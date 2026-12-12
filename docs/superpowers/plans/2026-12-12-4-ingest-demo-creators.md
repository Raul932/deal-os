# Ingest the demo creators (issue #4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Context

Issue #4 (S1, H1–H2) is the first real data in Deal OS. It pulls each demo creator's last 10
YouTube videos and last 10 TikTok posts into `content_items` and computes `median_views_10`
and the comments-to-views ratio. Issue #5 (Layer 1 detection, the ledger and
`/api/creators`) and every later engine read these rows. #2 (contract, DB, `seed_org`) is
built, but its PR #58 is still open (CI green). So this branch starts from it.

What's missing today (found while planning): `.env` has no `YOUTUBE_API_KEY` or
`APIFY_TOKEN`, the 5–6 demo creators are not picked, `backend/seed/creators.csv` has no
channel IDs or TikTok handles (only Selly's `@selly`), and `data/imports/apify/` does not
exist. **Raul adds the two keys. Claude does the rest**: picks the demo creators, finds their
handles and the demo story's paid post, and runs the ingest on real data (Tasks 7–8).

**Files the executor writes first (Task 1):** this file goes to
`docs/superpowers/plans/2026-12-12-4-ingest-demo-creators.md`. The Design part below goes to
`docs/superpowers/specs/2026-12-12-4-ingest-demo-creators-design.md`.

**Goal:** `scripts/ingest.py <creators…>` writes each demo creator's last 10 YouTube and
last 10 TikTok posts to `content_items`, scoped to the demo organization, with metrics
computed in SQL and every external call cached to disk.

**Architecture:** There are two thin client modules (`youtube.py`, `tiktok_apify.py`). Each
turns raw API JSON into one `IngestedPost` model, and every request goes through
`cache.py`. `services/content.py` is the only code that writes `content_items` and the
creator metrics. `services/ingest.py` runs one creator end to end, setting `index_status`
along the way, so #52's on-demand indexing can reuse it. `scripts/ingest.py` is a thin CLI
over it.

**Tech Stack:** Python 3.11, `uv`, `httpx2` (sync `Client`, `MockTransport` in tests),
`python-dotenv`, stdlib `sqlite3` with window functions, pytest, ruff, pyright strict. The
REST APIs are used directly, with no Google or Apify SDK.

**Spec:** `docs/superpowers/specs/2026-12-12-4-ingest-demo-creators-design.md`. Its content
is the Design section below.

---

## Design (→ spec file)

**Intent.** Real posts for the demo creators, fast and cheap, through a path that later
runs the full roster and the watchlist unchanged.

**Goals:** the 8 acceptance criteria of #4. **Non-goals:** comments (2c), transcripts and
contact sheets (P5), Instagram, detection (#5), `POST /api/creators` (#52). **Anti-goals:**
any `search.list` call, a key or token written to the cache or printed, mock data stored as
real, a second run that spends quota or Apify credits.

**Approaches**

| Option | Trade-off | Picked |
|---|---|---|
| A. Plain REST with `httpx2` and a hash-keyed JSON disk cache around each request | Small, fully typed under pyright strict, the cache key is exactly the request, tests use `MockTransport` | **Yes** |
| B. `google-api-python-client` and `apify-client` SDKs | Untyped under pyright strict, SDK objects hard to hash for the cache, two heavy dependencies | No |
| C. Async LangGraph pipeline | Not needed for 6–30 creators. LangGraph belongs to the brief run (#11) | No |

**Decisions (my calls unless marked)**

1. **Median (Raul's choice):** `median_views_10` is the median views of the creator's **10
   most recent posts across YouTube and TikTok together** (by `posted_at`, posts with views
   only). An even count averages the two middle values, rounded to an integer.
2. **Comments-to-views** = `SUM(comments_count) / SUM(views)` over the same 10 posts,
   counting only posts that have both numbers (ratio of sums, so a tiny post cannot swing
   it). It is `NULL` when no such post exists.
3. **Cache:** the file is `data/cache/<namespace>/<sha256>.json`. The key hashes the
   namespace plus a canonical JSON of the request (`sort_keys`, compact separators). Secrets
   are never part of the request dict: the client adds them at send time only. With
   `DEMO_MODE=1`, a miss raises `CacheMissError` and nothing goes over the network.
   `--refresh` refetches and overwrites. In-process counters (`hits`, `misses`) let
   `ingest.py` print how many external calls it made.
4. **YouTube** uses `channels.list` (`forHandle` → ID, 1 unit, only when the ID is empty;
   `contentDetails` → uploads playlist), then `playlistItems.list` (`maxResults=10`), then
   `videos.list` (`snippet,statistics`, the 10 IDs in one call). That is 3–4 units per
   creator. `is_sponsored` is always 0, because the Data API exposes no paid-promotion flag.
5. **TikTok** uses the Apify actor `clockworks~tiktok-profile-scraper` through
   `run-sync-get-dataset-items`. The input is
   `{"profiles": [handle], "resultsPerPage": 13, "profileSorting": "latest",
   "shouldDownloadVideos": false, "shouldDownloadCovers": false}`. 13 covers up to 3 pinned
   posts. The parser sorts by `createTimeISO` descending and keeps 10. If
   `data/imports/apify/tiktok/<handle>.json` exists (an Apify console export, or the
   Claude-in-Chrome fallback in the same fields), it is read instead and nothing is called.
   The handle is lower-cased with no `@`. The actor slug and field names are confirmed on
   the first real run (Task 8).
6. **Hashtags** go in a new column `content_items.hashtags_json TEXT NOT NULL DEFAULT '[]'`,
   so #5 can match them exactly. `create_tables` adds missing columns to an existing database
   (`ALTER TABLE … ADD COLUMN`), because `data/deal_os.db` already exists on the laptops.
   `db.py` is backend-owned, not a shared file.
7. **Upsert** on `UNIQUE (creator_id, platform, external_id)`, so a rerun updates views and
   comment counts without duplicating rows. Older rows stay, and the metrics only read the
   10 most recent.
8. **Status:** `index_status` goes `indexing` → `ready`, or `failed` with `index_error`. A
   creator with no handle on one platform simply skips that platform. A creator with a
   YouTube handle but no `YOUTUBE_API_KEY` fails with "YOUTUBE_API_KEY is not set". One
   creator's failure never stops the others. The script exits 1 if any creator failed.
9. **.env and data/:** the script loads `.env` from the main checkout (the parent of
   `git rev-parse --git-common-dir`, as `scripts/paths.mjs` does), so worktrees share keys.
   The `data_dir()` default moves to the same shared root. `DATA_DIR` still wins.
10. **`IngestedPost`** lives in `services/content.py`, not `schemas.py`: it is not a
    response shape, and `schemas.py` is a shared file. No API response changes, so
    `pnpm types` is not needed.
11. **Demo creators (Claude picks them, Raul confirms at the end):** first run a candidate
    set of about 8 creators: Erika Isac, Selly, Iorga, INNA, Carla's Dreams, Theo Zeciu,
    Albert NBN and Costi Max. From prep-pack: Script A's ANDA
    needs a creator with a real paid post, and Erika Isac, Selly and Iorga are Buzz House
    movie cast. The paid-collab creator is chosen from real `is_sponsored = 1` TikTok rows or
    disclosure words in captions. That is cheaper than hunting by hand. Then the set is cut
    to 5–6 and recorded in the spec.

---

## Global Constraints

- Branch `be/4-ingest-demo-creators` from `be/2-schemas-stubs`. Once #58 merges:
  `git rebase --onto origin/main be/2-schemas-stubs`.
- Python only via `uv run …` from `backend/`. Add packages with `uv add`.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright` (strict) and
  `uv run pytest -q` pass at every commit. Line length 100.
- Lane: edit only `backend/` and `docs/superpowers/`. Do not touch `schemas.py`,
  `contracts/`, `.env.example`, `frontend/`, root `package.json`, `CLAUDE.md`, `.claude/`
  or `.github/`.
- Every file read or written passes `encoding="utf-8"`. JSON is written with
  `ensure_ascii=False`.
- Never call `search.list`. Never print, log, cache or put in an exception message an API
  key or Apify token.
- Tests never touch the network: `httpx2.MockTransport` or fake functions only.
- Never push to `main`, never force-push, never `--no-verify`. No agent code reviews (the
  repo's pipeline reviews PRs).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A creator with YouTube but no TikTok handle, or the reverse, ingests the platform it has
   and ends `ready` (Task 6).
2. A video with comments disabled has no `commentCount`. It is stored with
   `comments_count = NULL`, is left out of the ratio, and causes no crash (Tasks 3 and 4).
3. A TikTok profile with old pinned posts still yields the 10 newest posts by date (Task 5).
4. Romanian diacritics and emoji in captions (`ț`, `ș`, `🔥`) come back byte-for-byte
   from both the cache file and the database (Tasks 2 and 5).
5. A YouTube HTTP error (403 quota, 400 bad key) raises `YouTubeError` whose message names
   the endpoint and status only. The URL with `key=` never appears (Task 4).

## File Structure

```
backend/
  app/config.py                 (modify) shared_root(), load_env(), data_dir() default
  app/models/db.py              (modify) hashtags_json column + add-missing-columns migration
  app/services/cache.py         cached(), request_key(), CacheMissError, stats
  app/services/content.py       IngestedPost, upsert_content_items, refresh_creator_metrics,
                                list_content_items
  app/services/youtube.py       YouTubeClient, YouTubeError
  app/services/tiktok_apify.py  parse_items, fetch_profile, latest_posts, ApifyError
  app/services/ingest.py        ingest_creator, IngestReport, select_creators
  scripts/ingest.py             CLI
  seed/creators.csv             (modify, Task 7) demo creators' handles and channel IDs
  tests/fixtures/youtube/*.json, tests/fixtures/tiktok/profile.json
  tests/test_cache.py, test_content.py, test_youtube.py, test_tiktok_apify.py,
  tests/test_ingest.py, test_no_search_list.py
```

---

### Task 1: Branch, dependencies, docs

**Files:** `backend/pyproject.toml`, `backend/uv.lock`, the spec and plan files under `docs/superpowers/`.

- [x] **Step 1:** `git switch be/2-schemas-stubs && git pull && git switch -c be/4-ingest-demo-creators`
- [x] **Step 2:** `cd backend && uv add httpx2 python-dotenv`. This moves `httpx2` from dev
      to runtime deps. Expected: the lockfile is updated and `uv run pytest -q` still passes.
- [x] **Step 3:** Write the spec file (the Design section plus Context) and the plan file
      (all of this document).
- [x] **Step 4:** Commit: `Plan issue #4: ingest the demo creators` (pyproject, uv.lock,
      both docs).

### Task 2: Disk cache — AC "cache unit test", "second run makes no external call"

**Files:** Create `app/services/cache.py`, `tests/test_cache.py`. Modify `app/config.py`.

**Interfaces — Produces:**
- `JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]`
- `request_key(namespace: str, request: Mapping[str, JsonValue]) -> str` (64-char sha256 hex)
- `cached(namespace: str, request: Mapping[str, JsonValue], fetch: Callable[[], JsonValue], *, refresh: bool = False) -> JsonValue`
- `class CacheMissError(RuntimeError)`
- `stats: CacheStats` (a dataclass with `hits: int` and `misses: int`) and `reset_stats() -> None`
- `config.shared_root() -> Path` and `config.load_env() -> None` (python-dotenv,
  `override=False`, `shared_root()/".env"`). `data_dir()` defaults to `shared_root()/"data"`.

- [x] **Step 1: Failing tests** in `tests/test_cache.py`, using the `tmp_path` and `DATA_DIR`
      monkeypatch:
  - `test_same_request_same_key`: `request_key("yt", {"a": 1, "b": [2]}) == request_key("yt", {"b": [2], "a": 1})`. A different namespace or value gives a different key.
  - `test_second_call_is_a_hit`: `fetch` counts calls. Calling `cached` twice gives a count of 1, both results equal, and `stats.hits == 1` and `stats.misses == 1`.
  - `test_file_location`: the file exists at `DATA_DIR/cache/yt/<request_key(...)>.json`.
  - `test_unicode_round_trip`: `{"t": "Mulțumesc ș 🔥"}` comes back equal, and the file holds the raw `ț` (not `ț`).
  - `test_refresh_refetches`: `refresh=True` calls `fetch` again and overwrites the file.
  - `test_demo_mode_miss_raises`: with `DEMO_MODE=1`, a miss raises `CacheMissError` and `fetch` is never called. A hit still returns.
  - `test_shared_root_is_main_checkout`: `shared_root()` equals `REPO_ROOT` in the main checkout (skip if `git` is unavailable).
- [x] **Step 2:** `uv run pytest tests/test_cache.py -q`. Expected: fails with ImportError.
- [x] **Step 3:** Implement. Write the file as temp + `os.replace` (atomic), so an
      interrupted run never leaves half a JSON. `shared_root()` runs
      `git rev-parse --path-format=absolute --git-common-dir` in `REPO_ROOT` and falls back
      to `REPO_ROOT`.
- [x] **Step 4:** `uv run pytest -q`. Expected: all pass. The `test_config` tests still pass.
- [x] **Step 5:** Commit: `Add the request-hash disk cache (#4)`.

### Task 3: Content store and SQL metrics — AC "content_items rows", "org-scoped", "median and ratio in SQL"

**Files:** Create `app/services/content.py`, `tests/test_content.py`. Modify
`app/models/db.py` and `tests/test_db.py`.

**Interfaces — Produces:**
- `class IngestedPost(BaseModel)` with these fields: `platform: Platform` (from schemas), `external_id: str`, `url: str`, `title: str | None = None`, `caption: str | None = None`, `hashtags: list[str] = []`, `posted_at: str | None`, `views: int | None`, `comments_count: int | None`, `cover_image_url: str | None = None`, `is_sponsored: bool = False`
- `upsert_content_items(conn: sqlite3.Connection, creator_id: int, posts: Sequence[IngestedPost]) -> int` (rows written)
- `refresh_creator_metrics(conn: sqlite3.Connection, creator_id: int) -> tuple[int | None, float | None]`, which also writes them to `creators`
- `list_content_items(conn: sqlite3.Connection, org_id: int, creator_id: int | None = None) -> list[sqlite3.Row]`, joined through `creators.org_id` and ordered by `posted_at DESC`

- [x] **Step 1: Failing tests** (on the `conn`/`org` fixtures plus one creator via `add_creator`):
  - `test_upsert_and_rerun`: 3 posts written twice, the second time with views changed. That leaves 3 rows with the new views. `hashtags_json` round-trips as a list.
  - `test_median_odd_even`: with views `[50, 100, 200, 300, 900]`, the median is `200`. Adding `400` gives an even count and a median of `250`.
  - `test_median_uses_ten_most_recent_across_platforms`: 7 YouTube and 5 TikTok posts with distinct `posted_at`. The 2 oldest are excluded, and the median equals a hand calculation written as a literal in the test.
  - `test_ratio_skips_missing_comments` (Review Focus 2): views `[1000, 1000, 2000]` and comments `[10, None, 30]` give a ratio of `(10 + 30) / (1000 + 2000)`.
  - `test_no_posts_gives_null`: the result is `(None, None)`.
  - `test_org_scope`: a second org gives an empty `list_content_items`, while the first org's ID returns the 3 rows.
  - `test_db.py`: `hashtags_json` exists. Calling `create_tables` on a DB created with the old `content_items` DDL adds the column and keeps the rows.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement. `db.py` gets an `_ensure_columns(conn)` called from
      `create_tables`. It reads `PRAGMA table_info(content_items)` and adds
      `hashtags_json TEXT NOT NULL DEFAULT '[]'` if missing. The metrics SQL is:

```sql
WITH recent AS (
  SELECT views, comments_count FROM content_items
  WHERE creator_id = :cid AND views IS NOT NULL
  ORDER BY posted_at DESC LIMIT 10),
ranked AS (
  SELECT views, ROW_NUMBER() OVER (ORDER BY views) AS rn, COUNT(*) OVER () AS n FROM recent)
SELECT (SELECT CAST(ROUND(AVG(views)) AS INTEGER) FROM ranked
        WHERE rn IN ((n + 1) / 2, (n + 2) / 2)) AS median,
       (SELECT CAST(SUM(comments_count) AS REAL) / NULLIF(SUM(views), 0) FROM recent
        WHERE comments_count IS NOT NULL) AS ratio
```

- [x] **Step 4:** `uv run pytest -q`. Expected: PASS.
- [x] **Step 5:** Commit: `Store content items and compute creator metrics in SQL (#4)`.

### Task 4: YouTube client — AC "last 10 YouTube videos", "title and description", "only three endpoints"

**Files:** Create `app/services/youtube.py`, `tests/test_youtube.py`,
`tests/fixtures/youtube/{channels_handle,channels_uploads,playlist_items,videos}.json`
(built by hand to the real Data API v3 shape; one video has no `commentCount`).

**Interfaces:**
- Consumes: `cached` (Task 2), `IngestedPost` (Task 3).
- Produces:
  - `BASE_URL = "https://www.googleapis.com/youtube/v3"`
  - `class YouTubeError(RuntimeError)`
  - `class YouTubeClient`, with `__init__(self, api_key: str, http: httpx2.Client | None = None, *, refresh: bool = False)` and these methods:
    - `resolve_channel_id(self, handle: str) -> str | None`: accepts `@Handle` or `Handle`.
    - `latest_videos(self, channel_id: str, limit: int = 10) -> list[IngestedPost]`
  - The private `_get(endpoint: Literal["channels", "playlistItems", "videos"], params: dict[str, str]) -> dict[str, JsonValue]` caches under namespace `"youtube"` with request `{"endpoint", "params"}` (no key).

- [x] **Step 1: Failing tests** (a `MockTransport` that records every request path):
  - `test_latest_videos_maps_fields`: returns 10 posts. Post 0 has `platform == "youtube"`, `url == "https://www.youtube.com/watch?v=<id>"`, `title` and `caption` (the description) from the snippet, `posted_at` equal to `publishedAt`, `views` as an int from the string `viewCount`, and `cover_image_url` set to the high thumbnail.
  - `test_comments_disabled_is_none`: the video with no `commentCount` gets `comments_count is None`.
  - `test_only_three_endpoints`: the recorded paths are a subset of `{"/youtube/v3/channels", "/youtube/v3/playlistItems", "/youtube/v3/videos"}`, and `videos` is called once with 10 comma-joined IDs.
  - `test_second_client_hits_cache`: a fresh client on the same `DATA_DIR` makes 0 transport calls.
  - `test_resolve_handle`: `"@selly"` sends `forHandle=selly` and returns the channel ID. An empty `items` list returns `None`.
  - `test_error_hides_key` (Review Focus 5): a 403 response raises `YouTubeError`, and `"SECRET" not in str(err)` holds when the client key is `"SECRET"`.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement. Requests use the `key` query param at send time. On a non-2xx
      response, raise `YouTubeError(f"{endpoint} returned {status}")` with no URL.
      `playlistItems` uses `part=contentDetails`, `maxResults=limit`, and the video IDs come
      from `contentDetails.videoId`. A channel with no uploads returns `[]`.
- [x] **Step 4:** `uv run pytest tests/test_youtube.py -q`. Expected: PASS.
- [x] **Step 5:** Commit: `Add the YouTube client: channels, uploads, videos (#4)`.

### Task 5: TikTok via Apify — AC "last 10 TikTok videos", "caption, hashtags, cover, isSponsored", "exports read from disk"

**Files:** Create `app/services/tiktok_apify.py`, `tests/test_tiktok_apify.py`, and
`tests/fixtures/tiktok/profile.json`. The fixture has 13 items: 2 old ones with
`isPinned: true`, one with `isSponsored: true`, one caption with `ț` and `🔥`, and one with
no `playCount`.

**Interfaces — Produces:**
- `ACTOR = "clockworks~tiktok-profile-scraper"` and `APIFY_URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"`
- `class ApifyError(RuntimeError)`
- `import_path(handle: str) -> Path`, which returns `data_dir()/"imports"/"apify"/"tiktok"/f"{handle.lstrip('@').lower()}.json"`
- `parse_items(items: list[JsonValue], limit: int = 10) -> list[IngestedPost]`
- `fetch_profile(handle: str, token: str | None, http: httpx2.Client | None = None, *, refresh: bool = False) -> list[JsonValue]`. It reads the import file if one exists. Otherwise it calls `cached("apify_tiktok", {"actor": ACTOR, "input": {...}}, …)`, and with no token it raises `ApifyError("APIFY_TOKEN is not set")`. Timeout is 300 s.
- `latest_posts(handle: str, token: str | None, http: httpx2.Client | None = None, *, refresh: bool = False) -> list[IngestedPost]`

- [x] **Step 1: Failing tests:**
  - `test_parse_keeps_newest_ten`: the result has 10 posts sorted by `posted_at` descending, and neither pinned old post is in it.
  - `test_parse_maps_fields`: the post has `url` = `webVideoUrl`, `caption` = `text`, `hashtags == ["tag1", "tag2"]` (from `hashtags[].name`), `views` = `playCount`, `comments_count` = `commentCount`, `posted_at` = `createTimeISO`, `cover_image_url` = `videoMeta.coverUrl`, and `external_id` = `id`.
  - `test_is_sponsored`: the sponsored item gives `is_sponsored is True`. A missing flag gives `False`.
  - `test_missing_play_count`: the post has `views is None` and is still kept.
  - `test_unicode_caption`: the caption equals the fixture text exactly.
  - `test_import_file_wins`: the fixture is copied to `import_path("@Selly")`, and `latest_posts("@Selly", token=None, http=<transport that fails the test if called>)` returns 10 posts.
  - `test_actor_call_cached`: with no import file, a transport records 1 POST whose JSON body has `profiles == ["selly"]` and `resultsPerPage == 13`. A second call makes 0 requests, and no cache file contains the token.
  - `test_skips_malformed`: items that are not dicts, or that have no `id`, are skipped.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement. Send the token as the `token` query param at send time only.
      On a non-2xx response, raise `ApifyError(f"actor returned {status}")`.
- [x] **Step 4:** `uv run pytest tests/test_tiktok_apify.py -q`. Expected: PASS.
- [x] **Step 5:** Commit: `Add the TikTok profile ingest through Apify (#4)`.

### Task 6: Ingest service and CLI — AC "ingest.py takes a list of creators", "second run makes no external call"

**Files:** Create `app/services/ingest.py`, `scripts/ingest.py`, `tests/test_ingest.py`, and
`tests/test_no_search_list.py`.

**Interfaces:**
- Consumes: `YouTubeClient`, `latest_posts`, `upsert_content_items`, `refresh_creator_metrics`, `stats`, `load_env`, and `DEMO_ORG_NAME` / `slugify` / `get_org_by_slug`.
- Produces:
  - `@dataclass IngestReport`, with `creator: str`, `youtube: int`, `tiktok: int`, `median_views_10: int | None`, `comments_to_views: float | None`, and `error: str | None`
  - `select_creators(conn, org_id: int, names: Sequence[str], *, roster: bool = False, watchlist: bool = False) -> list[sqlite3.Row]`. Names match case-insensitively. An unknown name raises `ValueError(f"unknown creator: {name}")`.
  - `ingest_creator(conn, creator: sqlite3.Row, youtube: YouTubeClient | None, tiktok_token: str | None, *, refresh: bool = False, http: httpx2.Client | None = None) -> IngestReport`
  - CLI: `uv run python -m scripts.ingest [NAME ...] [--roster] [--watchlist] [--org SLUG] [--refresh]`. The default org is the demo org. It prints one line per creator plus `external calls: <stats.misses>`, and exits 1 if any creator failed.

- [x] **Step 1: Failing tests** (fake clients via monkeypatch, temp DB):
  - `test_ingest_both_platforms`: the creator has a channel ID and a TikTok handle, giving 10 + 10 rows, `index_status == "ready"`, and the metrics set.
  - `test_resolves_and_saves_channel_id`: the creator has only `youtube_handle`. Afterwards `creators.youtube_channel_id` is set.
  - `test_one_platform_only` (Review Focus 1): a creator with only a TikTok handle ends `ready` with `youtube == 0`.
  - `test_missing_key_fails_creator`: YouTube handle with `youtube=None` → `failed`, `index_error == "YOUTUBE_API_KEY is not set"`, other creators unaffected.
  - `test_select_creators`: unknown name raises; `roster=True` returns only `is_roster = 1` rows of that org.
  - `test_second_run_no_external_calls`: with real `YouTubeClient` and `latest_posts` on `MockTransport`s, run twice; the second run has `stats.misses == 0` and the transports record 0 calls.
  - `test_no_search_list`: no file under `backend/app` or `backend/scripts` contains `search.list` or `/search?`.
- [x] **Step 2:** Run. Expected: FAIL.
- [x] **Step 3:** Implement. Set the creator `indexing` and commit before the platform calls.
      Catch `YouTubeError`, `ApifyError`, `CacheMissError` and `httpx2.HTTPError` per
      creator, then set `failed` with `str(err)`.
- [x] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check . && uv run ruff format --check .`. Expected: all clean.
- [x] **Step 5:** Commit: `Add ingest_creator and scripts/ingest.py (#4)`.

### Task 7: Pick the demo creators and fill their handles (needs Raul's keys)

**Files:** Modify `backend/seed/creators.csv`, and the spec (to record the demo set).

- [x] **Step 1:** Confirm that `YOUTUBE_API_KEY` and `APIFY_TOKEN` are set in `.env`, by
      checking only that they are non-empty and never printing them. If either is missing,
      stop and ask Raul.
- [x] **Step 2:** For the 8 candidates (Design 11), find the official YouTube handle and
      TikTok handle with WebSearch, and with Claude in Chrome on the channel or profile page
      when the search is unclear. Write them to `creators.csv`.
- [x] **Step 3:** `uv run python -m scripts.seed_org`, then
      `uv run python -m scripts.ingest "Erika Isac" Selly Iorga INNA "Carla's Dreams" "Theo Zeciu" "Albert NBN" "Costi Max"`.
      Expected: 8 report lines. Compare Apify's real field names with the parser, and fix
      the parser plus its fixture if they differ.
- [x] **Step 4:** Find the paid collab. Check `SELECT … WHERE is_sponsored = 1`, and grep the
      captions and descriptions for the strong terms in `disclosure_terms.csv`. Open the top
      hits in Chrome to confirm them. Choose the demo set: the paid-collab creator (for ANDA),
      a second Script A cast member (for TUDOR), and fillers, 5–6 in total. If no candidate
      has a real paid TikTok or YouTube post, ingest the next 4 roster creators and repeat.
      If none still, stop and tell Raul.
- [x] **Step 5:** Copy the resolved `youtube_channel_id`s into `creators.csv`. Record the
      demo set, the paid post URL and the reason for each pick in the spec under "Demo
      creators".
- [x] **Step 6:** Commit: `Fill the demo creators' handles and channel IDs (#4)`.

### Task 8: Real-data acceptance check, PR

- [x] **Step 1 (AC 1, 2):** `sqlite3` queries per demo creator count YouTube and TikTok rows
      (10 each, or fewer only where the creator has fewer posts or no account). TikTok rows
      have a caption, `hashtags_json`, `cover_image_url` and `is_sponsored`. YouTube rows
      have a title and description.
- [x] **Step 2 (AC 3):** `list_content_items(conn, demo_org_id)` returns them, and the same
      call with a new empty org's ID returns `[]`.
- [x] **Step 3 (AC 4):** For one demo creator, compute the median and ratio by hand from its
      10 newest rows (listed in the PR body), and check them against the `creators` row.
- [x] **Step 4 (AC 5):** Rerun the same ingest command. Expected: `external calls: 0`.
- [x] **Step 5 (AC 6, 7, 8):** `grep -rn "search.list" backend/` finds nothing, test
      `test_import_file_wins` passes, and the CLI takes names.
- [x] **Step 6:** `pnpm check` from the repo root. Expected: backend, frontend and contract
      all green.
- [x] **Step 7:** Tick #4's checklist and criteria (`gh issue edit 4`, editing only this
      issue). Update this plan file if anything changed. Push, then run `gh pr create` with
      "Closes #4", the hand calculation and the demo set. If #58 has merged by then, rebase
      first (Global Constraints) and target `main`. Otherwise target `be/2-schemas-stubs`.
- [ ] **Step 8:** Run `gh pr checks --watch`. Merge per CLAUDE.md step 6 only when all three
      checks are green and #58 is already in `main`.
- [ ] **Step 9:** Ask Raul before running `pnpm data:push`, which shares `data/` with Dev 2
      through a GitHub Release.

## Verification (end to end)

Run `uv run pytest -q` (all new tests are offline) and `pnpm check`. Then do the real run in
Task 7 Step 3 and the rerun in Task 8 Step 4, which must print `external calls: 0`. Inspect
the SQL for each creator (Task 8 Steps 1–3). Finally, open one stored TikTok
`cover_image_url` and one YouTube URL in Chrome to confirm they point at the real posts.

## Build notes (2026-12-12)

- Task 1's docs were committed with the plan; the dependency change is its own commit.
- The JSON readers (`as_dict`, `as_list`, `as_str`, `as_int`) live in `cache.py`, shared by
  both clients. Transport errors are wrapped too, so no URL with `key=` or `token=` reaches a
  message.
- `IngestError` covers a missing key and a handle with no channel. Posts are stored per
  platform as they arrive: if TikTok fails after YouTube, the YouTube rows stay and the
  creator is `failed`.
- `test_no_search_list` scans all of `backend/` and builds its needles from parts, so the
  name appears nowhere in `backend/`.
- Task 7: Claude in Chrome was not connected. TikTok handles were checked with a plain GET of
  the public profile page. Iorga is left out (no confirmed TikTok, empty YouTube channel).
  The demo set is in the spec under "Demo creators".
- Real run: 7 creators, 24 external calls; the rerun made 0. Apify field names matched the
  parser.
