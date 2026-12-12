# Two-Sided Deal OS — Implementation plan

Converted from "Two-Sided Deal OS — Implementation plan.pdf" (Dec 12, 2026, Raul). The PDF is the original.

Changed on Dec 12 at the start of the event: Phases 1 and 2 are re-cut into vertical slices (gates S1, S2 and S3 replace G1); organization setup is added, so the product works for any organization (Phase 2b); Phase 3 is reordered so the Vault loop closes at H12; transcripts, Layers 2 and 3 and concepts move to Phase 5. The PDF still shows the first version.

## Overview

Two developers build the must-have demo path in 20 hours and spend the last 4 hardening it. Every phase ends in a gate that must pass before the next phase starts. The work is cut into vertical slices: the thinnest path that runs end to end on real data comes first, and everything else is added behind it. The product is multi-organization: the demo organization is set up through the same path any other organization uses (see Organizations and setup). Feature scope comes from the companion doc, Two-Sided Deal OS — Final feature structure.

Event schedule: coding starts at 10:00 (H0). The first draft must be ready between 20:00 and 22:00 (H10–H12), when the organisers invite teams to present it. The plan assumes the final build closes 24 hours after the start, at 10:00 the next day (H24).

**Team split**

- Dev 1 — Backend: data ingestion, detection layers, LangGraph pipelines, pricing, FastAPI endpoints.
- Dev 2 — Frontend: Next.js console, shared components, all workspaces, live progress, PDF export.
- Both: kickoff (API contract), integration checkpoints at every gate, demo hardening and rehearsal.

Build order: Inbound first, because the Market Radar reuses its whole pipeline. Then Production, which feeds the Vault that Inbound sells. Radar last, as a thin layer on top of both.

**Assumptions**

- 24 continuous hours, 2 people. No code is written before the event; preparation is data, assets, keys and access only. If the Hackstage rules allow pre-written utilities, move the Phase 1 media utilities before the event.
- All demo creators, brands and contact sheets are pre-indexed during Phases 1 and 2 and cached locally.

**Stack**

- Backend: Python 3.11, FastAPI, LangGraph, Pydantic v2, SQLite, ChromaDB, Server-Sent Events for run progress.
- Media and data: YouTube Data API v3, youtube-transcript-api, Apify (TikTok and Instagram), FFmpeg, PyMuPDF, Groq Whisper as transcript fallback.
- Models: Gemini Flash for parsing, classification and contact-sheet vision; a stronger model (Gemini Pro or Claude) for rewrites and creative concepts; an image generation model for placement previews.
- Frontend: Next.js (App Router), TypeScript, Tailwind, shadcn/ui, browser print-to-PDF.

**Working rules**

1. Contract first: the API contract and mock JSON exist at H1, so the frontend never waits on the backend.
2. Every external call is cached to disk, keyed by a hash of the request. Reruns are free and the demo survives bad Wi-Fi.
3. Every LLM call returns Pydantic-validated JSON, with one automatic retry on validation failure.
4. No LLM arithmetic: every € figure comes from `pricing.py`.
5. Commit a working state to main at least every hour; never leave main broken across a gate.
6. Vertical slices: a slice is one user-visible path through both lanes on real data. It is done when it is merged on main and both developers have clicked it through in the browser. More creators, more detection layers and better scores are added only behind a path that already runs.
7. Slow jobs start early: bulk ingestion and Apify runs start in the background as soon as the script works on one creator.

## Before the event

Everything here is data, assets, keys and access, with no code. The demo story items matter most: without a real paid collaboration and a real rival campaign, the hard block, cast conflict and Radar moments have nothing to show.

### Seed data

- Roster (`creators.csv`): 25–30 creators and artists from WBT, Selly Media and Global Records with agency, YouTube channel ID, TikTok handle, Instagram handle.
- Watchlist (`watchlist.csv`): 30–50 outside Romanian creators, same columns.
- Sponsor catalog (`brands.csv`): 35–40 brands active in Romania with category, direct competitors, adjacent categories, budget tier, target audience, cooldown days (default 60).
- Brand dictionary (`brand_terms.csv`): each brand's name variants and misspellings, plus the disclosure phrasings Romanian creators actually use (#ad, #publicitate, paid-partnership wording).
- Pricing config: CPM per creator tier, base slot price per production type, integration multipliers. Sanity-check with someone from sales if possible. Also list a few music-catalog tracks, owned events and cameo-ready creators for `internal_assets.yaml`.

### Demo story

- Find 1–2 roster creators with a real, recent paid brand collaboration. This drives the Hard Block and the cast conflict.
- Find 2–3 real, recent paid campaigns a brand ran with outside creators. Check that the brand's competitors are in the catalog. This drives the Radar demo.
- Script A: a 4–5 page comedy film excerpt in screenplay format. Cast includes the creator with the paid collaboration. Include 6–8 natural placement spots across at least 3 categories, one unsafe scene (e.g. drunk driving) and one party scene for a music sync.
- Script B: a YouTube show episode outline (Selly Media style).
- 5 test briefs: one in a category Script A covers (for the Vault loop) and one for a competitor of the Radar campaign brand.
- Packshots: transparent PNGs for the 5–6 brands used in placement previews.
- Live URL: pick a recent YouTube video for the Live URL Analyzer, ideally one by an organizer.

### Keys and access

- YouTube Data API v3 key. Default quota is 10,000 units a day: use channel upload playlists and `videos.list`, not `search.list` (100 units per call).
- Google Cloud OAuth client with the YouTube Analytics read-only scope, consent screen in testing mode, the connecting artists' Google accounts added as test users.
- Ask Global Records: which 1–2 artists will connect live; whether the label manages channels through a YouTube CMS; analytics exports from YouTube Studio, TikTok and Instagram for 3–5 artists.
- Gemini API key with billing enabled, so free-tier rate limits do not hit during the demo.
- Key for the stronger model (Gemini Pro or Claude).
- Image model access, tested once by hand with a packshot.
- Apify account with credits; choose the TikTok profile, video and comment actors and run each once from the Apify console.
- Groq API key for the Whisper fallback.

### Machines

- Python 3.11, Node 20+ and FFmpeg on both laptops; empty Git repo shared by both.
- Phone hotspot as backup network.
- Projector resolution at the venue, if it can be checked.

## Timeline

*24-hour build · 2 lanes, 5 gates* (diagram not included)

Each developer owns one lane; both meet at every gate to integrate and test before the next phase starts.

## Phase 0 — Kickoff (H0–H1 · 10:00–11:00)

In the first hour both developers fix the contract between frontend and backend, so they can work in parallel for the next 19 hours without blocking each other.

**Both**

- Scaffold the repo (see Repository structure): FastAPI app with `/health`, Next.js app with Tailwind and shadcn/ui, `.env.example` listing every key, one command (`make dev`) that starts both.
- Walk through the API contract table together and agree on every response shape.
- Pick the 5–6 demo creators for Slice 1 and fill in their handles and channel IDs in `creators.csv` first.

**Dev 1**

- Write all Pydantic response models in `models/schemas.py`.
- Stub every endpoint to return a fixture from `contracts/mocks/` (offer, production analysis, radar feed, creator profile, vault).
- `create_db.py`: create all 11 SQLite tables, scoped by organization (see Organizations and setup).
- `services/orgs.py` and `scripts/seed_org.py`: create the demo organization with its own brands, and load `creators.csv`, `watchlist.csv` and `brands.csv` into it through the same functions the setup UI calls in Phase 2b.
- `config/pricing.yaml` with the agreed CPMs, base slot prices and multipliers.

**Dev 2**

- Generate TypeScript types from the backend's `/openapi.json` (openapi-typescript) into `lib/types.ts`.
- `lib/api.ts`: typed fetch helpers plus an SSE helper for run progress. Every request carries the selected organization in the `X-Org-Id` header.

**Gate G0: `make dev` starts both apps, and the frontend renders a mock offer fetched from a stub endpoint.**

## Phase 1 — Slice 1: one real paid exposure on screen (H1–H3 · 11:00–13:00)

By H3 the demo story's real paid post is in the ledger and visible in the console with its evidence. Only the 5–6 demo creators are ingested and only detection Layer 1 runs; the rest of the data core is added later, behind a path that already works. All data belongs to the demo organization created by `seed_org.py`, and every query is scoped by organization from the first endpoint.

Demo creators: the roster creator with the real paid collaboration, the two creators cast in Script A, and enough others to fill a Tier 1 offer (5–6 in total). Their handles and channel IDs go into `creators.csv` first; the rest of the roster and the watchlist are filled in while Slice 1 is built.

### Dev 1 — Ingest and detect, demo creators only

**H1–H2 · Ingest the demo creators**

- `services/cache.py`: disk cache keyed by a hash of the request (every later service uses it).
- `services/youtube.py`: per channel, `channels.list` → uploads playlist → last 10 videos via `playlistItems.list` → title, description and stats via `videos.list`. Never `search.list`. Comments come in Phase 2c and transcripts in Phase 5.
- `services/tiktok_apify.py`: profile actor for the last 10 videos (URL, caption, hashtags, views, comment count, video URL, cover image, `isSponsored`). Contact sheets come in Phase 5.
- Write `content_items`; compute `median_views_10` and the comments-to-views ratio in SQL.
- `scripts/ingest.py` takes a list of creators, so the same script later runs the full roster and the watchlist.

**H2–H3 · Layer 1, the ledger and the creators API**

- Brand dictionary: build `brand_terms.csv` (name variants and misspellings) from `brands.csv`; disclosure terms are in `disclosure_terms.csv`.
- Layer 1, text: regex over captions, descriptions and hashtags. A brand hit plus a disclosure term, or TikTok `isSponsored`, = `paid_ad` candidate.
- Write `brand_exposures`. Store the exposure type only; Hard Block vs Soft Warning is computed per query (see Pipeline specs). Evidence for a Layer 1 hit is the post itself: the link to the original, the matched text and, for TikTok, the cover image.
- `GET /api/creators` and `GET /api/creators/{id}` return real data.
- Hand-check the demo story's paid posts against the ledger.
- As soon as Gate S1 passes, start the full YouTube run and the Apify runs for the rest of the roster and the watchlist in the background.

### Dev 2 — Console shell and the Creators workspace

- Layout: sidebar with the 5 workspaces (Deal Room, Market Radar, Script-to-Sponsors, Inventory Vault, Creators), top bar with the organization name and the Live URL Analyzer button, dark agency theme.
- EvidenceViewer: modal showing a YouTube embed starting at t seconds, or the frame or cover image with zoom; caption with brand, exposure type, post date, matched text and link to the original.
- SeverityBadge: red, yellow, green with a tooltip; click opens EvidenceViewer.
- CreatorCard: avatar, median views, engagement, severity badges. Audience chips and the Verified audience badge are added in Phase 2c, when the data exists.
- Creators workspace: list plus profile page (metrics, exposure timeline) on mocks, switched to real data as soon as `/api/creators` returns it.

**Gate S1 (H3): the demo creators are in SQLite with YouTube and TikTok content items; the ledger holds the demo story's real paid collaboration; on both laptops the Creators workspace shows it on real data and EvidenceViewer opens the real post.**

## Phase 2a — Slice 2: brief → Tier 1 offer on the demo creators (H3–H6 · 13:00–16:00)

By H6 a pasted brief produces a priced Tier 1 offer with a real Hard Block, end to end, on the demo creators. The match score is deliberately crude: what matters is that every step of the path runs on real data four hours before the draft.

### Dev 1 — Thin inbound graph (`graphs/inbound.py`)

**H3–H4 · Parse, expand, price**

- `services/llm.py`: one wrapper (prompt file, Pydantic schema, tier `fast` or `strong`; disk cache; one retry with the validation error appended).
- `parse_brief`: pasted text → Gemini Flash with the `ParsedBrief` schema. PDF input comes in Phase 2c.
- `expand_competitors`: catalog lookup only. The LLM fallback for unknown brands comes in Phase 2b.
- `POST /api/briefs/parse` returns the parsed brief for the editable form.
- `services/pricing.py`: creator and slot formulas from `pricing.yaml`; unit tests on 3 hand-calculated cases.

**H4–H5 · Audit, match, select**

- `services/severity.py`: `severity()` turns each exposure into Hard Block, Soft Warning, Clean or Prior partner for the asking brand (see Pipeline specs); unit tests.
- `audit_exposures`: one SQL query for all candidates' exposures.
- `match_creators`, first version: engagement momentum only. Audience fit joins the score in Phase 2c; category affinity and tone fit in Phase 5. Hard filter: the brief's exclusions.
- Tier 1: highest-scoring non-blocked creators, added greedily until the budget is used.

**H5–H6 · Run endpoint and offer**

- Graph: `parse_brief → expand_competitors → [match_creators | audit_exposures] → select_tiers → compute_pricing → assemble_offer → save_offer`.
- `POST /api/briefs/run` starts the graph and streams SSE steps; the last event carries `offer_id`.
- `GET /api/offers/{id}` returns the offer with raw pricing inputs (median views, CPM) so the UI can recompute.
- Run the test brief that hits the demo story (Brief 3, Pepsi, or Brief 2, Glovo, depending on the paid post found); fix what breaks.

### Dev 2 — Thin Deal Room

- **H3–H4 · Brief intake:** textarea → parse → editable form (brand, budget, target, exclusions and competitors as removable chips) → Run. RunProgress: consumes SSE events and shows each pipeline step with spinner, check or error.
- **H4–H6 · Offer view, Tier 1:** RunProgress during the run; creator card grid with badges (click opens the evidence), include toggle and CPM slider (PriceSlider); sticky totals panel.
- `lib/pricing.ts`: the same formulas as `pricing.py`, so sliders and toggles recompute instantly on the client.

**Gate S2 (H6): a pasted brief runs end to end on real data on both laptops; one demo creator is hard-blocked with real, clickable evidence; client totals equal backend totals to the cent. Check the background ingestion: if it is behind, decide the cuts now (see Risks and fallbacks).**

## Phase 2b — Slice 3: set up any organization in the UI (H6–H8 · 16:00–18:00)

By H8 a brand-new organization can be created in the console, given its own brands, creators and sponsors by hand, and run a brief to a priced offer. Until now the demo organization came from `seed_org.py`; this slice puts the same service functions behind a UI, so nothing in the product depends on the hackathon's data. The model is in Organizations and setup.

### Dev 1 — Setup endpoints

**H6–H7 · Organizations, own brands and sponsors**

- `POST /api/orgs` and `GET /api/orgs`: create and list organizations. `GET /api/orgs/{id}` returns the setup status: counts of own brands, creators and sponsors, and how many creators are still indexing.
- `GET`, `POST`, `DELETE /api/entities`: the organization's own brands (label, agency, production company, event), each with a name and a kind.
- `POST /api/sponsors/suggest`: brand name → Gemini Flash with the `CompetitorExpansion` schema, extended with `category` and `name_variants`, → a suggested category, competitors, adjacent categories, cooldown and name variants for the user to confirm. An unknown brand in a brief goes through the same call, which makes this the LLM fallback of `expand_competitors`.
- `GET`, `POST`, `PATCH`, `DELETE /api/sponsors`: the organization's sponsor catalog, with the partner flag. Saving a sponsor writes its name variants to the brand dictionary and reruns Layer 1 over the organization's stored posts.

**H7–H8 · Add a creator, index on demand**

- `POST /api/creators` (name, own brand or watchlist, YouTube handle, TikTok handle): resolves the channel ID with `channels.list?forHandle=` (1 quota unit, never `search.list`), saves the creator with `index_status = pending` and starts ingestion and Layer 1 in a background task.
- `GET /api/creators` returns `index_status` (pending, indexing, ready, or failed with the reason); `POST /api/creators/{id}/reindex` retries a failed creator.
- `POST /api/creators/import` and `POST /api/sponsors/import`: the same CSV columns as the seed files, for organizations that arrive with a list.
- Isolation test: create a second organization through the API, add one own brand, two creators and two sponsors, run a brief; no row of the demo organization appears in any response.

### Dev 2 — Setup workspace (`app/setup/`)

- **H6–H7 · Organization, own brands and sponsors:** first-run screen "Create your organization" → Setup workspace with three lists: Your brands, Sponsors, Creators. Organization switcher in the top bar. Add own brand (name, kind). Add sponsor: type a name → the suggestion arrives → edit category, competitors and cooldown as chips → save.
- **H7–H8 · Creators and first run:** Add creator form (name, own brand or watchlist, handles) with a live index status on its row (pending, indexing, ready, failed with retry). CSV upload for creators and sponsors. A setup checklist that ends with "Run your first brief" and opens the Deal Room. Empty states in the Deal Room and Creators workspaces point to Setup.

**Gate S3 (H8): on both laptops, an organization created in the UI, with one own brand, two creators and two sponsors added by hand, runs a brief to a priced offer; switching back to the demo organization shows only its own data.**

## Phase 2c — Widen for the draft (H8–H10 · 18:00–20:00)

By H10 the Deal Room matches on real audience data, reads PDF briefs and has Tier 2, for the full roster. The two hours that organization setup takes come out of this phase: transcripts, Layers 2 and 3, voice profiles and concepts move to Phase 5. After each task, rerun the Gate S2 brief to check that nothing broke. Whatever is not merged by 19:30 stays out of the draft.

### Dev 1 — Audience, Tier 2 and the cached run

**H8–H9 · Audience and the match score**

- `services/youtube.py`: top 100 comments per video via `commentThreads.list` (order = relevance); store them in the ChromaDB `comments` collection with `creator_id` metadata. Run creators in parallel with a `ThreadPoolExecutor` (8 workers); cache every raw response under `data/cache/youtube/`.
- `services/audience.py`: sample up to 300 comments per creator → one Gemini Flash call with the `AudienceEstimate` schema (age band distribution, confidence, Romania vs diaspora countries, language mix, sentiment). Store aggregates only.
- `match_creators`, second version: audience fit and engagement momentum. Uses verified audience data when present, otherwise the estimate. Category affinity and tone fit join in Phase 5, with the transcripts. Hard filters: the brief's exclusions and the 18+ rule.
- `parse_brief`: PDF text via PyMuPDF.
- The full roster and watchlist run is complete: run Layer 1 over everything; hand-check 10 random exposures against the real posts.

**H9–H10 · Tier 2, test briefs and the cached run**

- `query_vault`: published slots whose category equals the brief's or an adjacent one.
- Tier 2: Tier 1 plus the best Vault slots and owned events, up to `tier2_budget_multiplier` × budget. The Vault fills in Phase 3; until then Tier 2 shows owned events only, from `config/internal_assets.yaml`, which is keyed by organization.
- Run the 5 test briefs on the demo organization and one on an organization created in the UI; fix matching and audit errors; log each run's duration.
- By 19:30, cache one complete brief run as the fallback for the draft presentation.

### Dev 2 — Audience, Tier 2 and the draft screens

- **H8–H9 · Audience and Tier 2:** CreatorCard gets audience chips and the Verified audience badge; the creator profile gets the audience section with its confidence; PDF drop on the brief intake; Tier 1 / Tier 2 toggle and Tier 2 slot cards (production, scene, integration level, price, preview thumbnail).
- **H9–H10 · Draft screens:** see Draft review below, including BudgetRecoveryBar as a reusable component. Share view and print stylesheet move to Phase 5.

**Gate G2 (H10): all roster and watchlist creators are in SQLite with content items, or the cuts are decided; a real brief runs end to end on real data in under 60 seconds (cached index), for the demo organization and for one created in the UI; at least one creator is hard-blocked with real, clickable evidence; client totals equal backend totals to the cent.**

## Draft review (H10–H12 · 20:00–22:00)

The draft shows the whole product story: Inbound running live on real data, Production and Radar as clickable screens on mock data. Phase 3 still starts at 20:00, so the review costs one person's time, not both.

**What the draft shows**

- The problem and the three loops, in under a minute.
- Live: create an organization and add a sponsor and a creator in the UI (Gate S3).
- Live: a real brief run end to end (Gate G2), with a Hard Block and its real evidence, Tier 1 ↔ Tier 2 and a CPM slider.
- Mocked, and said so: the Script-to-Sponsors and Market Radar screens on fixture data. Never present a mock as live.

**Preparation (H9–H10 · 19:00–20:00)**

- Dev 2: Script-to-Sponsors results (Budget Recovery Bar, scene list, one Before / After) and the Radar feed on `contracts/mocks/`. These become the real screens in Phases 3 and 4, so nothing is thrown away.
- Dev 1: freeze the inbound endpoints at 19:30; the cached run is ready as fallback.
- Both: a 3-minute draft pitch; decide who presents.

**During the window**

- The presenter takes the slot the organisers assign; the other keeps building Phase 3.
- Write the organisers' feedback into this doc right after the slot.

**Gate G-Draft (by 22:00): draft presented; a 15-minute re-plan moves Phase 3–5 priorities if the feedback calls for it.**

## Phase 3 — Module 3: Production (H10–H14 · 20:00–00:00)

By H12 the thin loop runs: Script A becomes priced slots, and publishing them makes them appear in an inbound offer. That closes the Vault loop, the core of the pitch, two hours before the gate. H12–H14 add cast conflicts, rewrites and previews on top of it.

### Dev 1 — Production graph (`graphs/production.py`)

**H10–H11 · Split, detect, price**

- `services/scenes.py`: PyMuPDF text; screenplays split on scene headings with a regex for `INT.`, `EXT.` and `INT./EXT.`; outlines and treatments split by Gemini Flash with the `SceneList` schema.
- `POST /api/productions` (file, type, entity, cast IDs, budget) saves the production and returns its ID.
- `detect_opportunities`: scenes in batches of 3–4, batches in parallel, Gemini Flash with the `SceneOpportunity` schema (category, integration level, character, Narrative Fit 1–10 with reason, safety flag with reason, source lines).
- Slot price from `pricing.py` (production type, integration level, cast reach).

**H11–H12 · Analyze, review, publish: the Vault loop**

- `POST /api/productions/{id}/analyze` streams SSE steps and ends with the full analysis; `GET /api/productions/{id}` returns the production with its slots.
- `PATCH /api/slots/{id}` (approve, reject, price) and `POST /api/productions/{id}/publish` (approved slots → status published).
- `GET /api/vault` with filters.
- Publish a Script A slot, then run a brief in its category: the slot appears in Tier 2 (AC-08).

**H12–H13 · Cast conflicts, sponsors, rewrites**

- `cast_conflict_check`: one SQL query over the cast's exposures → blocked competitor sets per category, with evidence, plus affinity brands.
- `sponsor_match`: catalog brands in the slot's category, minus blocked ones, ranked by affinity, audience fit with the cast and budget tier; top 3 per slot.
- `generate_rewrites`: stronger model, `SceneRewrite` schema (original, subtle and hero lines, speaker names kept). Reject the rewrite if the original lines are not found verbatim in the scene.

**H13–H14 · Previews and internal slots**

- `services/images.py`: prompt built from scene heading, description, characters and integration level; brand packshot passed as reference image; Pillow stamps a "Concept preview" watermark. `POST /api/slots/{id}/preview` with brand and variant.
- Internal slots from `config/internal_assets.yaml`: a catalog track for party or club scenes, owned events for travel or weekend scenes, cameo-ready roster creators.

### Dev 2 — Script-to-Sponsors and Vault workspaces

- **H10–H11 · Intake:** dropzone, production type, entity, cast multi-select with roster avatars, budget → Analyze.
- **H11–H12 · Results and publish:** BudgetRecoveryBar at the top; scene accordion with slot cards (level, Narrative Fit, € value, unsafe-scene flag); approve, reject and price edit; Publish to Vault button with confirmation; Inventory Vault workspace as a list.
- **H12–H13 · Conflicts and Before / After:** brand chips, conflict banner with evidence button and affinity badge on the slot cards; Before / After view in three columns (Original, Subtle, Hero) with changed words highlighted.
- **H13–H14 · Previews and the rest:** per-slot preview panel (generate, spinner, Subtle / Hero tabs); internal slots side panel; Vault filters by category, status and production.

**Gate G3 (H14): Script A yields at least 4 slots, 1 real cast conflict with evidence, Before / After rewrites and 1 preview; the Budget Recovery Bar updates on approval; after Publish, a brief in a matching category shows the new slot in Tier 2.**

## Phase 4 — Module 2: Market Radar (H14–H17 · 00:00–03:00)

By H17 a real campaign found on outside creators turns into a ready Deal Room and pitch for a competitor in one click. Most of the work is reuse: the ledger already holds the exposures and the inbound graph builds the offer.

### Dev 1 — Radar logic (`graphs/radar.py`)

**H14–H15 · Campaigns and opportunities**

- `cluster_campaigns`: paid exposures from the last 90 days, grouped by brand, split wherever two posts are more than 21 days apart. A cluster with at least 2 creators is a campaign.
- Per campaign: total views, estimated spend (pricing formula on each creator, labelled as an estimate), angle summary from captions and transcript quotes via Gemini Flash (`CampaignSummary` schema).
- Opportunities: each competitor of the campaign brand, flagged active if it has a paid exposure in the last 30 days; ranked by the opportunity score (Pipeline specs).
- `POST /api/radar/scan` re-runs clustering; `GET /api/radar/campaigns` and `GET /api/radar/opportunities` serve the feed.

**H15–H16 · Counter-campaign**

- `POST /api/radar/opportunities/{id}/build` creates a synthetic `ParsedBrief`: brand = the competitor, budget = the rival's estimated spend rounded to a tier, target = the rival creators' combined audience, blocked creators = the rival's creators who are in the roster.
- Invoke the inbound graph with `source = radar` and the rival's angle as a "differentiate from" hint for concepts; return `offer_id` over SSE.

**H16–H17 · Pitches and cooldowns**

- `POST /api/pitches`: stronger model with the `PitchEmail` schema (subject, body, evidence bullets). Every number is injected from the offer or campaign; the model only writes the words around them.
- `GET /api/radar/cooldowns`: roster creators whose last paid exposure plus the category cooldown ends in the next 30 days.

### Dev 2 — Market Radar workspace

- **H14–H16 · Feed:** campaign cards (brand, category, creator avatars, total views, estimated spend with an "estimate" label, dates, angle, evidence links); opportunity cards (competitor, why now, score, Build counter-campaign); Scan now button. Build shows RunProgress, then opens the new offer in the Deal Room tagged "Radar".
- **H16–H17 · Pitch modal and cooldowns:** one pitch modal reused by Deal Room, Radar and Production (editable subject and body, copy, PDF download); cooldown expiry list.

**Gate G4 (H17): at least 2 real campaigns are detected from watchlist data; Build counter-campaign produces a Deal Room in under 60 seconds with the rival's roster creators blocked; every number in the pitch matches the offer.**

## Phase 5 — Detection depth, integrations and should-haves (H17–H20 · 03:00–06:00)

These three hours finish the evidence ledger and add the verified audience and the proof features, in priority order; whatever is unfinished at H20 is cut, not carried into hardening.

Priority order: 1. Transcripts and Layer 2 → 2. Contact sheets and Layer 3 → 3. Verified audience (OAuth) → 4. Live URL Analyzer → 5. Voice profiles and in-voice concepts → 6. PDF export polish → 7. Per-brand sponsor pitch from Production → 8. Post-Campaign Proof → 9. Calibration view.

Items 1, 2 and 5 moved here from Phase 2 to make room for organization setup. If the 22:00 re-plan finds slack, pull item 1 forward: with spoken sponsorships in the ledger, the Radar finds more campaigns.

### Dev 1

- Transcripts and Layer 2: `services/transcripts.py` with youtube-transcript-api, languages `ro` then `en`; 30-second chunks with start time in the ChromaDB `transcripts` collection; Groq Whisper fallback only for demo creators with no captions. Dictionary match on transcript chunks; only matching chunks go to Gemini Flash with the `AudioMention` schema (brand, is_sponsored, quote, timestamp_sec, confidence). Evidence is the YouTube link at the exact second.
- Contact sheets and Layer 3: download MP4s to `data/media/tiktok/`. `services/contact_sheet.py`: `ffprobe` gives duration; take 9 frames at (i + 0.5) / 9 × duration with `ffmpeg -ss <t> -frames:v 1`; compose a 3×3 grid with Pillow, burning the timestamp into each tile's corner; save to `data/media/sheets/<item_id>.png` and keep the 9 single frames for evidence crops. One Gemini Flash vision call per contact sheet with the `VisualDetection` schema (brand, tile index, kind: logo, product, on-screen text or risk; confidence). Soft Warnings now appear in offers.
- Verified audience: `GET /api/connect/youtube/start` → Google consent with the YouTube Analytics read-only scope → `/callback` saves the connection in `platform_connections` (tokens in a local secrets file, only a reference in the DB) → pull viewer percentage by age group and gender, and views by country → `verified_audience_json`, `audience_source = verified`.
- `scripts/import_analytics.py`: load analytics exports from Global Records into the same fields.
- Live URL Analyzer: `POST /api/analyze-url`. YouTube: metadata, transcript, layers 1 and 2, under 10 seconds. TikTok: single-video Apify run, contact sheet, layer 3, with progress over SSE since it can take longer.
- Voice profiles and concepts: tone summary plus 10 representative transcript snippets per creator; category affinity and tone fit added to the match score (see Pipeline specs); `generate_concepts` with the stronger model, one call per Tier 1 creator in parallel, `InVoiceConcept` schema, rejecting any concept whose quoted snippet is not in that creator's stored snippets.
- Per-brand sponsor pitch: extend `/api/pitches` to take a production and brand, attaching only that brand's slots and previews.
- Post-Campaign Proof: `POST /api/proof` with offer, creator and URL → mandatory messages checked in the transcript (fuzzy match, then LLM confirmation), disclosure tag check, top 100 comments split into sponsor-related and general with sentiment → new paid exposure written to the ledger.
- Calibration: for creators with both sources, the difference between estimated and official age-band shares.

### Dev 2

- Evidence depth: EvidenceViewer opens a YouTube video at the exact second and a cropped frame with zoom; Soft Warning badges in offers and on creator profiles.
- Creator profile: Connect YouTube button, Verified audience badge, official vs estimated audience side by side.
- Live URL Analyzer drawer: URL input, RunProgress, transcript excerpt, contact sheet, detected brands with evidence.
- Concepts accordion on the offer's creator cards.
- Read-only share view for offers (moved from Phase 2), print stylesheet and PDF polish for offers and pitches: cover, brand name, tiers, evidence thumbnails, page breaks.
- Per-brand pitch button on Production slots; Post-Campaign Proof tab on offers.

**Gate G5 (H20) — feature freeze: every must-have works on real data; after this point only fixes, caching and polish.**

## Phase 6 — Demo hardening (H20–H24 · 06:00–10:00)

The last four hours make the 5-minute demo impossible to break: tested inputs, a full offline mode, a one-command reset and three timed rehearsals.

**H20–H21 · Stress test (both)**

- Run all 5 test briefs, both scripts and 3 Radar builds; log the duration of each run.
- Fix the three worst issues by demo impact; leave everything else.
- Freeze dependencies: no package upgrades after this point.

**H21–H22 · Demo mode**

- Dev 1: `DEMO_MODE=1` serves every external call from the disk cache and replays SSE steps with their recorded timings.
- Dev 1: pre-warm the demo inputs: Script A analysis and previews, plus brief outputs for the 3–4 categories the jury is most likely to name.
- Dev 1: `scripts/reset_demo.py` restores the database to a pre-demo snapshot, so Publish to Vault shows a fresh result every run.
- Dev 2: empty states, loading skeletons, error toasts; check font sizes and layout at 1920×1080 on the projector or a matching screen.
- Both: full run with Wi-Fi off; record a screen capture of the whole flow as the last-resort backup.

**H22–H24 · Rehearsal**

- Fix roles: one presents, one drives the laptop.
- Three timed rehearsals of the 5-minute flow, with `reset_demo.py` before each; cut any step that pushes past 5:00.
- Prepare answers for the obvious jury questions: data access and consent, accuracy of audience estimates, cost per brief, what is live vs cached.

**Gate G6 (H24): three clean rehearsals in a row under 5 minutes, one of them fully offline.**

## Organizations and setup

The product is multi-organization: nothing in it is specific to the hackathon's group. This section extends the data model in the feature structure doc from 9 to 11 tables.

- `organizations`: `name`, `slug`, `created_at`. Everything below belongs to exactly one organization.
- `entities`: the organization's own brands (labels, agencies, production companies, events): `org_id`, `name`, `kind`. `creators.agency` and `productions.entity` become `entity_id`.
- `org_id` on `creators` (roster and watchlist), `sponsor_catalog`, `productions`, `campaigns` and `offers`. Content items, exposures, slots and connections are reached through their creator or production.
- The selected organization travels in an `X-Org-Id` header, set once in `lib/api.ts`. One FastAPI dependency (`current_org`) reads it and every query filters by it. No endpoint returns another organization's rows.
- The demo organization is not special: `scripts/seed_org.py` creates it from the seed CSVs by calling the same functions in `services/orgs.py` that the setup endpoints call.
- Sponsor catalog per organization: the 16 categories are shared; the brands, their competitors, cooldowns and the partner flag (`is_ecosystem_partner`) are the organization's own.
- External calls are cached by request hash, so a creator added by two organizations is fetched once.
- Creators carry `index_status` (pending, indexing, ready, failed), because a creator added in the UI is indexed in the background.

Not in this build: login, passwords, roles and invitations (the console trusts whoever opens it); pricing config per organization (`pricing.yaml` stays global); editing owned events and catalog tracks in the UI (`internal_assets.yaml`, keyed by organization).

## Repository structure

One repo, two apps. Each service file maps to one pipeline step, so both developers know where everything lives.

```
deal-os/
├── Makefile                  # make dev, make seed, make reset
├── .env.example
├── contracts/mocks/          # fixture JSON agreed at H1
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI app, CORS, routers
│   │   ├── api/              # briefs, offers, productions, slots,
│   │   │                     # radar, pitches, vault, creators,
│   │   │                     # analyze_url, proof, connect,
│   │   │                     # orgs, entities, sponsors
│   │   ├── graphs/           # inbound.py, production.py, radar.py
│   │   ├── services/
│   │   │   ├── youtube.py, tiktok_apify.py, transcripts.py
│   │   │   ├── contact_sheet.py, detection.py, audience.py
│   │   │   ├── scenes.py, images.py, pricing.py, severity.py
│   │   │   ├── llm.py        # one wrapper: model routing, schema, retry
│   │   │   ├── orgs.py       # create org; add own brand, sponsor, creator
│   │   │   └── cache.py      # disk cache keyed by request hash
│   │   ├── models/           # schemas.py (Pydantic), db.py (SQLite)
│   │   └── prompts/          # one .md file per LLM call
│   ├── config/               # pricing.yaml, internal_assets.yaml
│   ├── seed/                 # creators.csv, watchlist.csv, brands.csv,
│   │                         # brand_terms.csv, demo scripts and briefs
│   ├── scripts/              # create_db, seed_org, ingest, detect, cluster_campaigns,
│   │                         # import_analytics, reset_demo
│   └── tests/                # pricing, severity, scene splitter
├── data/                     # gitignored: deal_os.db, chroma/, cache/,
│                             # media/ (tiktok, sheets, frames, previews)
└── frontend/
    ├── app/                  # setup, deal-room, radar, script-to-sponsors,
    │                         # vault, creators, offers/[id]
    ├── components/           # EvidenceViewer, SeverityBadge, RunProgress,
    │                         # CreatorCard, PriceSlider, BudgetRecoveryBar,
    │                         # SceneDiff, PitchModal, UrlAnalyzerDrawer
    └── lib/                  # api.ts, sse.ts, pricing.ts, types.ts
```

## API contract

All endpoints are stubbed with mocks at H1 and made real in the phase listed. Long runs stream progress as Server-Sent Events (`step`, `status`, `detail`); the final event carries the result ID. Every endpoint except `/api/orgs` is scoped to the organization in the `X-Org-Id` header.

| Method | Path | Purpose | Returns | Real by |
| --- | --- | --- | --- | --- |
| GET, POST | `/api/orgs` | List and create organizations | Organizations | Phase 1 (list), Phase 2b (create) |
| GET | `/api/orgs/{id}` | Setup status | Counts of own brands, creators, sponsors; creators still indexing | Phase 2b |
| GET, POST, DELETE | `/api/entities` | The organization's own brands | Entities | Phase 2b |
| POST | `/api/sponsors/suggest` | Suggest a sponsor's details from its name | `CompetitorExpansion` | Phase 2b |
| GET, POST, PATCH, DELETE | `/api/sponsors` | The organization's sponsor catalog | Sponsors | Phase 2b |
| POST | `/api/sponsors/import` | Load sponsors from CSV | Counts | Phase 2b |
| GET | `/api/creators` | Roster and watchlist list, with index status | Creator summaries | Phase 1 |
| POST | `/api/creators` | Add a creator and index it in the background | Creator with `index_status` | Phase 2b |
| POST | `/api/creators/{id}/reindex` | Retry a failed creator | Creator with `index_status` | Phase 2b |
| POST | `/api/creators/import` | Load creators from CSV | Counts | Phase 2b |
| GET | `/api/creators/{id}` | Creator profile | Metrics, audience, exposures, cooldowns | Phase 1 |
| POST | `/api/briefs/parse` | Parse brief text or PDF | `ParsedBrief` | Phase 2 |
| POST | `/api/briefs/run` | Run inbound pipeline (SSE) | `offer_id` | Phase 2 |
| GET | `/api/offers/{id}` | Offer with raw pricing inputs | Offer | Phase 2 |
| POST | `/api/productions` | Upload script with type, cast, budget | `production_id` | Phase 3 |
| POST | `/api/productions/{id}/analyze` | Run production pipeline (SSE) | Analysis | Phase 3 |
| GET | `/api/productions/{id}` | Production with slots | Analysis | Phase 3 |
| PATCH | `/api/slots/{id}` | Approve, reject, edit price | Slot | Phase 3 |
| POST | `/api/slots/{id}/preview` | Generate preview (brand, variant) | Image URL | Phase 3 |
| POST | `/api/productions/{id}/publish` | Publish approved slots | Published slot IDs | Phase 3 |
| GET | `/api/vault` | Vault slots with filters | Slots | Phase 3 |
| POST | `/api/radar/scan` | Re-cluster campaigns | Counts | Phase 4 |
| GET | `/api/radar/campaigns` | Campaign feed | Campaigns | Phase 4 |
| GET | `/api/radar/opportunities` | Ranked opportunities | Opportunities | Phase 4 |
| POST | `/api/radar/opportunities/{id}/build` | Counter-campaign (SSE) | `offer_id` | Phase 4 |
| GET | `/api/radar/cooldowns` | Cooldowns ending in 30 days | Creator, brand, end date | Phase 4 |
| POST | `/api/pitches` | Pitch for an offer, campaign or production + brand | `PitchEmail` | Phase 4 |
| GET | `/api/connect/youtube/start` | Start OAuth | Redirect | Phase 5 |
| GET | `/api/connect/youtube/callback` | Save connection, pull analytics | Redirect to profile | Phase 5 |
| POST | `/api/analyze-url` | Live URL analysis (SSE) | Transcript, sheet, detections | Phase 5 |
| POST | `/api/proof` | Post-campaign check | Proof report | Phase 5 |

## Pipeline specs

Three LangGraph graphs share one LLM wrapper, one pricing module and one severity function. Every threshold below is a starting value to tune during the Phase 6 stress test.

### Graphs

```
INBOUND     parse_brief → expand_competitors
            → [match_creators | audit_exposures | query_vault] (parallel)
            → select_tiers → [generate_concepts | compute_pricing] (parallel)
            → assemble_offer → save_offer

PRODUCTION  split_scenes → detect_opportunities (batches in parallel)
            → price_slots → cast_conflict_check → sponsor_match
            → [generate_rewrites | internal_slots] (parallel)
            → save_slots
            on demand: generate_preview, publish_to_vault, generate_pitch

RADAR       cluster_campaigns → summarize_campaigns → score_opportunities
            on demand: build_synthetic_brief → INBOUND (source = radar) → generate_pitch
```

### LLM wrapper (`services/llm.py`)

One function: prompt file, Pydantic schema, model tier (`fast` or `strong`). It checks the disk cache, calls the model with structured JSON output, validates, retries once with the validation error appended, and caches the result. Fast tier = Gemini Flash; strong tier = Gemini Pro or Claude.

### Schemas

| Schema | Step | Key fields | Tier |
| --- | --- | --- | --- |
| `ParsedBrief` | `parse_brief` | `brand`, `category`, `budget_eur`, `target_age_bands`, `target_countries`, `objectives`, `mandatory_messages`, `exclusions`, `timeline`, `max_under18_share` | `fast` |
| `CompetitorExpansion` | `expand_competitors`, `/api/sponsors/suggest` | `category`, `competitors`, `adjacent_categories`, `cooldown_days`, `name_variants` | `fast` |
| `AudioMention` | detection layer 2 | `brand`, `is_sponsored`, `quote`, `timestamp_sec`, `confidence` | `fast` |
| `VisualDetection` | detection layer 3 | `brand`, `tile_index`, `kind` (logo, product, text, risk), `description`, `confidence` | `fast` |
| `AudienceEstimate` | audience | `age_band_shares`, `confidence`, `country_shares`, `language_mix`, `sentiment` | `fast` |
| `SceneList` | `split_scenes` (outlines) | `scene_number`, `heading`, `text` | `fast` |
| `SceneOpportunity` | `detect_opportunities` | `scene_number`, `source_lines`, `category`, `integration_level`, `character`, `fit_score`, `fit_reason`, `safety_flag`, `safety_reason` | `fast` |
| `SceneRewrite` | `generate_rewrites` | `original_lines`, `subtle_lines`, `hero_lines` | `strong` |
| `InVoiceConcept` | `generate_concepts` | `title`, `hook`, `format`, `beats`, `quoted_snippet_id` | `strong` |
| `CampaignSummary` | `summarize_campaigns` | `angle`, `key_messages` | `fast` |
| `PitchEmail` | `generate_pitch` | `subject`, `body`, `evidence_bullets` | `strong` |

### Severity rules (`services/severity.py`)

Computed per query, because the result depends on which brand is asking.

| Exposure type | Relation to asking brand | Age | Result |
| --- | --- | --- | --- |
| `paid_ad` | Competitor | ≤ cooldown | Hard Block |
| `paid_ad` | Competitor | > cooldown | Clean, with a note |
| `paid_ad` | Same brand | Any | Prior partner (positive) |
| `organic_visual` or `audio_mention` | Competitor | ≤ 90 days | Soft Warning |
| `safety_risk` | Matches a brief exclusion | ≤ 180 days | Hard Block if confidence ≥ 0.8, else Soft Warning |

### Scores

- Creator match: audience fit 0.40 + engagement momentum 0.25 + category affinity 0.20 + tone fit 0.15. Audience fit = share of the creator's audience inside the brief's target age bands and countries. Category affinity = embedding similarity between the brief's objectives and the creator's transcripts.
- Radar opportunity:

```latex
score = \frac{views_{campaign}}{\max views} \times w_{budget\ tier} \times e^{-days\ since\ last\ post / 14}
```

### Config (`pricing.yaml`)

```yaml
# placeholder values: set before the event, tune in Phase 6
creator_cpm_eur: { default: 10, by_tier: { micro: 8, mid: 10, top: 14 } }
slot_base_eur: { film: 6000, youtube_show: 2500, music_video: 3000 }
integration_multiplier: { subtle: 1.0, prop: 2.0, hero: 4.0 }
cast_reach_factor: { per_million_median_views: 0.25, max: 2.0 }
tier2_budget_multiplier: 2.2
campaign_gap_days: 21
campaign_min_creators: 2
```

## Acceptance criteria

A feature is done only when its check passes on real data, with no hard-coded responses on the demo path.

| ID | Feature | Check | Gate |
| --- | --- | --- | --- |
| AC-01 | Ingestion | All roster and watchlist creators indexed with 10 recent posts each; 10 hand-checked exposures are correct (contact sheets for every TikTok: G5) | G2 |
| AC-02 | Evidence | Every badge opens a real frame or a YouTube video at the exact second | S1 for the demo story (the post itself), G5 for frames and exact seconds |
| AC-03 | Inbound run | A real brief produces a two-tier offer in under 60 s with a cached index | G2 |
| AC-04 | Brand safety | A paid competitor exposure inside the cooldown gives a Hard Block; an organic one gives a Soft Warning | S2 for the Hard Block, G5 for the Soft Warning |
| AC-05 | Pricing | Client and server totals match to the cent; slider changes recompute in under 100 ms | G2 |
| AC-06 | Production run | Script A gives at least 4 slots, 1 real cast conflict and Before / After rewrites in under 15 s | G3 |
| AC-07 | Previews | A watermarked preview is generated for an approved slot in under 20 s | G3 |
| AC-08 | Vault loop | A slot published in the session appears in Tier 2 of a brief in the same category | G3 |
| AC-09 | Radar | At least 2 real campaigns detected; a counter-campaign builds in under 60 s with the rival's creators blocked | G4 |
| AC-10 | Pitches | Every number in a generated pitch equals the source offer or campaign | G4 |
| AC-11 | Verified audience | One channel connected live via OAuth shows official demographics and the badge | G5 |
| AC-12 | Live URL | A YouTube URL returns transcript and detections in under 10 s | G5 |
| AC-13 | Resilience | The full demo runs with Wi-Fi off, except the Live URL step | G6 |
| AC-14 | Organization setup | An organization created in the UI, with one own brand, two creators and two sponsors added by hand, runs a brief to a priced offer and sees no other organization's data | S3 |

## Risks and fallbacks

The biggest schedule risk is the bulk ingestion, which runs in the background from H3. Check it at Gate S2 (H6) and decide the cuts by H8, not later.

| Risk | Early sign | Fallback |
| --- | --- | --- |
| Bulk ingestion overruns | Not all roster creators indexed by H6 | Cut the watchlist to 20 creators, drop Instagram, contact sheets only for demo creators |
| Apify slow or out of credits | Actor runs take minutes | Start the demo creators' runs at H1 and the rest at H3; limit to 10 videos; Layer 3 on YouTube Shorts only for non-demo creators |
| Apify credits run out | Runs refused or the balance near zero | Dev 2's browser agent (Claude in Chrome) collects TikTok and Instagram posts for the demo creators and the Radar campaign only: post URL, caption, hashtags, views, post date, paid-partnership label and one screenshot per post. It saves them in the same fields as the Apify output, so ingestion reads them unchanged. Too slow for the full roster or the watchlist: those stay YouTube-only |
| Transcript API blocked from the venue network | Repeated fetch errors | Transcripts pulled during ingestion and cached; Groq Whisper on downloaded audio |
| YouTube quota exhausted | 403 quota errors | No `search.list`; cache everything; a second Google Cloud project as spare key |
| LLM rate limits or latency | Slow or failed runs | Billing enabled, disk cache, `DEMO_MODE` |
| Vision false positives | Wrong brand on a frame | Hard Blocks only from paid signals; demo exposures hand-checked |
| No recent real campaign for the Radar | Clustering finds none | Use the campaigns researched before the event; widen the window to 180 days and say so on stage |
| Artist unavailable for live OAuth | No test user by H17 | Imported analytics export, badge labelled "Verified (imported)" |
| Weak or distorted previews | Product or logo looks wrong | Generate several ahead of the demo and keep the best; fallback composite: packshot pasted onto a generated empty scene with Pillow |
| Fatigue after H16 | Rising bug rate | Each developer takes one 60–90 minute break between H14 and H18 (00:00–04:00), while the other works on tasks that do not block |
| Indexing a creator added in the UI is slow or fails | The status stays on indexing for minutes, or turns to failed | The row shows the reason and a retry button; YouTube alone is enough to reach ready, and TikTok posts are added when their run finishes; in the demo, add a creator whose calls are already cached |
