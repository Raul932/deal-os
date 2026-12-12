# Add a creator and index it on demand (issue #52) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules: no agent code reviews (skip any "final review" step); never merge (open the PR, get CI green, stop). Raul says when and which tasks run.

**Goal:** A creator can be added from the app (name, own brand or watchlist, YouTube and TikTok handles). The YouTube handle is resolved at once (1 unit). The creator is saved as `pending` and indexed in the background: posts, metrics, Layer 1. It moves to `ready` or to `failed` with a reason, and failed creators can be retried. CSV import for creators (auto-indexed) and sponsors. A test proves that a second organization never sees the demo organization's rows.

**Architecture:** `services/orgs.py` validates the creator, normalizes its handles, resolves the channel and saves it. A new `services/indexing.py` runs each creator in two phases on its own DB connection: the first platform plus Layer 1 sets `ready`, then TikTok is added. FastAPI `BackgroundTasks` start it. An in-process "running" set stops two runs of the same creator. At startup, a creator left `indexing` is set to `failed`.

**Tech Stack:** Python 3.11, `uv`, FastAPI (`BackgroundTasks`, `UploadFile`), Pydantic v2, SQLite, `httpx2` `MockTransport` in tests, pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-52-add-creator-index-design.md` 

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
     2. **First phase.** YouTube if it has a channel or handle, otherwise TikTok: posts → `upsert_content_items` → `refresh_creator_metrics` → `ledger.detect_creator`. Any error → `failed` with the reason, then stop.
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
4. **Startup sweep (my call).** In `main.lifespan`, `indexing.sweep_interrupted(conn)` sets every `indexing` creator to `failed` with `"Indexing stopped when the server restarted: press reindex"`. Known gap: an imported creator still queued when the server stops stays `pending`. Reindex brings it back. The demo org's 20 seed creators are `pending` by design and are not touched.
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

## Global Constraints

- Python only through `uv run` from `backend/`. `ruff`, `pyright` strict and `pytest` stay green. `pnpm check` is green before the PR.
- No shared file changes (`schemas.py`, `contracts/`, `.env.example`, root `package.json`). If one turns out to be needed, stop and ask Raul to tell Marcu first.
- Every read and write is scoped by `org_id`. Another org's id gives 404.
- Tests never touch the network or the real `data/`. YouTube goes through `MockTransport` and fixtures. TikTok goes through a monkeypatched `latest_posts`. Cover downloads go through a monkeypatched `ledger.download_cover` (or a `MockTransport` `http`).
- Never `search.list` (`test_no_search_list.py` guards it).
- One agent per working tree: #52 gets `D:\Hackstage\deal-os-52`, and `deal-os-51` stays the #51 agent's. Never force-push. Rebase onto the finished #51 branch before Task 5. Once #51 (and #11) merge, run `git rebase --onto origin/main be/51-orgs-sponsors-catalog` before the first push.

## Review Focus

1. **A creator never stuck:** a background exception and a server restart mid-index both end in `failed` with a reason (Tasks 3, 4).
2. **`ready` before TikTok:** when the TikTok fetch is called, the creator is already `ready` with YouTube posts stored (Task 3).
3. **Reindex twice at once** → the second is 409, and only one run happens (Task 4).
4. **A CSV import queues only the rows it touched** that are not ready and have a handle. It never queues the demo org's other `pending` seed creators (Task 4).
5. **The isolation test** compares by name and by id, in both directions (Task 5).

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/services/indexing.py` (new) | `IndexDeps`, `claim`/`release`, `index_creator`, `index_creators`, `sweep_interrupted` |
| `backend/app/services/ingest.py` | Split out `fetch_youtube_posts`, `fetch_tiktok_posts`; `ingest_creator` unchanged in behaviour |
| `backend/app/services/orgs.py` | + `CreatorExistsError`, `NoHandleError`, `HandleNotFoundError`, `normalize_handle`, `create_creator`, `import_creator_rows` (`import_creators_csv` wraps it) |
| `backend/app/api/deps.py` | + `index_deps()`, `youtube_http_errors()` (YouTubeError → 502, missing key / CacheMissError → 503) |
| `backend/app/api/creators.py` | Real `POST /creators`, `/creators/import`, `/creators/{id}/reindex` |
| `backend/app/api/sponsors.py` | Real `POST /sponsors/import` |
| `backend/app/main.py` | Lifespan calls `sweep_interrupted` |
| Tests | `test_indexing.py`, `test_org_isolation.py` (new); `test_creators_api.py`, `test_orgs_service.py`, `test_sponsors_api.py`, `test_contract.py`, `test_ingest.py` |

---

### Task 1: Worktree, branch and docs

- [ ] **Step 1:** From `D:\Hackstage\deal-os`, run `git worktree add ../deal-os-52 -b be/52-add-creator-index be/51-orgs-sponsors-catalog`. Run `uv run pytest -q` in `backend/` to get a baseline. It should pass, or fail only in #51 work in progress; note which.
- [ ] **Step 2:** Write the spec `docs/superpowers/specs/2026-12-12-52-add-creator-index-design.md` (the Context and Design sections) and this plan as `docs/superpowers/plans/2026-12-12-52-add-creator-index.md`. Commit both by path: `Plan issue #52: add a creator and index it on demand`.

### Task 2: `POST /api/creators` resolves and saves as pending (AC 1, AC 4 first half)

**Files:** Create `app/services/indexing.py` (only `IndexDeps` for now). Modify `app/services/orgs.py`, `app/api/deps.py`, `app/api/creators.py`, `tests/test_creators_api.py`, `tests/test_orgs_service.py`, `tests/test_contract.py`.

**Produces:**
```python
# indexing.py
@dataclass(frozen=True)
class IndexDeps: youtube: YouTubeClient | None; tiktok_token: str | None; http: httpx2.Client | None = None
# orgs.py
class CreatorExistsError(ValueError): ...
class NoHandleError(ValueError): ...
class HandleNotFoundError(ValueError): ...      # args[0] = "@handle"
def normalize_handle(value: str | None, site: Literal["youtube", "tiktok"]) -> str | None
def create_creator(conn, org_id: int, data: CreatorCreate, youtube: YouTubeClient | None) -> CreatorSummary
# deps.py
def index_deps() -> IndexDeps
@contextmanager
def youtube_http_errors() -> Iterator[None]
```

- [ ] **Step 1: Failing tests** (YouTube through `MockTransport` serving `channels_handle.json`; a no-items body for an unknown handle; the background task stubbed with a recorder):
  - `test_create_resolves_handle_and_returns_pending`: POST `{"name": "Ana", "youtube_handle": "https://www.youtube.com/@ana", "tiktok_handle": "ana"}` → 201, `index_status == "pending"`, `handles.youtube_channel_id` == the fixture's ID, and the handles are `@ana`. The transport saw exactly one `channels` request with `forHandle=ana`.
  - `test_unknown_handle_is_422_and_saves_nothing`: → 422 `"No YouTube channel has the handle @nobody"`, and `GET /api/creators` is `[]`.
  - `test_no_handle_is_422`, `test_blank_name_is_422`, `test_duplicate_name_is_409` ("ana" when "Ana" exists), `test_entity_from_other_org_is_422`.
  - `test_missing_youtube_key_is_503`: `index_deps` overridden with `youtube=None`.
  - `test_tiktok_only_makes_no_youtube_call`.
  - `test_orgs_service.py::test_normalize_handle` covers the URL, `@`, blank and whitespace forms.
- [ ] **Step 2:** `uv run pytest tests/test_creators_api.py tests/test_orgs_service.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement Decision 1, adding the background task call as a no-op seam that Task 3 fills. In `test_contract.py`, move `POST /api/creators` to `REAL_CASES`.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS.
- [ ] **Step 5:** Commit: `Add a creator through the API: resolve the handle, save as pending (#52)`.

### Task 3: Background indexing, YouTube first, TikTok after (AC 2, AC 3, AC 4 second half)

**Files:** Create `tests/test_indexing.py`. Modify `app/services/indexing.py`, `app/services/ingest.py`, `app/api/creators.py`, `app/main.py`, `tests/test_ingest.py` (only if helpers move).

**Consumes:** `IndexDeps`, `index_deps()`, `create_creator` (Task 2).
**Produces:**
```python
# ingest.py (split out of ingest_creator; it calls them)
def fetch_youtube_posts(conn, creator: sqlite3.Row, youtube: YouTubeClient | None) -> list[IngestedPost]
def fetch_tiktok_posts(creator: sqlite3.Row, token: str | None, http: httpx2.Client | None) -> list[IngestedPost]
# indexing.py
def claim(creator_id: int) -> bool
def release(creator_id: int) -> None
def index_creator(org_id: int, creator_id: int, deps: IndexDeps) -> None
def index_creators(org_id: int, creator_ids: Sequence[int], deps: IndexDeps) -> None
def sweep_interrupted(conn) -> int
```

- [ ] **Step 1: Failing tests** (`test_indexing.py`; `download_cover` is monkeypatched to return `None`):
  - `test_youtube_and_tiktok_reach_ready_with_posts`: the creator ends `ready` with no error. `content_items` has 10 YouTube and 10 TikTok rows. Metrics are set, and a branded `#ad` post in the fixtures has a `layer1_text` exposure.
  - `test_ready_before_tiktok_runs`: the fake `latest_posts` records `index_status` and the YouTube row count when called → `("ready", 10)`.
  - `test_tiktok_failure_keeps_ready_with_note`: TikTok raises `ApifyError("actor returned 502")` → `ready`, `index_error == "TikTok: actor returned 502"`, and YouTube posts are kept.
  - `test_youtube_failure_is_failed_with_reason`: the transport returns 500 → `failed`, `"videos returned 500"` (or the endpoint that failed), and TikTok is not attempted.
  - `test_tiktok_only_creator_reaches_ready`.
  - `test_unexpected_error_is_failed_not_stuck`: `refresh_creator_metrics` raises `RuntimeError()` → `failed`, `"RuntimeError"`, and the creator is released.
  - `test_claimed_creator_is_skipped`.
  - `test_sweep_interrupted`: `indexing` → `failed` with the restart text. `pending`, `ready` and `failed` creators are untouched.
  - In `test_creators_api.py`, `test_post_then_get_shows_ready`: POST returns `pending`. The following `GET /api/creators` shows `ready` with the posts' metrics (the `TestClient` ran the task).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement Decisions 2 and 4. Wire `BackgroundTasks` into `create_creator`'s route, and call the sweep in `main.lifespan`. Confirm `test_ingest.py` still passes unchanged.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS.
- [ ] **Step 5:** Commit: `Index a new creator in the background: ready on YouTube, TikTok after (#52)`.

### Task 4: Reindex and the creators CSV import (AC 2 retry, AC 5 creators)

**Files:** Modify `app/services/orgs.py`, `app/api/creators.py`, `tests/test_creators_api.py`, `tests/test_orgs_service.py`, `tests/test_contract.py`.

**Consumes:** `claim`, `index_creators`, `IndexDeps` (Task 3).
**Produces:** `import_creator_rows(conn, org_id, text, *, force_watchlist=False) -> tuple[ImportCounts, list[int]]`. `import_creators_csv` returns its `[0]`.

- [ ] **Step 1: Failing tests.**
  - `test_reindex_brings_failed_to_ready`: first run with YouTube returning 500 → `failed`. Fix the transport, then `POST /reindex` → 200 `pending`, and the next GET shows `ready`.
  - `test_reindex_other_org_is_404`.
  - `test_reindex_while_running_is_409`: `claim(id)` beforehand → 409 `"Ana is already indexing"`.
  - `test_import_creators_counts_and_indexes_touched_rows`: the org already has a seeded `pending` creator "Old One" with a handle. The CSV (seed columns, BOM, one blank-name row) has two new creators with handles and one without. Result: `created == 3`, `skipped == 1`, and the errors name the row. Both new creators with handles end `ready`; the one without stays `pending`; "Old One" stays `pending` and was never claimed.
  - `test_import_bad_file_is_422`: non-UTF-8 bytes, and a CSV without `name`.
  - `test_seed_org.py` still passes (the wrapper is unchanged for `seed_org.py`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement Decisions 3 and 5. In `test_contract.py`, move `POST /api/creators/import` and `/reindex` to `REAL_CASES`.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright`. Expected: PASS.
- [ ] **Step 5:** Commit: `Reindex a creator and import creators from CSV, indexed one at a time (#52)`.

### Task 5: Sponsors CSV import and the isolation test (AC 5 sponsors, AC 6)

**Precondition:** #51 is finished (all its tasks committed on `be/51-orgs-sponsors-catalog`). Rebase this local branch onto it (`git rebase be/51-orgs-sponsors-catalog`), or onto `origin/main` if #51 has merged. Then run `uv run pytest -q`: it should PASS.

**Files:** Create `tests/test_org_isolation.py`. Modify `app/api/sponsors.py`, `tests/test_sponsors_api.py`, `tests/test_contract.py`.

- [ ] **Step 1: Failing tests.**
  - `test_import_sponsors_counts_and_reruns_layer1`: a creator's old post says "Vlog cu Braun #ad". The CSV in `brands.csv` columns has Braun (beauty), a `furniture` row and a duplicate Braun row. Result: `created 1, updated 1, skipped 1`, and the ledger now has a Braun `layer1_text` row.
  - `test_import_sponsors_other_org_untouched`.
  - `test_org_isolation.py::test_second_org_sees_nothing_of_the_demo_org`, as in Decision 7, plus the reverse check.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement Decision 6. Move `POST /api/sponsors/import` to `REAL_CASES`.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check`. Expected: PASS.
- [ ] **Step 5:** Commit: `Import sponsors from CSV; a second organization sees nothing of the demo (#52)`.

### Task 6: Real data, acceptance and PR (Done when, AC 1–8)

- [ ] **Step 1:** Start the backend on the real database (`uv run uvicorn app.main:app` in `backend/`, with `YOUTUBE_API_KEY` and `APIFY_TOKEN` in `.env`). With `curl`:
  - `POST /api/orgs {"name":"Creator Check"}`.
  - `POST /api/creators` with the handles of a seed creator that has YouTube and TikTok and is still `pending` in the demo org. Pick it from `seed/creators.csv` and a read-only SQL query. It returns `pending` at once.
  - Poll `GET /api/creators` (with `X-Org-Id` = Creator Check) until `ready`. A read-only SQL query shows real YouTube posts in `content_items`, and later TikTok posts too.
  - `POST /api/creators` with `@this-handle-does-not-exist-52` → 422 with the clear message.
  - `POST /api/creators/{id}/reindex` on one of the demo org's `pending` seed creators → `ready` with real posts.
  - `POST /api/creators/import` with a two-row CSV → counts, and both rows move to `ready`.
  - `POST /api/sponsors/import` → counts.
  - The demo org's `GET /api/creators` does not show Creator Check's rows.
- [ ] **Step 2:** Paste the outputs into the spec under "Real runs". `pnpm check` from the repo root is green, and `pnpm types` gives no diff. Commit: `Record the #52 creator endpoints on real data (#52)`.
- [ ] **Step 3:** Tick #52's checklist and acceptance criteria with a targeted edit (`gh issue view 52 --json body`, then `gh issue edit 52 --body-file`). Never run `fresh-repo/create-issues.mjs`. Update this plan if the work changed it.
- [ ] **Step 4:** If #51 has merged, rebase per Global Constraints. Push and run `gh pr create` with "Closes #52", the real-run outputs, and a note for Marcu (Setup UI):
  - `POST /api/creators` errors: 422 messages, 409 for a duplicate, 503/502 for YouTube problems
  - poll `GET /api/creators` for the status
  - `ready` can carry a `TikTok: …` note in `index_error`
  - reindex gives 409 while a run is going
  - the imports return counts, and imported creators index one at a time
  - no contract change
- [ ] **Step 5:** `gh pr checks --watch`. Fix any red check on the branch. When all are green, **stop and report the PR link**: the review pipeline merges.

## AC trace

| AC | Task |
|---|---|
| 1 `POST /api/creators` resolves with `forHandle`, returns `pending` at once, no `search.list` | 2, 6 (`test_no_search_list.py` stays green) |
| 2 Status pending → indexing → ready; `failed` with reason; reindex brings it to ready | 3, 4, 6 |
| 3 YouTube alone reaches ready; TikTok added when its run finishes | 3 |
| 4 Unresolved handle gives a clear error; no creator stuck on pending | 2, 3 (sweep, never-raise), 6 |
| 5 Creators and sponsors CSV import, seed columns, counts | 4, 5, 6 |
| 6 `test_org_isolation.py`: second org runs a brief, no demo row in any response | 5 |
| 7 An API-added creator reaches ready with real posts in `content_items` | 6 |
| 8 `pnpm check:be` passes | every task, 6 |

## Verification (end to end)

1. `uv run pytest -q` (offline), `uv run pyright` and `pnpm check` are green. `pnpm types` gives no diff.
2. On the running backend with the real database: a creator added through the API answers `pending` at once and reaches `ready` with real YouTube posts. TikTok posts follow.
3. A bad handle gives 422 and saves nothing. A demo seed creator brought through reindex reaches `ready`.
4. The imports return counts. Imported creators move to `ready` one at a time. A sponsor import reruns Layer 1.
5. The isolation test passes. Gate S3 (#55) can then be clicked through once Marcu's Setup UI lands.

## Changes during the build

- **#51 merged first** (PR #73, with a review fix). The branch was rebased onto `origin/main` before Task 5. One import-line conflict in `orgs.py` was resolved.
- **`YouTubeKeyMissingError`** was added to `orgs.py`, so a missing key maps to 503 apart from `YouTubeError` (502).
- **Claims.** `index_creator` expects the caller to hold the creator's claim and releases it. `index_creators` claims each id. Reindex claims in the route before queueing, so two quick reindexes cannot both queue a run.
- **No handle.** A creator with no handle at all ends `failed` with "No YouTube or TikTok handle".
- **The creators import** also normalizes handles to `@x`. The seed CSV already uses `@x`, so `seed_org.py` is unchanged.
- **Shared decoding.** `deps.csv_text` decodes both uploads.
- **The Layer 1 check** in `test_indexing.py` uses a fake TikTok post naming Glovo, because no fixture post names a brand.
- **`test_briefs_run._run` became `run_brief`**, so the isolation test can reuse it under pyright strict. The isolation test also has positive controls.
- **Contract.** `pnpm types` now gives a description-only diff, from the route docstrings. It was regenerated and committed.
- **Real runs (Task 6).** No demo seed creator with handles was still `pending`. So reindex ran on a Creator Check creator, and a never-fetched creator proved the live fetch. The demo org was not touched.
