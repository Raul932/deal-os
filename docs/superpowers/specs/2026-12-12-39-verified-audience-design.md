# Verified audience through YouTube OAuth (issue #39): design

Implementation plan: `docs/superpowers/plans/2026-12-12-39-verified-audience.md`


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
