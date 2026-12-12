# Future Stars Discovery (rollout issue 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `POST /api/radar/future-stars/discover` finds Romanian creators we do not track yet, from TikTok hashtag/keyword search, YouTube search and YouTube trending, and stores them as prospects with followers and found-via evidence. `GET` lists them, and `shortlist` / `dismiss` set their status.

**Architecture:** Two source adapters fetch seed posts and their authors: `tiktok_apify.search_posts`, and `YouTubeClient.search_recent` + `channel_stats`. A new service, `app/services/prospects.py`, turns each author into a `ProspectFound`. It keeps only Romanian ones, skips roster, watchlist and non-creator names, and upserts into two new tables, `star_prospects` and `star_prospect_reasons`. Routes live in `app/api/radar.py`. Scoring, the deep safety check and the screen are later issues.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, httpx2, Apify `clockworks~tiktok-scraper`, YouTube Data API v3.

**Spec:** `docs/superpowers/specs/2026-12-12-134-future-stars-discovery-design.md` (sections 1 and 4, "Calls settled after the builder check").

## Global Constraints

- Every external call is cached under `data/cache/` with `app.services.cache.cached`. Search results change daily, so the cache key carries a `{"day": <ISO date>}` tag, as `youtube.trending` does. Keys and tokens are never in a cache key, file, error or note.
- Romanian only. Roster creators, watchlist creators (any `creators` row of the org, any `watch_candidates` row) and `is_non_creator` names never become prospects.
- Two records are the same person only when `watchlist.same_person` says so (channel id or a shared handle). A name alone never merges them.
- A dismissed prospect stays dismissed when discovery sees it again. It gets no new reasons and no status change.
- YouTube `search.list` costs 100 units. It is allowed only in `YouTubeClient.search_recent`, at most `discovery.youtube_max_searches` calls a run.
- Shared files (`app/models/schemas.py`, `contracts/`): Emanuel tells Raul before the PR. Run `pnpm types` after schema changes and commit the output.
- Checks: only `uv run pytest tests/<file>.py -q`, plus `ruff check`, `ruff format --check` and `pyright` on touched files. No full runs. No reviewer subagents.

## Review Focus

1. **A seed fails (Apify 402, YouTube 403 quota) partway through.** The run goes on with the other seeds, keeps what it found and says in `notes` which seed was skipped. Test: `test_discover_one_seed_fails_others_kept` (Task 5).
2. **The same creator turns up from two sources** (TikTok hashtag and TikTok search, or trending and search). One prospect with two reasons, and the followers come from the newest sighting. Test: `test_same_author_two_sources_one_prospect` (Task 4).
3. **The author is already on the watchlist under another platform's handle** (watchlist row has `tiktok_handle`, the prospect comes in by the same TikTok handle). Skipped. Test: `test_watchlist_creator_skipped_by_handle` (Task 4).
4. **Hidden subscriber count or no `fans` field.** `followers = None` is stored, never 0. Tests: `test_channel_stats_hidden_subscribers` (Task 2), `test_author_without_fans` (Task 3).
5. **The run repeats on the same day.** No external call, and no duplicate reasons. Test: `test_discover_twice_no_network_no_duplicates` (Task 5).

---

### Task 1: Contract, config and stub routes

**Files:**
- Modify: `backend/app/models/schemas.py`, `backend/app/config.py`, `backend/config/pricing.yaml`, `backend/app/api/radar.py`, `backend/tests/registry.py`, `backend/tests/test_mocks.py` (32 → 33), `backend/tests/test_config.py`
- Create: `contracts/mocks/star_prospects.json`
- Test: `backend/tests/test_radar_api.py`

**Interfaces — Produces** (in `schemas.py`, after `FutureStars`):
```python
ProspectSource = Literal["tiktok_hashtag", "tiktok_search", "youtube_search", "youtube_trending"]
ProspectStatus = Literal["new", "shortlisted", "dismissed"]

class ProspectReason(BaseModel):
    source: ProspectSource
    subject: str          # the hashtag, the query, or "trending"
    evidence_url: str     # the post that found them
    seen_on: date

class Prospect(BaseModel):
    id: int
    name: str
    platform: Platform    # where first found
    handles: Handles
    avatar_url: str | None = None
    followers: int | None = None   # newest sighting; None = unknown, never 0
    country: str | None = None     # ISO alpha-2 when the source gives it
    status: ProspectStatus
    note: str | None = None
    first_seen: date
    last_seen: date
    reasons: list[ProspectReason]  # newest first

class ProspectDiscovery(BaseModel):
    new_prospects: int
    seen_again: int
    skipped_known: int    # roster, watchlist or non-creator
    notes: list[str]
    prospects: list[Prospect]      # status != dismissed, most reasons first, then newest

class ShortlistRequest(BaseModel):
    note: str | None = None
```
Config (`config.py`): `FutureStarsSeeds(tiktok_hashtags: list[str], tiktok_queries: list[str], youtube_queries: list[str])` and `FutureStarsDiscovery(tiktok_results_per_seed: int, youtube_results_per_query: int, youtube_max_searches: int, youtube_published_days: int, trending_results: int)`, both `extra="forbid"`. Add them as `FutureStarsConfig.seeds` and `.discovery`. Values in `pricing.yaml` under `future_stars:`:
```yaml
  seeds:
    tiktok_hashtags: [romania, fypromania, romanesc, bucuresti, umorromanesc, tiktokromania]
    tiktok_queries: [vlog romania, provocare, reactie]
    youtube_queries: [vlog, provocare, reactie, gaming romania, farse]
  discovery:
    tiktok_results_per_seed: 30
    youtube_results_per_query: 25
    youtube_max_searches: 5
    youtube_published_days: 30
    trending_results: 50
```
Routes (stubs in this task, each returning the mock): `POST /radar/future-stars/discover` → `ProspectDiscovery` (the `prospects` from the mock, counts 0, notes `[]`), `GET /radar/future-stars/prospects?status=` → `list[Prospect]`, `POST /radar/future-stars/prospects/{prospect_id}/shortlist` (body `ShortlistRequest`) → `Prospect`, `POST /radar/future-stars/prospects/{prospect_id}/dismiss` → `Prospect`.

- [ ] **Step 1: Failing tests.** In `test_radar_api.py`, `test_prospects_stub_matches_mock`: GET returns 200 and a body equal to `contracts/mocks/star_prospects.json`. In `test_config.py`, `test_future_stars_discovery_config`: `fs.discovery.youtube_max_searches * 100 <= 1000` (at most a tenth of the daily quota), every seed list is non-empty, and no hashtag starts with `#`.
- [ ] **Step 2:** Run `uv run pytest tests/test_radar_api.py tests/test_config.py -q -k "prospects or discovery_config"`. Expected: FAIL (404, missing attribute).
- [ ] **Step 3:** Add the models, config and stub routes. Write `star_prospects.json` with 3 prospects: TikTok `new` with 2 reasons, YouTube `shortlisted` with a note, YouTube `new` with `followers: null`. Use `example.com` URLs (`test_mocks.py` allows only placeholder hosts). Register `"star_prospects": (Prospect, True)`.
- [ ] **Step 4:** Run the same command, then `uv run pytest tests/test_mocks.py -q`. Expected: PASS.
- [ ] **Step 5:** From the repo root, run `pnpm types`. Commit the files above plus `contracts/openapi.json` and `frontend/lib/types.ts` with the message "Future Stars prospects contract and config".

### Task 2: YouTube search and channel stats

**Files:** Modify `backend/app/services/youtube.py`, `backend/tests/test_no_search_list.py`; Test `backend/tests/test_youtube.py`

**Interfaces — Produces:**
```python
@dataclass(frozen=True)
class SearchHit:
    video_id: str
    channel_id: str
    channel_title: str
    title: str
    description: str
    @property
    def url(self) -> str: ...   # https://www.youtube.com/watch?v=<id>

@dataclass(frozen=True)
class ChannelStats:
    channel_id: str
    title: str
    handle: str | None        # '@x' from customUrl
    avatar_url: str | None
    subscribers: int | None   # None when hiddenSubscriberCount is true or missing
    country: str | None       # snippet.country

def search_recent(self, query: str, day: date, published_days: int, limit: int) -> list[SearchHit]
def channel_stats(self, ids: Sequence[str]) -> dict[str, ChannelStats]
```
`search_recent` calls endpoint `"search"` (add it to `Endpoint`) with `part=snippet`, `type=video`, `order=viewCount`, `regionCode=RO`, `relevanceLanguage=ro`, `publishedAfter=<day − published_days>T00:00:00Z`, `maxResults=limit`, and `tag={"day": day.isoformat()}`. `channel_stats` calls `channels` with `part=snippet,statistics`, 50 ids per call. It is a new method, so `trending`'s cached `part=snippet` key stays as it is and its demo caches keep working.

- [ ] **Step 1: Failing tests** (with a `MockTransport`, as the existing YouTube tests do):
  - `test_search_recent_params`: the request path ends in `/search`, the params have `regionCode == "RO"`, `relevanceLanguage == "ro"`, `order == "viewCount"`, and `publishedAfter == "2026-11-12T00:00:00Z"` for day 2026-12-12 with 30 days. The hits are parsed.
  - `test_search_recent_cached_per_day`: the same day makes 1 request, the next day makes 2.
  - `test_channel_stats_parses` (subscribers as `int` from the string, country, handle `@x`).
  - `test_channel_stats_hidden_subscribers`: `hiddenSubscriberCount: true` gives `subscribers is None`.
- [ ] **Step 2:** Run `uv run pytest tests/test_youtube.py -q -k "search_recent or channel_stats"`. Expected: FAIL.
- [ ] **Step 3:** Implement both methods. Change the module docstring: the search endpoint is "only in `search_recent` (Future Stars discovery, capped by `future_stars.discovery.youtube_max_searches`)". Rewrite `test_no_search_list.py` as `test_search_endpoint_only_in_search_recent`. It asserts that the string `"search"` appears as an `Endpoint` literal in `youtube.py`, and that no other `app/` file contains `/search?` or `search.list`. Its docstring says why the exception exists.
- [ ] **Step 4:** Run `uv run pytest tests/test_youtube.py tests/test_no_search_list.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit with the message "YouTube search and channel stats for Future Stars".

### Task 3: TikTok seed search

**Files:** Modify `backend/app/services/tiktok_apify.py`; Test `backend/tests/test_tiktok_apify.py`

**Interfaces — Produces:**
```python
@dataclass(frozen=True)
class TikTokAuthor:
    handle: str               # lower case, no '@'
    nickname: str | None
    fans: int | None
    region: str | None        # authorMeta.region when present, upper case
    avatar_url: str | None

@dataclass(frozen=True)
class TikTokSeedPost:
    post: IngestedPost
    author: TikTokAuthor

def search_posts(kind: Literal["hashtag", "query"], seed: str, day: date, per_seed: int,
                 token: str | None, http: httpx2.Client | None = None, *,
                 refresh: bool = False) -> list[TikTokSeedPost]
```
One actor run per seed on `POST_ACTOR`. The input is `{"hashtags": [seed]}` or `{"searchQueries": [seed]}`, with `resultsPerPage: per_seed`, `shouldDownloadVideos: false` and `shouldDownloadCovers: false`. The cache key is `{"actor", "input", "day"}`. Items without `authorMeta.name` are skipped. Confirm the exact input field names against one real actor run in Task 6. If they differ, fix them here.

- [ ] **Step 1: Failing tests:** `test_search_posts_hashtag_input` (the body sent has `hashtags == ["romania"]`), `test_search_posts_parses_author` (handle lower case, `fans` int, region `"RO"`), `test_author_without_fans` (`fans is None`), `test_search_posts_cached_per_day`, `test_search_no_token_raises` (`ApifyError`, the message never has the token).
- [ ] **Step 2:** Run `uv run pytest tests/test_tiktok_apify.py -q -k search`. Expected: FAIL.
- [ ] **Step 3:** Implement. Reuse `_run_actor` and `_post`.
- [ ] **Step 4:** Run it again. Expected: PASS.
- [ ] **Step 5:** Commit with the message "TikTok hashtag and keyword search for Future Stars".

### Task 4: Prospect pool

**Files:** Create `backend/app/services/prospects.py`; Modify `backend/app/models/db.py`, `backend/app/services/watchlist.py` (rename only); Test `backend/tests/test_prospects.py`

**Interfaces:**
- Consumes: `watchlist.same_person`, `watchlist.is_non_creator`, `watchlist.handle_key`, and the models from Task 1.
- `watchlist.py`: rename `_identity` → `identity` and `_row_identity` → `row_identity` (public, used by `prospects.py`) and update its own callers. No behaviour change.
- Produces:
```python
@dataclass(frozen=True)
class ProspectFound:
    name: str
    platform: Platform
    source: ProspectSource
    subject: str
    evidence_url: str
    seen_on: date
    followers: int | None
    country: str | None
    youtube_channel_id: str | None = None
    youtube_handle: str | None = None   # '@x'
    tiktok_handle: str | None = None    # '@x'
    avatar_url: str | None = None

def looks_romanian(text: str) -> bool
def tiktok_found(posts: Sequence[TikTokSeedPost], source: ProspectSource, subject: str, day: date) -> list[ProspectFound]
def youtube_found(hits: Sequence[SearchHit] | Sequence[TrendingVideo], stats: Mapping[str, ChannelStats], source: ProspectSource, subject: str, day: date) -> list[ProspectFound]
RecordOutcome = Literal["new", "seen_again", "known", "dismissed"]
def record_prospect(conn: sqlite3.Connection, org_id: int, found: ProspectFound) -> RecordOutcome
def list_prospects(conn: sqlite3.Connection, org_id: int, status: ProspectStatus | None = None) -> list[Prospect]
def set_status(conn: sqlite3.Connection, org_id: int, prospect_id: int, status: ProspectStatus, note: str | None = None) -> Prospect | None
```
Tables, in `SCHEMA` and left out of `TABLES` (the same choice as `future_star_runs`, so `test_db.py` does not change):
```sql
CREATE TABLE IF NOT EXISTS star_prospects (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL, platform TEXT NOT NULL,
    youtube_channel_id TEXT, youtube_handle TEXT, tiktok_handle TEXT, instagram_handle TEXT,
    avatar_url TEXT, followers INTEGER, country TEXT,
    status TEXT NOT NULL DEFAULT 'new', note TEXT,
    first_seen TEXT NOT NULL, last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS star_prospect_reasons (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER NOT NULL REFERENCES star_prospects(id),
    source TEXT NOT NULL, subject TEXT NOT NULL, evidence_url TEXT NOT NULL, seen_on TEXT NOT NULL,
    UNIQUE (prospect_id, source, subject, evidence_url)
);
```
Rules:
- `looks_romanian`: true if the text has any of `ăâîșțşţ` (either case). Otherwise, true if it has at least 2 distinct words from `RO_WORDS = {"si", "sunt", "pentru", "asta", "acum", "foarte", "cand", "unde", "frate", "mersi", "aici", "ceva", "nimic", "doar", "vreau", "fratilor", "romania", "bucuresti", "noi", "voi"}`. Words are matched on the folded text (`watchlist.fold` with the diacritics stripped by NFD).
- Romanian filter: TikTok keeps an author when `region == "RO"`, or when `region is None` and `looks_romanian(caption)`. YouTube keeps a hit when `country == "RO"`, or when `country is None` and `looks_romanian(title + " " + description)`. A trending video has no description, so it is judged on the channel country and title alone.
- `record_prospect` order: first `known` (`is_non_creator`, or `same_person` with any `creators` row of the org or any `watch_candidates` row of the org). Then a match among the org's `star_prospects`: when it is `dismissed`, return `dismissed` and write nothing. Otherwise refresh `followers` (when the new value is not None), `country`, `avatar_url`, missing handles and `last_seen`, add the reason (`INSERT OR IGNORE`) and return `seen_again`. With no match, insert the prospect and its reason and return `new`.

- [ ] **Step 1: Failing tests:**
  - `test_looks_romanian`: true for `"ce faceți fraților"`, `"asta e vlog nou si sunt aici"` and `"București"`. False for `"best day ever"`, `"de la casa"` and `""`.
  - `test_tiktok_found_filters_region`: authors with RO, with `None` and a Romanian caption, and with `"US"` give 2 found.
  - `test_record_new_then_seen_again`: 1 row, 2 reasons after 2 sightings, `followers` is the newest non-None value, and `last_seen` moves.
  - `test_same_author_two_sources_one_prospect`: a TikTok hashtag and a TikTok search sighting of `@ana` give 1 prospect with 2 reasons.
  - `test_roster_creator_skipped` and `test_watchlist_creator_skipped_by_handle`: the outcome is `known` and no row is written.
  - `test_non_creator_skipped`: a name in `watchlist_non_creator_names` is `known`.
  - `test_dismissed_stays_dismissed`: after `set_status(..., "dismissed")`, a new sighting returns `dismissed`, the reason count stays the same and the status stays the same.
  - `test_other_org_isolated`: a prospect of org A is never matched or listed for org B.
  - `test_list_prospects_order_and_filter`: most reasons first, then newest `last_seen`. `status="shortlisted"` filters.
  - `test_set_status_note`: shortlist with a note gives the `Prospect` with that note. An unknown id gives None.
- [ ] **Step 2:** Run `uv run pytest tests/test_prospects.py -q`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement the tables, the rename and `prospects.py`.
- [ ] **Step 4:** Run `uv run pytest tests/test_prospects.py tests/test_watchlist.py tests/test_db.py -q`. Expected: PASS (the watchlist tests show the rename broke nothing).
- [ ] **Step 5:** Commit with the message "Future Stars prospect pool".

### Task 5: Discovery run and real routes

**Files:** Modify `backend/app/services/prospects.py`, `backend/app/api/radar.py`; Test `backend/tests/test_prospects.py`, `backend/tests/test_radar_api.py`

**Interfaces — Produces:**
```python
def discover_prospects(conn: sqlite3.Connection, org_id: int, youtube: YouTubeClient | None,
                       tiktok_token: str | None, http: httpx2.Client | None, today: date,
                       cfg: FutureStarsConfig | None = None) -> ProspectDiscovery
```
Order: TikTok hashtags, then TikTok queries, then YouTube searches (the first `youtube_max_searches` queries), then YouTube trending (`trending(today, "RO", trending_results)`). The channels of every YouTube hit go through one `channel_stats` pass per source. Notes:
- No token: "APIFY_TOKEN is not set: TikTok search skipped".
- No YouTube client: "YOUTUBE_API_KEY is not set: YouTube search and trending skipped".
- A seed that fails: "<source> '<seed>' skipped: <error message>". `ApifyError`, `YouTubeError` and `CacheMissError` are caught per seed.
- Queries past the cap: "YouTube search: N queries past the limit of M skipped".

Routes: `discover` uses `Depends(index_deps)` for `youtube`, `tiktok_token` and `http`, and `creators_api.today()`. It returns `discover_prospects(...)`. `GET prospects` returns `list_prospects`. `shortlist` and `dismiss` return `set_status`, and 404 "Prospect not found" when it gives None.

- [ ] **Step 1: Failing tests** (fake YouTube client and an Apify `MockTransport`, overriding `index_deps` as the watchlist API tests do):
  - `test_discover_records_tiktok_and_youtube`: 1 TikTok RO author, 1 YouTube RO channel and 1 US channel give `new_prospects == 2`.
  - `test_discover_skips_known`: an author with a watchlist handle gives `skipped_known == 1`.
  - `test_discover_one_seed_fails_others_kept`: the first hashtag returns 402 and the second works. The prospects from the second are stored, and the notes name the first seed without the token.
  - `test_discover_no_keys_notes`: both notes, `new_prospects == 0`, no exception.
  - `test_discover_youtube_cap`: 7 queries with a cap of 5 give 5 search requests and the cap note.
  - `test_discover_twice_no_network_no_duplicates`: the second call with a transport that raises on any request gives the same reason count and `new_prospects == 0`.
  - API: `test_discover_route_returns_discovery`, `test_shortlist_route_sets_note`, `test_dismiss_route_hides_from_discovery_list`, and `test_unknown_prospect_404`. Remove the Task 1 stub test, because the mock no longer matches real data.
- [ ] **Step 2:** Run `uv run pytest tests/test_prospects.py tests/test_radar_api.py -q -k "discover or prospect or shortlist or dismiss"`. Expected: FAIL.
- [ ] **Step 3:** Implement `discover_prospects` and replace the stub routes.
- [ ] **Step 4:** Run the same command. Expected: PASS. Then run `uv run ruff check`, `uv run ruff format --check` and `uv run pyright` on every touched file.
- [ ] **Step 5:** Run `pnpm types` if a route signature changed the OpenAPI. Commit with the message "Future Stars discovery run and routes".

### Task 6: Real-data check and PR

- [ ] **Step 1:** In the main checkout's `.env`, set `APIFY_TOKEN` and `YOUTUBE_API_KEY` (they are read automatically). Start `pnpm dev` and call `POST http://localhost:8000/api/radar/future-stars/discover` with the org header. Check: `new_prospects >= 20`, every prospect has `followers` (or a YouTube channel with hidden subscribers), and every reason has an `evidence_url` that opens the post. Open 5 of them by hand: are they Romanian creators?
- [ ] **Step 2:** If the TikTok actor input or output field names differ from Task 3 (`hashtags`, `searchQueries`, `authorMeta.fans`, `authorMeta.region`), fix the parser, update the Task 3 test fixture to the real shape and commit with the message "Match the real TikTok search fields".
- [ ] **Step 3:** Call `discover` a second time. Check the backend log for no Apify or YouTube request (cache).
- [ ] **Step 4:** Create the issue with `gh issue create`, using the spec's acceptance criteria for rollout issue 1 (the first two bullets, the cache bullet, and "No prospect is a roster or watchlist creator"). Open the PR with "Closes #N", the acceptance criteria ticked, and a line for Raul: "schemas.py, contracts and test_no_search_list.py change: YouTube search is now allowed in search_recent only". Report the link and stop.

## Spec coverage (issue 1)

- Discovery A (TikTok hashtags/queries, YouTube search): Tasks 2, 3 and 5. Discovery B (YouTube trending): Task 5. TikTok trending is left for later: the actor has no stable trending input, and hashtag results sorted by the actor already surface viral posts.
- Prospect pool, status and evidence: Task 4. Skipping roster, watchlist and non-creators: Task 4. Romanian only: Task 4.
- Shortlist with a note and dismiss (Emanuel's decision): Tasks 1, 4 and 5.
- Size band, scoring, `origin` column, deep safety and screen: issues 2–4, not this plan.

## Changes made while building

- Mock URLs use `example.com`: `test_mocks.py` allows only placeholder hosts.
- `tests/test_contract.py` lists the four new routes (47 → 51 operations).
- Real run (org 1, 12 Dec): 147 new prospects, all with followers; a rerun with the network
  blocked made no call. The TikTok actor never returns `authorMeta.region`, so TikTok
  prospects pass the Romanian check on their captions.
