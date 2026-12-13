# #166 Radar R9: feed order and noise (design)

Issue: #166. Base: PR #186 (`fe/158-radar-real-numbers`, weighted score with `score_parts`).

## Problem

The Radar feed lists campaigns by `last_seen DESC` (`list_campaigns` in
`backend/app/services/radar.py`). The rep sees the newest campaign first, not the best one.
On real data (org 1, 29 current campaigns) the first card today is FOREO (best score 0.07).
The highest-score campaign, L'Oreal (0.46), is in position 24. Fourteen small-brand campaigns
from one creator (Liliana Buzduga, scores 0.0005 to 0.0034) sit among the strong ones. An old
Tefal campaign (last post 2026-10-19) has the same weight as this week's campaigns.

The card also does not say when the campaign brand is a catalog partner (only the competitor
opportunity shows `partnerWarning`). Roster creators in a mixed cluster are marked only by
" · Roster" in muted text after the view count.

## Acceptance criteria (from the issue)

- AC 1: The first card on real data is the highest-score campaign.
- AC 2: Campaigns older than 30 days are collapsed under "Earlier".
- AC 3 (What to build, item 2): brands we already work with (catalog partner) and roster
  creators in mixed clusters are marked.

## Approach

### The campaign's R1 score

A campaign has no score of its own. Its opportunities have the R1 score (#158). The
campaign's score is **the best score of its opportunities** (`MAX(o.score)`). This is the
score of the best pitch the rep can make from the card, and the card already lists its
opportunities best score first. A campaign with no opportunity ranks after all scored ones.

Rejected: a new campaign-level weighted score from `score_parts`. It duplicates the R1
formula and needs a scan migration. Rejected: the sum or mean of the opportunity scores.
A sum rewards brands with long competitor lists, and a mean punishes them.

### Order (backend)

`list_campaigns` orders by best opportunity score DESC (no opportunity last), then
`last_seen DESC`, then `id`. One SQL query with a correlated `MAX(score)` subquery on
`opportunities` (same org). The `/api/radar/campaigns` route needs no change. The frontend
keeps the backend order (`groupOpportunities` maps over `campaigns` in order).

The order is on the server, so every client of the endpoint gets the same feed. The
frontend does not sort again.

### "Earlier" (frontend)

A pure helper `splitByAge(groups, today)` in `frontend/lib/radar.ts` returns
`{ recent, earlier }`. A campaign is "earlier" when `last_seen` is more than 30 days before
`today` (UTC dates; exactly 30 days is still recent). Both lists keep the backend order.

`RadarFeed` renders `recent` in the grid as today. When `earlier` is not empty, it renders
a native `<details>` (closed by default) after the grid, with the summary
"Earlier (N)" and the line "Last post more than 30 days ago." The pattern is the same as
`production/SceneList.tsx`: `min-h-11` summary, chevron, focus ring, keyboard access
from the browser. When every campaign is earlier, the grid shows
"No campaigns in the last 30 days." above the "Earlier" section.

`today` is `new Date()` in the server component, after `await io()`.

### Partner mark

`Campaign` gets `brand_is_partner: bool = False`, computed at read time in
`_campaign_from_row` from the org's sponsor catalog (`match_sponsor`, the same match the scan
uses; the catalog is read once per `list_campaigns` call). It is true when the matched
catalog row has `is_ecosystem_partner`. Read time, not scan time, so a catalog change shows
without a re-scan and there is no DB migration.

`CampaignCard` shows a "Catalog partner" pill next to the brand name (visible text, no
ARIA label on a plain span). The competitor `partnerWarning` stays as it is.

Rejected: set `campaign_brand_is_partner` on the `same_brand` opportunity. A campaign with
no opportunity would lose the mark, and the stored rows would need a re-scan.

### Roster mark in mixed clusters

In `CampaignCard`:
- A roster creator gets a "Roster" pill (the same pill style as "Story"), in place of the
  " · Roster" text.
- Roster creators are listed first.
- When the campaign has roster and outside creators, the header line adds
  "· N roster creator(s)", so the rep sees the mix before the creator list.

Real data: Garnier (2 of 3), L'Oreal (1 of 2), Tefal id 4 (1 of 2).

## Data and API changes

- `backend/app/models/schemas.py`: `Campaign.brand_is_partner: bool = False`.
- `backend/app/services/orgs.py`: `catalog_sponsors(conn, org_id)` (catalog in id order,
  the order `match_sponsor` breaks clashes by); `find_sponsor` uses it.
- `frontend/lib/radar.ts`: `splitByAge` and `rosterNote` (the header text for a mixed cluster).
- `contracts/openapi.json`, `frontend/lib/types.ts`: regenerated with `pnpm types`.
- `contracts/mocks/campaigns.json`: add `"brand_is_partner": false`.
- No DB change. No new endpoint. The `/api/radar/campaigns` order changes.

## Assumptions

- "The R1 score" of a campaign is its best opportunity score.
- "Older than 30 days" is measured from today's date to `last_seen`, not to `first_seen`.
  Today (2026-12-13) only Tefal id 4 (2026-10-19) is earlier. Tefal id 5 (2026-11-16) is
  27 days old and stays in the main list.
- "Brands we already work with" means `sponsor_catalog.is_ecosystem_partner`. No current
  campaign for org 1 has a partner brand today. Tests cover the mark.
- The Liliana Buzduga "noise" is left to the order. No extra filter (out of the issue's
  criteria). Note from the build: the counts above are the stored scores before #186's scan.
  After `scripts.cluster_campaigns --save` with #158's weighted score, her campaigns score
  0.43 to 0.69 and sit in the middle of the feed, not at the bottom. The first card is
  Aqua Carpatica (0.78), then Garnier (0.78). A follow-up issue can weigh down
  single-creator, small-brand campaigns if the rep wants them lower.

## Risks

- The age cut uses the wall clock. If the demo data gets old, more campaigns move under
  "Earlier". That is the intended behavior.
- Campaigns with equal best scores (Burger King and Pepsi, 0.0674) use recency, then id.
