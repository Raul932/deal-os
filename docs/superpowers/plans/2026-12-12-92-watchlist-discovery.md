# Watchlist discovery Implementation Plan (issue #92)

**Spec:** `docs/superpowers/specs/2026-12-12-92-watchlist-discovery-design.md`


> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override skills: no reviewer subagents, no final branch review, never merge (CLAUDE.md → Rules).

**Goal:** Outside creators enter the Global Records watchlist only from a source with a stored reason and evidence link, ranked strongest first, promoted and indexed.

**Architecture:** Two new tables (`watch_candidates`, `watch_reasons`) behind one service, `backend/app/services/watchlist.py`, fed by two sources (a cached YouTube trending call in `youtube.py`, and the Chrome discovery files). A new router `backend/app/api/watchlist.py` exposes discover/list/watch/dismiss; promotion reuses `orgs.add_creator` and `indexing.index_creators`. `creators.py` adds the reasons to the profile.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, httpx2, pytest; `uv run` from `backend/`.

**Spec:** the Design section above → `docs/superpowers/specs/2026-12-12-92-watchlist-discovery-design.md`.

## Global Constraints

- Never the YouTube search endpoint; `test_no_search_list` must pass. Trending is `videos.list chart=mostPopular regionCode=RO maxResults=50`.
- Every external call goes through `cache.cached` under `data/cache/`; the trending request includes the day.
- `schemas.py` and `contracts/` are shared: Raul tells Marcu before Task 1 lands. Run `pnpm types` after changing response models and commit the generated files.
- Mock fixtures: URLs only on `example.com` / `placehold.co`; creator names end in ` (mock)`.
- Reason texts exactly: `Trending in Romania, position {n} on {YYYY-MM-DD}`, `Paid post for {brand} on {YYYY-MM-DD}`, `Added by the agency on {YYYY-MM-DD}`.
- Config: `watchlist_auto_promote: 15`, `watchlist_trending_results: 50` in `backend/config/pricing.yaml`.
- Branch `be/92-watchlist-discovery` from fresh `origin/main`, in a new worktree `D:\Hackstage\deal-os-92`. `pnpm check:be` green before the PR. Agents never merge.

## Review Focus

1. A discovery file that is not valid JSON or not a list: skipped with a note, the run still succeeds (test in Task 4).
2. A trending channel with no `customUrl`: still a candidate (channel id only), and a roster creator with that channel id still excludes it (Task 4).
3. Running discover twice: no duplicate candidates or reasons, and watching never exceeds 15 (Task 5).
4. A dismissed candidate found again: reasons refresh, never auto-promoted (Task 5).
5. No YouTube key, or a DEMO_MODE cache miss: trending skipped with a note, paid posts still produce candidates (Task 5).

---

### Task 1: Worktree, docs and the contract

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-92-watchlist-discovery-design.md`, `docs/superpowers/plans/2026-12-12-92-watchlist-discovery.md` (from this file)
- Modify: `backend/app/models/schemas.py`
- Create: `backend/app/services/watchlist.py` (only `ChromeDiscoveryRow` for now)
- Create: `contracts/mocks/watch_candidates.json`, `contracts/mocks/chrome_discovery.json`
- Modify: `backend/tests/registry.py`, `backend/tests/test_mocks.py` (count 28 → 30)
- Regenerated: `contracts/openapi.json`, `frontend/lib/types.ts`

**Interfaces — Produces:**
- `schemas.py`: `WatchStatus = Literal["candidate", "watching", "dismissed"]`, `WatchSource = Literal["youtube_trending", "paid_post", "manual"]`, `WatchReason(source: WatchSource, text: str, evidence_url: str, seen_on: date)`, `WatchCandidate(id: int, name: str, platform: Platform, handles: Handles, avatar_url: str | None = None, status: WatchStatus, creator_id: int | None = None, first_seen: date, last_seen: date, reasons: list[WatchReason])`, `WatchDiscovery(new_candidates: int, promoted_ids: list[int], notes: list[str], candidates: list[WatchCandidate])`; `CreatorProfile.watch_reasons: list[WatchReason] = []`.
- `watchlist.py`: `class ChromeDiscoveryRow(BaseModel)`: `platform: Platform`, `handle: str` (min length 1), `display_name: str | None = None`, `brand: str`, `post_url: str`, `posted_at: date`, `disclosure: str` (min length 1). A datetime string like `2026-12-03T10:00:00+00:00` must validate (use a `field_validator(mode="before")` that cuts to the date part).

- [ ] **Step 1:** `git fetch && git worktree add -b be/92-watchlist-discovery D:/Hackstage/deal-os-92 origin/main`; work there from now on. Copy the Design section into the spec path and the plan part into the plan path.
- [ ] **Step 2: Failing tests.** In `registry.py` add `"watch_candidates": (WatchCandidate, True)` and `"chrome_discovery": (ChromeDiscoveryRow, True)`; in `test_mocks.py` change the count to 30. Add `test_chrome_discovery_accepts_a_datetime_post_date` in `backend/tests/test_watchlist.py`: `ChromeDiscoveryRow.model_validate({... "posted_at": "2026-12-03T10:00:00+00:00"}).posted_at == date(2026, 12, 3)`.
- [ ] **Step 3:** Run `uv run pytest tests/test_mocks.py tests/test_watchlist.py -q` → FAIL (missing names/files).
- [ ] **Step 4:** Add the schemas and `ChromeDiscoveryRow`. Write `watch_candidates.json`: 3 candidates ("Ana Nouă (mock)" watching with 2 reasons youtube_trending + paid_post, "Radu Test (mock)" candidate with 1 paid_post, "Ioana Veche (mock)" dismissed), URLs on example.com. Write `chrome_discovery.json`: 3 rows (instagram, tiktok; one `posted_at` as datetime), URLs on example.com.
- [ ] **Step 5:** Tests pass; `pnpm types` from the repo root; `pnpm check:be`.
- [ ] **Step 6:** Commit `Watchlist contract: candidates, reasons and the Chrome discovery row (#92)`. Push the branch; Raul sends Marcu the two fixture paths (the discovery shape for #91).

### Task 2: Tables and config

**Files:** Modify `backend/app/models/db.py`, `backend/config/pricing.yaml`, `backend/app/config.py`, `backend/tests/test_db.py`, `backend/tests/test_config.py`

**Interfaces — Produces:** tables `watch_candidates`, `watch_reasons` exactly as in the Design's Data model, appended to `TABLES`; `PricingConfig.watchlist_auto_promote: int`, `PricingConfig.watchlist_trending_results: int`.

- [ ] **Step 1: Failing tests.** `test_db.py`: the `TABLES` tuple assertion gains `"watch_candidates", "watch_reasons"` (rename the test to `test_creates_the_tables`); new `test_watch_reason_rejects_blank_evidence`: inserting a reason with `evidence_url = '  '` raises `sqlite3.IntegrityError`. `test_config.py`: key set gains the two keys; `load_pricing().watchlist_auto_promote == 15`, `.watchlist_trending_results == 50`.
- [ ] **Step 2:** Run them → FAIL.
- [ ] **Step 3:** Add the DDL to `SCHEMA` and the names to `TABLES`; add the yaml keys with a comment line; add the two fields.
- [ ] **Step 4:** `uv run pytest tests/test_db.py tests/test_config.py -q` → PASS.
- [ ] **Step 5:** Commit `Watchlist tables and config (#92)`.

### Task 3: YouTube trending in Romania

**Files:** Modify `backend/app/services/youtube.py`, `backend/tests/test_youtube.py` (Recorder routing); Create `backend/tests/fixtures/youtube/videos_most_popular.json`, `backend/tests/fixtures/youtube/channels_snippet.json`

**Interfaces — Produces:**
- `@dataclass(frozen=True) class TrendingVideo: position: int; video_id: str; channel_id: str; channel_title: str; channel_handle: str | None; avatar_url: str | None` (`url` property → `https://www.youtube.com/watch?v={video_id}`)
- `YouTubeClient.trending(self, day: date, region: str = "RO", limit: int = 50) -> list[TrendingVideo]`: `videos` with `part=snippet, chart=mostPopular, regionCode, maxResults`, then one `channels` call `part=snippet, id=<comma ids>` for `customUrl` (handle, `@` form) and the default thumbnail. `_get` gains a keyword `tag: dict[str, JsonValue] | None = None` merged into the cache request (`{"day": day.isoformat()}`), never sent to the API.

- [ ] **Step 1: Fixtures.** Record one real response of each call with the key (or write by hand in the API shape), trimmed to 8 videos: two from the same channel (positions 2 and 5), one channel without `customUrl`, one channel with `customUrl` `@outsideone` (title "Outside One"), the rest distinct. Task 4's tests rely on these. Recorder: `/videos` with `chart` param → `videos_most_popular.json`; `/channels` with `part=snippet` → `channels_snippet.json`.
- [ ] **Step 2: Failing tests** in `test_youtube.py`: `test_trending_maps_positions_and_handles` (8 items, positions 1–8 in order, `channel_handle` from `customUrl`, None for the channel without it); `test_trending_is_cached_per_day` (same day twice → 2 requests total; a different day → 2 more); `test_trending_never_calls_search` (every recorded path ends in `/videos` or `/channels`).
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement. **Step 5:** `uv run pytest tests/test_youtube.py tests/test_no_search_list.py -q` → PASS (AC 5).
- [ ] **Step 6:** Commit `YouTube trending in Romania, cached per day (#92)`.

### Task 4: Candidates store and the two sources

**Files:** Modify `backend/app/services/watchlist.py`; Create `backend/tests/fixtures/chrome/discovery/emag.json`; Test `backend/tests/test_watchlist.py`

**Interfaces — Consumes:** `TrendingVideo`, `YouTubeClient.trending` (Task 3); `orgs.fold`, `orgs.find_sponsor`, `orgs.normalize_handle`.
**Produces (all in `watchlist.py`):**
- `@dataclass(frozen=True) class Found`: `name: str, platform: Platform, source: WatchSource, subject: str, text: str, evidence_url: str, seen_on: date, youtube_channel_id: str | None = None, youtube_handle: str | None = None, tiktok_handle: str | None = None, instagram_handle: str | None = None, avatar_url: str | None = None`
- `handle_key(value: str | None) -> str | None` — strip, drop leading `@`, casefold; blank → None.
- `record_found(conn, org_id: int, found: Found, today: date) -> tuple[int | None, bool]` — candidate id (None when the person is a roster creator) and whether a candidate was created. Applies the Design's Identity, Roster exclusion and Merge rules; the reason upsert keeps the row with the newer `seen_on` (trending: same day → lower position wins).
- `list_candidates(conn, org_id: int, status: WatchStatus | None = None) -> list[WatchCandidate]` — Design's Order.
- `get_candidate(conn, org_id: int, candidate_id: int) -> WatchCandidate | None`
- `trending_found(videos: list[TrendingVideo], day: date) -> list[Found]` — one `Found` per channel at its best position; subject `"trending"`; platform `youtube`; handle in `youtube_handle`.
- `discovery_dir() -> Path` = `data_dir() / "imports" / "chrome" / "discovery"`
- `discovery_found(conn, org_id: int, directory: Path) -> tuple[list[Found], list[str]]` — rows for catalog brands only (subject and text use the catalog `Sponsor.brand`); handle into the field of its platform (`normalize_handle` for youtube/tiktok, bare for instagram); name = `display_name` or the handle; notes for an unreadable file, invalid rows (count per file) and a missing directory.

- [ ] **Step 1: Discovery test fixture** `emag.json` (rows, all with a disclosure): `outsideone` instagram, display "Outside One", eMAG, 2026-12-10; `newface` tiktok, eMAG, 2026-12-05; `newface` tiktok, Glovo, 2026-12-08; `selly` tiktok (roster, different case `SELLY`), Glovo; `ghost` instagram brand `NotInCatalog`; one row missing `disclosure`. Plus a second file `broken.json` containing `{not json`.
- [ ] **Step 2: Failing tests** (org seeded with `tests.test_ledger.seed_sponsors`; roster creators added with `orgs.add_creator`: "Selly" with `tiktok_handle="@selly"`, and one with `youtube_channel_id` = the fixture's position-1 channel):
  - `test_roster_creator_is_never_a_candidate` — by channel id, by handle in another case, by folded name; `record_found` returns `(None, False)` (AC 2).
  - `test_same_person_from_both_sources_is_one_candidate_with_two_reasons` — trending `@outsideone` + discovery `outsideone` → one candidate, reasons `{youtube_trending, paid_post}` (AC 3).
  - `test_reason_upsert_keeps_the_newest` — same brand, posts 12-01 then 12-05 → one reason dated 12-05; rerun with 12-01 → still 12-05.
  - `test_discovery_skips_other_brands_bad_rows_and_bad_files` — no `ghost`; notes mention `broken.json` and 1 invalid row.
  - `test_channel_without_handle_is_a_candidate` (Review Focus 2).
  - `test_candidates_and_order_from_recorded_sources` (AC 4): run `trending_found` on the Task 3 fixture (day 2026-12-12) and `discovery_found` on the fixture dir through `record_found`; assert the exact `list_candidates` names in order: first `Outside One` (2 reasons, newest 12-12), then `newface` (2 reasons, newest 12-08), then the trending-only channels in chart order (1 reason each, all 12-12, ties broken by id, which follows the order recorded); the roster channel absent; the duplicate channel has `position 2` in its text.
- [ ] **Step 3:** Run → FAIL. **Step 4:** Implement. **Step 5:** PASS.
- [ ] **Step 6:** Commit `Watchlist candidates from YouTube trending and Chrome paid posts (#92)`.

### Task 5: Promotion, dismiss, discover and the API

**Files:** Modify `backend/app/services/watchlist.py`; Create `backend/app/api/watchlist.py`; Modify `backend/app/api/__init__.py` (add `watchlist` to `scoped`); Test `backend/tests/test_watchlist.py`, `backend/tests/test_watchlist_api.py`, `backend/tests/test_org_isolation.py`

**Interfaces — Consumes:** Task 4; `orgs.add_creator`, `CreatorCreate`; `indexing.index_creators`, `IndexDeps`; `tiktok_apify.import_path`; `api.deps` (`Db`, `CurrentOrg`, `index_deps`).
**Produces:**
- `class MissingReasonError(ValueError)`, `class RosterClashError(ValueError)` (args[0] = creator name)
- `watch_candidate(conn, org_id: int, candidate_id: int) -> tuple[WatchCandidate, int | None] | None` — None if not in the org; the int is the new creator id to index (None when already watching or linked to an existing creator that is ready).
- `dismiss_candidate(conn, org_id: int, candidate_id: int) -> WatchCandidate | None`
- `discover(conn, org_id: int, youtube: YouTubeClient | None, today: date, top_n: int) -> tuple[WatchDiscovery, list[int]]` — runs both sources (trending errors `YouTubeError`/`CacheMissError` and no client → a note), records, promotes in order until `top_n` watching, adds a note per promoted creator with no YouTube channel/handle: TikTok without `import_path(handle)` file → `"TikTok @x has no Chrome export: indexing will use Apify"`; Instagram-only → `"Instagram x needs a Chrome export (#91) and Instagram indexing (#93)"`. Returns the result and the creator ids to index.
- Routes (handler names = operation ids): `discover_watchlist` `POST /watchlist/discover` → `WatchDiscovery`; `list_watch_candidates` `GET /watchlist/candidates?status=` → `list[WatchCandidate]`; `promote_watch_candidate` `POST /watchlist/candidates/{candidate_id}/watch` → `WatchCandidate` (404 / 422 `"This candidate has no reason with evidence"` / 409 `"<name> is on the roster"`); `dismiss_watch_candidate` `POST /watchlist/candidates/{candidate_id}/dismiss`. Indexing via `BackgroundTasks.add_task(index_creators, org.id, ids, deps)`. Module-level `today()` for tests, like `api/creators.py`.

- [ ] **Step 1: Failing service tests:**
  - `test_promotion_fails_without_a_reason` — a candidate row inserted with no reasons → `MissingReasonError`; no creator row added (AC 1).
  - `test_promotion_creates_an_outside_creator` — `is_roster=0`, handles copied, candidate `watching` with `creator_id`; promoting again returns `(candidate, None)`.
  - `test_promotion_refuses_a_roster_name_clash` — roster creator with the same name added after discovery → `RosterClashError`.
  - `test_discover_tops_up_to_n_and_is_idempotent` — top_n=2: 2 watching after the first run, still 2 and no new reasons after the second (Review Focus 3).
  - `test_dismissed_candidate_is_never_auto_promoted` (Review Focus 4).
  - `test_discover_without_youtube_still_reads_paid_posts` — `youtube=None` → note contains `YOUTUBE_API_KEY`; paid-post candidates exist (Review Focus 5).
  - `test_discover_notes_creators_without_a_chrome_export`.
- [ ] **Step 2: Failing API tests** (`test_watchlist_api.py`, `yt` fake from `test_creators_api`, Recorder serving the trending fixtures, `DATA_DIR` discovery dir holding the Task 4 fixture, `index_creators` monkeypatched to record calls): discover returns `WatchDiscovery` and queues the promoted ids; list is ordered; watch 422/404/409 paths; dismiss.
- [ ] **Step 3: Failing org isolation test** in `test_org_isolation.py`: `test_watchlist_is_org_scoped` — discover in org A (catalog has eMAG) and org B (empty catalog); B lists no paid-post candidates of A; `watch`/`dismiss` on A's candidate id with B's header → 404; A's promoted creators have `org_id = A` (AC 6).
- [ ] **Step 4:** Run → FAIL. **Step 5:** Implement. **Step 6:** PASS; `pnpm types`; `pnpm check:be`.
- [ ] **Step 7:** Commit `Watchlist discover, watch and dismiss endpoints (#92)`.

### Task 6: Manual reasons and the profile's "why watched"

**Files:** Modify `backend/app/services/watchlist.py`, `backend/app/api/creators.py`, `backend/app/services/creators.py`; Test `backend/tests/test_watchlist.py`, `backend/tests/test_creators_api.py`; update `contracts/mocks/creator_profile.json` only if its creator is a watchlist one (then add a reason).

**Interfaces — Produces:**
- `profile_url(row: sqlite3.Row) -> str | None` (watchlist.py) — first of `https://www.youtube.com/channel/{id}`, `https://www.youtube.com/@{h}`, `https://www.tiktok.com/@{h}`, `https://www.instagram.com/{h}/`.
- `record_manual_reasons(conn, org_id: int, creator_ids: Sequence[int], today: date) -> None` — Design's Manual reasons rule.
- `watch_reasons_for(conn, org_id: int, creator_id: int) -> list[WatchReason]` in `creators.py` (direct SQL; `creators.py` must not import `orgs` or `watchlist`), newest `seen_on` first; `get_creator_profile` fills `watch_reasons`.

- [ ] **Step 1: Failing tests:** `test_hand_added_watchlist_creator_gets_a_manual_reason` (POST `/api/creators` with `is_roster=false`, `youtube_handle="@outside"` → profile `watch_reasons == [manual, "Added by the agency on 2026-12-12", "https://www.youtube.com/@outside"]`); `test_roster_creator_gets_no_reason`; `test_csv_watchlist_row_gets_a_manual_reason`; `test_promoted_creator_profile_lists_its_reasons` (discovery reasons on `GET /api/creators/{id}`); `test_manual_add_merges_into_a_discovered_candidate` (no second candidate).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement; call `record_manual_reasons` after `save_creator` in `create_creator` and after `import_creator_rows` in `import_creators`. **Step 4:** PASS; `pnpm types`; `pnpm check:be`.
- [ ] **Step 5:** Commit `Watch reasons on the creator profile, manual adds included (#92)`.

### Task 7: Real data, PR and the frontend issue

- [ ] **Step 1:** `pnpm data:pull` (Marcu's discovery files from #91, if pushed). With `pnpm dev` running: `curl -X POST http://localhost:8000/api/watchlist/discover -H "X-Org-Id: <Global Records Group id>"`. Read `notes`.
- [ ] **Step 2:** Poll `GET /api/creators?is_roster=false` until none is `pending`/`indexing`. Need ≥ 12 `ready`. If Instagram-only ones failed, they wait for #93; YouTube candidates fill the gap: raise `watchlist_auto_promote` only if needed, and say so in the PR.
- [ ] **Step 3:** List every promoted creator's reasons and evidence URLs for Raul to check by hand (AC 7). Record the count and anything rejected in the PR body.
- [ ] **Step 4:** `pnpm check` green. `gh pr create` with "Closes #92", the AC ticked, spec and plan linked; tick the issue checklist; link spec/plan in the issue's Plan section. `gh pr checks --watch`; fix red checks; stop (never merge).
- [ ] **Step 5:** Draft the frontend issue for Marcu (labels `frontend`, `founder-priority`, template `.github/ISSUE_TEMPLATE/task.md`): a Watchlist tab on `/creators` listing candidates from `GET /api/watchlist/candidates` with reasons and evidence links, Discover / Watch / Dismiss buttons, the discover `notes` shown, the "why watched" on the profile; starts on `contracts/mocks/watch_candidates.json`. Show Raul the text, create it on his OK.

---

## Verification

- `cd backend && uv run pytest tests/test_watchlist.py tests/test_watchlist_api.py tests/test_org_isolation.py tests/test_youtube.py tests/test_no_search_list.py -q`
- `pnpm check` (backend, frontend, contract) green.
- Real data: Global Records Group has ≥ 12 `is_roster=false` creators `ready`, each with a reason on `GET /api/creators/{id}` → `watch_reasons`, checked by Raul against its evidence link.

## AC trace
1 promotion needs a reason → Task 2 (CHECK), Task 5 Step 1 · 2 roster never a candidate → Task 4 · 3 one candidate, two reasons → Task 4 · 4 recorded trending + discovery fixture, order → Task 4 · 5 no search, cached → Task 3 · 6 org isolation → Task 5 Step 3 · 7 real data ≥ 12 → Task 7 · 8 `pnpm check:be` → every task.

---

## Amendment, 2026-12-12 evening (Raul, after the first real-data run)

The first real discover run promoted the top 15 of "Trending in Romania": IGN, Brawl Stars,
PlayStation, HBO Max, Paramount Pictures, AmmA Music & Sound and so on, which are brand,
media and label channels, not creators. It ran on the shared `data/deal_os.db`, so the result
showed in the live app (cleaned up since). Changes, which override the text above:

1. **Only a paid post promotes.** YouTube trending is evidence only: it adds a reason to a
   candidate a paid post already made, and never creates or promotes one. `discover` reads
   the paid posts first, then trending. Auto-promotion (`watchlist_auto_promote`) takes only
   candidates with a paid-post reason; `POST .../watch` answers 422 without a paid-post (or
   `manual`) reason.
2. **Non-creators are dropped from every source** (paid posts and trending; agency adds are
   kept): a name that is a catalog brand of the org (`orgs.find_sponsor`), a name in
   `watchlist_non_creator_names`, or a name holding a word of `watchlist_non_creator_words`
   (both in `backend/config/pricing.yaml`: studios, game publishers, streaming services, TV
   channels, labels, "- Topic" channels).
3. **Real-data checks run on a copy of the database** (`DATA_DIR` pointed at a scratch copy),
   never on the shared `data/deal_os.db`.
4. From the issue's CEO-call revision: a discovery row's brand is free text (a catalog brand is
   named as in the catalog, any other as written, and still makes a candidate); rows carry
   `brand_handle`, `brand_in_catalog` and `found_via` (#91's shape); candidates with a paid
   post rank before the others.

Not in this PR: re-indexing promoted creators when their Instagram files from #91 appear. It
needs Instagram indexing (#93).
