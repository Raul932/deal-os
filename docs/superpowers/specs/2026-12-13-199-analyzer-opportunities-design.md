# #199 · Live URL Analyzer: turn an analyzed ad into Radar opportunities

## Intent

The ad check (#183) tells a rep that a post is an ad for brand X, with proof. Radar
(#34, #114) turns "brand X paid an outside creator" into two kinds of opportunity:
`same_brand` (pitch X itself) and `competitor` (pitch X's catalog competitors). Each one
has a Build button that streams a priced counter-campaign offer. Today, Radar only learns
about ads from ingestion. This feature lets one pasted link feed Radar.

The demo loop: paste a rival creator's post → "Ad · Elfi at 3:19" → **Turn into
opportunity** → opportunity cards → **Build** → a priced offer.

## Goals

- On a non-roster post whose verdict is `ad` or `likely_ad`, a **Turn into opportunity**
  button on the analyzer result.
- The click creates Radar opportunities in exactly the way Radar does: same data, same
  functions, same scoring, same builder.
- The opportunities show in the drawer (with Radar's Build button) and in the Market Radar
  feed.
- A later full Radar scan keeps them (same campaign id, same opportunity ids).

## Non-goals

- No change to the counter-campaign builder, the pricing engine or the Radar feed UI.
- No opportunity from roster posts: Radar treats a roster-only campaign as our own deal,
  not market information (`cluster_campaigns`).
- No opportunity from `not_ad` posts.
- No automatic action: nothing happens until the rep clicks.
- No channel-wide scan (several posts at once).

## Anti-goals

- A second copy of the build logic or of the scoring rules.
- The click wiping or reordering the rest of the Radar feed by itself.
- A euro figure from the model.
- A Build that blocks nobody: the poster must be a real creator row, so the builder blocks
  them and targets their audience.

## Approaches

- **A. Put the post in the ledger, then run Radar's own steps on it (picked).** The poster
  becomes a watchlist creator, the post a content item, each advertised brand a `paid_ad`
  ledger row. Radar's functions turn that one post into a campaign and opportunities. The
  next full scan finds the same ledger rows and keeps the ids.
- **B. A standalone "analyzer campaign" the scan skips.** No creator or ledger rows. The
  builder blocks creators and targets audiences by creator id, so without a creator row
  the offer would block nobody and have no audience; fixing that means changing the
  builder. Rejected.

Emanuel picked A, and picked "in the drawer and in the Radar feed" over "drawer only".

## Design

### 1. The poster's identity is stored with each analysis

`url_analyses` gains a nullable `poster_json` column (added through the column-migration
list in `backend/app/models/db.py`). `save_analysis` writes it on every run:

```json
{"name": "<channel title or TikTok author name>",
 "channel_id": "<YouTube channel id or null>",
 "handle": "<TikTok handle, lower case, no @, or null>",
 "post": <IngestedPost as JSON>}
```

The YouTube metadata already fetches `snippet.channelTitle`; `VideoMeta` carries it to the
graph state (builder's call how). Analyses saved before this change have no `poster_json`:
the endpoint answers 409 "Analyze the link again".

### 2. `POST /api/analyze-url/{analysis_id}/opportunities` → `list[Opportunity]`

The existing `Opportunity` schema; no new response model. Steps, in one transaction where
the code allows:

1. Load the analysis of the current org. 404 when it isn't the org's. 409 when it is a
   roster post (`on_roster`), when `ad` is None or its verdict is `not_ad`, when
   `poster_json` is missing, or when the post has no `posted_at` (a ledger row needs a
   date).
2. **Creator.** Find the org's creator by `youtube_channel_id` or `tiktok_handle`
   (case-insensitive, no `@`). A roster match → 409. A watchlist match is reused.
   Otherwise insert a watchlist creator (`is_roster = 0`) with the name, channel id or
   handle (TikTok handles in the format `orgs.normalize_handle` gives). When the name is
   taken (`UNIQUE (org_id, name)`), append ` · YouTube` or ` · TikTok`.
   The new creator is a full watchlist member: watchlist ingestion and `redetect_org` pick
   it up, so Radar sees the creator's future ads too. Emanuel accepted this side effect
   when picking approach A. So that the watchlist shows why the creator is there, the
   click also records a watch reason through the existing `watch_candidates` /
   `watch_reasons` tables: "Ad for <brands> found by the URL analyzer", with the post URL
   as evidence and the post's day. *(My call: the source value follows the table's
   existing values; extend them if they are a closed list.)*
3. **Post.** `upsert_content_items(conn, creator_id, [post])`.
4. **Ledger.** One `paid_ad` row per brand in `ad.brands`, through the ledger's upsert
   (conflict key `content_item_id, brand, detector`), with:
   - `detector = "analyzer_ad"`
   - `category`: the catalog sponsor's category, else `UNKNOWN_CATEGORY`
     (`"uncategorized"`, `detection.py`)
   - `in_catalog` from `AdBrand.in_catalog`
   - `matched_text`: the first evidence quote
   - `evidence_url`: the post URL; for speech evidence, the URL at that second
   - `timestamp_sec`: the first speech evidence's second, else null
   - `posted_at`: the post's date
5. **Campaign: the same clusters the scan would make.** Run `load_paid_posts` and
   `cluster_campaigns` over the whole org, exactly as the scan does, and keep only the
   clusters that contain this content item. Do not build a one-post cluster: when Radar
   already tracks the brand, or the post is already in the ledger, a one-post campaign
   would either duplicate the brand's campaign (and be deleted by the next scan) or shrink
   an existing campaign to this one post. With the scan's own clusters, the click produces
   exactly the campaign the next scan produces, so the ids stay stable. *(My call, from
   "implement it as Market Radar does".)* The campaign may then hold more posts than the
   pasted one; that is correct, because it is the brand's campaign. For each kept cluster:
   `describe_campaign` (creators, views, spend from `creator_spend`) and
   `summarize_campaign` (one fast-model call per cluster; on `LlmError` the angle stays
   empty and the key messages stay `[]`).
6. **Opportunities.** `score_opportunities` on these drafts, with one change: `max_views`
   is the largest of these drafts' views and the org's stored current campaigns'
   `total_views`, so a single post doesn't automatically rank first in the feed.
   `score_opportunities` gains an optional `max_views: int | None = None` parameter; the
   scan passes nothing and behaves as today.
7. **Save without wiping.** A new `save_campaigns(conn, org_id, drafts, opportunities)` in
   `services/radar.py` upserts these campaigns (matched to a stored campaign of the same
   brand that shares a ledger row, as `_match_existing` does; with the scan's clusters, an
   existing campaign of the brand shares its older rows and keeps its id) and their opportunities
   (`ON CONFLICT (campaign_id, brand)`), and deletes nothing else. `save_scan`'s campaign
   upsert and opportunity upsert are factored out and shared by both, so there is one SQL
   for each.
8. Return the opportunities of these campaigns (`list_opportunities` filtered by
   campaign id), best score first, with their contacts, as the feed shows them.

**Idempotent:** a second click on the same analysis matches the same creator, post, ledger
rows (upsert), campaign (shared ledger row) and opportunities (upsert), and returns the
same ids. It does spend one more model call for the summary (cached on disk by request).

**Next full scan:** the ledger rows are `paid_ad` rows of a non-roster creator, inside the
90-day window, and `campaign_min_creators` is 1, so the scan rebuilds the same campaign and
`save_scan` keeps its id through the shared ledger row. A post older than the window drops
out at the next scan, as any Radar campaign does, unless an offer was built from it.

### 3. Drawer

In the result's Ads section (`frontend/components/UrlAnalysisResult.tsx`), when
`!result.on_roster` and `result.ad?.verdict` is `ad` or `likely_ad`: a **Turn into
opportunity** button. On click: POST, a busy state ("Finding opportunities…"), then the
returned opportunities as Radar's `OpportunityCard`s (which carry Radar's `BuildButton`),
inside a `BuildLockProvider`. An error shows with the app's `ErrorNote`. Zero
opportunities cannot happen (every brand gets `same_brand`), but the empty list still
renders a one-line note. Below the cards: a link "Open in Market Radar" to `/radar`.

```
Ads   Ad · Paid flag on; Elfi at 3:19
  Elfi · not in catalog · Speech 3:19 ▸
  [Turn into opportunity]
        ↓ click
  Elfi · Same brand · Active          score 0.62
  Elfi paid Vlad for paid posts on 2026-12-01; offer them our roster next.
  [Build Elfi's next wave]
  Open in Market Radar →
```

### 4. Contract

`contracts/mocks/analyze_url_opportunities.json` (an `Opportunity` list) and the endpoint
in `contracts/openapi.json` and `frontend/lib/types.ts` through `pnpm types`.

## Constraints

- Contract first: the mock and the generated types land before the UI.
- Every euro figure from `pricing.py` (`creator_spend`, `counter_budget`).
- The model call is cached under `data/cache/` (the existing `ModelClient` cache) and
  returns validated JSON (the existing `summarize_campaign`).
- Never present mock data as live: the real-data check runs on `VzzTmE6OEL8`.
- Scoped test runs only (CLAUDE.md).

## Left to the builder

- How `channelTitle` reaches the graph state and `save_analysis`.
- Whether the endpoint lives in `api/analyze_url.py` or `api/radar.py` (path fixed above).
- The exact names of the factored-out SQL helpers.
- The busy and error copy, within the app's existing patterns.
