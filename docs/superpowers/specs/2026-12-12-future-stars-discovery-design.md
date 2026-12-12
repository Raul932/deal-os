# Future Stars v2: discover new creators, measure "new", deep brand-safety check — design

Issue: not created yet (to be filed with the acceptance criteria below). Builds on #96
(`backend/app/services/future_stars.py`, spec `2026-12-12-96-future-stars-design.md`).

## Intent and why

WBT's CEO wants "future stars": new Romanian creators who are taking off, have potential
and are safe for advertisers, so WBT can be the first to contact them. #96 built the
ranking and a text-only safety check, but it only looks at creators already on the Market
Radar watchlist, which are by definition people we already know. Emanuel: "for the future
stars feature we especially want to find new people that have potential so we can be the
first who contacts them as early as possible."

The costly mistake is still a wrong "yes": a creator we recommend whom a brand would walk
away from (CEO's example: Abi Talent). Emanuel: most of those cases "would be fixed if we
have a transcript and history of the person".

## Goals

1. **Own discovery.** Find Romanian creators we do not track yet, from (A) searches on
   Romanian hashtags and keywords and (B) trending videos. Separate from the watchlist.
2. **Measure "new"** with signals that work from one scrape (agreed with Emanuel):
   - Size band: 5k–300k followers on the main platform (config).
   - Breakout ratio: median views of recent posts ÷ followers.
   - Growth: the existing #96 momentum (newest 5 posts vs the 5 before).
   - Untapped: few or no paid posts so far. A bonus in the score, never a filter.
3. **Deep safety check** on the shortlist: transcripts of up to the last 30 posts
   (YouTube, TikTok, Instagram reels), stories where we catch them, and one web/news search
   per creator. Every reason keeps its evidence link.
4. **A Future Stars screen** in Market Radar.

## Non-goals

- Follower history over days (we score from one scrape; snapshots can come later).
- Contacting creators or finding their contact details.
- Following graphs (who roster stars follow or tag): approach C, rejected for now.
- Changing the Market Radar watchlist or its discovery (#92).

## Anti-goals

- A creator rated `no` in the recommended list.
- Any number that an LLM produced (scores, ratios, counts come from code).
- A flag without evidence: a post URL with a verified quote, a ledger row, or a web
  source URL with its cited text.
- Future Stars prospects showing up in the Market Radar feed, watchlist or Tier 2
  campaigns. Roster or watchlist creators showing up as prospects.
- Mock data shown as live.

## Constraints

- Every external call (Apify, YouTube API, Groq Whisper, Gemini, Claude, web search) is
  cached under `data/cache/`, keyed by a request hash. Ingestion runs from the laptops.
- Every LLM call returns Pydantic-validated JSON with one retry (`call_llm`).
- Instagram: Emanuel decided (brand outreach, same day) that Instagram and stories are
  collected through Claude in Chrome on the laptops, not by automated scraping, because of
  Meta's terms and account risk. The existing Instagram path reads import files
  (`instagram_import.py`). Future Stars follows the same rule.
- YouTube Data API quota: 10k units/day; `search.list` costs 100. Seed queries are cached
  per day.
- Shared files (`schemas.py`, `contracts/`, `.env.example`): tell Raul before the PR
  changes them; regenerate types with `pnpm types`.
- Credits: Gemini and Claude are both available, so #96's cap of 15 model-checked
  creators can go up (config).

## Approaches

Where new names come from:
- **A. Romanian hashtag and keyword search (picked).** TikTok through Apify
  (`clockworks~tiktok-scraper` with `hashtags` / `searchQueries`), YouTube `search.list`
  with `regionCode=RO`, `relevanceLanguage=ro`, `publishedAfter` = 30 days ago.
  Instagram hashtag pages through Claude in Chrome into import files.
  Seeds live in config.
- **B. Trends (picked, as an extra seed source).** YouTube trending RO (fetched by
  `youtube.trending`; its `channels` call must ask `part=snippet,statistics` to get
  `subscriberCount` and `country`, still 1 unit) and TikTok trending/top results for the seeds. Finds viral moments;
  the size band filters out the ones who are already big.
- **C. Who follows or tags whom (rejected for now).** Good quality, slow, risky under
  Meta's terms.

## Design

### 1. Prospect pool (discovery)

`POST /api/radar/future-stars/discover` (my call: discovery and scoring are separate
steps, because discovery is the slow, scraping-heavy part and is run from the laptop).

- For each seed (config `future_stars.seeds`: `tiktok_hashtags`, `tiktok_queries`,
  `youtube_queries`, `instagram_hashtags`) and for trending: collect recent posts and their
  authors. Seed results carry the author's follower count (TikTok `authorMeta.fans`,
  YouTube `channels.list statistics.subscriberCount`, Instagram from the import file).
- Each author becomes a **prospect** with handles, followers, platform, avatar, and
  "found via" evidence: the seed, the post URL, the date.
- Store prospects in a new table `star_prospects` (my call), with `status`
  (`new` / `shortlisted` / `dismissed`), an optional `note`, and `first_seen`,
  `last_seen`. (`shortlisted` here is the user's pick, not the scoring shortlist below.)
  Evidence goes in `star_prospect_reasons`, like `watch_reasons`.
- Skip authors who are roster or watchlist creators (match by handle / channel id with
  `watchlist.same_person`), dismissed prospects, and non-creator names
  (`is_non_creator`).
- Romanian only: YouTube channel `country = RO` or the post language, TikTok author region
  `RO` when given; otherwise Romanian text in captions (diacritics or common words). The
  exact check is left to the builder; it must be deterministic and tested.

### 2. Score ("new")

`POST /api/radar/future-stars/run` (replaces #96's source: it reads prospects only.
Emanuel decided: watchlist creators leave Future Stars, which is for people nobody has
found yet; Market Radar keeps covering them).

1. **Size band:** drop prospects outside `followers_min`–`followers_max` (5 000–300 000).
2. **Shortlist:** rank by the seed-scrape breakout ratio; the top `shortlist_size`
   (config, e.g. 40) get their profile scraped (latest posts through the existing
   `tiktok_apify.latest_posts`, YouTube uploads, Instagram import). Their posts land in
   `content_items` under a `creators` row (needed for the existing post, ledger and
   transcript code), marked `origin = 'future_stars'` (new column; existing rows default
   to roster/watchlist as today). Every Market Radar and watchlist query must exclude
   `origin = 'future_stars'` (anti-goal).
3. **Metrics, all deterministic:**
   - `breakout_ratio = median views of the newest window_posts eligible posts / followers`
   - growth, cadence, engagement: #96 `compute_momentum` as is.
   - `paid_posts_count` from the ledger; `untapped` part = 1 at 0 paid posts, falling to 0
     at `untapped_max_paid` (config, e.g. 5).
4. **Score** in [0, 1], weights in config (my proposal): breakout 0.35, growth 0.35,
   cadence 0.1, engagement 0.1, untapped 0.1. Breakout counts fully at `breakout_cap`
   (e.g. 3.0). Unknown parts are left out and the weights renormalised, as in #96.
5. Fewer than `min_posts` eligible posts → not-enough-data list (as #96).

### 3. Deep safety check (shortlist only)

For the top `max_llm_creators` (config, raised from 15 to e.g. 30) by score:

- **Transcripts** of up to `check_posts` (30) newest posts: YouTube captions, else
  Whisper; TikTok videos and Instagram reels through yt-dlp + Whisper
  (`transcripts.py`, extended to take a post URL instead of only a YouTube id). Cached per
  post. A post with no audio or a failed download keeps its text check and is counted as
  "no transcript".
- **Stories:** for shortlisted creators, Claude in Chrome collects their current Instagram
  stories into import files (`is_story = 1`, column exists). Optional per run; the screen
  says how many stories were checked.
- **Post check:** the #96 `ad_friendliness` model check, now with each post's title,
  caption, hashtags and **transcript text** (not only the summary). Gemini (fast tier) does
  it, the quote is verified against the post's text or transcript as today.
- **Web/news check:** one Claude call with the web search tool per creator (cached per
  creator per 7 days). It returns findings `{source_url, cited_text, kind, severity}`.
  Code keeps a finding only if its `cited_text` came from the search result citations.
  The "names the handle or channel" test runs on the cited text plus the result's title
  and URL, with no page fetch (my call: cheap and strict; a miss only lowers `no` to
  `caution`).
- **Final verdict:** rules, not the model:
  - `no`: a severe post flag, a ledger `safety_risk` ≥ 0.8 within 180 days, or a severe
    web finding whose page names the creator's handle or channel (name only →
    `caution`, because of name collisions).
  - `caution`: mild flags, mild web findings, restricted-category paid posts, not
    model-checked, or fewer than half the checked posts with a transcript.
  - `yes`: none of the above.

### 4. Response (schema changes, shared)

`FutureStar` gains: `followers`, `breakout_ratio`, `paid_posts_count`, `found_via`
(list of `{source, subject, evidence_url, seen_at}`), `transcripts_checked`,
`stories_checked`, `news_checked`; `AdReason.kind` gains `news`. `CreatorSummary` stays.
New fixture in `contracts/mocks/future_stars.json` updated first so the screen can be built
against it.

Endpoints: `POST /future-stars/discover`, `POST /future-stars/run`, `GET /future-stars`,
`POST /future-stars/{id}/shortlist` (body: optional `note`; sets status `shortlisted`),
`POST /future-stars/{id}/dismiss`. Emanuel decided: a liked prospect stays in Future
Stars as shortlisted, to contact first; it does not move into the watchlist, so the
watchlist code is untouched. A "move to watchlist" action can come later.

### 5. Screen (Market Radar → Future Stars tab)

```
Future Stars                              Last scan 12 Dec 14:20   [Discover] [Score]
───────────────────────────────────────────────────────────────────────────────────
● Ana Pop  @anapop · TikTok · 42k followers        yes   Score 0.81
  Breakout 3.4× · +140% views (12k → 29k) · 4 posts/week · 0 paid posts
  Found via #romania, 10 Dec ↗   ·  28 transcripts · 3 stories · news checked
  [Shortlist] [Dismiss]   ▸ Why
● ...                                             caution
▸ Not recommended (4)      ▸ Not enough data (7)
```

"Why" opens the reasons, each with its link (post, quote, news source). Apple HIG rules
and the `/impeccable audit` apply (Emanuel's UI rules).

## Rollout (my call: separate issues, in this order)

1. Prospect pool + discovery (A and B), TikTok and YouTube first.
2. "New" scoring on prospects (replaces #96's source).
3. Deep safety: transcripts for TikTok/Instagram, web/news check, verdict rules.
4. Future Stars screen.
5. Instagram hashtags and stories through Claude in Chrome.

## Acceptance criteria (draft, for the issue)

- [ ] `POST /api/radar/future-stars/discover` on real data adds at least 20 Romanian
      prospects not on the roster or watchlist, each with followers and a found-via link.
- [ ] `POST /api/radar/future-stars/run` returns only prospects within the size band, each
      with breakout ratio, growth, paid post count and a code-computed score.
- [ ] No prospect appears in the Market Radar feed or watchlist (test).
- [ ] Shortlisted creators are checked with transcripts; every flag has a post URL and a
      quote found in that post's text or transcript (test).
- [ ] Web findings carry a source URL and cited text; a name-only match never gives `no`
      (test).
- [ ] A `no` creator never appears in `recommended` (test).
- [ ] A second run with the same inputs makes no external call (cache test).
- [ ] The Future Stars tab shows the real list with links that open the evidence.

## Calls settled after the builder check

- **Paid posts and safety rows for prospects:** run only the text layer of the ledger
  detection (`ledger.detect_creator`, Layer 1) on shortlisted prospects, plus TikTok's
  `isSponsored` flag. No audio or visual detection pass: too slow for 40 creators. The
  deep safety check covers what audio would add.
- **YouTube search:** `youtube.py` says "never the search endpoint". Future Stars drops
  that rule on purpose for its seed queries only, cached per query per day, with a config
  cap on searches per run.
- **Full transcript text** goes in a new table `post_transcripts (content_item_id, source,
  text)`; `content_items.transcript_summary` stays as is.
- **TikTok search:** `tiktok_apify._post` is extended to keep `authorMeta` (handle, fans,
  region, avatar).
- **Scope of the first plan:** rollout issue 1 (prospect pool and discovery). Each later
  issue gets its own plan.

## Left to the builder

- Exact Apify input fields and page sizes, YouTube query parameters.
- The Romanian-language check, as long as it is deterministic and tested.
- Table and column names beyond what is fixed above.
- How the web search call is wired in `llm.py`.
