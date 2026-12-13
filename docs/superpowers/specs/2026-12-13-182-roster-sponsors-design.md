# #182 · Setup sponsor catalog shows only the roster's sponsors: design

## Why

The Setup sponsor list shows every catalog brand: about 100 market brands from
`backend/seed/brands.csv` plus the few the user added. The list must show only the roster's
sponsors. Script-to-Sponsors and Market Radar must keep proposing market brands.

## What we found

- Real data (Global Records Group): 105 catalog brands, 54 with a roster `paid_ad`.
- 6 catalog brands are not in `brands.csv` (Aqua Carpatica, Borotalco, Cristim Lactate,
  FOREO, Huawei, Persil). The user added them, so they stay visible.
- Market Radar (`graphs/radar.py`, `services/radar_leads.py`), the ledger
  (`services/ledger.py`, `services/detection.py`), cooldowns (`services/creators.py`) and
  Script-to-Sponsors (`graphs/production.py` through `orgs.list_sponsors`) read
  `sponsor_catalog` directly. Deal Room conflicts read `brand_exposures.in_catalog`.
  No catalog row is removed, so none of these change.
- Two other screens call `GET /api/sponsors` for catalog lookups: the brief form
  (`BriefIntake.tsx`, `BriefIntakeFromOffer.tsx`) and the Vault (`VaultView.tsx`).
- A catalog brand and its ledger rows share the exact brand string (`b.brand = s.brand`):
  on real data no `in_catalog` paid row misses the join.

## Goals

- Setup lists roster sponsors only, each with its number of roster paid posts.
- A new roster paid exposure for a market brand makes it a roster sponsor, with no
  extra step.
- A brand added on Setup (form or CSV import) is a roster sponsor with no exposure.
- Script-to-Sponsors, Market Radar, the brief form, the Vault and Deal Room conflicts work
  as before.

## Non-goals

- No change to what the ledger stores or how it matches brands.
- No new "market brands" screen.
- Delete on Setup keeps its current behaviour (it removes the catalog row).

## Approaches

- **A. Compute on read (chosen by Emanuel).** One stored column,
  `sponsor_catalog.added_by_user`. A row is a roster sponsor when `added_by_user = 1` or
  the ledger has a `paid_ad` for its brand by a roster creator of the org. The same query
  gives the paid-post count. Promotion is automatic. It is always correct when a creator
  joins or leaves the roster.
- **B. Stored `is_roster_sponsor` flag.** Every ledger write path (text, video detection,
  URL Analyzer) sets it. Cheaper reads, but it goes stale when a path is missed or a
  creator leaves the roster. Rejected.

## Design

### Data

- `sponsor_catalog.added_by_user INTEGER NOT NULL DEFAULT 0`, in the `CREATE TABLE` and in
  `ADDED_COLUMNS`.
- One-time backfill, run only when the column is added to an existing database: set
  `added_by_user = 1` on every row whose brand is not in `backend/seed/brands.csv`.
  The 6 hand-added brands above keep their place. This runs on both laptops through the
  normal `create_tables`.

### Writes

- `add_sponsor(..., by_user: bool)`. The API (`POST /api/sponsors`) and the CSV import
  route (`POST /api/sponsors/import`) pass `True`. `scripts/seed_org.py` passes `False`.
  An update never clears the mark: `added_by_user = MAX(added_by_user, ?)`. A user who
  adds a brand that is already a market brand promotes it.
- `import_sponsors_csv(..., by_user: bool)` passes the value through.

### Reads

- `Sponsor` (response model) gets two fields: `is_roster_sponsor: bool` and
  `roster_paid_posts: int` (count of `paid_ad` rows by the org's roster creators for that
  brand). Every reader gets them; internal callers ignore them.
- `list_sponsors(conn, org_id, *, roster_only: bool = False)`. The default stays "all", so
  Script-to-Sponsors keeps every brand.
- `GET /api/sponsors?include_market=false` (default). `include_market=true` returns every
  brand. The route calls `list_sponsors(..., roster_only=not include_market)`.
- `setup_status.sponsors_count` counts roster sponsors, to match the list.

### Frontend

- `SponsorList.tsx` keeps calling `GET /api/sponsors` (roster only) and shows
  "N paid posts" on each row (or "Added by hand" at 0).
- `BriefIntake.tsx`, `BriefIntakeFromOffer.tsx` and `VaultView.tsx` pass
  `include_market=true`.
- `pnpm types` regenerates `contracts/openapi.json` and `frontend/lib/types.ts`;
  `contracts/mocks/` sponsor fixtures get the two new fields.

### Open question in the issue

A brand that the Live URL Analyzer finds in a roster creator's paid post becomes a roster
sponsor automatically. The analyzer writes the ledger only for roster creators, and
approach A reads the ledger. No confirmation step.

## Constraints

- `schemas.py` and `contracts/` are shared files: tell Raul before the PR.
- Tests are scoped runs only (`CLAUDE.md` → Rules).

## Known limits

- Renaming a sponsor on Setup does not relink old ledger rows, which keep the old brand
  string. A renamed brand with no new paid post can drop off the list unless the user
  added it. This was already true for cooldowns; out of scope.

## Left to the builder

- Exact SQL shape (subquery or `LEFT JOIN ... GROUP BY`).
- Where the backfill helper sits in `db.py`, and how it finds `brands.csv`.
- Row copy wording on Setup.
