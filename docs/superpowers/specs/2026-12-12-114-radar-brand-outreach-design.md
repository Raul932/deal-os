# Market Radar: pitch the brands outside creators promote (issue #114) — design

## Intent

WBT's CEO wants the sales team to look outside the roster. Example: one creator did paid
posts for 7 brands in one week. Each of those brands is a lead: we pitch the brand itself
with the best-fitting roster creators, or we pitch its competitors. The team also needs a
way to reach the brand.

Market Radar (#33, #34, #36) already turns paid posts into campaigns and pitches competitors.
This feature extends it. Emanuel builds it end to end (backend, contract and frontend) in
one branch, `fe/114-radar-brand-outreach`; from this issue on, features are built end to
end, not by lane.

## Goals

1. A paid post or story by **one** outside creator is enough to make a campaign.
2. Instagram and TikTok **stories** enter the ledger as paid exposures, with a saved
   screenshot as evidence that stays after the story expires.
3. Each campaign gets a **"Pitch this brand"** opportunity next to the competitor ones, and
   Build makes a Deal Room for the campaign brand itself.
4. Each opportunity shows **one possible contact** for its brand, marked "Unverified" until a
   rep changes it, with a link to where it was found.

## Non-goals

- Sending email or DMs. Sending stays manual (copy or PDF), as today.
- A scheduler for daily story runs. For the demo, the Chrome run happens by hand.
- YouTube stories (they do not exist), Apify for stories, LinkedIn as a contact source.
- Changes to watchlist discovery (#92). The creators of the CEO's example are added to the
  watchlist with the existing flow.

## Anti-goals (a failure even if it works)

- An unverified contact that looks verified, or a contact with no source link.
- A guessed address (for example `firstname.lastname@brand.ro`) in the database.
- A contact with status `opted_out` that is shown again, or that a re-import brings back.
- A story with no saved screenshot in the ledger: its URL is dead after 24 hours, so it has
  no evidence.
- Our own roster deals shown as market campaigns.
- Mock data shown as live.

## Constraints

- Collection runs in Claude in Chrome on the laptops, with a neutral Instagram/TikTok account
  that has no link to WBT (story viewers are visible to the creator; Meta's terms forbid
  automated collection, so the account is at risk, not the company's).
- Chrome writes files under `data/imports/`; the backend only reads files (no network call in
  the import). Files are shared between laptops with `pnpm data:push` / `data:pull`.
- Every euro figure comes from `services/pricing.py`. Every LLM call is Pydantic-validated
  and cached. Response models change in `schemas.py`, then `pnpm types` and the mocks in
  `contracts/mocks/` change in the same PR.
- GDPR and Romanian law 506/2004: contacts only from public business sources, sending one to
  one by a person, opt-out respected. The first message to a named person states where the
  address was found and how to opt out.

## Approaches considered

1. **Extend the existing Radar (chosen).** Stories go into `content_items` and the ledger like
   posts; the scan's rules change; opportunities get a `kind`; contacts are a new table joined
   onto opportunities. Reuses detection, clustering, scoring, Build, the feed and the pitch
   modal. Cost: touches tested Radar code, so existing tests must be updated with care.
2. **A separate "Brand Leads" module** with its own tables and screen. Clean separation, but
   it duplicates clustering, scoring and Build, and splits one story ("a brand paid a
   creator") over two screens.
3. **Contacts as columns on `sponsor_catalog`.** Smallest change, but a brand outside the
   catalog (common for the CEO's example) gets no contact, and a brand can have only one.
   Rejected in favour of a `brand_contacts` table.

Emanuel picked approach 1, with the rule below on outside creators.

## Design

### 1. Campaign rule: at least 1 outside creator

- `campaign_min_creators` in `backend/config/pricing.yaml` goes from 2 to 1.
- New rule in `cluster_campaigns` (`backend/app/graphs/radar.py`): a cluster is a campaign
  only if at least one of its creators is **not** on the roster (`creators.is_roster = 0`).
  `PaidPost` carries `is_roster` for this. Roster-only clusters are our own deals and never
  appear in the Radar. Mixed clusters count.
- Texts that assume several creators ("ran paid posts with 1 creators") read correctly for 1.

### 2. Stories

**Chrome export format** (one file per creator and platform):
`data/imports/chrome/stories/<platform>/<handle>.json`, `platform` = `instagram` | `tiktok`,
handle cleaned like `instagram_import._clean`. A JSON list of:

```json
{
  "storyId": "3512345678901234567",
  "url": "https://www.instagram.com/stories/<handle>/3512345678901234567/",
  "takenAt": "2026-12-11T18:20:00+02:00",
  "capturedAt": "2026-12-12T09:05:00+02:00",
  "paidPartnershipLabel": true,
  "partnerBrand": "lidlromania",
  "visibleText": "Promo de Crăciun @lidlromania link în bio",
  "mentions": ["lidlromania"],
  "isVideo": true
}
```

The screenshot is `data/imports/chrome/<platform>/screens/story-<storyId>.png`: the folder
and key that `evidence_image` already reads for post screenshots (#93), so the ledger needs
no story branch. Extra video frames may be saved as `story-<storyId>-1.png`, `-2.png`; only
the unsuffixed file is the evidence. *(Builder's call: reuse the #93 path.)*

**Import** (`backend/app/services/story_import.py`, called by the existing ingest for each
roster and watchlist creator):

- A story with no screenshot file, or a `storyId` that is not a safe name, is skipped with a
  warning.
- Becomes an `IngestedPost` with `platform` = the platform, `external_id` = `story-<storyId>`,
  `url` = `url`, `posted_at` = `takenAt`, `views` = null, `is_sponsored` =
  `paidPartnershipLabel`, and `caption` = a text built for Layer 1. It **starts with
  `@<partnerBrand>`** when labelled, so the tagged-account rule credits the right brand, then
  `"Paid partnership with <partnerBrand>"`, then `visibleText`, then `@mention` for each
  other mention. Catalog brands are found by the existing Layer 1 regex and brand terms.
- `detect_unknown_brand` today only runs on Instagram. It is extended to TikTok **stories**
  (`is_story` items only), so a paid TikTok story for a brand outside the catalog also
  becomes a campaign. TikTok posts keep today's behaviour. *(Builder's call.)*
- New column `content_items.is_story INTEGER NOT NULL DEFAULT 0`, added through the existing
  `ALTER TABLE` list in `db.py`.
- The screenshot becomes the exposure's `evidence_frame_path` through the existing
  `evidence_image` copy to `media/frames/`, the same way #93 handles post screenshots. The
  import checks that the file exists before it writes the content item, so no story reaches
  the ledger without its screenshot.
- A story with no paid label and a brand seen only in text stays as it is classed today
  (Soft Warning, never a campaign). Vision on story screenshots is not in this feature.

**Contract:** `Exposure` gets `is_story: bool = False`. Story views are null, so a story
adds 0 to `total_views`; campaign spend already comes from the creator's price, not views.

### 3. "Pitch this brand" opportunities

- `Opportunity` gets `kind: Literal["same_brand", "competitor"]`. The `opportunities` table
  gets `kind TEXT NOT NULL DEFAULT 'competitor'`. `UNIQUE (campaign_id, brand)` still holds,
  because a competitor is never the campaign brand.
- `score_opportunities` adds one `same_brand` opportunity per campaign, **also for brands
  outside the catalog** (category from the exposure, tier `mid`, as competitors outside the
  catalog are handled today). `is_active` = true. Score = the same `opportunity_score` with
  the campaign's own views, tier and recency. `why_now`, e.g. "Lidl paid Andra Gogan for 2
  posts from 2026-12-08 to 2026-12-11; offer them our roster next."
- If the campaign brand is an ecosystem partner, its `same_brand` opportunity carries no
  partner warning (the warning is for pitching a partner's competitors).
- **Build** (`POST /api/radar/opportunities/{id}/build`) branches on `kind`.
  `competitor` is unchanged. `same_brand` builds a `ParsedBrief` for the campaign brand:
  budget = `counter_budget(est_spend)`, target = the campaign creators' combined audience
  (same `_counter_target`), objectives = "Continue <brand>'s creator campaign with new
  faces" and "Angle that worked: <angle>". Campaign creators are **not** blocked (promoting
  this brand is affinity, not a conflict); the inbound audit still blocks roster creators who
  promoted the brand's competitors. The offer is tagged Radar and linked to the campaign, as
  today.

### 4. Brand contacts

**Chrome export format:** `data/imports/chrome/contacts/brands.json`, a JSON list of:

```json
{
  "brand": "Lidl",
  "handles": ["lidlromania", "lidl.romania"],
  "value": "presa@lidl.ro",
  "kind": "generic",
  "sourceUrl": "https://corporate.lidl.ro/presa",
  "foundAt": "2026-12-12"
}
```

`kind` = `generic` | `person` | `agency`; `value` may be an email, a phone number or a
contact-form URL. Allowed sources, in order of preference: the brand's own contact, press or
partnership page; the brand's Instagram business contact button; the brand's agency page.
A `person` contact only when the company publishes it itself.

**Table** `brand_contacts`: `id`, `org_id`, `brand`, `value`, `kind`, `source_url`,
`found_at`, `status` (`unverified` | `verified` | `bounced` | `opted_out`, default
`unverified`), `UNIQUE (org_id, brand, value)`.

**Import** (`backend/scripts/import_contacts.py`, also run by the ingest):

- Rejects a row whose `sourceUrl` host is `linkedin.com` (or a subdomain), whose `sourceUrl`
  is not http(s), or whose fields are missing. A rejected row gives a warning.
- Upserts on `(org_id, brand, value)`: it updates `kind`, `source_url`, `found_at`, and
  **never changes `status`**, so a re-import cannot revive an opted-out contact.
- **Matching brands outside the catalog.** For a brand outside the catalog, the campaign
  brand is the tagged account (e.g. `lidlromania`, from `detect_unknown_brand`), not the
  display name. So each contact row also carries `handles`, the brand's Instagram/TikTok
  accounts (lower case, no `@`), stored in `brand_contacts.handles_json`. A contact belongs to
  an opportunity brand when `fold(brand)` matches, a catalog name variant matches, or the
  opportunity brand equals one of the handles. *(Builder's call.)*
- Contacts belong to the org the ingest runs for (the demo org today); `brands.json` has no
  org field. *(Builder's call.)*
- Brand names are matched with the same `fold` as the catalog, so "LIDL" and "Lidl" are one.

**Contract:**

- `BrandContact { id, brand, handles, value, kind, source_url, found_at, status }`.
- `Opportunity.contact: BrandContact | None`: the opportunity brand's best contact that is
  not `opted_out` or `bounced`. Order: `verified` before `unverified`, then `generic`,
  `agency`, `person`, then newest `found_at`.
- `PATCH /api/brand-contacts/{id}` with `{ "status": ... }` returns the updated contact.
  Only the org's own contacts; 404 otherwise.

**Named-person notice:** when any pitch email (Radar, or one made from an offer) is made for
a brand whose best contact is `kind = person` and not yet `verified`, code (not the LLM)
appends one line: "I found your address on <source_url>. Reply 'stop' and I won't write
again." *(Builder's call: every pitch path, since the person is the same.)*

### 4b. Pitch email for `same_brand`

`campaign_source` and `prompts/pitch_email.md` assume a competitor campaign ("never propose
those creators", `competitor_brand`, `estimated_competitor_spend_eur`). A `same_brand` pitch
gets its own fact set and prompt branch:

- Facts: the brand's own campaign (creators, dates, views, angle), the offer's roster
  creators and prices from the offer, all numbers injected by code.
- Message: "You just ran <angle> with <outside creators>; here are roster creators who fit
  the same audience for the next wave." It may name the outside creators (they are the
  brand's own partners); it never claims to represent them.
- The competitor branch is unchanged. *(Builder's call.)*

For a brand outside the catalog, the `same_brand` brief uses the exposure's category
(`UNKNOWN_CATEGORY` when Layer 1 did not set one); the inbound graph's existing LLM fallback
for unknown brands supplies competitors.

### 5. Frontend (Market Radar workspace)

- **Campaign card:** each evidence item shows its platform, and a "Story" badge when
  `is_story`. The evidence viewer opens the saved screenshot (`evidence_frame_url`) and says
  "Story, captured <date>; the original has expired" instead of linking only to the dead URL.
- **Opportunity card:** a label "This brand" (`same_brand`) or "Competitor"; the button reads
  "Build pitch" or "Build counter-campaign". `same_brand` cards are listed first under their
  campaign.
- **Contact row** on the opportunity card: the value (copy button), kind, an "Unverified"
  badge (or "Verified"), a "Source" link that opens `source_url` in a new tab, and a small
  menu: Mark verified, Mark bounced, Mark opted out. A bounced or opted-out contact
  disappears from the card after the request succeeds. No contact: "No contact found yet".
- **Pitch modal:** the frontend has no pitch modal yet (no `/api/pitches` caller), so the
  contact lives on the opportunity card only. When the modal is built, it shows
  "To: <value> (unverified)".
- Every UI change follows the project's design rules and gets the `/impeccable audit`
  afterwards.

### 6. Contract and mocks

`schemas.py` changes (`Exposure.is_story`, `Opportunity.kind`, `Opportunity.contact`,
`BrandContact`, the PATCH body), then `pnpm types`. `contracts/mocks/` gets a story exposure,
a `same_brand` opportunity with an unverified contact and a competitor opportunity without
one. The Radar screens show nothing from the mocks when the backend runs on real data.

### 7. Data for the demo (done in Chrome, not code)

1. Add the CEO's example creators to the watchlist (existing flow).
2. Run the Chrome collection for their stories and posts (Instagram, then TikTok) with the
   neutral account; write the files above and the screenshots.
3. Run the contact scrape for the brands of the detected campaigns; write `brands.json`.
4. Ingest, scan, and `pnpm data:push`.

### 8. Unconfirmed leads and the Instagram reach estimate (added 2026-12-12)

The first real run showed two gaps. Most ads from outside creators carry no paid label: all
11 stories and Andra Gogan's posts were judged `suspected` or `none` by the Chrome session,
so nothing reached the ledger. The "ads only" exports also carry no views or comments for
Instagram photos, so spend, score and budget came out at €0. Emanuel asked to solve both in
#114.

**Unconfirmed leads.** The importers keep the export's `adDecision`, `adReason` and a brand
handle guess on `content_items` (`ad_decision`, `ad_reason`, `ad_brand`). The guess, in
order: a story's `partnerBrand`, then its first mention; a post's first co-author that is not
the creator, then its owner when the owner is not the creator (a collab the brand posted),
then the first `@mention` in the caption. `GET /api/radar/leads` lists, per brand, the
`suspected` items of outside creators (`is_roster = 0`) posted in the last
`campaign_window_days`, that have a brand guess and no `brand_exposures` row. A brand in the
catalog shows its catalog name and category; any other shows its handle. Each lead carries
its evidence (link, reason, story screenshot) and the brand's best contact. Leads are read
only: they never enter the conflict audit, the campaigns, Build or a pitch email, because a
pitch that says "you paid X" for a post with no label could be wrong. The UI labels them "Not
confirmed: no paid label".

**Instagram reach estimate.** The Chrome session exports follower counts to
`data/imports/chrome/profiles/instagram.json` (`[{handle, followers, capturedAt}]`), stored as
`creators.instagram_followers` at ingest. When a paid Instagram item has no views, the Radar
uses `estimated_post_views(followers, is_story)` from `pricing.py`: followers ×
`instagram_reach_rate` (`post: 0.10`, `story: 0.05` in `pricing.yaml`, a rule of thumb for
organic reach). The campaign is flagged `views_estimated`, and the UI shows "~N views
(estimate)". Without a follower count the views stay 0.

## Left to the builder

- How story import plugs into the ingest script (flag or always on).
- Exact wording of `why_now` and of the UI texts, within the meaning above.
- Test fixture contents and file splits.
- PR slicing (one PR is acceptable; the issue's acceptance criteria are the bar).

## Acceptance criteria (from #114)

See https://github.com/Raul932/deal-os/issues/114. The `pytest` criterion covers
`cluster_campaigns` with 1 outside creator, a roster-only cluster that is dropped, and the
`same_brand` opportunity.
