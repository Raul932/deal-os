# Deal Room redesign: design

Issues #123 (backend), #124 (home), #125 (deal page), #126 (offer card), #127 (brief form and run), #128 (client link and PDF).
Plan: `docs/superpowers/plans/2026-12-12-123-deal-room.md`. Mockups: https://claude.ai/artifact/W5mMeLUDT3b51Z1dQeQwht (private until Raul shares them).

## Context

Raul asked (2026-12-12 evening) to make the Deal Room feel authentic and nicer to use, to add a deal history, and to judge the open issues that touch it. He answered four questions: deal history means **both** the list of deals and the activity inside a deal; statuses are **Draft, Sent, Won, Lost**, set by hand; the plan covers **all six steps**; **his agents build all of it**, new screens included (this replaces the "refine only" focus for the Deal Room).

What existed when this was planned (`main` at b2ee85a: all of #117 is merged, PRs #118, #119 and #121):

- `/deal-room` is only `BriefIntake`; a run ends in `router.push('/offers/{id}')`. `backend/app/api/offers.py` has one route, `GET /offers/{offer_id}`. 40 offers are saved and none can be found from the app.
- `OfferEditor` edits live in a reducer and are never saved (`OfferTotals`: "Edited · not saved").
- The offer page does not show the brief. `OfferCreator.concepts`, `OfferCreator.score_parts` and `Offer.share_token` are saved and never shown.
- A base-fee creator gets a CPM slider (Majii: €1,200 fee, slider "€494.44 CPM").
- The brief form has no category field, though the category picks the price multiplier.

## Design

### Data (backend)

- `offers` gains `status TEXT NOT NULL DEFAULT 'draft'`, `edits_json TEXT NOT NULL DEFAULT '{}'`, `updated_at TEXT`, `archived_at TEXT` (in `SCHEMA` and in `ADDED_COLUMNS`, `backend/app/models/db.py`).
- New table `offer_events (id INTEGER PRIMARY KEY, offer_id INTEGER NOT NULL REFERENCES offers(id), at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)`.
- The run's `tier1_json`, `tier2_json`, `excluded_json` are never rewritten. Saved edits are overrides on the editable Tier 1 creators: `{creator_id: {included, cpm_eur | fee_eur}}`. An entry equal to the run's values is dropped, so `{}` means untouched.
- Price of an edited creator: `pricing.offer_price(fee_eur, build.category_factor, build.partner_factor)` for a base-fee creator (`price_build.mode == "premium"`); `pricing.creator_price(median_views_10, cpm_eur)` for a CPM creator whose CPM changed; otherwise the run's `price_eur`. Total: `pricing.offer_total` over the included ones. On save `offers.total_eur` is set to that total.
- The "built" event is never stored: it is computed from `created_at` and the offer, so old offers have it too. Stored kinds: `edited`, `status`, `archived`, `restored`.
- Runs of the same brief fold in the list. Same brief = same `brief_key`: sha256 of `[source, source_campaign_id, brand_key(brand), category, budget_eur, sorted ages, sorted countries, sorted exclusions, sorted folded competitors]`. Archiving or restoring a deal applies to every offer of the organization with its key.

### API

| Route | Does |
|---|---|
| `GET /api/offers?archived=false` | `list[OfferSummary]`, newest id first; live offers folded by `brief_key` (newest is the row, the rest are `earlier_runs`); `archived=true` lists archived ones, not folded |
| `GET /api/offers/{id}` | `Offer`, now with `status`, `edits`, `updated_at`, `archived_at`, `events` |
| `PATCH /api/offers/{id}` | body `OfferPatch {status?, edits?, archived?}`; `edits` replaces the saved edits; returns the `Offer`; 404 outside the org, 422 for an edit on a blocked or unknown creator or of the wrong kind |
| `GET /api/categories` | `list[str]` from `load_categories()` (step E) |
| `GET /api/share/{token}` | `SharedOffer`, no `X-Org-Id` (step F) |

### Screens

1. **Deal Room home** (`/deal-room`): the brief box as a compact strip (2 rows until focused or filled), then **Deals**: status chips with counts (All, Draft, Sent, Won, Lost, Archived), brand search, a table (brand + category + id, status, total against budget with a meter, creators in / blocked, source, built time, row menu: Open, Edit brief and run again, Archive), "N earlier runs" expanding under a row.
2. **Brief and run**: the form gains Category (required select), Objectives and Mandatory messages (chips), Timeline (text). Run progress becomes a timeline with friendly step names and durations, beside the form on wide screens. `/deal-room?from=<id>` opens the form filled from that offer.
3. **Deal page** (`/offers/[id]`): header (brand, category, id, status select, source, built time; actions), **The brief** panel, tier switch, **In the offer** (included creators as cards), **Bench** (editable creators not included, one line each, Add with the budget effect), **Blocked** (one line each, reason, evidence badge), totals with budget meter and Save / Discard / "Back to the run's offer", **Activity**. The card gains match parts, concepts, and a fee slider for base-fee creators; it keeps #117's price build-up.
4. **Client view** (`/share/[token]`, outside the console): light sheet with the included creators (audience, concepts, price), totals, Tier 2 extras, the cooldown line; a Print button; print styles. The deal page's "Copy client link" copies its URL; "Export PDF" opens it with `?print=1`.

### Approaches considered

- **Chosen: a deal is an offer**, extended in place. The 40 saved offers become the history at once; one new table.
- A `deals` entity above offers (versions under a deal): cleaner for re-runs, but every screen and the Radar's offer builder change. Too heavy.
- Browser-only history and edits: no backend, but it would not show the saved offers or follow the data between laptops.

### Left out on purpose

Post-Campaign Proof tab (`api/proof.py` is a stub returning a fixture); per-brand pitch button (Script-to-Sponsors); the quoted snippet text on concepts (the offer stores only its id); changes to matching or selection; comments, email sending, concurrent editing; an unsaved-changes guard on navigation.

## Open issues that touch the Deal Room

| Issue | Verdict |
|---|---|
| #44 concepts on cards | Include (Part D) |
| #44 share view, PDF | Include (Part F) |
| #44 Proof tab, per-brand pitch button | Leave out |
| #90 category required, fee slider | Include (Parts E and D) |
| #117 (PRs #118, #119, #121) | Merged. Parts C and D build on its `OfferCreatorCard` and price build-up |
| #48 empty states, skeletons | Deal Room part only, inside Parts B and C |
| #12, #13, #19 | Built; close after the real-data check (Final task, with Raul's OK) |
| #14, #22 | Not changes; their checks are this plan's verification |

