# Two-Sided Deal OS — Final feature structure

Converted from "Two-Sided Deal OS — Final feature structure.pdf" (Dec 12, 2026, Raul). The PDF is the original.

Dec 12, 2026 · Raul

## Product overview

Two-Sided Deal OS (working name) is one commercial operating system for an entertainment group: three engines share one data core, so every signal one engine captures becomes sellable inventory or a sales lead in another.

Problem. Turning a brand brief into a campaign takes days. Sales teams mostly wait for inbound leads. Creator deals are sold separately from films, shows and music videos, so production inventory is never bundled into offers.

Solution. Three engines, one database:

| Engine | Who uses it | Input | Output |
| --- | --- | --- | --- |
| 1. Inbound Deal Room | Sales team, brand clients | Brand brief (text or PDF) | Conflict-free, priced two-tier offer as an interactive Deal Room + PDF |
| 2. Market Radar | Sales team | Continuous scan of outside creators' content | Live feed of competitor campaigns + ready-to-send counter-campaign pitches |
| 3. Production Monetization | Producers, directors (film, YouTube shows, music videos) | Script, outline or treatment + cast + budget | Scored sponsor slots, cast conflicts, scene rewrites, visual product previews, pitches |

Three loops make it one product, not three tools:

1. Vault loop. Approved production slots go to the Inventory Vault and appear automatically as Tier 2 upsell in matching inbound offers.
2. Radar loop. A paid campaign detected on an outside creator triggers a pre-built counter-campaign for that brand's competitors, assembled with the same Deal Room builder.
3. Evidence loop. One brand-exposure scan powers three checks: creator audits (Inbound), cast conflicts (Production) and competitor campaign detection (Radar).

*architecture · 3 engines, 5 shared components* (diagram not included)

The Inventory Vault is the hinge: production publishes into it, and every inbound or radar-built offer sells from it.

## Shared data core

All three engines read and write the same five components. Build and seed these first: every demo moment depends on them.

### 1. Creator Intelligence Index

- Two populations: the roster (~25–30 public creators and artists from WBT, Selly Media, Global Records) and a watchlist of outside creators (~30–50 top Romanian creators) that feeds the Market Radar.
- Performance: median views over the last 10 posts, comments-to-views ratio, posting cadence. The median removes one-off viral outliers.
- Audience demographics, two sources:
  - Verified (roster): official age, gender and country data from platform analytics, connected once by the artist or by the label. YouTube Analytics API via OAuth (a label CMS may cover many channels in one connection); TikTok Business Account API and Instagram Graph API where app access is approved; otherwise analytics exports imported from YouTube Studio, TikTok or Instagram. These creators get a "Verified audience" badge.
  - Estimated (everyone else): age band from slang, style and Romglish, shown with a confidence level; Romania vs diaspora split; language mix. The only source for watchlist creators in the Market Radar.
- Engagement signals from comments (all creators): language and Romglish, sentiment, whether the diaspora actually engages, brands fans mention. Kept for verified creators too: official data shows who watches, comments show who engages.
- Calibration: for creators with both sources, the gap between the comment-based estimate and official data is measured and shown, which validates the estimate the Radar relies on.
- Voice profile: tone and style summary plus transcript snippets, used later to write concepts in the creator's own voice.
- Commercial defaults: default CPM per creator, agency, platform handles.

### 2. Brand Exposure Ledger

Every brand appearance found in indexed content, with proof. Three detection layers:

1. Text and metadata: captions, hashtags (#ad, #publicitate), mentions, YouTube descriptions.
2. Audio: timestamped transcripts (`youtube-transcript-api`, Whisper fallback only where captions are missing), pre-filtered locally with a Romanian brand dictionary and regex, then verified by a fast LLM on suspicious chunks only.
3. Visual: FFmpeg extracts 9 keyframes per short video into a 3×3 contact sheet with burned-in timestamps; one VLM call detects products, logos, on-screen text (OCR) and risky scenes.

Each exposure stores: brand, category, type (paid ad, organic visual, audio mention, safety risk), severity, timestamp, evidence (YouTube link at t=…s or cropped frame) and post date.

### 3. Sponsor Catalog and Competitor Graph

~35–40 brands active in Romania (BT, eMAG, LIDL, URSUS, Pepsi, Coca-Cola, Red Bull, Glovo, Bolt, Vodafone, Orange, Dacia, KFC and others). Per brand: category, direct competitors, adjacent categories, cooldown window per category (default 60 days), budget tier, target audience.

### 4. Inventory Vault

Published placement slots from productions: production, scene, category, integration level, Narrative Fit score, price, availability window and status (draft, published, reserved, sold). Any engine can query it by category.

### 5. Deterministic Pricing Engine

No price is ever produced by an LLM. Creator price:

```latex
P_{creator} = \frac{\text{median\_views}_{10}}{1000} \times CPM
```

Production slot price:

```latex
P_{slot} = \text{base}_{production\ type} \times m_{integration} \times f_{cast\ reach}
```

Integration multipliers (Subtle, Prop, Hero), base prices and the reach factor are config values the team sets before the demo. Offer total = sum of creator prices + sum of slot prices. CPM and toggles update totals live in the UI.

## Module 1 — Inbound: Brand Brief → Deal Room

A brand brief becomes a verified, priced, two-tier offer in about 90 seconds instead of days.

1. Brief intake and parser
   - Paste text or upload a PDF.
   - Extracts structured JSON: brand, industry, budget, target demographic, objectives, mandatory messages, hard exclusions (e.g. no gambling, no explicit language, no alcohol association), timeline.
   - Shown as an editable form so the sales rep confirms before the run.
2. Competitor expansion
   - Expands the brand into direct competitors and adjacent categories from the Sponsor Catalog (e.g. Coca-Cola → Pepsi, Pop Cola, 7Up; cooldown 60 days).
   - LLM fallback for brands not in the catalog; the rep can add or remove competitors.
3. Creator matching on real audience data
   - Ranks roster creators by audience fit (age band, geography vs target), engagement momentum, category affinity and tone fit.
   - Auto-excludes mismatches the brief forbids, e.g. an 18+ product vs a creator whose comments suggest a mostly under-16 audience.
4. Brand safety and exclusivity audit
   - Checks every candidate in the Brand Exposure Ledger against the brand, its competitors and the brief's exclusions.
   - Hard Block (red): paid competitor campaign inside the cooldown window, or a serious safety risk. Creator excluded, proof attached.
   - Soft Warning (yellow): organic competitor appearance (e.g. holding a Pepsi can with no #ad) or ambiguous content. Creator kept, flagged with the frame or exact timestamp for a 5-second human decision.
   - Clean (green): no relevant exposure found.
5. Two-tier offer
   - Tier 1 — Exact brief: 4–5 validated creators that fit the stated budget.
   - Tier 2 — Cross-Empire Upsell: Tier 1 plus matching Inventory Vault slots (film scenes, show episodes, music videos) and owned events or festivals.
6. In-voice creative concepts
   - 3 concept ideas per creator, written in that creator's real style and anchored in quoted transcript snippets.
   - Optional storyboard frame per concept.
7. Interactive Deal Room
   - Shareable link plus one-click PDF export.
   - Toggle creators on and off, switch Tier 1 / Tier 2, move CPM sliders, click any badge to see its evidence. Totals recompute live.
8. Post-Campaign Proof
   - Paste the URL of the published sponsored video.
   - Checks the transcript for the brief's mandatory messages and the disclosure tag (#ad / #publicitate).
   - Separates comment sentiment about the sponsor from comments about the creator.
   - Writes the new paid exposure back to the ledger, so the creator's cooldown for competitors starts automatically.

## Module 2 — Market Radar: Competitor Campaigns → Proactive Pitches

The sales team stops waiting for briefs: when a brand runs a campaign with outside creators, the system hands the team a ready-to-send counter-campaign for that brand's competitors.

1. Watchlist scanning
   - Re-indexes outside creators (and the roster) with the same three detection layers as the Brand Exposure Ledger.
   - Runs on a schedule in production; for the demo, pre-indexed data plus a manual "Scan now" button.
2. Campaign detection
   - Groups paid exposures of one brand inside a time window into a single campaign.
   - Per campaign: brand, category, creators involved, first and last seen, total views reached, estimated spend (same pricing formula, labelled as an estimate) and a one-line summary of the campaign's angle.
3. Competitor opportunity feed
   - For each detected campaign, lists the brand's competitors from the graph and whether they are currently active with creators.
   - Ranks opportunities with a deterministic score: rival campaign reach × competitor budget tier × recency.
   - Example card: "Vodafone reached ~2.1M views through 4 creators in the last 14 days. Orange and Digi have no active creator campaign."
4. Ready-to-go counter-campaign
   - One click runs the Module 1 pipeline with a synthetic brief: brand = the competitor, budget = the rival's estimated spend tier, target = the rival campaign's audience.
   - Creators locked by the rival's campaign are blocked automatically; concepts are written to differentiate from the rival's angle.
   - Output opens as a normal Deal Room, Tier 2 Vault slots included.
5. Outbound pitch generator
   - Email and one-page PDF for the competitor's marketing team: what the rival just did (with evidence links), the ready campaign, audience fit, price.
   - Sending stays manual (copy or download); the system never emails brands on its own.
6. Cooldown expiry alerts
   - Flags roster creators whose exclusivity with a brand ends soon, so they can be pitched to that brand's competitors from the expiry date.
7. Category share of voice (should-have)
   - Per category: which brands are active with creators over the last 30, 60 or 90 days, roster vs outside creators.

## Module 3 — Production: Script → Sponsor Slots

Producers upload a script before filming and leave with scored sponsor slots, cleared cast, a visual preview per placement and part of the budget covered before day one of the shoot.

1. Multi-format ingestion
   - PDF, DOCX or text. Production types: film screenplay (standard INT./EXT. scene headings), YouTube show outline, music video treatment.
   - The producer selects the attached cast from the roster, the producing entity and the estimated budget.
2. Scene parsing and opportunity detection
   - Splits the document into scenes and finds organic placement slots at three integration levels:
   - Subtle (background): product on a table, car in frame, logo on location.
   - Prop (active interaction): a character pays by phone, orders food, drinks at a party.
   - Hero (plot or verbal): the product or place solves a problem in the scene.
3. Dual scoring
   - Narrative Fit (1–10): how naturally the placement fits without breaking humour or pacing.
   - Safety flag: scenes where no brand may appear (e.g. a drunk character driving gets no car or beer placement).
   - Commercial value (€): from the deterministic slot price formula.
4. Cast conflict and affinity check
   - Queries the Brand Exposure Ledger for every attached cast member.
   - Conflict: a cast member promoted a competitor inside the cooldown window → rival sponsors are blocked for that slot, proof is shown, and the system proposes the incumbent brand or moving the prop to another character.
   - Affinity: brands that recently worked with the cast, or match the cast's audience, get a High-Conversion Sponsor Match badge.
5. Sponsor matching — 2–3 suggested brands per slot from the Romanian Sponsor Catalog, with conflicts already removed.
6. Scene rewrites (Before / After) — the original 3–4 lines next to a Subtle and a Hero rewrite, keeping the script's dialogue style so the director can approve on the spot.
7. Visual placement previews
   - For an approved slot and brand, generates a concept frame of the scene with the product placed in it, in Subtle and Hero variants.
   - Inputs: scene heading and description, characters, and a brand packshot (uploaded or from the catalog). Optional: a location photo or a still from a previous episode as the base image.
   - Every image is watermarked "Concept preview" and goes into the sponsor pitch.
8. Internal ecosystem slots — a separate panel for opportunities with no external budget: sync a track from the group's music catalog, place an owned event or festival, cast a roster creator in a cameo.
9. Slot review — approve, reject or edit price per slot.
10. Production Budget Recovery Bar — always visible at the top: "Budget €250,000 → €92,500 covered by 6 approved slots (37%)", updated live as slots are approved.
11. Actions
    - Generate sponsor pitch: email or mini-deck for one brand, containing only its relevant scenes, previews, cast audience profile and price.
    - Publish to Inventory Vault: approved slots become available to Module 1 (Tier 2 upsell) and Module 2 (counter-campaigns) immediately.

## UI workspaces

One operator console with five workspaces in the sidebar and three shared components.

| Workspace | Purpose | Key elements |
| --- | --- | --- |
| Deal Room | Answer inbound briefs | Brief form, creator cards with red / yellow / green badges, Tier 1 ↔ Tier 2 toggle, CPM sliders, concepts, PDF export |
| Market Radar | Find brands to pitch proactively | Campaign feed, competitor opportunity cards, "Build counter-campaign" button, cooldown expiry list |
| Script-to-Sponsors | Monetize productions | Script dropzone, cast and budget selector, Budget Recovery Bar, scene list with Before / After diff, preview images, Publish to Vault |
| Inventory Vault | See everything sellable | Slots by production, category and status; filters; which offers include each slot |
| Creators | Inspect the roster | Performance, audience signals with confidence, brand exposure timeline, active cooldowns |

Shared components:

- Evidence Viewer: every badge opens its proof — YouTube player at the exact second, or the cropped contact-sheet frame with its timestamp.
- Live URL Analyzer: a drawer where any YouTube or TikTok URL returns transcript, contact sheet and detected brands in under 10 seconds.
- Run progress: visible pipeline steps during every run ("Scanning 3×3 frames…", "Checking cast conflicts…").

## Data model

Nine SQLite tables plus ChromaDB for embeddings (comments, transcript chunks, scenes). Six come from the earlier draft; `campaigns`, `offers` and `platform_connections` are new, and two tables gain fields.

| Table | Purpose | Key fields | Used by |
| --- | --- | --- | --- |
| `creators` | Roster and watchlist | `name`, `agency`, `is_roster`, `handles`, `median_views_10`, `default_cpm`, `audience_age_json`, `diaspora_json`, `audience_source` (verified or estimated), `verified_audience_json`, `tone_summary` | All |
| `platform_connections` | Official analytics access | `creator_id`, `platform`, `connected_by` (artist or label), token reference, `scopes`, `connected_at`, `last_sync`, `revoked` | Creator Index |
| `content_items` | Indexed posts | `creator_id`, `platform`, `url`, `posted_at`, `views`, `comments_count`, `transcript_summary`, `contact_sheet_path` | All |
| `brand_exposures` | The evidence ledger | `creator_id`, `content_item_id`, `brand`, `category`, `exposure_type`, `severity`, `timestamp_sec`, `evidence_url`, `evidence_frame_path`, `posted_at` | All |
| `sponsor_catalog` | Brands and competitor graph | `brand`, `category`, `competitors_json`, `cooldown_days`, `budget_tier`, `target_audience` | All |
| `productions` | Uploaded scripts | `title`, `type`, `entity`, `budget`, `cast_ids_json`, `raw_text` | Module 3 |
| `placement_slots` | Slots and the Vault | `production_id`, `scene`, `integration_level`, `fit_score`, `safety_flag`, `value_eur`, `suggested_brands_json`, `rewrites`, `preview_paths_json`, `is_internal`, `status` | Modules 1, 2, 3 |
| `campaigns` | Detected market campaigns | `brand`, `category`, `creator_ids_json`, `first_seen`, `last_seen`, `total_views`, `est_spend`, `angle_summary` | Module 2 |
| `offers` | Deal Rooms and pitches | `source` (brief, radar, production), `brand`, `parsed_brief_json`, `tier1_json`, `tier2_json`, `total_eur`, `share_token` | Modules 1, 2 |

## Scope for 24 hours, 2 people

Build everything the 5-minute demo touches first; the rest is added only once that path runs end to end twice in a row.

### Must-have (the demo path)

- Data core seeded and pre-indexed: roster, watchlist, Brand Exposure Ledger (all three layers), Sponsor Catalog, pricing engine.
- Module 1: brief parser, competitor expansion, creator matching, Hard Block / Soft Warning badges, Evidence Viewer, Tier 1 / Tier 2 Deal Room with live CPM sliders, Verified audience badge on 1–2 roster channels connected live via YouTube OAuth (app in testing mode).
- Module 2: campaign detection on pre-indexed data, competitor opportunity feed, one-click counter-campaign (reuses the Module 1 pipeline), pitch email.
- Module 3: scene parsing, slots with Narrative Fit and € value, cast conflict check, Before / After rewrites, at least one visual preview, Budget Recovery Bar, Publish to Vault.

### Should-have

- In-voice creative concepts per creator.
- PDF export of Deal Room and pitches; per-brand sponsor pitch in Module 3.
- Internal ecosystem slots panel.
- Live URL Analyzer.
- Post-Campaign Proof.
- Cooldown expiry alerts.

### Stretch

- Category share of voice.
- Storyboard image per creative concept.
- Scheduled re-scanning of the watchlist.
- DOCX input; previews built on real location photos.

Cache for resilience: every pre-indexed asset, contact sheet and one full run of each demo input stays local, so the demo survives bad venue Wi-Fi.

## 5-minute demo flow

Start on the production side, close the loop in the Deal Room, then show the Radar turning a rival's campaign into a new sale.

1. 0:00–0:30 — Hook. Briefs take days, sales waits for inbound, and creator deals are sold apart from films, shows and music videos. One system now works in both directions.
2. 0:30–1:45 — Script → Sponsors. Drop a 4–5 page script with 2 real roster creators in the cast. Show the Budget Recovery Bar filling, one cast conflict with its TikTok proof, a Before / After rewrite and the visual preview of the product in the scene. Click Publish to Vault.
3. 1:45–3:15 — Brief → Deal Room. Ask the jury for a brand in the category of a slot just published. Show one creator hard-blocked with the real frame or timestamp, then toggle Tier 1 → Tier 2: the scene uploaded two minutes earlier appears in the offer, preview included. Move a CPM slider.
4. 3:15–4:30 — Market Radar. Open a real campaign a brand is running with outside creators. Click "Build counter-campaign" for one of its competitors: a full Deal Room and pitch email appear, with the rival's creators automatically blocked.
5. 4:30–5:00 — Proof and close. Paste a fresh YouTube URL into the Live URL Analyzer to show the pipeline is live, then close on time and cost per brief.

## Design rules and risks

These rules keep the product credible in front of a jury of industry people.

- Hard Blocks only on paid signals. #ad, #publicitate, a platform paid-partnership label or a spoken sponsorship mention. Anything visual-only is a Soft Warning, which avoids false positives.
- Verified audience data beats estimates. Official platform data is used wherever the account is connected; otherwise the estimate is shown as a band with confidence. For 18+ products a strong under-18 signal excludes the creator; a weaker one becomes a Soft Warning.
- Rival spend is an estimate. Always labelled as such, with the formula visible on hover.
- No LLM arithmetic. Every € figure comes from the pricing engine; LLMs only parse, classify and write.
- Previews are concepts. Generated images carry a "Concept preview" watermark and are used only inside pitches, never published.
- Humans send every pitch. The system drafts emails and PDFs; it never contacts brands on its own.
- Public data, aggregated. Only public posts are indexed; comment analysis is stored as aggregate signals per creator, never as profiles of individual commenters. Connected accounts grant read-only analytics access, which the artist or label can revoke at any time.
- Scraping limits. TikTok and Instagram access via Apify costs time and credits, so all demo creators are pre-indexed; the Live URL Analyzer is YouTube-first with TikTok as a bonus.
