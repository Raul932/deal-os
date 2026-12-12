# Add a creator and index it on demand (issue #52): design

Implementation plan: `docs/superpowers/plans/2026-12-12-52-add-creator-index.md`

## Context

Issue #52 (S3, H7–H8) is Dev 1's second Slice 3 task, after #51. Gate S3 (#55, AC-14) needs a new organization with two creators added by hand, both reaching `ready`, then a brief run to a priced offer. Marcu's Setup UI (Add creator form with live status and retry, CSV upload) consumes these endpoints.

What's true today (found while planning):
- **#51 is being built** on `be/51-orgs-sponsors-catalog` in `D:\Hackstage\deal-os-51`, cut from #11's branch (`be/11-run-endpoint-offer`, PR #71 open). #52 edits the same files (`services/orgs.py`, `api/sponsors.py`) and needs #51's `redetect_org` and category check, plus #11's `POST /api/briefs/run`.
- **Still stubs** (`api/creators.py`): `POST /api/creators`, `POST /api/creators/import`, `POST /api/creators/{id}/reindex`. `POST /api/sponsors/import` is a stub too (#51 leaves it). `GET /api/creators` is real and already returns `index_status` and `index_error` (`services/creators.list_creator_summaries`).
- **The contract fits:** `CreatorCreate`, `CreatorSummary` (`index_status`, `index_error`), `ImportCounts` and `IndexStatus = pending|indexing|ready|failed` exist. **No shared file changes**, and `pnpm types` gives no diff.
- **Ingestion exists:**
  - `services/ingest.py`: `_set_status`, `_youtube_posts` (resolves a handle through `YouTubeClient.resolve_channel_id`, i.e. `channels?forHandle=`) and `ingest_creator`, which does both platforms and marks `failed` on **any** error. It is used by `scripts/ingest.py`.
  - `tiktok_apify.latest_posts`: a synchronous Apify run of up to 300 s. An import file in `data/imports/apify/tiktok/` wins over the actor.
  - `content.upsert_content_items` and `refresh_creator_metrics`.
  - `ledger.detect_creator(conn, org_id, creator_id)` runs Layer 1. It downloads TikTok covers, never raises, and takes `http=`.
- **Writes:**
  - `orgs.add_creator` upserts by exact name and raises `EntityNotFoundError` for an entity outside the org.
  - `orgs.import_creators_csv` and `import_sponsors_csv` exist. `seed_org.seed_demo_org(conn)` builds the demo organization from `backend/seed/`.
- **Every external call is cached** (`cache.cached`). A failed fetch is not stored. With `DEMO_MODE=1` a miss raises `CacheMissError`.
- **`test_no_search_list.py`** already fails the build if any `.py` file names the search endpoint.
- **Tests:**
  - YouTube is faked with `httpx2.MockTransport` over `tests/fixtures/youtube/*.json`. `test_ingest.fake_tiktok` monkeypatches `ingest.latest_posts`.
  - `conftest` points `DATA_DIR` at a temp folder, so `connect()` in a background task opens the same test database.
  - Starlette's `TestClient` runs background tasks before `client.post` returns.
- **Seed brands:** Braun, Remington and Philips are not in `seed/brands.csv`, so they are safe names for the second org in the isolation test.

---

## Design

**Intent.** Gate S3 says any organization can be set up without scripts. A creator typed into the app must become usable for briefs without anyone running `scripts.ingest` and `scripts.detect`. The status must always say where it is (pending, indexing, ready, or failed with a reason), and a creator must never get stuck.

**Goals:** the eight acceptance criteria of #52. **Non-goals:**
- the Setup UI (Marcu)
- editing or deleting creators
- Instagram ingestion
- Layers 2 and 3
- a persistent job queue that survives restarts

**Anti-goals:**
- any use of `search.list`
- a creator stuck on `pending` or `indexing` for good
- a slow or failing TikTok run blocking `ready` when YouTube worked
- a CSV import that silently starts indexing creators it did not touch
- any row of another organization in a response

**Approaches** (Raul's picks)
- **Branch: now, on top of #51 (Raul).** A worktree `deal-os-52` is cut from `be/51-orgs-sponsors-catalog`'s current head. The creator tasks (2–4) come first, because they barely touch #51's code. The branch is rebased onto the finished #51 before Task 5, the sponsor import and the isolation test. Rejected: waiting for #51, which gains no conflicts saved for an hour lost.
- **CSV creators: indexed automatically, one at a time (Raul).** Rejected: leaving them `pending` until someone presses reindex. That leaves a list on pending, against the AC's spirit.
- **TikTok fails after YouTube is ready: stay `ready` with a note (Raul).** `index_error = "TikTok: <reason>"`. Rejected: turning the creator `failed`, which contradicts "YouTube alone is enough to reach ready".
- **Background mechanism: FastAPI `BackgroundTasks` (my call).** The response is sent, then the task runs in the threadpool. Tests see the final state when `client.post` returns. Rejected: a hand-rolled worker thread and queue. It needs draining in tests and adds lifecycle code. A hackathon server on a laptop doesn't need it.

**Decisions** (Raul's where marked, otherwise my calls)
1. **`POST /api/creators`** calls `orgs.create_creator(conn, org_id, data, youtube) -> CreatorSummary`.
   - **Name:** blank → 422 `"Type a name"`. A name equal by `fold` to one in the org → 409 `"{name} already exists"`.
   - **Own brand:** `entity_id` outside the org → 422 `"Unknown own brand: {id}"`. `is_roster` comes from the body: own brand = roster, watchlist = `is_roster: false`.
   - **Handles** are normalized: `@x`, `x` and `https://www.youtube.com/@x` (or `tiktok.com/@x`) all become `@x`. Neither a YouTube handle nor a channel ID nor a TikTok handle → 422 `"Give a YouTube or TikTok handle"`.
   - **YouTube** (only when no `youtube_channel_id` is given): `youtube.resolve_channel_id(handle)`.
     - not found → 422 `"No YouTube channel has the handle @x"`, and nothing is saved
     - no `YOUTUBE_API_KEY` → 503
     - `YouTubeError` → 502
     - `CacheMissError` → 503 with the demo-mode text
   - Then `add_creator` saves it with the resolved `youtube_channel_id` and `index_status = 'pending'`. The route returns 201 with the summary (`pending`) and adds `index_creators(org_id, [id], deps)` as a background task.
2. **`services/indexing.py`.**
   - `IndexDeps(youtube: YouTubeClient | None, tiktok_token: str | None, http: httpx2.Client | None)` is built by an `index_deps()` dependency in `api/deps.py` from the environment. Tests override it.
   - A module-level `_running: set[int]` behind a `threading.Lock`, with `claim(id) -> bool` and `release(id)`.
   - **`index_creator(org_id, creator_id, deps)`** opens its own `connect()` and never raises:
     1. `indexing`, with the error cleared.
     2. **First phase.** YouTube if it has a channel or handle, otherwise TikTok: posts → `upsert_content_items` → `refresh_creator_metrics` → `ledger.detect_creator`. An error on YouTube with a TikTok handle makes TikTok the first phase (a failure there ends `failed` with both reasons; success ends `ready` with `index_error = "YouTube: <reason>"`); an error with nothing else to try → `failed` with the reason.
     3. `ready`.
     4. **Second phase,** if it has both: TikTok → upsert → metrics → `detect_creator`. An error leaves `ready` with `index_error = "TikTok: <reason>"`.
     5. Anything unexpected → `failed` with `type(error).__name__` if there is no message. Always `release` in `finally`.
   - **`index_creators(org_id, ids, deps)`** runs them one after another and skips ids it cannot `claim`.
   - Helpers are split out of `ingest.py` (`fetch_youtube_posts`, `fetch_tiktok_posts`) and reused. **`ingest_creator` and `scripts/ingest.py` keep their behaviour.**
3. **`POST /api/creators/{id}/reindex`.**
   - 404 if the creator is not in the org.
   - 409 `"{name} is already indexing"` if it is claimed.
   - Otherwise it sets `pending`, clears the error, returns the summary and queues `index_creators`.
   - It is allowed from any other status: `failed`, a `pending` seed creator, or a `ready` one. Fetches come from the cache, and a failure was never cached.
4. **Startup sweep (my call).** In `main.lifespan`, `indexing.sweep_interrupted(conn)` sets every `indexing` creator, and every `pending` one that has a handle (the app queued it and the run never reached it), to `failed` with `"Indexing stopped when the server restarted: press reindex"`. There is no known gap: a creator queued when the server stops shows `failed` with that text, and reindex brings it back. An imported row with no handle is saved `failed` with "No YouTube or TikTok handle". The demo org's 20 seed creators have no handle, are `pending` by design and are not touched.
5. **`POST /api/creators/import` (Raul: auto-index).**
   - The upload is decoded as `utf-8-sig`. Anything else → 422 `"The file is not UTF-8 CSV"`. A missing column → 422 with its `ValueError` text.
   - It calls `orgs.import_creator_rows(conn, org_id, text) -> tuple[ImportCounts, list[int]]`. `import_creators_csv` becomes a wrapper over it, so `seed_org.py` is unchanged.
   - Of the ids it touched, those not `ready` and with a YouTube or TikTok handle or channel are queued in one `index_creators` task, one at a time. It returns `ImportCounts`.
   - The import does **not** resolve handles up front, because that would cost a request per row. An unknown handle shows up as `failed` on its row.
6. **`POST /api/sponsors/import`.** The same decoding → `import_sponsors_csv` (with #51's unknown-category skip). Then `ledger.redetect_org(conn, org_id)` runs once if anything was created or updated. It returns `ImportCounts`.
7. **Isolation test** (`tests/test_org_isolation.py`).
   - **The demo org:** `seed_demo_org(conn)` with the real seed files. Two of its creators get YouTube posts and a Layer 1 run, and one demo brief is run to an offer.
   - **Org B, through the API only:** `POST /api/orgs`; one own brand; two creators (YouTube faked, TikTok monkeypatched); sponsors Braun (beauty, competitors Remington, Philips) and Remington. Then a Braun brief through `POST /api/briefs/run` → an offer.
   - **Check:** every org-B response is collected, from those calls plus `GET /api/orgs/{B}`, `/api/entities`, `/api/creators`, `/api/creators/{id}` for each creator, `/api/sponsors` and `/api/offers/{id}`. None contains a demo creator name, entity name or sponsor brand, and no creator id in them belongs to the demo org. The reverse holds for the demo org's lists.


---

## Real runs (2026-12-12, real database, real `YOUTUBE_API_KEY` and `APIFY_TOKEN`)

Backend from this branch on port 8052. A new organization, "Creator Check" (id 4).

**No seed creator with handles was still `pending`.** In the demo org, every seed creator with a YouTube or TikTok handle is already `ready`, and the 20 `pending` ones have no handles. So the reindex check ran on a Creator Check creator, and the demo org was not touched.

| Step | Result |
|---|---|
| `POST /api/creators` Theo Zeciu (`https://www.youtube.com/@theozeciu`, `theozeciu`) | 201 in 0.18 s, `pending`, handles `@theozeciu`, channel `UCWqGogE346kgF_RinYKtCtw` resolved. `ready` 3 s later, median views 129,937 (cached fetches) |
| `POST /api/creators` `@this-handle-does-not-exist-52` | 422 `No YouTube channel has the handle @this-handle-does-not-exist-52`, nothing saved |
| `POST /api/creators` MrBeast (`@MrBeast`, `https://www.tiktok.com/@mrbeast`): a creator never fetched before | 201 `pending`, channel `UCX6OQ3DkcsbYNE6H8uQQuVA`. 13:22:40 `indexing` → 13:22:42 `ready` with 10 YouTube posts in `content_items` → 13:23:08 10 TikTok posts too (live Apify run), still `ready`, no error |
| `POST /api/creators/28/reindex` | 200 `pending` → `ready` |
| `POST /api/creators/1/reindex` with `X-Org-Id: 4` (a demo creator) | 404 `Creator not found` |
| `POST /api/creators/import` (Costi Max, Albert NBN) | `{"created":2,"updated":0,"skipped":0,"errors":[]}`. Both `ready` 4 s later (median views 10,382 and 1,320,141) |
| `POST /api/sponsors/import` (Braun, Remington, a `furniture` row) | `{"created":2,"updated":0,"skipped":1,"errors":["row 3: unknown category furniture"]}` |
| Demo org `GET /api/creators` | 27 creators, none of Creator Check's (ids 28–31) |

The server log had no errors.
