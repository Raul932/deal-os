# Verified audience through YouTube OAuth (issue #39) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules win over the skill: no reviewer subagents, no merge (CLAUDE.md, Rules).

**Goal:** Replace the YouTube OAuth stub with the real Google flow, which stores official age, gender and country shares as the creator's verified audience. Add a YouTube Studio CSV importer as the "Verified (imported)" fallback.

**Architecture:** Plain `httpx2` calls, following the pattern in `services/youtube.py`. Four small services each do one job: signed state and token exchange, the token secrets file, Analytics reports, and turning reports into an `Audience`. The connect routes put them together in one callback that redirects back to the creator profile. The importer feeds the same `Audience` builder.

**Tech Stack:** Python 3.11, `uv`, FastAPI, Pydantic v2, SQLite, `httpx2` (`MockTransport` in tests), pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-39-verified-audience-design.md` (the Design section below, committed in Task 0)

---

# Part 1: Design (becomes the spec file)

## Context

Issue #39 (P5, priority 3, H17–H20, Dev 1) replaces the OAuth stub with the real Google flow. A creator's YouTube channel is connected once, and YouTube Analytics age, gender and country data becomes the creator's verified audience. A Studio-export importer is the fallback for an artist who can't connect live, and it gets the "Verified (imported)" badge. The goal is AC-11: one real channel connected live shows official demographics and the badge. #42 (Marcu) adds the Connect button and the badge on the profile. #17 adds estimates and the 18+ rule that reads this data.

What's true today on `origin/main` (found while planning; the local checkout sits on the stale `be/9` branch):
- **`api/connect.py` is a stub:**
  - `/start?creator_id=` → `/callback?code=mock&state=<id>` → `FRONTEND_URL/creators/<id>?connected=youtube`.
  - `tests/test_sse.py` tests the stub (`test_oauth_start_redirects_to_the_callback`, `test_oauth_callback_redirects_to_the_profile`).
  - `tests/test_contract.py` lists both routes.
- **No migration needed:**
  - `platform_connections` exists with `creator_id, platform, connected_by, token_ref, scopes, connected_at, last_sync, revoked`.
  - `creators` already has `audience_source` and `verified_audience_json`.
- **The profile never shows a verified audience:** `services/creators.get_creator_profile` always returns `verified_audience=None`. `CreatorSummary.audience_source` is already read from the row.
- **The schema can't mark an import:**
  - `schemas.Audience` = `source: verified|estimated`, `age_band_shares`, `country_shares`, `language_mix` (required), `gender_shares?`, `sentiment?`, `confidence?`.
  - `AgeBand = 13-17|18-24|25-34|35+`.
  - Nothing can tell an import apart from an OAuth pull.
- **OAuth settings exist:** `.env.example` already has `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and `GOOGLE_OAUTH_REDIRECT_URI` (default `http://localhost:8000/api/connect/youtube/callback`).
- **Where tokens can safely go:**
  - `data/` is gitignored.
  - `pnpm data:push` uploads only `deal_os.db, chroma, cache, media/*` (`scripts/data.mjs`), so `data/secrets/` never leaves the laptop.
  - `data/cache/` *is* uploaded, so tokens must never enter the cache.
- **Pattern to follow:** `services/youtube.py`.
  - An `httpx2` client is injected.
  - Errors name the endpoint and status only.
  - `cache.cached(namespace, request, fetch)` stores responses, and secrets are added only at send time.
  - Tests fake HTTP with `httpx2.MockTransport` (`tests/test_youtube.py`, `Recorder`).
  - `conftest` overrides `index_deps`, so no test reaches a real service.
- **From the prep-pack:**
  - `reports.query` needs `youtube.readonly` too.
  - The `ageGroup` dimension includes 13–17, YouTube's under-18 estimate.
  - Test-mode authorizations expire after 7 days.
  - A Brand Account can authorize if a test user manages it.

## Design

**Intent.** Official numbers beat estimates, both for the 18+ rule and for the sales pitch. One live connection on stage proves it. The importer keeps the feature alive if no artist can connect.

**Goals:** the five acceptance criteria of #39.

**Non-goals:**
- the profile UI (#42) and the card badge (#20)
- audience estimates and the 18+ rule itself (#17)
- a periodic re-sync or token refresh job
- TikTok and Instagram analytics
- demo-mode replay of the OAuth exchange (#47)

**Anti-goals:**
- a token in a log, a response, an error, the DB or `data/cache/`
- another channel's numbers attached to a creator
- a forged or expired `state` connecting a creator
- any `search.list` call

**Approaches** (Raul's picks)
- **HTTP: plain `httpx2`, like `services/youtube.py` (Raul).** Rejected: `google-auth-oauthlib` with `google-api-python-client`. They're heavy, fight pyright strict, bypass the disk cache and are harder to fake in tests.
- **Import format: YouTube Studio "Table data.csv" exports as they are (Raul).** One file per report (Viewer age, Viewer gender, Geography), recognised by its header. Rejected: a hand-typed JSON (someone has to retype the numbers) and both formats (too much for the slot).

**Flow**
1. **Start.** `GET /api/connect/youtube/start?creator_id=N`:
   - Unknown creator → 404. OAuth client not configured → 503.
   - Otherwise 307 to `https://accounts.google.com/o/oauth2/v2/auth` with `client_id`, `redirect_uri`, `response_type=code`, `access_type=offline`, `prompt=consent` and `state`.
   - `scope` is exactly `https://www.googleapis.com/auth/yt-analytics.readonly https://www.googleapis.com/auth/youtube.readonly`. No `include_granted_scopes`.
2. **State (my call).** base64url JSON `{creator_id, nonce, exp}` + `.` + HMAC-SHA256 keyed on the client secret.
   - Expires after 10 minutes; checked with `hmac.compare_digest`.
   - Survives `uvicorn --reload`.
3. **Callback.** `GET /api/connect/youtube/callback?code&state&error`, in this order:
   1. Verify the state. A bad or expired one → 400 with no redirect, because the creator is unknown.
   2. Google sent `error` (for example `access_denied`) → redirect with `?connect_error=denied`.
   3. POST `https://oauth2.googleapis.com/token`. Never cached.
   4. The granted `scope` must contain both scopes, else `denied`.
   5. `channels.list?part=id,snippet&mine=true` with the Bearer token. Not cached.
4. **Channel check (my call).**
   - The creator has a `youtube_channel_id` and it differs, or the account has no channel → `connect_error=wrong_channel`. Nothing is stored and the token is discarded.
   - The creator has no channel ID → adopt the connected one.
5. **Analytics.** Last 90 days ending yesterday (my call). `ids=channel==<channel_id>`, an explicit ID so the cache key is per channel. `GET https://youtubeanalytics.googleapis.com/v2/reports`:
   - `metrics=viewerPercentage`, `dimensions=ageGroup,gender`
   - `metrics=views`, `dimensions=country`, `sort=-views`

   Both are cached under namespace `youtube_analytics`. The request key is the endpoint plus the params, never the token.
6. **Build the `Audience`.**
   - **Age:** an age group maps to a band by its lower bound: 13→`13-17`, 18→`18-24`, 25→`25-34`, ≥35→`35+`. All four band keys are always present, and they sum to 1.
   - **Gender:** shares summed over age; keys `female`, `male`, `user_specified`. Age shares are summed over gender.
   - **Country:** views / total views, keys uppercase ISO-2.
   - `language_mix = {}`, `source = verified`, `verified_via = "oauth"`.
   - **No age rows** (below YouTube's privacy threshold) → `connect_error=no_data`. The connection is still saved (my call).
7. **Persist in one transaction.**
   - Older `youtube` rows for this creator → `revoked = 1`, and their tokens are removed from the secrets file after commit.
   - Insert a `platform_connections` row: `platform=youtube`, `connected_by=<channel title>`, `token_ref=<uuid4>`, `scopes=<granted>`, `connected_at=now`, `last_sync=now`.
   - Set `verified_audience_json` to the Audience JSON and `audience_source = 'verified'`.
8. **Redirect.** Success goes to `FRONTEND_URL/creators/<id>?connected=youtube` (same as the stub). Failures use `?connect_error=denied|wrong_channel|no_data|failed`. Tell Marcu (#42).

**Tokens.**
- `data/secrets/youtube_tokens.json`: `{token_ref: {access_token, refresh_token, expires_at, scope, channel_id}}`, written atomically. The DB holds only `token_ref`.
- Error messages name the endpoint and status only. No response body is logged.
- "Who connected" is the channel title, because the two scopes give no email (my call).

**Contract (shared files; tell Marcu).**
- `Audience.verified_via: Literal["oauth", "import"] | None = None`. #42 shows "Verified (imported)" when it is `import`.
- `contracts/mocks/creator_profile.json` gets an example `verified_audience`.
- `pnpm types` regenerates `openapi.json` and `types.ts`.

**Profile.** `get_creator_profile` returns `verified_audience` parsed from `verified_audience_json`; a malformed value → `None`. `estimated_audience` stays #17's.

**Under-18 for #17.** The rule reads `verified_audience.age_band_shares["13-17"]`, the same `AgeBand` keys the estimate uses. No helper is added here.

**Importer.**
- Run: `uv run python -m scripts.import_analytics --creator-id N <csv>...`
- It reads Studio `Table data.csv` files: age (`Viewer age`, `Views (%)`), gender (`Viewer gender`, `Views (%)`) and geography (`Geography`, `Views`). It skips the `Total` row. The age file is required.
- It writes the same fields with `verified_via = "import"` and creates no connection row.
- The last write wins over OAuth data, and the script prints what it replaced (my call).
- The parser is written against a **real export** of Raul's own channel, captured first as test fixtures. Unrecognised headers fail with a message that names the expected columns.

**Left to the builder:** the exact Studio label spellings (taken from the real export) and private helper names.

---

# Part 2: Implementation plan (becomes the plan file)

## Global Constraints

- Python only through `uv run` from `backend/`; pyright strict, ruff (line 100), pytest. `pnpm check` before the PR.
- Never print, log, cache or return a token. Errors name endpoint + status only (like `YouTubeError`).
- Exact scopes: `https://www.googleapis.com/auth/yt-analytics.readonly`, `https://www.googleapis.com/auth/youtube.readonly`.
- Token file: `data_dir() / "secrets" / "youtube_tokens.json"`. DB stores only `token_ref`.
- Redirects: `f"{FRONTEND_URL}/creators/{creator_id}?connected=youtube"` or `?connect_error=denied|wrong_channel|no_data|failed`.
- Never `search.list` (`tests/test_no_search_list.py` guards it).
- Shared files touched: `backend/app/models/schemas.py`, `contracts/mocks/creator_profile.json`. Raul tells Marcu. Generated `contracts/openapi.json` and `frontend/lib/types.ts` come from `pnpm types`, committed in the same PR.
- Commit by path (`git commit -m "..." -- <paths>`); end messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge, never force-push, never `--no-verify`.

## Review Focus

1. The user cancels on Google's consent screen (`?error=access_denied`, no `code`): they return to the profile with `connect_error=denied` and no row is written. Tested in Task 5.
2. The user unticks one scope on Google's granular consent: `denied`, with nothing stored and no token kept. Tested in Task 5.
3. The Google account manages a different channel than the creator's: `wrong_channel`, the creator stays unchanged, and the secrets file has no new entry. Tested in Task 5.
4. A tampered, expired or hand-written `state` (e.g. the stub's old `state=3`) is rejected with 400 and connects nothing. Tested in Tasks 2 and 5.
5. Reconnecting the same creator leaves exactly one non-revoked row, and the old token entry is gone from the secrets file. Tested in Task 5.

## File structure

| File | Responsibility |
|---|---|
| `backend/app/models/schemas.py` (modify) | `VerifiedVia`, `Audience.verified_via` |
| `backend/app/services/creators.py` (modify) | profile returns `verified_audience` |
| `backend/app/services/verified_audience.py` (create) | age-band mapping, reports → `Audience`, save/load on the creator |
| `backend/app/services/google_oauth.py` (create) | config from env, signed state, authorize URL, code exchange, scope check |
| `backend/app/services/token_store.py` (create) | the secrets file: save, delete |
| `backend/app/services/youtube_analytics.py` (create) | `channels.list?mine=true` and the two cached reports |
| `backend/app/services/connections.py` (create) | revoke and insert `platform_connections` rows |
| `backend/app/api/deps.py` (modify) | `GoogleDeps`, `google_deps()` |
| `backend/app/api/connect.py` (rewrite) | start and callback routes |
| `backend/app/services/studio_import.py` (create) | parse Studio CSV texts → `Audience` |
| `backend/scripts/import_analytics.py` (create) | CLI over `studio_import` + `save_verified_audience` |
| `backend/tests/conftest.py` (modify) | autouse: no test reaches Google |
| tests: `test_verified_audience.py`, `test_google_oauth.py`, `test_token_store.py`, `test_youtube_analytics.py`, `test_connect_api.py`, `test_studio_import.py`, `test_import_analytics.py`; fixtures `tests/fixtures/youtube_analytics/*.json`, `tests/fixtures/studio/*.csv` | |

---

### Task 0: Branch and commit the spec and the plan

**Files:** Create `docs/superpowers/specs/2026-12-12-39-verified-audience-design.md` (Part 1 above) and `docs/superpowers/plans/2026-12-12-39-verified-audience.md` (this whole file).

- [ ] **Step 1:** Check the main checkout is clean (`git status --short` empty), then `git switch main && git pull && git switch -c be/39-verified-audience` in `D:\Hackstage\deal-os`. If another agent is working in that checkout, use a worktree `D:\Hackstage\deal-os-39` instead.
- [ ] **Step 2:** Write both files.
- [ ] **Step 3:** Commit: `git add -- <both paths> && git commit -m "Plan issue #39: verified audience through YouTube OAuth" -- <both paths>`

### Task 1: Contract field and the profile's verified audience

AC: the creator profile serves the verified audience (AC 3 and AC-11 visible through the API). Contract for "Verified (imported)" (AC 4).

**Files:** Modify `backend/app/models/schemas.py`, `backend/app/services/creators.py`, `contracts/mocks/creator_profile.json`. Create `backend/app/services/verified_audience.py` (load only, for now). Test: `backend/tests/test_creators_api.py`.

**Interfaces:**
- Produces: `VerifiedVia = Literal["oauth", "import"]` and `Audience.verified_via: VerifiedVia | None = None` in `schemas.py`. `load_verified_audience(raw: str | None) -> Audience | None` in `services/verified_audience.py` (`None` for `None` or invalid JSON/shape; uses `Audience.model_validate_json`, catches `ValidationError`).

- [ ] **Step 1: Failing tests** in `test_creators_api.py`, next to the existing profile test (reuse its creator setup):
  - `test_profile_serves_the_verified_audience`: set the creator's `verified_audience_json` to `Audience(source="verified", verified_via="import", age_band_shares={"13-17": 0.1, "18-24": 0.5, "25-34": 0.3, "35+": 0.1}, country_shares={"RO": 1.0}, language_mix={}, gender_shares={"female": 0.6, "male": 0.4}).model_dump_json()` and `audience_source='verified'`. The GET profile response has `verified_audience["verified_via"] == "import"`, `verified_audience["age_band_shares"]["13-17"] == 0.1` and `creator["audience_source"] == "verified"`.
  - `test_profile_ignores_a_malformed_verified_audience`: `verified_audience_json = "{not json"` → `verified_audience is None`, status 200.
- [ ] **Step 2:** `cd backend; uv run pytest tests/test_creators_api.py -v`. Expected: the two new tests FAIL.
- [ ] **Step 3:** Add `VerifiedVia` and the field. Add `load_verified_audience`. In `get_creator_profile`, select `verified_audience_json` too and pass `verified_audience=load_verified_audience(...)`. Change the "Audiences arrive with 2c" comment so it covers only the estimate.
- [ ] **Step 4:** Put an example `verified_audience` into `contracts/mocks/creator_profile.json` (source `verified`, `verified_via` `oauth`, the four bands, a few countries, gender shares). Run `pnpm types` from the repo root.
- [ ] **Step 5:** `uv run pytest -q` (whole suite, including `test_mocks` and `test_contract`). Expected: PASS.
- [ ] **Step 6:** Commit the schema, service, mock, generated files and test: "Serve the verified audience on the creator profile (#39)".

### Task 2: Reports → Audience, and saving it on the creator

AC 3 (age-group and gender shares, views by country, `audience_source = verified`, the under-18 share as `13-17`).

**Files:** Modify `backend/app/services/verified_audience.py`. Test: `backend/tests/test_verified_audience.py`.

**Interfaces:**
- Produces:
  - `age_band(label: str) -> AgeBand | None`: first integer in the label; 13→`13-17`, 18→`18-24`, 25→`25-34`, ≥35→`35+`, anything else `None`. Handles `age13-17`, `age65-`, `13–17`, `65+`.
  - `audience_from_reports(age_gender: list[tuple[str, str, float]], countries: list[tuple[str, int]], via: VerifiedVia) -> Audience | None`: `None` when no age row maps to a band. Shares are normalised by their totals. All four bands are present. Gender keys are lowercased with spaces→`_`. Country keys are uppercased. `countries` empty → `{}`.
  - `save_verified_audience(conn: sqlite3.Connection, creator_id: int, audience: Audience) -> None`: sets `verified_audience_json` and `audience_source='verified'`. **Does not commit.**

- [ ] **Step 1: Failing tests** (hand-calculated):
  - `test_age_band_maps_youtube_and_studio_labels`: `age13-17`→`13-17`, `age18-24`→`18-24`, `age25-34`→`25-34`, `age35-44`, `age45-54`, `age55-64`, `age65-`, `65+`→`35+`; `13–17`→`13-17`; `Total`→`None`.
  - `test_audience_from_reports_sums_bands_and_genders`: rows `[("age13-17","female",10.0),("age13-17","male",5.0),("age18-24","female",30.0),("age18-24","male",25.0),("age35-44","male",20.0),("age65-","female",10.0)]`, countries `[("RO",600),("de",300),("ZZ",100)]`, via `"oauth"`. Expect age `{"13-17":0.15,"18-24":0.55,"25-34":0.0,"35+":0.30}`, gender `{"female":0.5,"male":0.5}`, countries `{"RO":0.6,"DE":0.3,"ZZ":0.1}` (all `pytest.approx`), `source=="verified"`, `verified_via=="oauth"`, `language_mix=={}`.
  - `test_audience_from_reports_without_age_rows_is_none`: `audience_from_reports([], [("RO",10)], "oauth") is None`.
  - `test_save_verified_audience_marks_the_creator` (uses the `conn` and `org` fixtures with a creator row): after save and commit, the row has `audience_source=='verified'` and `load_verified_audience(row["verified_audience_json"])` equals the audience.
- [ ] **Step 2:** `uv run pytest tests/test_verified_audience.py -v`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement the three functions.
- [ ] **Step 4:** Same command. Expected: PASS.
- [ ] **Step 5:** Commit: "Build and store the verified audience from Analytics rows (#39)".

### Task 3: OAuth helpers and the token file

AC 1 (exact scopes) and AC 2 (tokens only in a gitignored secrets file).

**Files:** Create `backend/app/services/google_oauth.py` and `backend/app/services/token_store.py`. Tests: `backend/tests/test_google_oauth.py`, `backend/tests/test_token_store.py`.

**Interfaces:**
- Produces, in `google_oauth.py`:
  - `SCOPES: tuple[str, str]` (the two exact URLs), `AUTH_URL`, `TOKEN_URL`, `STATE_TTL_S = 600`.
  - `@dataclass(frozen=True) OAuthConfig(client_id: str, client_secret: str = field(repr=False), redirect_uri: str)`.
  - `oauth_config() -> OAuthConfig | None`: calls `load_env()`; `None` when the ID or secret is empty; `redirect_uri` defaults to `http://localhost:8000/api/connect/youtube/callback`.
  - `sign_state(creator_id: int, secret: str, now: float) -> str`.
  - `verify_state(state: str, secret: str, now: float) -> int | None`: `None` for a bad signature, bad shape or expiry.
  - `authorize_url(cfg: OAuthConfig, state: str) -> str`.
  - `@dataclass(frozen=True) TokenSet(access_token, refresh_token: str | None, expires_at: float, scope: str)`, with both tokens `field(repr=False)`.
  - `class GoogleOAuthError(RuntimeError)`.
  - `exchange_code(cfg: OAuthConfig, code: str, http: httpx2.Client, now: float) -> TokenSet`: form POST to `TOKEN_URL` with `grant_type=authorization_code`. Not cached. Errors: `"token request failed: <ExcName>"`, `"token endpoint returned <status>"`, `"token response is missing fields"`.
  - `has_scopes(granted: str) -> bool`.
- Produces, in `token_store.py`:
  - `tokens_path() -> Path` (`data_dir()/"secrets"/"youtube_tokens.json"`).
  - `save_tokens(tokens: TokenSet, channel_id: str) -> str` (returns a uuid4 hex ref; atomic write like `cache._write_atomic`).
  - `delete_tokens(refs: Iterable[str]) -> None`.

- [ ] **Step 1: Failing tests**
  - `test_authorize_url_asks_for_exactly_two_scopes`: parse the query. `scope.split(" ") == list(SCOPES)`, `access_type=="offline"`, `prompt=="consent"`, `response_type=="code"`, `"include_granted_scopes" not in query`, the state round-trips.
  - `test_state_round_trip`, `test_state_rejects_tampering` (flip one char of the payload and of the signature), `test_state_expires` (`verify_state(sign_state(7, "s", 1000.0), "s", 1000.0 + 601) is None`), `test_state_rejects_a_bare_creator_id` (`verify_state("3", "s", now) is None`), `test_state_rejects_another_secret`.
  - `test_exchange_code_posts_the_code`: a MockTransport sees a POST with `code`, `client_id`, `redirect_uri`, `grant_type=authorization_code`. It returns `{"access_token":"ya29.SECRET","refresh_token":"1//SECRET","expires_in":3599,"scope":"<both>"}`, and the result has `expires_at == now + 3599`.
  - `test_exchange_code_error_hides_the_body`: a 400 with body `{"error":"invalid_grant","secret":"ya29.SECRET"}` → `GoogleOAuthError`, and `"SECRET" not in str(error)`.
  - `test_token_set_repr_hides_tokens`: `"SECRET" not in repr(tokens)`.
  - `test_has_scopes`: both → True; one only → False; both plus extras → True.
  - `test_oauth_config_none_without_client` (monkeypatch both env vars empty and `load_env` to a no-op).
  - `test_token_store_round_trip` (`DATA_DIR` = tmp): `save_tokens` → the file holds `{ref: {...,"channel_id":"UC1"}}`; `delete_tokens([ref])` → the ref is gone, and other refs stay.
  - `test_tokens_path_is_gitignored`: `git check-ignore` exits 0 for `data/secrets/youtube_tokens.json`, run with `subprocess.run(["git","check-ignore","-q", ...], cwd=REPO_ROOT)`.
- [ ] **Step 2:** `uv run pytest tests/test_google_oauth.py tests/test_token_store.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. The state payload is `base64.urlsafe_b64encode(json.dumps({"c": id, "n": secrets.token_hex(8), "e": now+600}))`, stripped of `=`; the signature is `hmac.new(secret.encode(), payload, sha256).hexdigest()`.
- [ ] **Step 4:** Same command. Expected: PASS.
- [ ] **Step 5:** Commit: "Google OAuth helpers and the token secrets file (#39)".

### Task 4: Analytics client

AC 3 (pull viewer percentage by age group and gender, and views by country).

**Files:** Create `backend/app/services/youtube_analytics.py` and the fixtures `backend/tests/fixtures/youtube_analytics/{channels_mine,age_gender,countries}.json`, shaped like the real API (`columnHeaders` + `rows`; `items[0].id`, `items[0].snippet.title`). Test: `backend/tests/test_youtube_analytics.py`.

**Interfaces:**
- Produces:
  - `REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"`, `CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"`.
  - `class AnalyticsError(RuntimeError)`: endpoint + status only.
  - `report_window(today: date) -> tuple[date, date]` = `(today - 90 days, today - 1 day)`.
  - `class AnalyticsClient(access_token: str, http: httpx2.Client, *, refresh: bool = False)` with:
    - `my_channel() -> tuple[str, str] | None` (channel ID and title; not cached);
    - `age_gender(channel_id: str, start: date, end: date) -> list[tuple[str, str, float]]`;
    - `countries(channel_id: str, start: date, end: date) -> list[tuple[str, int]]`.
  - Reports read columns by `columnHeaders[].name`, not position. Both reports go through `cached("youtube_analytics", {"endpoint": "reports", "params": params}, fetch)`. The token is sent only as the `Authorization: Bearer` header.

- [ ] **Step 1: Failing tests** (a `Recorder`-style MockTransport like `test_youtube.py`; `DATA_DIR` = tmp):
  - `test_my_channel_sends_mine_true_with_bearer`: the request has `mine=true` and `Authorization: Bearer ya29.SECRET`; returns `("UC...", "Title")`. An empty `items` → `None`.
  - `test_age_gender_query`: params `ids=channel==UC1`, `metrics=viewerPercentage`, `dimensions=ageGroup,gender`, `startDate`/`endDate` as ISO; returns the fixture rows as tuples.
  - `test_countries_query`: `metrics=views`, `dimensions=country`, `sort=-views`.
  - `test_reports_are_cached_without_the_token`: a second `age_gender` call makes no request. No file under `tmp/cache/youtube_analytics/` contains `ya29.SECRET`.
  - `test_analytics_error_names_status_only`: a 403 with the token in the body → `AnalyticsError`, `"SECRET" not in str(e)`.
  - `test_report_window`: `report_window(date(2026,12,12)) == (date(2026,9,13), date(2026,12,11))`.
- [ ] **Step 2:** `uv run pytest tests/test_youtube_analytics.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same command. Expected: PASS.
- [ ] **Step 5:** Commit: "YouTube Analytics client for verified demographics (#39)".

### Task 5: Connect routes and the connection row

AC 1, AC 2, AC 3. Covers Review Focus 1–5.

**Files:** Create `backend/app/services/connections.py`. Modify `backend/app/api/deps.py` and `backend/tests/conftest.py`. Rewrite `backend/app/api/connect.py`. Remove the two stub tests from `backend/tests/test_sse.py`. Test: `backend/tests/test_connect_api.py`.

**Interfaces:**
- Consumes: Tasks 2–4 as declared.
- Produces:
  - `replace_youtube_connection(conn, creator_id: int, *, connected_by: str, token_ref: str, scopes: str, now: datetime) -> list[str]` in `connections.py`. It revokes the creator's non-revoked `youtube` rows, inserts the new one (`connected_at = last_sync = now.isoformat()`), returns the old `token_ref`s and does not commit.
  - `@dataclass GoogleDeps(config: OAuthConfig | None, http: httpx2.Client)` and `google_deps() -> GoogleDeps` in `deps.py`.
  - Routes keep their names `start_youtube_connect(creator_id: int)` and `finish_youtube_connect(state: str, code: str | None = None, error: str | None = None)`.
  - conftest autouse fixture `no_real_google`: overrides `google_deps` with `GoogleDeps(None, <MockTransport raising AssertionError>)`. A fixture `use_google(handler) -> None` sets a config `OAuthConfig("cid", "csecret", "http://localhost:8000/api/connect/youtube/callback")` and a MockTransport over `handler`.
- Callback order: config `None` → 503; `verify_state` `None` → 400; creator missing → 404; `error` or no `code` → `denied`; `exchange_code` fails → `failed`; `not has_scopes` → `denied`; `my_channel` is `None` or differs from a set `youtube_channel_id` → `wrong_channel`; Analytics/`CacheMissError` fails → `failed`. Then `save_tokens` and `replace_youtube_connection`, set `youtube_channel_id` if it was empty, and save the audience if there is one. Commit; on a DB error, delete the new token ref. After the commit, `delete_tokens(old_refs)`. Redirect `connected` or `no_data`. Failures are logged as `logger.warning("YouTube connect failed for creator %s: %s", id, error)`, where the message carries no token.

- [ ] **Step 1: Failing tests** (`client`, `conn` and `org` fixtures, a creator with `youtube_channel_id="UC1"`, and a fake Google handler serving the token JSON with `ya29.SECRET`/`1//SECRET`, `channels_mine` = UC1 "Test Channel", and the two report fixtures):
  - `test_start_redirects_to_google_with_two_scopes`: 307; location host `accounts.google.com`; `scope` split equals `list(SCOPES)`; `verify_state(state, "csecret", time.time()) == creator_id`.
  - `test_start_unknown_creator_404`, `test_start_without_oauth_config_503` (default autouse deps).
  - `test_callback_connects_and_stores_the_verified_audience`: redirect `http://localhost:3000/creators/<id>?connected=youtube`. One `platform_connections` row with `platform=="youtube"`, `connected_by=="Test Channel"`, `scopes` containing both, a non-null `connected_at` and `token_ref`, and `revoked==0`. The creator has `audience_source=="verified"`, and `verified_audience.age_band_shares["13-17"]` equals the fixture's hand-calculated value. `GET` profile shows `verified_audience.verified_via=="oauth"`. `tokens_path()` holds `token_ref` → `access_token=="ya29.SECRET"`.
  - `test_no_token_leaks` (`caplog` at DEBUG): after a successful and a failed (`wrong_channel`) callback, neither `ya29.SECRET` nor `1//SECRET` appears in any response's headers or text, in `caplog.text`, in `"\n".join(conn.iterdump())`, or in any file under `DATA_DIR/cache`.
  - `test_callback_user_cancelled` (`error=access_denied`, no code) → `?connect_error=denied`, zero rows, and no token request was made.
  - `test_callback_missing_scope` (the token `scope` holds only the analytics scope) → `denied`, zero rows, and `tokens_path()` absent or empty.
  - `test_callback_wrong_channel` (channels_mine = UC2) → `wrong_channel`, zero rows, creator unchanged, no secrets entry.
  - `test_callback_adopts_the_channel_when_creator_has_none` → `connected`; the creator's `youtube_channel_id=="UC1"`.
  - `test_callback_no_demographics` (age report has no rows) → `no_data`, one connection row, `audience_source` unchanged.
  - `test_callback_bad_state_400`: `state="3"`, and a tampered signed state.
  - `test_reconnect_revokes_the_old_connection`: two callbacks → two rows, exactly one with `revoked==0`; the first `token_ref` is no longer in the secrets file.
  - `test_analytics_failure_redirects_failed`: the reports return 500 → `failed`, zero rows.
- [ ] **Step 2:** `uv run pytest tests/test_connect_api.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `connections.py`, the deps, the routes and the conftest fixtures. Delete `test_oauth_start_redirects_to_the_callback` and `test_oauth_callback_redirects_to_the_profile` from `test_sse.py`. Update the `connect.py` module docstring: the routes are not header-scoped, and the creator implies the organization.
- [ ] **Step 4:** `uv run pytest -q`. Expected: all PASS. Then `pnpm types` (the callback's query params changed) and check that `git diff contracts/openapi.json` only touches the connect routes.
- [ ] **Step 5:** Commit: "Connect a YouTube channel through Google OAuth (#39)".

### Task 6: Studio export importer

AC 4 ("Verified (imported)").

**Files:** Create `backend/app/services/studio_import.py`, `backend/scripts/import_analytics.py`, `backend/tests/fixtures/studio/{age,gender,geography}.csv`. Tests: `backend/tests/test_studio_import.py`, `backend/tests/test_import_analytics.py`.

**Interfaces:**
- Consumes: `age_band`, `save_verified_audience`, `load_verified_audience` (Tasks 1–2).
- Produces:
  - `class StudioImportError(ValueError)`.
  - `parse_studio_exports(texts: list[str]) -> Audience` (`verified_via="import"`). Each text is one `Table data.csv`. Its kind comes from the first header cell (`Viewer age`, `Viewer gender`, `Geography`). Rows whose first cell is `Total` are skipped. A leading BOM is ignored. No age file → `StudioImportError("No Viewer age export: expected columns 'Viewer age' and 'Views (%)'")`. An unknown header → an error naming the three accepted headers.
  - `import_analytics(conn, creator_id: int, paths: list[Path]) -> tuple[Audience, VerifiedVia | None]` in the script (the new audience and the previous `verified_via`; commits). The CLI is `main(argv: list[str] | None = None) -> int`, with `--creator-id`, file paths, and exit code 1 with a message for an unknown creator or a `StudioImportError`.

- [ ] **Step 1 (Raul, manual; blocking):** In YouTube Studio → Analytics → Advanced mode, export the **Viewer age**, **Viewer gender** and **Geography** reports for the last 90 days as CSV. Save each zip's `Table data.csv` as `backend/tests/fixtures/studio/age.csv`, `gender.csv` and `geography.csv`. Rounding the numbers is fine. The executor stops and asks for these files if they're missing, and never invents the format.
- [ ] **Step 2: Failing tests**, with expected values hand-calculated from the captured files and written as literals:
  - `test_parses_the_three_exports`: age bands (all four keys, summing to 1), gender shares, country shares (ISO-2 keys), `verified_via=="import"`, `source=="verified"`.
  - `test_age_export_alone_is_enough`: `country_shares=={}`, `gender_shares is None`.
  - `test_missing_age_export_fails` and `test_unknown_header_fails`: `StudioImportError` with the expected-columns text.
  - `test_bom_and_total_row_are_ignored`: prepend `"\ufeff"` to the age file → the same result.
  - `test_import_analytics_writes_imported_audience` (in `test_import_analytics.py`, `conn`/`org`/creator): after the import, the profile's `verified_audience.verified_via=="import"`, `audience_source=="verified"`, and no `platform_connections` row exists.
  - `test_import_replaces_oauth_data_and_reports_it`: when the creator already has an `oauth` audience, the call returns `previous == "oauth"`.
  - `test_cli_unknown_creator_exits_1`.
- [ ] **Step 3:** `uv run pytest tests/test_studio_import.py tests/test_import_analytics.py -v`. Expected: FAIL.
- [ ] **Step 4:** Implement with the `csv` module. Studio geography values are mapped to ISO-2: a two-letter value is uppercased; a country name gets a small explicit name→code dict covering the names in the fixture plus the main diaspora countries (RO, MD, IT, ES, DE, GB, FR, US, AT, BE). An unknown name → an error naming it. The script prints `Imported audience for creator N (13-17: x%)`, plus `Replaced an oauth audience` when that applies.
- [ ] **Step 5:** Same command. Expected: PASS.
- [ ] **Step 6:** Commit: "Import YouTube Studio exports as a verified audience (#39)".

### Task 7: Checks, PR and the live run (AC-11)

AC 5 (AC-11), plus every AC ticked in the issue.

- [ ] **Step 1:** `pnpm check` from the repo root. Expected: backend, frontend and contract all pass.
- [ ] **Step 2:** Push `be/39-verified-audience` and `gh pr create` with "Closes #39". The body has: the ticked ACs; a **Note for Marcu (#42)** listing `Audience.verified_via`, the redirect `?connected=youtube` / `?connect_error=denied|wrong_channel|no_data|failed`, and Connect as a plain link to `http://localhost:8000/api/connect/youtube/start?creator_id=<id>`; and the attribution line `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- [ ] **Step 3:** `gh pr checks --watch` until green; fix on the branch if red. **Do not merge.**
- [ ] **Step 4 (Raul, live):** `GOOGLE_OAUTH_CLIENT_ID/SECRET` set in `.env`, consent screen in testing mode with the artist's managing Google account as a test user, and the redirect URI registered as `http://localhost:8000/api/connect/youtube/callback`. Then:
  1. `pnpm dev`.
  2. Open `http://localhost:8000/api/connect/youtube/start?creator_id=<roster creator>` in the browser.
  3. Consent.
  4. Land on `/creators/<id>?connected=youtube`.
  5. `GET http://localhost:8000/api/creators/<id>` (with `X-Org-Id`) shows `verified_audience` with real shares and `audience_source: "verified"`.

  The on-screen badge arrives with #42/#20. Fallback if no artist is available: run `import_analytics` on that creator's Studio export.
- [ ] **Step 5:** Write the AC-11 result (which channel, the 13–17 share, the date) as a comment on #39 and tick the issue's checkboxes.

## Verification (end to end)

- `cd backend; uv run pytest -q` and `pnpm check` are green.
- The token-leak test passes, and `git status` after a live run shows no new tracked file (`data/secrets/` is ignored).
- The live run in Task 7 Step 4 shows the real demographics in the profile JSON.
- `uv run python -m scripts.import_analytics --creator-id N age.csv gender.csv geography.csv` prints the import line, and the profile shows `verified_via: "import"`.
