# R5 (#162) · Catalog suggestions from the Chrome files: design

Issue: #162. Why: `docs/plan/radar-improvements.md`, "Other improvements" 4 and 5.
Base: `fe/158-radar-real-numbers` (PR #186).

## Problem

On real data (org 1), 15 of the 30 stored Radar campaigns show a raw Instagram handle as
their brand (`getsmileprovide`, `camileandstone`, `yslbeauty`, `larocheposay`...) with the
category `uncategorized`. These brands are not in `sponsor_catalog`, so Layer 1 stores the
tagged account (`detect_unknown_brand`) and `score_opportunities` makes no competitor cards
for them. The overnight Chrome run already researched most of them:
`data/imports/chrome/contacts/competitors_suggested.json` (164 rows today:
`{brand, category | null, competitors[], reason, suggestedAt}`) and `brands.json` (brand to
handles, already imported into `brand_contacts.handles_json`). Nothing reads the suggestions
file.

Real-data check (DB copy, 2026-12-13): 14 of the 15 handles map to a suggestion, 13 through
`brand_contacts` handles (`getsmileprovide` to Smile Provide) and `larocheposay` through
`brand_key` (La Roche-Posay). Only `feetzandco` has no suggestion: it needs the model.

## Approach

1. **Table `catalog_suggestions`** (org_id, brand, category NULL, competitors_json,
   name_variants_json, reason, source `chrome` | `model`, suggested_at, status `pending` |
   `approved` | `dismissed`, UNIQUE (org_id, brand)). A re-import updates the content of a
   pending row and never changes a status, so a dismissed suggestion stays dismissed (the
   same rule as `brand_contacts`).
2. **Import** (`services/catalog_suggestions.py`, `import_suggestions_file`): each valid row
   becomes a suggestion. Name variants = the brand + every handle that `brand_contacts` holds
   for that brand (matched by `brand_key`). A category outside `categories.yaml` is stored as
   NULL. A bad row is skipped with a warning. Brands already in the catalog are imported but
   not listed.
3. **Model suggestions for campaign brands.** A new last scan step `suggest_sponsors` (only
   when the scan saves) imports the file, then, for each saved campaign brand with no catalog
   entry and no suggestion row in any status that covers it, calls the existing
   `orgs.suggest_sponsor(handle, client=llm)` (Pydantic-validated, one retry, cached by
   `call_llm`). Its display brand is the first name variant that is not handle-shaped
   (`[a-z0-9._]+`), else the handle; the handle is always a name variant. An `LlmError` for
   one brand is skipped and counted in the step detail; the scan does not fail.
   "Covers" = the handle folds to a name variant of the suggestion, or has the same
   `brand_key` as its brand.
4. **Approve** = `add_sponsor` with the suggestion's (or the rep's edited) brand and category,
   its competitors and name variants, then `redetect_org` (as every catalog write). Layer 1
   then matches `@getsmileprovide` to the variant `getsmileprovide`, so the ledger row
   becomes `Smile Provide` with its category, and the next scan makes a catalog campaign with
   competitor cards. Variants that another catalog entry already claims are dropped
   (`sponsor_clash`); a brand clash is 409.
5. **Safety net for AC 2:** `load_paid_posts` names each post by `find_sponsor(raw).brand`
   when the catalog matches the raw ledger brand, so a handle row from any detector shows
   the catalog name even before a re-detection.

## API (`backend/app/api/sponsors.py`, schemas in `models/schemas.py`)

- `CatalogSuggestion {id, brand, category: str | None, competitors, name_variants,
  reason: str | None, source: "chrome" | "model", suggested_at, campaign_brand: str | None}`.
  `campaign_brand` is the current campaign brand (handle) the suggestion covers, computed on
  read.
- `GET /api/sponsors/suggestions` → pending suggestions whose brand is not in the catalog:
  the ones with a `campaign_brand` first, then by brand.
- `POST /api/sponsors/suggestions/{id}/approve` body `SuggestionApproval {brand?: str,
  category?: str}` → 201 `Sponsor`. 422 when no category (the suggestion has none and the
  body gives none) or the category is unknown; 404 when not pending in the org; 409 on a
  brand clash.
- `POST /api/sponsors/suggestions/{id}/dismiss` → 204.
- `pnpm types`; mocks `contracts/mocks/catalog_suggestions.json`.

## UI (Setup page, `frontend/components/setup/`)

A "Suggested sponsors" section above "Sponsors" (`SponsorSuggestions.tsx`, server component,
own Suspense, reads the suggestions and `/api/categories`). Each row: brand, category (or
"No category"), the first competitors (`competitorLine`), the reason, a source label ("Chrome
research" or "Model suggestion") and, when set, "Radar campaign @handle". The rows with a
Radar campaign show first; the others stay behind a "Show N more" disclosure (164 rows is too
long). Each row is a client component, `SuggestionRow.tsx`: "Approve" opens an inline form with
the brand (editable, so a model guess or a handle can be fixed) and a category select
(required when empty), then "Add to catalog"; "Dismiss". Both buttons 44 px, keyboard
reachable, a spinner while the request runs (approval re-detects the ledger: seconds), the
error text on failure, `router.refresh()` on success. Same styles as `AddSponsor`/`SponsorList`
(`ROW`, `INPUT`, `LABEL`).

## Rejected

- **Read the file on every GET, no table:** dismiss needs a stored status, and model
  suggestions need a place to live.
- **Auto-approve:** the issue says a rep approves; scraped competitor lists are unverified.
- **Model call on GET or on page load:** a page view must not cost LLM calls; the scan already
  holds an LLM client.
- **Rename ledger rows directly on approve:** `redetect_org` already does it from the catalog,
  for every detector-1 row, and keeps one code path.
- **Change the `expand_competitors` prompt to return a display name:** it is shared with the
  Setup and inbound flows; the editable brand in the approve form covers it.

## Assumptions

- Org 1 is the target org; the file has no org, so the import goes to the org being scanned.
- A suggestion for a brand already in the catalog is not shown (no merge of competitors).
- The `brand_contacts` table is the source of handles (it is imported from `brands.json`).

## Risks

- #182 (`fe/182-roster-sponsors`, not merged) changes `GET /api/sponsors` and
  `SponsorList.tsx`. An approved suggestion is a user action, so it must count as
  "added by user" once #182 lands; the review pipeline resolves the overlap.
- A short brand name as a Layer 1 word term (`HONOR`) can match unrelated text. This is the
  catalog's existing behaviour; the rep sees the name before approving.
