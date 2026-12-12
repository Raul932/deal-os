# #20 · Audience on cards and profiles, PDF drop and Tier 2 — design

Issue: #20 (Phase 2c, Dev 2). Plan: `docs/plan/implementation-plan.md` → Phase 2c — Dev 2.

## Intent

The Deal Room has to sell on audience, not only on views: a brand asks "who watches this
creator?" and the console must answer on the creator list, the profile and the offer. The
offer also has to show the group's upsell, Tier 2 (Tier 1 plus Vault slots and owned
events), with totals that still match the backend to the cent. Briefs often arrive as PDFs,
so the intake takes a dropped PDF as well as pasted text.

## Goals

- `CreatorCard` (Creators list) and `OfferCreatorCard` (offer) show audience chips from
  real data; a Verified audience badge only when the audience is verified; an estimate
  shows its confidence.
- The creator profile has an audience section: age bands, countries, language mix,
  sentiment; an estimate is labelled as such, with its confidence.
- Dropping (or choosing) a PDF on the brief intake fills the same form as pasted text.
- A Tier 1 / Tier 2 toggle on the offer. Tier 2 = the Tier 1 creators (same live edits) plus
  slot cards (production, scene, integration level, price, preview thumbnail) and owned
  event cards. Both totals equal the backend's to the cent; switching recomputes on the
  client.

## Non-goals

- Official vs estimated side by side and Connect YouTube: #42. The profile shows the
  verified audience when there is one, else the estimate.
- Toggling or repricing Tier 2 slots and events: they are read-only here.
- Generating previews (#31). A slot with no preview shows a placeholder.
- Share view and print stylesheet (Phase 5).

## Anti-goals

- A chip or total computed from fixture data and shown as real.
- Tier 2 totals that drift from the backend by a cent.
- Any LLM or ad hoc arithmetic on euros outside `lib/pricing.ts` / `lib/offer-state.ts`.

## Approaches (for the creator-card data)

`CreatorSummary` carried only `audience_source`: no shares, no confidence.

- **A (picked):** add `audience: Audience | None` to `CreatorSummary` (verified if present,
  else the estimate), built by the existing `parse_audience`. Emanuel makes this backend
  change himself in this PR, with Raul informed in person (shared file
  `backend/app/models/schemas.py`), then `pnpm types`.
- B: list card shows only a source badge; chips only on offer cards. Rejected: misses the
  acceptance criteria.
- C: fetch every profile from the list. Rejected: one request per card.

## Design

**Backend (small, in this PR).** `schemas.CreatorSummary` gains `audience: Audience | None =
None`. `services/creators.creator_summary` sets it to `parse_audience(verified, "verified")
or parse_audience(estimated, "estimated")`. A test in `backend/tests/test_creators_api.py`
covers verified-wins, estimate-only and none. `contracts/mocks/creators.json` gets an
`audience` per creator matching its `audience_source`. `pnpm types` regenerates
`contracts/openapi.json` and `frontend/lib/types.ts`.

**Audience rules (`frontend/lib/audience.ts`, pure and tested).**

- `audienceChips(a)`: the top age band ("18–24 · 48%") and the top country ("RO 82%"); two
  chips at most, empty shares give no chip.
- `confidenceLabel(c)`: High ≥ 0.7, Medium ≥ 0.4, else Low; null → no label.
- `sourceBadge(a)`: verified via oauth → "Verified audience"; via import → "Verified
  (imported)"; estimate → "Estimated · {level} confidence".
- Percent formatting rounds to whole percent; shares are sorted descending.

**`AudienceChips` component.** Badge plus chips, used by `CreatorCard` (below the metrics)
and `OfferCreatorCard` (below the views line). No audience → nothing rendered on the card.

**Profile `AudienceSection`.** A section in `CreatorProfileView`: heading with the source
badge; age bands as horizontal share bars in fixed band order (13–17 … 35+); top countries
and language mix as share lists; sentiment as a −1…1 word (Negative / Mixed / Positive) with
the number. No audience → "No audience data yet" empty state.

**PDF drop on `BriefIntake`.** The brief textarea becomes a drop target, with a "Choose
PDF" button beside Parse (hidden file input, `accept="application/pdf"`). A dropped or
chosen PDF parses at once, sending the file plus any pasted text in the same multipart
body. Client checks before upload: PDF type and ≤ 10 MB, with the backend's own wording.
Server 413 / 415 / 422 map to messages in `briefErrorMessage`. The file name shows while
parsing. The result fills the same form via `formFromParse`.

**Tier toggle and Tier 2 (`OfferEditor`, `lib/offer-state.ts`).**

- A two-option segmented control (Tier 1 · Tier 2) above the grid; local state, Tier 1 by
  default.
- `tier2ExtrasCents(offer)` = `offerTotalCents` over `tier2.slots[].value_eur` and
  `tier2.internal_assets[].price_eur`. `totals(offer, state, tier)` adds it on Tier 2, so
  creator edits move both totals. Unedited, Tier 1 = `tier1.total_eur` and Tier 2 =
  `tier2.total_eur` to the cent (tested on the mock offer).
- Tier 2 shows the same creator cards, then "Vault slots" (`Tier2SlotCard`: production
  title and type, scene number and heading, integration level, price, thumbnail from the
  first preview with a "Concept preview" label, else a placeholder) and "Owned events"
  (`InternalAssetCard`: name, description, price). With neither: "No Vault slots or owned
  events fit this brief's Tier 2 budget".
- `OfferTotals` names the tier it totals.

## Constraints

- Real data: the local DB has no audience yet. Run `uv run python -m scripts.audience
  --roster --watchlist` (laptop, not cloud) or `pnpm data:pull` before the live checks.
- Apple HIG + `/impeccable audit` after the UI changes (team rule).
- `pnpm check` green; `pnpm types` output committed.

## Left to the builder

Exact spacing and colours (follow existing cards and `LEDGER_TONE`), chip icon choice,
copy polish.
