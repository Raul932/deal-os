# Future Stars: Influencers.club source and Chrome profile check — Implementation Plan

> **For agentic workers:** an orchestrator runs this plan (Emanuel, 13 Dec): one implementer subagent per task, one at a time in this working tree, no reviewer subagents (CLAUDE.md). Implementers follow superpowers:executing-plans to implement
> this plan task-by-task (CLAUDE.md forbids reviewer subagents, so not subagent-driven). Steps
> use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Discover also finds fast-growing Romanian creators through Influencers.club. A Claude
in Chrome session checks the top 10 prospects, and code gives each a verdict that the Future
Stars card shows.

**Architecture:** A new cached client `influencers_club.py` feeds `ProspectFound` items into the
existing `discover_prospects` run. A new service `prospect_checks.py` writes the queue file,
imports the check files into `star_prospect_checks`, and computes the verdict when a prospect
is read. The frontend adds a check strip, a Confirmed filter, a Rejected group and new card
parts, with display logic in `frontend/lib/prospects.ts`.

**Tech Stack:** FastAPI, Pydantic v2, SQLite, httpx2 (MockTransport in tests), pytest; Next.js
16, TypeScript, Vitest, Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-13-168-future-stars-ic-check-design.md` (issue #168).

## Global Constraints

- Every number and verdict comes from code. The Chrome session only reads the page.
- Every Influencers.club call goes through `cache.cached("influencers_club", request, fetch)`.
  `request` is exactly the POST body. There is no date and no key in it, and a second call
  with the same body makes no HTTP call.
- The key lives only in `.env` as `INFLUENCERS_CLUB_API_KEY`. `.env.example` gets an empty line.
  Never print the key.
- A null value is unknown, never 0 (followers, views, dates, growth).
- Shared files (Raul has been told): `backend/app/models/schemas.py`, `contracts/`, `.env.example`,
  `backend/config/pricing.yaml`. After each response-model change: `pnpm types`, then commit
  `contracts/openapi.json` and `frontend/lib/types.ts` with it.
- Checks: run only scoped checks. Backend from `backend/`: `uv run pytest tests/<file>.py -q`,
  then `uv run ruff check <files>`, `uv run ruff format --check <files>` and
  `uv run pyright <files>`. Frontend: `pnpm --dir frontend test <path>`,
  `pnpm --dir frontend exec eslint <files>` and `pnpm --dir frontend typecheck`. Never run
  `pnpm check*`, a bare pytest or `next build`.
- Instagram handles are stored without `@`. TikTok and YouTube handles are stored with it
  (`"@x"`), as today.
- Fixed copy: the reason label is "Influencers.club: fastest growing". The growth line is
  "+38% followers in 3 months · Influencers.club". The strip reads "Profile check: N of M
  checked", with the buttons "Prepare next 10" and "Load check results". The group heading is
  "Rejected by the profile check (N)". The badges read "Confirmed", "Doubtful", "Rejected" and
  "Not checked yet".
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Commit by path.

## Review Focus

1. **Check file for a dismissed or deleted prospect, or for another org.** The import skips it
   with a warning and does not crash. Test in Task 5: `test_import_skips_unknown_and_other_org`.
2. **A screenshot path in the file that tries to leave the folder (`../../x.png`) or does not
   exist.** The check is stored with `screenshot_url` null, and nothing is copied. Test in
   Task 5: `test_import_rejects_unsafe_screenshot`.
3. **An Influencers.club answer with missing or wrong-typed fields** (no `profile`, followers as
   a string, no `matched_filters`). Each bad account is skipped or gets null fields, and the run
   goes on. Test in Task 2: `test_parse_tolerates_missing_fields`.
4. **A second "Load check results" with an older `checkedAt` for the same prospect.** The newer
   check stays. Test in Task 5: `test_import_keeps_newer_check`.
5. **Growth from another platform on a merged prospect.** It is not stored. Test in Task 3:
   `test_growth_stays_on_its_own_platform`.

---

### Task 1: Key, probe calls and fixtures (needs the key; one person runs it)

**Files:**
- Modify: `.env.example` (add `INFLUENCERS_CLUB_API_KEY=` under `APIFY_TOKEN=`)
- Create: `backend/tests/fixtures/influencers_club/{tiktok,instagram,youtube}.json`,
  `backend/tests/fixtures/influencers_club/locations_tiktok.json`
- Probe script (not committed): `<scratchpad>/ic_probe.py`

**Interfaces:**
- Produces: the real response shape, the exact location string and the growth field path. Task
  2 parses these. The probe writes through `cache.cached` with the same body Task 2 builds, so
  dev runs reuse the probe answers and spend no credit.

- [ ] **Step 1:** Emanuel or Raul signs up for the Influencers.club trial and puts the key in
  `.env` as `INFLUENCERS_CLUB_API_KEY`. Check: `grep -c INFLUENCERS_CLUB_API_KEY .env` prints 1.
  Do not print the value.
- [ ] **Step 2:** Location lookup (0 credits):
  `GET https://api-dashboard.influencers.club/public/v1/discovery/classifier/locations/tiktok/?search=Romania`
  with `Authorization: Bearer <key>`. Save the answer to `locations_tiktok.json` and note the
  exact string for Romania.
- [ ] **Step 3:** Write the probe script. For each platform, it builds the body from the spec's
  section A with `limit: 10`, the location string from Step 2, and `number_of_subscribers` /
  `subscriber_growth` for YouTube. It calls
  `cached("influencers_club", body, fetch)`, where `fetch` POSTs to
  `/public/v1/discovery/?return_filter_values=true`, and saves each answer as a fixture. Run it
  from `backend/` with `uv run python <scratchpad>/ic_probe.py`. Expected cost: about 0.9 credit.
- [ ] **Step 4:** Read the fixtures. Write down in the plan's notes below: where the growth
  value is in `matched_filters`, whether `growth_percentage` is a minimum, which
  `time_range_months` worked, the follower field for YouTube, and `credits_left`. If the call
  fails (400/402/403), stop and report the error body to Emanuel.
- [ ] **Step 5:** Remove anything secret from the fixtures (`grep -ri bearer` finds nothing).
  Commit `.env.example` and the fixtures.

Probe notes (Task 1 done by the orchestrator, 13 Dec 00:35; real answers):
- location string: `"Romania"` (same on all three platforms; city strings also exist).
- Answer keys: `total`, `limit`, `accounts`, `credits_left`, `credits_cost`,
  `trial_searches_left`. The trial has two limits: credits (9.7 at the start) and 30 searches.
- Account: `user_id` ("uc_…"), `profile.{full_name, username, picture, followers,
  engagement_percent}`, `matched_filters.{number_of_followers | number_of_subscribers,
  creator_growth, location}`.
- Growth is `matched_filters.creator_growth`, a float in percent (2010.51 = +2011%). It was
  present on all 300 accounts. `growth_percentage: 10` worked as a minimum (lowest seen: 51).
- `time_range_months: 3` was accepted.
- Usernames: TikTok and Instagram without `@`; YouTube WITH `@` ("@sacalov.vision"). Strip a
  leading `@` before building handles. YouTube gives no channel id: `channel_id` stays None.
- Totals: TikTok 80884, Instagram 8017, YouTube 794.
- **Real data already fetched into the disk cache** (`data/cache/influencers_club/`, 7 files):
  page 0 and page 1 at limit 50 for each platform (300 unique creators), plus one TikTok page 0
  at limit 10. 0.7 credit left, so **no more uncached IC calls are possible on the trial**.
  `request_body` MUST produce exactly this body for the cache to hit (keys are sorted by the
  cache, but `10` and `10.0` differ, so `growth_min_pct` is an **int**):
  ```json
  {"platform": "tiktok", "paging": {"limit": 50, "page": 0},
   "sort": {"sort_by": "growth_rate", "sort_order": "desc"},
   "filters": {"location": ["Romania"],
               "number_of_followers": {"min": 1000, "max": 100000},
               "follower_growth": {"growth_percentage": 10, "time_range_months": 3}}}
  ```
  YouTube: `number_of_subscribers` and `subscriber_growth` in place of the two follower keys.
  So `page_size` is 50 in `pricing.yaml` from the start (not 10), and `growth_min_pct: 10`
  is an int. Task 2 adds a test that `request_body("tiktok", cfg, 0)` equals the body above.
- Fixtures: `tiktok.json` (limit 10 answer), `instagram.json` and `youtube.json` (page 0,
  trimmed to 10 accounts), `locations_<platform>.json`.

### Task 2: Config and the Influencers.club client

**Files:**
- Modify: `backend/config/pricing.yaml` (under `future_stars`), `backend/app/config.py`
- Create: `backend/app/services/influencers_club.py`, `backend/tests/test_influencers_club.py`

**Interfaces:**
- Produces, in `app.config`:
  - `FutureStarsInfluencersClub(platforms: list[Platform], location: str, followers_min: int,
    followers_max: int, growth_min_pct: int, growth_months: int, page_size: int,
    max_creators_per_platform: int, credit_floor: float, credit_per_creator: float)`
  - `FutureStarsProfileCheck(queue_size: int, followers_tolerance: float, min_posts_30d: int,
    posts_window_days: int, min_views_ratio: float)`
  - Both are `extra="forbid"`, on `FutureStarsConfig` as `influencers_club` and
    `profile_check`. The values are those in the spec, except `growth_min_pct: int`. `location` is the probe's string, and
    `page_size` is 50 and `growth_min_pct` is an int (see the Task 1 probe notes).
- Produces, in `app.services.influencers_club`:
  - `class InfluencersClubError(RuntimeError)`
  - `@dataclass(frozen=True) class IcCreator: platform: Platform; user_id: str | None;
    username: str; full_name: str | None; picture: str | None; followers: int | None;
    growth_pct: float | None; channel_id: str | None`
  - `def request_body(platform: Platform, cfg: FutureStarsInfluencersClub, page: int) ->
    dict[str, JsonValue]`
  - `@dataclass(frozen=True) class IcPage: creators: list[IcCreator]; credits_left: float | None;
    total: int | None; cached: bool`
  - `def parse_page(platform: Platform, answer: JsonValue) -> IcPage` (with `cached=False`)
  - `def fetch_page(platform: Platform, cfg: FutureStarsInfluencersClub, page: int, key: str,
    http: httpx2.Client | None = None) -> IcPage`. `cached` is True when the answer came from
    the disk cache: check `cache._path(...)`'s file before calling `cached`, or compare
    `cache.stats.misses` before and after.
  - `IC_TIMEOUT_S = 20.0`

- [ ] **Step 1: Write the failing tests** in `test_influencers_club.py`, using the Task 1
  fixtures and the `data` fixture pattern from `test_prospects.py` (a `DATA_DIR` tmp dir, no
  `DEMO_MODE`):
  - `test_request_body_page`: `request_body("tiktok", cfg, 2)["paging"] == {"limit":
    cfg.page_size, "page": 2}`.
  - `test_request_body_tiktok`: `request_body("tiktok", cfg, 0)["filters"]["number_of_followers"]
    == {"min": 1000, "max": 100000}`, `sort == {"sort_by": "growth_rate", "sort_order": "desc"}`,
    and `"Authorization"` appears nowhere in the body.
  - `test_request_body_youtube_uses_subscribers`: the body has `number_of_subscribers` and
    `subscriber_growth` and no `number_of_followers`.
  - `test_parse_fixture_<platform>` (3 tests): the first creator's `username` and `followers`
    equal the fixture's values, and `growth_pct` is a float.
  - `test_parse_tolerates_missing_fields`: in `{"accounts": [{}, {"profile": {"username": "x",
    "followers": "12"}}, "junk"]}`, the first and third items are skipped, and the second gives
    `IcCreator(username="x", followers=12, growth_pct=None, …)`.
  - `test_second_call_hits_cache`: the first `fetch_page` goes through a MockTransport that
    returns the fixture (`cached is False`). The second uses a transport that raises
    AssertionError, and it returns the same creators with `cached is True`.
  - `test_parse_reads_total_and_credits`: `total` and `credits_left` equal the fixture's.
  - `test_key_not_in_cache_file`: after a call, no file under `DATA_DIR/cache` contains the key
    string.
  - `test_http_error_raises`: a 402 answer raises `InfluencersClubError`, and nothing is cached
    (a second call reaches the transport again).
  - `test_pricing_yaml_parses`: `load_pricing().future_stars.influencers_club.platforms ==
    ["tiktok", "instagram", "youtube"]` and `profile_check.queue_size == 10`.
- [ ] **Step 2:** `uv run pytest tests/test_influencers_club.py -q`. Expect FAIL on the import.
- [ ] **Step 3:** Add the config models and the yaml block. Implement the client. Read fields
  with `as_dict/as_list/as_str/as_int`. Growth comes from the path found in Task 1. A float
  growth goes through `float(...)` when it is int or float, and is None otherwise. HTTP errors,
  `httpx2.HTTPError` and invalid JSON raise `InfluencersClubError("<platform>: <status or
  error type>")`, and the message never contains the key. The client is
  `http or httpx2.Client(timeout=IC_TIMEOUT_S)`.
- [ ] **Step 4:** Run the tests. Expect PASS. Then run ruff, format --check and pyright on the
  changed files.
- [ ] **Step 5:** Commit: "#168: Influencers.club client, cached by request; config for IC and
  the profile check".

### Task 3: Influencers.club in Discover, growth on the prospect

**Files:**
- Modify: `backend/app/models/schemas.py` (`ProspectSource` gains `"influencers_club"`, and
  `Prospect` gains `growth_pct: float | None = None` and `growth_months: int | None = None`)
- Modify: `backend/app/models/db.py` (`ADDED_COLUMNS` gets `("star_prospects", "growth_pct",
  "REAL")` and `("star_prospects", "growth_months", "INTEGER")`; the CREATE TABLE gets both too)
- Modify: `backend/app/services/prospects.py`, `backend/app/services/indexing.py`
  (`IndexDeps.influencers_club_key: str | None = None`), `backend/app/api/deps.py`
  (`index_deps` reads `INFLUENCERS_CLUB_API_KEY`), `backend/app/api/radar.py` (passes the key)
- Modify: `contracts/mocks/star_prospects.json` (one IC prospect with growth, and the new
  fields as null on the others), then `pnpm types`
- Test: `backend/tests/test_prospects.py`

**Interfaces:**
- Consumes: `discover`, `IcCreator` and `FutureStarsInfluencersClub` from Task 2.
- Produces:
  - `ProspectFound` gains `instagram_handle: str | None = None`, `growth_pct: float | None = None`
    and `growth_months: int | None = None`. `_found_values` returns `instagram_handle`.
  - `def ic_subject(cfg: FutureStarsInfluencersClub) -> str` gives `"Romania, 1k-100k, fastest
    growing"` for the default config (location, then `followers_min`/`followers_max` as `1k`/`100k`).
  - `def ic_found(creators: Sequence[IcCreator], cfg: FutureStarsInfluencersClub, day: date) ->
    list[ProspectFound]`
  - `discover_prospects(..., deadline_s=RUN_DEADLINE_S, ic_key: str | None = None)`. The new
    parameter is last, so existing tests do not change.
  - `profile_url(platform: Platform, handles: Mapping[str, str | None]) -> str | None` in
    `prospects.py`. It is the backend twin of the frontend `profileUrl` and is used for
    `evidence_url` and the queue (Task 5). TikTok gives `https://www.tiktok.com/@x`, YouTube
    gives `https://www.youtube.com/@x` (else `/channel/<id>`), and Instagram gives
    `https://www.instagram.com/x/`.

- [ ] **Step 1: Write the failing tests** (extend `Network` so it answers the IC host with the
  Task 1 fixtures, and counts IC requests):
  - `test_ic_found_maps_handles`: a TikTok creator gives `tiktok_handle="@user"`, an Instagram
    one gives `instagram_handle="user"`, a YouTube one gives `youtube_handle="@user"` and
    `youtube_channel_id` when given. All have `country="RO"`, `source="influencers_club"`,
    `subject=ic_subject(cfg)`, `evidence_url=profile_url(...)` and `growth_months=3`.
  - `test_discover_adds_ic_prospects_with_growth`: a run with `ic_key="K"` stores prospects
    whose `Prospect.growth_pct` equals the fixture value and `growth_months == 3`.
  - `test_discover_without_ic_key_notes`: `ic_key=None` gives the note
    `"INFLUENCERS_CLUB_API_KEY is not set: Influencers.club skipped"`, and the other sources
    still record.
  - `test_discover_ic_error_noted`: a 500 on one platform gives the note
    `"influencers_club 'tiktok' skipped: …"`, and the other two platforms still record.
  - `test_discover_ic_runs_after_deadline`: with `deadline_s=0`, the TikTok and YouTube notes
    say "not run", and IC prospects are still recorded.
  - `test_discover_twice_no_ic_call`: the second run makes 0 IC requests.
  - `test_ic_pages_round_robin`: with `page_size=2`, `max_creators_per_platform=4` and full
    pages, the IC requests come in the order tiktok p0, instagram p0, youtube p0, tiktok p1,
    instagram p1, youtube p1.
  - `test_ic_platform_stops_on_short_page_or_total`: a page with fewer than `page_size`
    accounts, or `page × page_size ≥ total`, stops that platform only.
  - `test_ic_stops_at_credit_floor`: an answer with `credits_left=0.55`, `page_size=2` and
    `credit_per_creator=0.03` (next page 0.06, which would leave 0.49 < 0.5) makes no further
    uncached request. The note says `"Influencers.club: stopped at the credit floor (0.55
    credits left)"`.
  - `test_ic_cached_pages_ignore_floor`: pages already in the cache are always read, even
    below the floor.
  - `test_ic_and_search_merge_into_one`: a TikTok hashtag sighting of `@ana` and an IC TikTok
    hit for `ana` give one prospect with reasons from 2 sources.
  - `test_growth_stays_on_its_own_platform`: `same_person` matches a shared handle on any
    platform (`watchlist.same_person`), so an IC Instagram hit `ana` (growth 50) merges into
    the TikTok prospect `@ana` (growth 20 from an IC TikTok hit). After the merge,
    `growth_pct == 20`, `followers` is still the TikTok count, and
    `handles.instagram_handle == "ana"`.
  - `test_prospect_handles_instagram`: the stored `handles.instagram_handle` comes back on
    `Prospect`.
- [ ] **Step 2:** `uv run pytest tests/test_prospects.py -q`. Expect the new tests to FAIL.
- [ ] **Step 3:** Implement it:
  - `_influencers_club(conn, org_id, key, http, today, cfg, tally, notes)`. It runs after
    `_youtube` and ignores the deadline. It pages round-robin over
    `cfg.influencers_club.platforms` by the spec's paging rules. It catches
    `InfluencersClubError | CacheMissError` into notes (an error stops that platform only) and
    records `ic_found(...)` per page. Before an uncached page it checks the newest known
    `credits_left` against the floor: a page that would go below the floor is not fetched. It
    is fetched when no credit figure is known yet. At the end it adds the note
    `"Influencers.club: N credits left"`.
  - `_record_locked`: the insert writes `instagram_handle`, `growth_pct` and `growth_months`.
    The update adds `instagram_handle = COALESCE(instagram_handle, ?)`. The growth columns
    change only when `found.platform == match["platform"]` and `found.growth_pct is not None`.
  - `_Tally.record`: the known key also falls back to `instagram_handle`.
  - `_prospect` returns `growth_pct` and `growth_months`.
  - The docstring of the `/radar/future-stars/discover` route names Influencers.club.
- [ ] **Step 4:** Run `test_prospects.py` (all of it passes), then `uv run pytest
  tests/test_radar_api.py tests/test_contract.py -q`, then ruff and pyright on the files you
  changed.
- [ ] **Step 5:** Update `contracts/mocks/star_prospects.json`. Run `pnpm types`. Run
  `pnpm --dir frontend typecheck`.
- [ ] **Step 6:** Commit: "#168: Influencers.club in Discover; growth and Instagram handle on
  prospects; contract".

### Task 4: The verdict

> **Changed 13 Dec (after the user saw the first real checks):** two more facts in the check
> file and the verdict. `contentStyle` (`personal` or `edits` Rejected; `unclear` or null
> Doubtful) and `adRisks` (any risk Rejected; null Doubtful; `[]` adds nothing). Both are
> stored in `star_prospect_checks`, carried on `ProfileCheck` and shown in the facts box
> ("Content", "Ad-friendly"). Chrome cannot hear audio: `talks` rests on what is visible and
> profanity on captions, on-screen text and subtitles. See the spec's "Calls made during the
> build".

**Files:**
- Create: `backend/app/services/prospect_checks.py` (the verdict part)
- Modify: `backend/app/models/schemas.py`: add `Verdict = Literal["confirmed", "doubtful",
  "rejected"]`, `AccountKind = Literal["person", "brand", "fan_page", "repost_page", "unclear"]`,
  `ProfileCheck`, and `Prospect.check: ProfileCheck | None = None`
- Test: `backend/tests/test_prospect_checks.py`

**Interfaces:**
- Produces:
  - `class ProfileCheck(BaseModel)`: `verdict: Verdict`, `checked_at: datetime`,
    `followers_seen: int | None`, `posts_30d: int | None`, `median_views: int | None`,
    `views_ratio: float | None`, `reasons: list[str]`, `account_kind: AccountKind | None`,
    `account_kind_reason: str | None`, `romanian_reason: str | None`,
    `screenshot_url: str | None`.
  - `@dataclass(frozen=True) class CheckPost: url: str; posted_at: date | None; views: int | None;
    paid_label: bool | None`
  - `@dataclass(frozen=True) class CheckFacts`: `checked_at: datetime`, `found: bool`,
    `private: bool`, `followers: int | None`, `account_kind: AccountKind | None`,
    `account_kind_reason: str | None`, `romanian: bool | None`, `romanian_reason: str | None`,
    `posts: tuple[CheckPost, ...]`, `screenshot_url: str | None`
  - `def judge(facts: CheckFacts, stored_followers: int | None, cfg: FutureStarsProfileCheck) ->
    ProfileCheck`

- [ ] **Step 1: Write the failing tests.** A `facts(**over)` helper builds a clean case: a
  found person, Romanian, followers 40000, stored 40000, and 12 posts in the last 30 days, each
  with 4000 views. That case is Confirmed with `reasons == []`. Then one test per rule, each
  asserting the verdict and that one reason contains the numbers:
  - `test_not_found_rejected`, `test_private_rejected`,
    `test_brand_fan_repost_rejected` (parametrized), `test_not_romanian_rejected`
  - `test_unclear_kind_doubtful`, `test_null_kind_doubtful`
  - `test_saw_too_little_doubtful`: `romanian=None` and `posts=()` give Doubtful, and the reason
    is `"The check saw too little: probably a login wall"`.
  - `test_followers_off_by_more_than_25pct_doubtful`: seen 30000 against stored 41000 is
    Doubtful, and seen 31000 against 40000 (22.5%) is Confirmed.
  - `test_few_recent_posts_doubtful`: 12 posts with 2 in the last 30 days give the reason
    `"12 posts seen, 2 in the last 30 days (needs 3)"`.
  - `test_low_views_ratio_doubtful`: median 1500 on 40000 followers (3.75%) is Doubtful,
    and `views_ratio == 0.0375`.
  - `test_nulls_skip_rules`: stored None skips the follower rule; all `posted_at` None skips the
    30-day rule (`posts_30d is None`); all views None skips the ratio rule
    (`median_views is None`). Each of these is Confirmed.
  - `test_rejected_wins_over_doubtful`: private plus few posts is Rejected, and both reasons are
    listed.
  - `test_window_counts_from_checked_at`: a post dated exactly 30 days before the
    `checked_at` date counts. One dated 31 days before does not.
- [ ] **Step 2:** `uv run pytest tests/test_prospect_checks.py -q`. Expect FAIL.
- [ ] **Step 3:** Implement `judge`. The median is `statistics.median` of the non-null views,
  rounded to int. The ratio is the median divided by `followers_seen`, or by the stored count
  when the seen count is null. With no follower count the ratio rule is skipped. Rejected rules
  first, then Doubtful; the verdict is the worst that fired.
- [ ] **Step 4:** Run the tests. Expect PASS. Then ruff and pyright.
- [ ] **Step 5:** Commit: "#168: profile check verdict from the check facts".

### Task 5: Queue, import, table and routes

**Files:**
- Modify: `backend/app/models/db.py`: add the table:
  ```sql
  CREATE TABLE IF NOT EXISTS star_prospect_checks (
      id INTEGER PRIMARY KEY,
      prospect_id INTEGER NOT NULL UNIQUE REFERENCES star_prospects(id),
      checked_at TEXT NOT NULL, found INTEGER NOT NULL, private INTEGER NOT NULL,
      followers INTEGER, account_kind TEXT, account_kind_reason TEXT,
      romanian INTEGER, romanian_reason TEXT, posts_json TEXT NOT NULL DEFAULT '[]',
      screenshot_rel TEXT
  );
  ```
- Modify: `backend/app/services/prospect_checks.py`, `backend/app/services/prospects.py`
  (`_prospect` reads the check and calls `judge`), `backend/app/api/radar.py`,
  `backend/app/models/schemas.py` (`CheckQueue`, `CheckImport`), `contracts/mocks/` (a check
  on two mock prospects, one Confirmed and one Rejected; mocks for the two new routes if the
  mock router needs them), `backend/tests/test_contract.py` (two `Case`s)
- Test: `backend/tests/test_prospect_checks.py`, `backend/tests/test_radar_api.py`

**Interfaces:**
- Consumes: `judge`, `CheckFacts` and `ProfileCheck` (Task 4), `profile_url` (Task 3), and
  `list_prospects`.
- Produces:
  - `def checks_dir() -> Path` gives `data_dir()/imports/chrome/prospect_checks`.
  - `class QueueItem(BaseModel)`: `prospect_id: int`, `platform: Platform`, `handle: str`,
    `profile_url: str`, `followers_stored: int | None`.
  - `class CheckQueue(BaseModel)`: `prepared_at: datetime`, `path: str` (relative to the
    repo's data dir), `prospects: list[QueueItem]`.
  - `class CheckImport(BaseModel)`: `loaded: int`, `skipped: int`, `warnings: list[str]`.
  - `def write_queue(conn, org_id, now: datetime, cfg) -> CheckQueue`. The file is camelCase
    JSON: `{"preparedAt", "prospects": [{"prospectId", "platform", "handle", "profileUrl",
    "followersStored"}]}`. The handle has no `@`.
  - `def import_checks(conn, org_id) -> CheckImport`
  - `def load_check(conn, prospect_id, stored_followers, cfg) -> ProfileCheck | None`
  - Routes: `POST /radar/future-stars/checks/queue` → `CheckQueue`, and
    `POST /radar/future-stars/checks/import` → `CheckImport`.

- [ ] **Step 1: Write the failing tests:**
  - `test_queue_takes_first_10_unchecked_in_list_order`: with 12 prospects, one dismissed and
    one already checked, the queue holds the first 10 of the other 10 in `list_prospects`
    order, and the file on disk matches the camelCase shape.
  - `test_queue_skips_prospect_without_handle_for_its_platform`
  - `test_queue_overwrites_file`
  - `test_import_stores_check_and_prospect_shows_verdict`: write a check file, then import.
    `list_prospects(...)[i].check.verdict == "confirmed"`, and `screenshot_url` starts with
    `/media/prospect_checks/`.
  - `test_import_skips_unknown_and_other_org`: a file with an unknown `prospectId`, one with
    another org's prospect and one with a wrong platform give `skipped == 3` and 3 warnings.
  - `test_import_skips_bad_json`: a non-JSON file gives a warning and no crash.
  - `test_import_keeps_newer_check`: import a file with a newer `checkedAt`, then one with an
    older `checkedAt` for the same prospect. The newer stays.
  - `test_import_rejects_unsafe_screenshot`: `"screenshot": "../../etc/x.png"` gives a stored
    check with `screenshot_url is None` and nothing copied outside `media/prospect_checks`.
  - `test_import_ignores_queue_file`
  - `test_tiktok_date_from_video_id`: a TikTok post with `postedAt: null` and URL
    `https://www.tiktok.com/@x/video/<id>` gets `posted_at` = the UTC date of `id >> 32`. Build
    the id in the test from a known Unix time: `(ts << 32) | 12345`. A non-TikTok post or an
    unparseable URL stays null. Put the helper in `prospect_checks.py` as
    `tiktok_posted_on(url: str) -> date | None`.
  - `test_paid_label_null_kept`: `paidLabel: null` is stored as null and does not crash.
  - `test_threshold_change_applies_without_reimport`: change `min_posts_30d` in the cfg passed
    to `list_prospects`/`load_check`, and the verdict changes.
  - API, in `test_radar_api.py`: `test_checks_queue_and_import_routes`. With org headers, the
    queue answers 200 with N items and the import answers 200. With no `X-Org-Id`, both
    answer 400.
- [ ] **Step 2:** Run both test files. Expect FAIL.
- [ ] **Step 3:** Implement it. The screenshot copy reuses `import_files.path_under` on
  `checks_dir()/"screens"` with the file name from the JSON's basename (it must pass
  `safe_name`). The target is `data_dir()/media/prospect_checks/<name>`, and the URL is
  `/media/prospect_checks/<name>`. Files are read with `import_files.read_json(path, warnings)`.
  Parsing uses the `as_*` readers, and an unparseable `checkedAt` skips the file with a
  warning. The upsert is
  `INSERT … ON CONFLICT(prospect_id) DO UPDATE … WHERE excluded.checked_at > checked_at`.
  `list_prospects` gains an optional `cfg: FutureStarsConfig | None = None`, which defaults to
  `load_pricing().future_stars`.
- [ ] **Step 4:** Run `test_prospect_checks.py test_prospects.py test_radar_api.py
  test_contract.py`. Expect PASS. Then ruff and pyright.
- [ ] **Step 5:** Update the mocks. Run `pnpm types` and `pnpm --dir frontend typecheck`.
- [ ] **Step 6:** Commit: "#168: check queue file, import of check results, verdict on
  prospects; contract".

### Task 6: Frontend display logic

**Files:**
- Modify: `frontend/lib/prospects.ts`, `frontend/lib/prospects.test.ts`,
  `frontend/components/radar/RadarTabs.tsx` (parses `filter=confirmed`)

**Interfaces:**
- Consumes: the generated `Prospect`, `ProfileCheck`, `CheckQueue` and `CheckImport` types.
- Produces:
  - `type ProspectFilter = "all" | "confirmed" | "shortlisted"`
  - `type Verdict = ProfileCheck["verdict"] | "unchecked"`, and
    `verdictOf(p: Prospect): Verdict`
  - `VERDICT_LABEL: Record<Verdict, string>` with the copy from Global Constraints
  - `reasonLabel` has the case `"influencers_club"` → `"Influencers.club: fastest growing"`
  - `profileUrl(p)` handles `platform === "instagram"` →
    `https://www.instagram.com/<handle>/`. `prospectHandle(p): string | null` gives the handle
    to show for the prospect's platform (`@x` for every platform)
  - `sourceCount(p): number` (distinct `reasons[].source`), and `foundBy(n)`, which gives
    `"Found by 1 source"` or `"Found by N sources"`
  - `growthLine(p): string | null`, for example `"+38% followers in 3 months ·
    Influencers.club"`. The percent is rounded to a whole number. It is null when `growth_pct`
    is null. Negative values print as "−12%".
  - `splitProspects(ps: Prospect[]): { main: Prospect[]; rejected: Prospect[] }`. Dismissed
    prospects are dropped, and rejected ones go to `rejected`.
  - `checkProgress(ps): { checked: number; total: number }`, over the prospects that are not
    dismissed
  - `formatRatio(r: number): string` gives `"3.8% of followers"`
- [ ] **Step 1:** Write the failing Vitest cases, one `describe` per function above, with the
  values given there. For `splitProspects`, a dismissed rejected prospect is in neither list.
- [ ] **Step 2:** `pnpm --dir frontend test lib/prospects.test.ts`. Expect FAIL.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run the test (PASS), eslint on the file and `pnpm --dir frontend typecheck`.
- [ ] **Step 5:** Commit: "#168: prospect display logic for verdicts, growth, sources and
  Instagram".

### Task 7: Future Stars screen

**Files:**
- Create: `frontend/components/radar/ProfileCheckStrip.tsx` and `ProfileCheckStrip.test.tsx`,
  `frontend/components/radar/ProfileCheckBox.tsx`, `frontend/components/radar/VerdictBadge.tsx`
- Modify: `frontend/components/radar/FutureStars.tsx` and `FutureStars.test.tsx`,
  `ProspectCard.tsx`, `DiscoverButton.tsx`

**Interfaces:**
- Consumes: the Task 6 helpers, plus the routes `/api/radar/future-stars/checks/queue` and
  `/checks/import`.
- Produces: `<ProfileCheckStrip checked={n} total={m} />` (client component),
  `<VerdictBadge verdict={Verdict} />` and `<ProfileCheckBox check={ProfileCheck} />`.

- [ ] **Step 1: Write the failing tests:**
  - `ProfileCheckStrip.test.tsx`, in the `ProspectActions.test.tsx` mock pattern:
    - The strip shows "Profile check: 3 of 12 checked".
    - "Prepare next 10" POSTs to the queue route, shows "10 prospects written to the queue"
      in an aria-live region, and calls `refresh` once.
    - "Load check results" POSTs to the import route, shows "8 loaded, 1 skipped" and lists
      the warnings.
    - A double click sends one request.
    - An API error shows a `role="alert"` message.
  - `FutureStars.test.tsx` (extend it):
    - The intro text names "the Influencers.club database".
    - There are 3 filter links with counts, and Confirmed links to `filter=confirmed`.
    - A rejected prospect is not in the "Prospects" list and appears under the heading
      "Rejected by the profile check (1)".
    - A card shows the badge text "Doubtful" (as text, not only colour), "Found by 2
      sources", the growth line and a "Screenshot" link with the media URL.
    - An Instagram prospect has a link to `instagram.com`.
- [ ] **Step 2:** Run both test files. Expect FAIL.
- [ ] **Step 3:** Build it to the spec's section C:
  - The strip follows the DiscoverButton pattern: a ref guard, an AbortController on unmount
    and `briefErrorMessage`.
  - The badge is an icon plus a word: `CircleCheck`, `CircleAlert`, `CircleX` or `CircleDashed`
    from lucide.
  - The Rejected group is a `<details>`, closed by default, with the same `ProspectCard`.
  - The Profile check box has a `<dl>` of the facts, a list of the reasons, the kind and
    Romanian reasons, and a Screenshot link that opens in a new tab and has the sr-only text.
  - Tap targets are `min-h-11`, as elsewhere.
  - `DiscoverButton` running text: "Searching TikTok, YouTube and Influencers.club, up to 4
    minutes. …" (the rest unchanged).
  - `ProspectCard` uses `prospectHandle(p)` instead of its TikTok/YouTube ternary.
- [ ] **Step 4:** Run the tests (PASS), eslint on the touched files and
  `pnpm --dir frontend typecheck`.
- [ ] **Step 5:** Run `pnpm dev` and look at the tab with the mock data. Then run the
  `/impeccable audit` on the Future Stars tab and fix what it finds (Emanuel's UI rule).
- [ ] **Step 6:** Commit: "#168: Future Stars screen: check strip, verdicts, growth, sources,
  Rejected group".

### Task 8: Session D prompt

**Files:**
- Modify: `docs/plan/radar-chrome-prompts.md` (a new section "Session D: Future Stars profile
  checks", after Session C)

- [ ] **Step 1:** Write the prompt in the style of Sessions A–C. Base it on the draft in the
  spec, with these changes:
  - The session reads `ROOT\chrome\prospect_checks\queue.json`. It does not call the backend.
  - It writes `ROOT\chrome\prospect_checks\<platform>-<handle, no @, lower case>.json` in the
    exact format from the spec (camelCase keys, newest 12 posts).
  - The screenshot is `ROOT\chrome\prospect_checks\screens\<platform>-<handle>.png`, and the
    JSON field `screenshot` holds the file name only.
  - On a login wall it writes found=true, with what it can see and null for the rest.
  - Speed rules from the spec's "Faster checks": read views (and YouTube dates) from the grid;
    on TikTok do not open videos for dates (leave `postedAt` null: code derives it); on
    Instagram open posts newest first only until one is older than 30 days; `paidLabel` is
    null for a post it did not open.
  - Before each profile, the session skips a prospect whose check file already exists (so a
    stopped session can be resumed with "continue").
  - It never invents a value.
  - "1.2M" is written as 1200000.
  - The report lists checked, skipped and why.
  Also say at the top of the file that Session D does not follow the AD DECISION and WHAT TO
  SAVE rules.
- [ ] **Step 2:** Run the humanizer and asd-ste100 skills on the new section (Emanuel's
  writing rule).
- [ ] **Step 3:** Commit: "#168: Session D prompt for Future Stars profile checks".

### Task 9: Real-data run and PR

- [ ] **Step 1:** Set `influencers_club.page_size` to 50 in `pricing.yaml`. Emanuel approved
  (13 Dec) spending the trial down to the 0.5 credit floor, about 300 creators. Run `pnpm dev`
  and run Discover (the button, or `POST /api/radar/future-stars/discover` with the org
  header). Check that IC
  prospects show a growth line and that the run notes have no IC error.
- [ ] **Step 2:** Press Discover again. The notes show no new credit use, and the cache
  `data/cache/influencers_club/` file count does not change.
- [ ] **Step 3:** Press "Prepare next 10". Check that `queue.json` lists 10 prospects.
- [ ] **Step 4:** The orchestrator runs a Claude in Chrome subagent with the shared rules plus
  Session D, 3 rounds of 10 (30 prospects). If the subagent stops, the orchestrator counts the
  check files and tells it to continue. After each round, run "Load check results" and then
  "Prepare next 10". Then check:
  - 30 cards show a verdict, the facts and a screenshot link that opens.
  - A rejected prospect is in the Rejected group only.
  - One prospect shows "Found by 2 sources" (or note in the PR that no overlap occurred on
    real data).
- [ ] **Step 5:** Run `pnpm data:push` if the team shares `data/` that way (ask Emanuel
  first). Tick the issue's checklist and acceptance criteria.
- [ ] **Step 6:** Push the branch. Open the PR with `gh pr create`. The body has "Closes #168",
  the ticked criteria, a note that the shared files were changed with Raul told, and the
  Influencers.club terms note. Report the link and stop.
