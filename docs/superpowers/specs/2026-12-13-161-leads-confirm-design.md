# #161 Radar R4: unconfirmed leads a rep can act on (design)

Issue: #161. Plan: `docs/plan/radar-improvements.md`, "Other improvements" 3 and 4.
Branch `fe/161-leads-confirm`, based on `fe/158-radar-real-numbers` (PR #186).

## Problem

`GET /api/radar/leads` (`backend/app/services/radar_leads.py`) lists suspected ads of
watchlist creators per brand. The list is read only. A rep cannot:

1. confirm a lead, so it never reaches the ledger or a campaign;
2. dismiss a wrong lead, so it stays on the feed;
3. read a story series as one item: Alina Ceușan's 4 @tasihomestudio stories of 11 Dec show
   as 4 rows;
4. see the brand name for a handle: `tasihomestudio` shows as `@tasihomestudio`, but
   `brands.json` already says its brand is "Tasi Home Studio".

## Approach

### Brand for a lead handle (one resolver)

New `lead_brand(conn, org_id, handle) -> LeadBrand(name, category, in_catalog)` in
`radar_leads.py`, used by the list and by "Confirm", so the lead and the campaign carry the
same brand:

1. `find_sponsor(handle)` finds a catalog entry: its catalog name and category.
2. Else a `brand_contacts` row lists the handle in `handles_json`: `find_sponsor` on that
   row's brand. A catalog match gives the catalog name and category. Without one, the
   contact's brand name ("Tasi Home Studio"), category `None`.
3. Else `@handle` for display, as today. The ledger stores the bare handle, as Layer 1 does
   for an unknown brand.

On today's data no lead handle maps to a catalog brand. The contact names (Tasi Home Studio,
Fratelli, Dr. Max, Pinko, Metapic, Legacy Med, Gabor Privé) show. Unit tests cover the
catalog path.

### Story series

In `list_leads`, inside a brand group, stories of the same creator on the same local day
(`local_day`) are one `LeadEvidence` row. Posts stay one row each. The row keeps the first
story's URL, reason and screenshot and gets:

- `content_item_ids: list[int]`: every item in the row (one for a post);
- `last_posted_at: datetime | None`: the last story's time; `None` for a single item.

### Confirm

`POST /api/radar/leads/confirm`, body `LeadConfirmRequest {content_item_ids: list[int]
(1..200), note: str | None (max 500)}`, response 204. For each item it upserts one
`brand_exposures` row: `exposure_type 'paid_ad'`, `detector 'rep'`, brand and category from
`lead_brand` (category `uncategorized` when unknown, as Layer 1), `in_catalog` from the
resolver, `matched_text` = the note, or "Confirmed by a rep" without one,
`confidence 1.0`, `evidence_url` = the item URL, `evidence_frame_path` = the saved
screenshot when there is one, `posted_at` = the item's. The upsert is on the existing
unique index `(content_item_id, brand, detector)`, so a second confirm is harmless.

All ids must be current leads of the org (suspected, outside creator, not dismissed, no
`paid_ad` row). Otherwise 404 and nothing is written.

The lead then drops out of `LEADS_SQL` (it has a `paid_ad` row). `load_paid_posts` reads
every detector, so the next scan clusters it. `campaign_min_creators` is 1 and the creator
is outside the roster, so one confirmed lead makes a campaign. `graphs/radar.py` needs no
change. Layer 1 prunes only its own detector, so a re-detect never removes a `rep` row.

### Dismiss

`POST /api/radar/leads/dismiss`, body `LeadDismissRequest {content_item_ids}`, response 204,
the same 404 rule. New table `lead_dismissals (org_id, content_item_id, dismissed_at,
UNIQUE (org_id, content_item_id))`; `LEADS_SQL` adds `NOT EXISTS` on it. A new suspected
item for the same brand shows as a lead again.

## Data and API changes

- `db.py`: table `lead_dismissals` in `SCHEMA` (`TABLES` is a fixed core list that `test_db.py` pins, so it stays as it is, like `brand_contacts`).
- `schemas.py`: `LeadEvidence.content_item_ids`, `LeadEvidence.last_posted_at`, new
  `LeadConfirmRequest`, `LeadDismissRequest`.
- `api/radar.py`: the two routes; the leads docstring loses "Read only".
- `pnpm types`: `contracts/openapi.json`, `frontend/lib/types.ts`;
  `contracts/mocks/radar_leads.json` gets the new fields and one series row.

## UI

`LeadCard` (`frontend/components/radar/`):

- A series row: "Alina Ceusan · Instagram · Story series · 4 stories", the time range
  (local time, "23:02–23:31"), "Open first story", "Screenshot".
- New client component `LeadActions`, like `ProspectActions`. "Confirm as paid" (primary)
  opens a dialog with an optional note: "Adds N items to the ledger as paid ads by
  {brand}. The next scan groups them into a campaign." "Dismiss" (outline) hides the lead.
  Both send every `content_item_ids` of the card, then `router.refresh()`. They use 44 px
  targets, `aria-label`s that name the brand, double-send guards and an error under the
  buttons.
- The "unconfirmed" notice stays. The card comment "Read only" goes.

## Rejected

- **Confirm or dismiss per evidence row.** Fewer clicks per lead is the demo need. A wrong
  row in a lead is rare on real data. The API takes ids, so a per-row button can come
  later.
- **Storing a dismissal in `content_items.ad_decision`.** The Chrome re-import overwrites
  that column (`content.py` upsert), so the lead would come back.
- **Confirm runs the scan.** A scan is an LLM call per campaign. The AC says "after the next
  scan", and the feed has a Scan button.
- **A new `confirmed_by` user column.** There are no user accounts. `detector 'rep'` is the
  source.

## Assumptions

- The rep's note is optional; the ledger gets the default text without one.
- A series is stories only. Two posts of one brand on one day stay two rows.
- The brand of a contact not in the catalog goes to the ledger by its contact name. A later
  Layer 1 row for the same account stores the handle and clusters on its own. Rare: these
  items have no paid label.

## Real-data check

The DB copy and `imports/`, `media/frames`, `cache/` go to the scratchpad `161/`, with
`DATA_DIR` set to it. The @tasihomestudio stories (11 Dec) are inside the 90-day window on
13 Dec, so no fixed "today" is needed. A backend runs on :8161 and a frontend on :3161. In
the UI: Tasi Home Studio shows one series row; Confirm with a note; Scan; a "Tasi Home
Studio" campaign shows. Dismiss "Metapic"; after a reload it is gone.
