# Watchlist discovery: outside creators with a reason — design (issue #92)

## Context

The founder of We Believe in Talent asked for Future Stars (#96) and "brands buying now" (#94).
Both need outside creators, and the Global Records Group org has none: 27 roster, 0 outside.
Decided with Raul: the watchlist is discovered from a source with a visible reason and an
evidence link, never hard-coded. #92 builds the candidates store, two sources (YouTube trending
in Romania, and the Chrome paid-post files from Marcu's #91), discovery and promotion endpoints,
and the "why watched" on the creator profile. Done when Global Records has at least 12 indexed
outside creators, each with a reason Raul checked.

---


### Intent

Every outside creator the app watches can say why: a source, a sentence and a link to the post
or video that proves it. Discovery finds candidates, ranks the strongest first and promotes the
top ones into real `is_roster=false` creators, which the existing indexing makes `ready`.

### Goals
- Candidates from YouTube trending RO (`videos.list chart=mostPopular regionCode=RO`) and from
  the Chrome discovery files in `data/imports/chrome/discovery/`.
- One candidate per person, with one reason per (source, subject); strongest first.
- Promotion creates and indexes the creator; discover promotes the top N automatically.
- The creator profile lists the reasons.

### Non-goals
- No UI. A frontend issue for Marcu (watchlist candidates tab) is drafted after this plan.
- No Instagram indexing (that is #93). No YouTube search endpoint, ever.

### Anti-goals
- A watched creator with no stored source, reason and evidence URL.
- A roster creator listed as a candidate.
- One org's candidates visible in another org.

### Approaches (decided with Raul)
- **A, picked: two tables.** `watch_candidates` (one row per person) and `watch_reasons` (one row
  per source and subject). Merge on write; ranking, promotion and status work on one row.
- B: one reasons table grouped on read. Rejected: identity and status re-derived on every read.
- C: candidates as `creators` rows with a status. Rejected: unindexed candidates would leak into
  `GET /creators`, matching and the Radar.

### Decisions by Raul
- **Auto-promotion takes the top N whatever the platform.** Indexing reads the Chrome export
  first when one exists (the TikTok reader already checks `data/imports/apify/tiktok/<handle>.json`;
  #93 adds Instagram). Without one, a TikTok-only creator goes to Apify; an Instagram-only one
  fails with "No YouTube or TikTok handle" until #93 extends indexing. The discover response
  notes each promoted handle that has no Chrome export, so Marcu knows what to collect.
- **Hand-added watchlist creators get a `manual` reason**: "Added by the agency on <date>", with
  the creator's profile URL as evidence. The doors stay open: `POST /api/creators` with
  `is_roster=false` (Setup's "Add creator" button) and the creators CSV import.
- **Two tables (approach A).**
- **A frontend issue** for the candidate screen, drafted after plan approval.

### Data model (`backend/app/models/db.py`, added to `SCHEMA` and `TABLES`)

```sql
CREATE TABLE IF NOT EXISTS watch_candidates (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    platform TEXT NOT NULL,            -- where it was first found
    youtube_channel_id TEXT,
    youtube_handle TEXT,               -- '@x'
    tiktok_handle TEXT,                -- '@x'
    instagram_handle TEXT,             -- 'x'
    avatar_url TEXT,
    status TEXT NOT NULL DEFAULT 'candidate',   -- candidate | watching | dismissed
    creator_id INTEGER REFERENCES creators(id),
    first_seen TEXT NOT NULL,          -- ISO date
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watch_reasons (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES watch_candidates(id),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),       -- youtube_trending | paid_post | manual
    subject TEXT NOT NULL,             -- 'trending', the catalog brand, or 'manual'
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    evidence_url TEXT NOT NULL CHECK (length(trim(evidence_url)) > 0),
    seen_on TEXT NOT NULL,             -- ISO date the evidence is from
    UNIQUE (candidate_id, source, subject)
);
```

### Rules
- **Identity** (`same_person`): two records are the same person when the YouTube channel ids are
  equal, or any handle equals any handle (any platform, `@` stripped, case-folded), or the names
  are equal under `orgs.fold`.
- **Roster exclusion:** a found person who is the same as any `is_roster=1` creator of the org is
  skipped. A found person who is an existing `is_roster=0` creator not linked to a candidate gets
  a candidate with `status=watching` and `creator_id` set (their reasons now show on the profile).
- **Merge:** a found person matching an existing candidate of the org adds missing handles to it,
  updates `last_seen`, and upserts the reason by `(source, subject)`. The newest evidence wins
  (a later post date for a brand; the latest day for trending, best position that day).
- **Reason texts:** `Trending in Romania, position {n} on {YYYY-MM-DD}` (evidence: the video URL);
  `Paid post for {brand} on {YYYY-MM-DD}` (evidence: the post URL, date: the post date);
  `Added by the agency on {YYYY-MM-DD}` (evidence: the profile URL).
- **Order (strongest first):** number of reasons desc, then the newest `seen_on` desc, then id.
  One reason per brand means a creator paid by 7 brands ranks high.
- **Trending source:** `YouTubeClient.trending(region, limit, day)` is a `videos.list` call
  (`part=snippet`, `chart=mostPopular`, `regionCode=RO`, `maxResults=50`, 1 unit) with `day`
  added to the cache request so each day is fetched once, then one `channels.list`
  (`part=snippet`, up to 50 ids, 1 unit) for `customUrl` (handle) and the avatar. Position = 1-based
  rank in the chart. A channel's best position counts. No key, or a DEMO_MODE cache miss, skips
  the source with a note: the paid-post source still runs.
- **Paid-post source:** every `*.json` file in `data/imports/chrome/discovery/` is a JSON list of
  rows (`ChromeDiscoveryRow`: platform, handle, display_name, brand, post_url, posted_at,
  disclosure). A row whose brand is not in the org's catalog (`orgs.find_sponsor`) is skipped; the
  reason names the catalog brand. Invalid rows are skipped and counted in a note. No directory
  means no candidates from this source, with a note.
- **Promotion** (`watch_candidate`): refused (`MissingReasonError` → 422, nothing written) unless
  the candidate has at least one reason; the DB CHECKs keep reason fields non-blank. It creates the
  creator with `orgs.add_creator(CreatorCreate(is_roster=False, ...handles))`. A name clash with
  an org watchlist creator links that creator instead; with a roster creator it is refused (409).
  Status becomes `watching`, `creator_id` set, and the creator is queued for
  `indexing.index_creators`. Watching an already-watched candidate returns it unchanged. A
  dismissed candidate can be watched by hand.
- **Auto-promotion:** after both sources run, `discover` promotes candidates in order (status
  `candidate` only) until the org has `watchlist_auto_promote` watching candidates (config,
  default 15, a buffer over the 12 needed).
- **Dismiss:** `POST /api/watchlist/candidates/{id}/dismiss` sets `dismissed`. Discovery keeps
  updating a dismissed candidate's reasons but never promotes it.
- **Manual reasons:** after `POST /api/creators` and `POST /api/creators/import`, every touched
  `is_roster=0` creator without a linked candidate gets one (merged into a matching unlinked
  candidate if there is one) with status `watching` and a `manual` reason. A creator with no
  handle has no profile URL, so no reason is recorded; it cannot be indexed either.
- **Org isolation:** candidates carry `org_id`; every query filters on it; ids from another org
  answer 404.

### API (new router `backend/app/api/watchlist.py`, in `scoped`)
- `POST /api/watchlist/discover` → `WatchDiscovery`; promoted creators are indexed in the
  background.
- `GET /api/watchlist/candidates?status=` → `list[WatchCandidate]`, strongest first.
- `POST /api/watchlist/candidates/{id}/watch` → `WatchCandidate` (422 no reason, 404, 409 roster
  clash).
- `POST /api/watchlist/candidates/{id}/dismiss` → `WatchCandidate`.

### Schemas (`schemas.py`, a shared file: tell Marcu first)
```python
WatchStatus = Literal["candidate", "watching", "dismissed"]
WatchSource = Literal["youtube_trending", "paid_post", "manual"]
class WatchReason(BaseModel): source: WatchSource; text: str; evidence_url: str; seen_on: date
class WatchCandidate(BaseModel):
    id: int; name: str; platform: Platform; handles: Handles; avatar_url: str | None = None
    status: WatchStatus; creator_id: int | None = None
    first_seen: date; last_seen: date; reasons: list[WatchReason]
class WatchDiscovery(BaseModel):
    new_candidates: int; promoted_ids: list[int]; notes: list[str]
    candidates: list[WatchCandidate]
# CreatorProfile gains: watch_reasons: list[WatchReason] = []
```
The import model `ChromeDiscoveryRow` lives in `backend/app/services/watchlist.py` (not an API
shape). Fixtures: `contracts/mocks/watch_candidates.json` (list of `WatchCandidate`) and
`contracts/mocks/chrome_discovery.json` (list of `ChromeDiscoveryRow`, the shape #91 writes),
both with placeholder URLs and "(mock)" names, registered in `backend/tests/registry.py`.

### Left to the builder
Function boundaries inside `watchlist.py`, note wording, the exact trending fixture contents
(record one real response with the key, trimmed to ~8 items).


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
