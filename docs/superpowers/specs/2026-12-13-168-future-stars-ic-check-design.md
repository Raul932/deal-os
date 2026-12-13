# Future Stars: Influencers.club source and Chrome profile check (design)

Issue: #168. Extends #134 (prospect pool) and the
Future Stars tab (#97). Decided by Raul and Emanuel on 12 Dec 2026, about 23:00.

## Intent and why

Discover finds Romanian creators from TikTok hashtags and searches, YouTube searches and
YouTube trending. It does not find who is growing fast, and it cannot tell a real person from a
fan page, a repost page or a brand. Two additions fix that for the demo:

1. Influencers.club is a database of creators. Discover asks it for Romanian creators with
   1k–100k followers, sorted by fastest follower growth, on TikTok, Instagram and YouTube.
2. A Claude in Chrome session opens the top 10 unchecked prospects and writes what it sees.
   Code turns each file into a verdict (Confirmed, Doubtful, Rejected) and the card shows it.

Success: in the demo, the Future Stars tab shows Romanian prospects with a growth figure from
real Influencers.club data, and 10 of them carry a verdict with facts and a screenshot.

## Goals

- New prospect source `influencers_club`, run inside `discover_prospects` after the existing
  searches, with a growth figure stored on the prospect.
- A queue file of the next 10 prospects to check, written by a "Prepare next 10" button.
- An import of the check files ("Load check results") and a verdict computed by code.
- The card shows the verdict, the growth line, all sources and the profile check facts.
  Rejected prospects move to a separate group under the list.
- The session prompt in `docs/plan/radar-chrome-prompts.md`.

## Non-goals

HypeAuditor. The #134 score and deep safety check (steps 2–3). Follower snapshots over time.
An Apify version of the profile check.

## Anti-goals

- A verdict or a number made by the model. The model only reads the page; code decides.
- A second Discover with the same inputs on the same day that spends credits again.
- Mock or fixture data shown as if it were live.
- An Influencers.club key in git, in a log or in a cache key.

## Constraints

- No key exists yet. One person signs up for the free trial and puts the key in `.env` as
  `INFLUENCERS_CLUB_API_KEY`. The trial is about 10 credits (or 30 requests; their pages
  disagree). A full run costs about 4.5 credits (0.03 per creator, 50 per platform × 3).
  During development, use limit 10.
- The API shape below is from their docs, not tested. Step 1 of the build is one real call per
  platform (and the free location lookup). The parser is written from those real responses.
- Every route needs the `X-Org-Id` header (`deps.current_org`). A Chrome tab cannot send it, so
  the session reads its list from a file. It does not call the backend.
- Shared files: `backend/app/models/schemas.py`, `contracts/`, `.env.example`,
  `backend/config/pricing.yaml`. Raul has been told (the task note is the notice).
- Influencers.club terms: internal use only. Showing their data to clients in the product needs
  a signed agreement. This is fine for the demo. Tell Raul before a client uses it.

## Approaches

How the Chrome session gets its list (decided by Emanuel):

1. **Queue file written by a button (chosen).** "Prepare next 10" in the Profile check strip
   writes `data/imports/chrome/prospect_checks/queue.json`. The session reads it from disk, as
   it reads `creators.csv` today. It keeps the header rule, and the list stays fixed during a
   session. One extra click.
2. A GET route with the org in the query string, opened by the session in a tab. No extra
   click, but it breaks the header rule for one route. Not chosen.
3. The session reads the Future Stars page. It needs no backend change, but it breaks when
   the layout changes. Not chosen.

How check results are stored (my call): "Load check results" imports each file into a table of
raw facts. The verdict is computed when the prospect is read, so a threshold change in
`pricing.yaml` applies at once with no re-import. The other option, reading the files on every
list request, does disk work on each page load and has no record of which checks failed.

## Design

### A. Influencers.club source (backend)

**Client** `backend/app/services/influencers_club.py`:
- `discover(platform, cfg, today, key, http) -> list[IcCreator]`.
  `POST https://api-dashboard.influencers.club/public/v1/discovery/?return_filter_values=true`,
  header `Authorization: Bearer <key>`. Body (from their docs, to confirm in step 1):
  ```json
  {"platform": "tiktok", "paging": {"limit": 50, "page": 0},
   "sort": {"sort_by": "growth_rate", "sort_order": "desc"},
   "filters": {"location": ["Romania"],
               "number_of_followers": {"min": 1000, "max": 100000},
               "follower_growth": {"growth_percentage": 10, "time_range_months": 3}}}
  ```
  YouTube uses `number_of_subscribers` and `subscriber_growth`.
- The call goes through `cache.cached("influencers_club", request, fetch)`. The request dict is
  the body (which holds the platform). It has no date (Emanuel, 13 Dec: the trial credits do
  not allow one call per day). The same filters never call twice. A config change, such as a
  new limit, makes a new request. Fresh data means deleting the cache file by hand. The key is
  added only at send time.
- The parser uses the `as_dict`/`as_int`/`as_str` readers. A missing field gives `None`, never a
  crash. It reads `accounts[]`: `user_id`, `profile.full_name`, `profile.username`,
  `profile.picture`, `profile.followers`, and the growth value from `matched_filters`.
  It also reads `credits_left`, which goes into the run notes.
- Errors (HTTP 4xx/5xx, timeout, bad JSON) raise `InfluencersClubError`. Discover catches it
  and adds a note for that platform. The run goes on.
- Unknowns, settled in step 1: the exact location string (from
  `GET /public/v1/discovery/classifier/locations/{platform}/?search=Romania`, 0 credits),
  whether `growth_percentage` is a minimum, which `time_range_months` values are allowed, and
  where the growth number is in `matched_filters`. Each real response is saved to a test
  fixture with the key removed.

**Config** `pricing.yaml` → `future_stars.influencers_club` (new `FutureStarsInfluencersClub`
model, `extra="forbid"`):
```yaml
  influencers_club:
    platforms: [tiktok, instagram, youtube]
    location: Romania          # the classifier's exact string, set in step 1
    followers_min: 1000
    followers_max: 100000
    growth_min_pct: 10
    growth_months: 3
    page_size: 50              # the API's maximum per request; 10 while developing
    max_creators_per_platform: 100
    credit_floor: 0.5          # stop paging when the next page would go below this
    credit_per_creator: 0.03
```

**Paging (Emanuel, 13 Dec: spend the trial down to 0.5 credit, about 300 creators).** Each page
is its own request (the body holds `paging.page`), so each page is cached on its own. Pages go
round-robin: page 0 of each platform, then page 1 of each, and so on. A platform stops when its
`max_creators_per_platform` is reached, when a page returns fewer than `page_size` accounts, or
when `page × page_size ≥ total`. All paging stops when `credits_left − page_size ×
credit_per_creator < credit_floor`. The run uses the `credits_left` of the newest answer. A
cached page costs nothing and is always read.

**Discover**: `_influencers_club(...)` runs after `_youtube` in `discover_prospects`, paging
as above. With no key, it adds the note "INFLUENCERS_CLUB_API_KEY is not set:
Influencers.club skipped" (like APIFY_TOKEN). It is not stopped by the shared 120 s deadline
(my call). On an uncached day TikTok and YouTube can use all 120 s, and IC would never run.
Instead each IC call has its own 20 s timeout. A fully uncached run of 6 pages adds at most
2 minutes, and a cached run adds nothing. The Discover button's "up to 2 minutes" text becomes
"up to 4 minutes". The key comes from `index_deps()` as a new
`IndexDeps.influencers_club_key`.

**Each hit becomes a `ProspectFound`**: `source="influencers_club"`, `country="RO"`,
`followers`, `name=full_name or username`, `avatar_url=picture`, the handle for its platform
(`tiktok_handle="@x"`, `youtube_handle="@x"`, `instagram_handle="x"` without the @, as the
watchlist stores it), `evidence_url` = the profile URL, and
`subject="Romania, 1k-100k, fastest growing"` (built from the config, stable across runs).
New fields on `ProspectFound`: `instagram_handle`, `growth_pct: float | None`,
`growth_months: int | None`. `_found_values` returns `instagram_handle`.
For YouTube, if IC gives a channel id, it fills `youtube_channel_id` too.

**Storage**: new columns on `star_prospects` (through `ADDED_COLUMNS`): `growth_pct REAL`,
`growth_months INTEGER`. The insert writes them. A seen-again update sets them only when the
hit has a value and the hit's platform is the prospect's platform (my call, the same rule as
followers). Growth on another platform must never sit next to this platform's follower count.
The update also fills `instagram_handle` with COALESCE.
Matching against existing prospects uses the current `same_person` identity, so a person found
by TikTok search and by IC becomes one prospect with two reasons.

### B. Profile check

**Queue** `POST /radar/future-stars/checks/queue` → `CheckQueue`. It writes
`data/imports/chrome/prospect_checks/queue.json` and returns what it wrote. The queue holds the
first 10 prospects in list order (`list_prospects`) that are not dismissed and have no check.
Each entry is `{"prospectId", "platform", "handle", "profileUrl", "followersStored"}`. The
handle and profile URL are those of the prospect's own `platform`. A prospect with no handle
for its platform is left out. The file holds a JSON object:
`{"preparedAt": ISO, "prospects": [...]}`. The button overwrites the file. A session that runs
again on an old queue does no harm: the import keys checks by prospect id.

**Check file** (written by the session), one per prospect:
`data/imports/chrome/prospect_checks/<platform>-<handle without @, lower case>.json`
```json
{"prospectId": 12, "platform": "tiktok", "handle": "x", "profileUrl": "...",
 "checkedAt": "ISO 8601", "found": true, "private": false, "followers": 41200,
 "accountKind": "person|brand|fan_page|repost_page|unclear", "accountKindReason": "...",
 "romanian": true, "romanianReason": "...",
 "posts": [{"url": "...", "postedAt": "YYYY-MM-DD", "views": 1200, "paidLabel": null}],
 "screenshot": "<platform>-<handle>.png"}
```
`posts` holds the newest 12. `screenshot` is the file name in `prospect_checks/screens/`.

**Faster checks (Emanuel, 13 Dec):**
- The session reads views (and YouTube dates) from the profile grid, without opening posts.
- TikTok: the session does not open videos for dates. The import derives `postedAt` from the
  video id in the URL when it is null (the top 32 bits of a TikTok video id are its Unix upload
  time).
- Instagram and TikTok dates: where a date needs the post opened, the session opens posts
  newest first and stops at the first one older than 30 days. The rest get `postedAt: null`.
  The 30-day rule counts only dated recent posts, so the result is the same.
- `paidLabel` is `true`, `false` or `null`. It is `null` when the session did not open the
  post. It is not part of the verdict.
- The overnight run checks 30 prospects (3 rounds of "Prepare next 10").

**Import** `POST /radar/future-stars/checks/import` → `CheckImport` (`loaded`, `skipped`,
`warnings`, `prospects`). It reads every `*.json` in the folder except `queue.json`, using
`import_files.read_json` (it skips a bad file with a reason). A file is skipped when its
`prospectId` is not a prospect of this org, or when its platform does not match the prospect's
platform. It upserts one row per prospect into a new table `star_prospect_checks`:
`prospect_id` (unique), `checked_at`, `found`, `private`, `followers`, `account_kind`,
`account_kind_reason`, `romanian`, `romanian_reason`, `posts_json`, `screenshot_rel`. A newer
`checkedAt` replaces an older one. The screenshot is copied to
`data/media/prospect_checks/<name>.png` (same safe-path rules as `media.copy_screenshot`), and
`screenshot_rel` is that path, served by the existing `/media/{path}` route. A missing
screenshot gives `null`, and the check is still stored.

**Verdict** (pure function `verdict(check, stored_followers, today, cfg)`, thresholds in
`future_stars.profile_check` in pricing.yaml):
```yaml
  profile_check:
    queue_size: 10
    followers_tolerance: 0.25     # Doubtful when seen vs stored differ by more than this
    min_posts_30d: 3
    posts_window_days: 30
    min_views_ratio: 0.05         # median views / followers
```
- **Rejected** if any of these is true: `found` false, `private` true, `accountKind` is
  `brand`, `fan_page` or `repost_page`, or `romanian` false. Added 13 Dec (see Calls made
  during the build): `contentStyle` is `personal` ("Posts personal photos and clips, not
  content a brand pays for") or `edits` ("Posts edits set to music, with no voice of its
  own"); or `adRisks` lists one risk or more ("Not ad-friendly: <risks in plain words>").
- **Doubtful** if any of these is true (Emanuel, 13 Dec: the first two):
  `accountKind` is `unclear` or null; the check saw too little, meaning `romanian` is null and
  no post was read (reason: "The check saw too little: probably a login wall");
  |seen − stored| / stored > 0.25; fewer than 3 posts
  dated in the last 30 days (from `checkedAt`'s date); or the median views of the posts that
  have a view count divided by the followers seen is under 0.05. Added 13 Dec:
  `contentStyle` is null ("Content style not checked yet") or `unclear` ("Content style
  unclear: not sure the creator talks or performs"); `adRisks` is null ("Ad-friendliness not
  checked yet"). `talks`, `performs` and an empty `adRisks` add nothing.
- **Confirmed**: none of the above. Confirmed always means the session saw a person.
- A null value skips its own numeric rule, never counts as 0. If no post has a date, the 30-day rule is
  skipped. If no post has views, or followers are unknown, the ratio rule is skipped. With no
  stored figure, the follower rule is skipped.
- Each rule that fires adds one reason in plain words, with the numbers. Example: "12 posts
  seen, 1 in the last 30 days (needs 3)".

**On `Prospect`** (shared schema): `growth_pct: float | None`, `growth_months: int | None`, and
`check: ProfileCheck | None`. `ProfileCheck` holds `verdict` (Literal confirmed, doubtful,
rejected), `checked_at`, `followers_seen`, `posts_30d`, `median_views`, `views_ratio`,
`reasons: list[str]`, `account_kind`, `account_kind_reason`, `romanian_reason` and
`screenshot_url` (`/media/...` or null). `ProspectSource` gains `"influencers_club"`. A null
`check` means "Not checked yet". `ProspectFound` and the new models follow the existing
conventions. After the schema change: `pnpm types` and update `contracts/mocks/star_prospects.json`.

**Session prompt** in `docs/plan/radar-chrome-prompts.md`, a new section "Session D: Future
Stars profile checks", in the style of the others. Built from the draft in the task: it reads
`ROOT\chrome\prospect_checks\queue.json` and does not ask the backend. It opens each profile
with no login, follow, like or comment. On a login wall it writes found=true with what it can
see and null for the rest. It reads the follower count and the newest 12 posts, decides
accountKind and romanian with a one-sentence reason each, takes one header screenshot, writes
the file and goes to the next. It never invents a value. It reports checked and skipped (with
the reason) at the end.

### C. Screen (Future Stars tab)

- **Intro line**: "New Romanian creators from TikTok and YouTube searches and the
  Influencers.club database, not on your roster or watchlist."
- **Filters**: All, Confirmed, Shortlisted (with counts). The URL is `filter=confirmed`.
  `ProspectFilter` grows to three values.
- **Profile check strip**: "Profile check: N of M checked". M = visible prospects that are not
  dismissed. N = those with a check. The strip has two buttons, "Prepare next 10" and "Load
  check results". Each shows its result inline (for example "10 prospects written to the
  queue", or "8 loaded, 1 skipped" plus the warnings) and refreshes the page. It follows the
  DiscoverButton pattern: a ref guard, aria-live, and errors through `briefErrorMessage`.
- **Card**:
  - A verdict badge next to the name, with an icon and a word ("Confirmed", "Doubtful",
    "Rejected", "Not checked yet"), so colour is never the only signal.
  - A growth line when `growth_pct` is set: "+38% followers in 3 months · Influencers.club".
  - "Found by N sources" (N = distinct sources) above the existing reason links. An IC reason
    reads "Influencers.club: fastest growing".
  - A **Profile check box** when checked: followers seen, posts in 30 days, median views and
    the ratio, kind and Romanian reasons, the reasons for Doubtful or Rejected, and a
    "Screenshot" link (opens in a new tab).
  - Instagram prospects get a profile link (`instagram.com/<handle>`) and the label
    "Instagram". `profileUrl` and the handle shown on the card handle `instagram`.
- **Rejected group**: prospects with verdict rejected leave the main list and the filters'
  counts. They appear under the list in a "Rejected by the profile check (N)" group, closed by
  default (`<details>`), using the same card.
- Run the `/impeccable audit` after the UI change (Emanuel's rule).

## Acceptance criteria (for the issue)

- [ ] With `INFLUENCERS_CLUB_API_KEY` set, Discover adds Romanian prospects from
      Influencers.club with a growth figure, on real data (seen on the Future Stars tab).
- [ ] A second Discover with the same filters makes no Influencers.club call (cache hit, test).
- [ ] With no key, Discover runs the other sources and returns the "not set" note (test).
- [ ] "Prepare next 10" writes `queue.json` with 10 unchecked, not-dismissed prospects in list
      order (test plus the real file).
- [ ] A Chrome session run from the prompt checks 30 prospects. After "Load check results"
      their cards show a verdict, the facts and a working screenshot link.
- [ ] Verdict rules: one test per Rejected and Doubtful rule, null-skips, and Confirmed.
- [ ] A prospect found by TikTok or YouTube search and by Influencers.club shows both sources
      and "Found by 2 sources".
- [ ] A rejected prospect is not in the main list or the counts. It is in the Rejected group.
- [ ] The key is only in `.env`. `.env.example` has an empty `INFLUENCERS_CLUB_API_KEY=`.

## Rollout (my call)

One issue and one PR, branch `fe/168-future-stars-ic-check` from fresh `main` (Emanuel
builds end to end). Order: probe calls → IC client and discover → queue and import → verdict →
schema and contract → screen → prompt → real-data run.

## Left to the builder

- The exact IC field paths, the location string and the growth range, from the probe calls.
- Pydantic names of the new response models (`CheckQueue`, `CheckImport`), within the shapes
  above.
- Copy wording on the card beyond the strings named here.

## Calls made during the build (orchestrator, 13 Dec)

- List order tie-break: prospects with the same reason count and the same `last_seen` now come
  fastest growth first (`growth_pct DESC NULLS LAST`), then the newest row. Without it the 300
  Influencers.club prospects (all seen the same day) listed slowest growth first, and the check
  queue would have checked the +51% creators before the +3698% ones.
- The live database had an older `star_prospect_reasons` key (one reason per post), which
  crashed Discover. `create_tables` now rebuilds such a table, keeping the newest row of each
  (prospect, source, subject).
- Content style (Emanuel, 13 Dec): the user saw Confirmed accounts that only post selfies,
  photo slideshows or music edits, and a brand does not pay for those. The check now records
  `contentStyle` (`talks`, `performs`, `personal`, `edits`, `unclear`) and a reason.
  `personal` and `edits` are Rejected; `unclear` or not checked is Doubtful. Chrome cannot
  hear audio, so `talks` rests on what is visible: a face to camera, captions, a person
  speaking.
- Ad-friendly check (Emanuel, 13 Dec): a talent agency signs only ad-friendly creators. The
  check records `adRisks`, a list of profanity, sexual, violence, drugs, alcohol_tobacco,
  gambling, politics, hate, dangerous and shock, with a reason. Any risk seen rejects; an
  empty list adds nothing; null is Doubtful. Unknown risk names are dropped on import.
  Chrome cannot hear audio, so profanity rests on captions, on-screen text and subtitles.
