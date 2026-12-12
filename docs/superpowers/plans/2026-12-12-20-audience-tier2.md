# #20 Audience on cards and profiles, PDF drop and Tier 2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Creator cards, offer cards and the creator profile show the real audience; the brief intake takes a PDF; the offer switches between Tier 1 and Tier 2 with totals equal to the backend's to the cent.

**Architecture:** `CreatorSummary` gains `audience` (verified, else estimate) so the list cards have data. Pure rules live in `frontend/lib/audience.ts` and `frontend/lib/offer-state.ts`; components (`AudienceChips`, `AudienceSection`, `Tier2SlotCard`, `InternalAssetCard`, `TierSwitch`) only render them. The PDF path reuses the existing multipart `POST /api/briefs/parse`.

**Tech Stack:** FastAPI + Pydantic v2 + pytest (one backend change), Next.js 16 App Router, React 19, Tailwind 4, shadcn, lucide-react, openapi-fetch, Vitest + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-20-audience-tier2-design.md`

**Branch:** `fe/20-audience-tier2` from fresh `origin/main` (`git fetch && git switch -c fe/20-audience-tier2 origin/main`). Commit the spec and this plan first.

## Global Constraints

- Backend files touched: `backend/app/models/schemas.py` (shared; Raul informed in person by Emanuel), `backend/app/services/creators.py`, `backend/tests/test_creators_api.py`. Nothing else in `backend/`.
- Generated files (`contracts/openapi.json`, `frontend/lib/types.ts`) only via `pnpm types`, committed in the same PR.
- Money is integer cents on the client; sums go through `offerTotalCents` / `toCents` from `lib/pricing.ts`. `pricing.ts` itself does not change.
- Copy, exact: "Verified audience", "Verified (imported)", "Estimated · High confidence" / "Medium" / "Low", "No audience data yet", "Concept preview", "No preview yet", "No Vault slots or owned events fit this brief's Tier 2 budget", "Choose PDF", "Upload a PDF", "The PDF is over 10 MB".
- Confidence levels: High ≥ 0.7, Medium ≥ 0.4, else Low.
- Age bands in fixed order: `13-17`, `18-24`, `25-34`, `35+`; displayed with an en dash ("18–24").
- Read `frontend/AGENTS.md` before Next-specific code. Tap targets ≥ 44 px (`min-h-11`), as the existing components do.
- After the UI tasks: run `/impeccable audit` on the touched screens and fix what it flags (team rule).
- `pnpm check` green before the PR. No agent code review; the pipeline reviews and merges.

## Review Focus

- An audience with empty `age_band_shares` or `country_shares` (verified via import has `language_mix: {}`): no empty chip, no "NaN%", the profile list for that dimension says "—". Tests in Task 2 and Task 3.
- A verified audience whose `confidence` is null: no confidence text, badge still shows. Test in Task 2.
- A dropped file that is not a PDF (e.g. `.docx`) or over 10 MB: rejected on the client with the backend's wording, nothing uploaded. Test in Task 4.
- Toggling a creator off, then switching to Tier 2: Tier 2 total drops by the same cents as Tier 1. Test in Task 5.
- An offer whose Tier 2 has no slots and no events: Tier 2 still renders the creators and the empty note; total equals Tier 1. Test in Task 5.

---

### Task 1: `CreatorSummary.audience` in the backend, mocks and types

**Files:**
- Modify: `backend/app/models/schemas.py` (`CreatorSummary`)
- Modify: `backend/app/services/creators.py` (`creator_summary`)
- Modify: `contracts/mocks/creators.json`, `contracts/mocks/creator_profile.json` (its `creator` object)
- Test: `backend/tests/test_creators_api.py`
- Regenerated: `contracts/openapi.json`, `frontend/lib/types.ts`

**Interfaces:**
- Produces: `CreatorSummary.audience: Audience | None = None` (TS: `components["schemas"]["CreatorSummary"]["audience"]`). Verified wins over the estimate.

- [x] **Step 1: Write the failing tests** next to `test_profile_shows_estimated_audience`:

```python
def test_summary_audience_is_the_estimate(client, world, conn) -> None:
    store_estimate(conn, world.selly, ESTIMATE)  # module-level Audience, confidence=0.6
    rows = client.get("/api/creators", headers=_h(world.org_a)).json()
    selly = next(r for r in rows if r["id"] == world.selly)
    assert selly["audience"]["source"] == "estimated"
    assert selly["audience"]["confidence"] == 0.6

def test_summary_audience_prefers_verified(client, world, conn) -> None:
    store_estimate(conn, world.selly, ESTIMATE)
    save_verified_audience(conn, world.selly, VERIFIED)  # source="verified", verified_via="oauth"
    conn.commit()
    rows = client.get("/api/creators", headers=_h(world.org_a)).json()
    selly = next(r for r in rows if r["id"] == world.selly)
    assert selly["audience"]["source"] == "verified"
    assert selly["audience"]["verified_via"] == "oauth"

def test_summary_audience_is_none_without_data(client, world) -> None:
    rows = client.get("/api/creators", headers=_h(world.org_a)).json()
    assert next(r for r in rows if r["id"] == world.watcher)["audience"] is None
```

Move the `Audience(...)` from `test_profile_shows_estimated_audience` to a module constant `ESTIMATE` and reuse it there.

- [x] **Step 2: Run** `uv run pytest tests/test_creators_api.py -k summary_audience` in `backend/`. Expected: FAIL with `KeyError: 'audience'`.
- [x] **Step 3: Implement.** Add `audience: Audience | None = None` to `CreatorSummary` after `audience_source` (move the `Audience` class above `CreatorSummary` if needed for ordering). In `creator_summary` set `audience=parse_audience(row["verified_audience_json"], "verified") or parse_audience(row["estimated_audience_json"], "estimated")` (the query already selects `c.*`).
- [x] **Step 4: Run** `uv run pytest tests/test_creators_api.py` → PASS.
- [x] **Step 5: Mocks.** In `contracts/mocks/creators.json` give each creator an `audience` that matches its `audience_source` (null source → `null`; `"verified"` → a verified audience with `verified_via: "oauth"` and `confidence: null`; `"estimated"` → an estimate with a `confidence`, one of them ≥ 0.7, one 0.4–0.7). Add the same field to the `creator` object in `creator_profile.json` (equal to its `verified_audience`).
- [x] **Step 6: Run** `pnpm types`, then `pnpm check:be`. Expected: contract test passes against the new mocks; types regenerated.
- [x] **Step 7: Commit** `Creator summaries carry their audience (#20)`, by path: the six files above plus the two generated ones.

### Task 2: Audience rules and `AudienceChips` on both creator cards

**Files:**
- Create: `frontend/lib/audience.ts`, `frontend/lib/audience.test.ts`
- Create: `frontend/components/AudienceChips.tsx`, `frontend/components/AudienceChips.test.tsx`
- Modify: `frontend/components/CreatorCard.tsx` (+ test), `frontend/components/OfferCreatorCard.tsx` (+ test)

**Interfaces:**
- Consumes: `Audience` type = `components["schemas"]["Audience"]`.
- Produces (in `lib/audience.ts`):
  - `type Audience`
  - `AGE_BANDS: readonly ["13-17","18-24","25-34","35+"]`
  - `formatShare(share: number): string` → `"48%"` (whole percent, `Math.round(share*100)`)
  - `bandLabel(band: string): string` → `"18–24"` (hyphen to en dash)
  - `sortedShares(shares: Record<string, number> | null | undefined): [string, number][]` → descending by share, ties by key; empty/null → `[]`
  - `audienceChips(a: Audience): string[]` → up to 2: `"18–24 · 48%"` (top band), `"RO 82%"` (top country)
  - `confidenceLevel(c: number | null | undefined): "High" | "Medium" | "Low" | null`
  - `sourceLabel(a: Audience): string` → `"Verified audience"` | `"Verified (imported)"` | `"Estimated · Medium confidence"` | `"Estimated"` (estimate with null confidence)
- Produces: `<AudienceChips audience={Audience | null | undefined} />` renders nothing for null; else a list: source pill (verified pills use the success tone, `BadgeCheck` icon; estimate pills neutral) then the chips.

- [x] **Step 1: Write failing tests** in `audience.test.ts`:
  - `audienceChips` on the profile mock's estimate → `["18–24 · 48%", "RO 82%"]`
  - `audienceChips` with `age_band_shares: {}` and `country_shares: {RO: 1}` → `["RO 100%"]`; both empty → `[]`
  - `confidenceLevel(0.7) === "High"`, `(0.69) === "Medium"`, `(0.4) === "Medium"`, `(0.39) === "Low"`, `(null) === null`
  - `sourceLabel`: oauth → `"Verified audience"`; import → `"Verified (imported)"`; estimate 0.7 → `"Estimated · High confidence"`; estimate null confidence → `"Estimated"`
  - `sortedShares({a: 0.2, b: 0.5, c: 0.2})` → `[["b",0.5],["a",0.2],["c",0.2]]`
- [x] **Step 2: Run** `pnpm --dir frontend vitest run lib/audience.test.ts` → FAIL (module not found).
- [x] **Step 3: Implement** `lib/audience.ts` per the Interfaces block.
- [x] **Step 4: Write failing component tests:**
  - `AudienceChips.test.tsx`: verified audience shows "Verified audience" and no "confidence"; estimate 0.7 shows "Estimated · High confidence" and "18–24 · 48%"; `audience={null}` renders an empty container (`container.firstChild === null`).
  - `CreatorCard.test.tsx`: a mock creator with `audience_source: "verified"` shows "Verified audience"; one with `audience: null` shows no "Estimated" or "Verified" text.
  - `OfferCreatorCard.test.tsx`: an offer creator with `audience` shows its chips; with `audience: null` shows none.
- [x] **Step 5: Run** them → FAIL.
- [x] **Step 6: Implement** `AudienceChips` and render it in `CreatorCard` (between the metrics `dl` and the ledger badges) and in `OfferCreatorCard` (right after the median-views line, both variants).
- [x] **Step 7: Run** `pnpm check:fe` → PASS.
- [x] **Step 8: Commit** `Audience chips on creator and offer cards (#20)`.

### Task 3: Audience section on the creator profile

**Files:**
- Create: `frontend/components/AudienceSection.tsx`, `frontend/components/AudienceSection.test.tsx`
- Modify: `frontend/components/CreatorProfileView.tsx` (+ its test)

**Interfaces:**
- Consumes: `AGE_BANDS`, `bandLabel`, `formatShare`, `sortedShares`, `sourceLabel` from Task 2.
- Produces: `<AudienceSection audience={Audience | null} />`; the profile passes `profile.verified_audience ?? profile.estimated_audience`.
- Adds to `lib/audience.ts`: `sentimentLabel(s: number | null | undefined): string | null` → `"Negative"` (< −0.2), `"Mixed"` (−0.2…0.2 inclusive), `"Positive"` (> 0.2); null → null.

- [x] **Step 1: Write failing tests:**
  - `sentimentLabel(0.64) === "Positive"`, `(0.2) === "Mixed"`, `(-0.21) === "Negative"`, `(null) === null` (in `audience.test.ts`)
  - `AudienceSection` with the profile mock's estimate: heading "Audience"; "Estimated · High confidence"; four age rows in order 13–17, 18–24, 25–34, 35+ with "12%", "48%", "28%", "12%"; countries "RO" before "MD"; language "ro 93%"; "Positive" and "0.64".
  - With the mock's verified audience (`language_mix: {}`, `sentiment: null`): "Verified audience"; the languages list shows "—"; no sentiment row.
  - With `null`: "No audience data yet".
  - A band missing from `age_band_shares` shows "0%".
- [x] **Step 2: Run** → FAIL.
- [x] **Step 3: Implement.** Section in the profile's existing `<section aria-labelledby>` pattern. Age bands as rows with a share bar: a track `div` and a fill `div` with `style={{ width: formatShare(x) }}`, the bar `aria-hidden`, the percent as text. Countries (top 5) and languages as two `dl` share lists. Sentiment as "Positive · 0.64". Place it after the metrics in `CreatorProfileView`.
- [x] **Step 4: Run** `pnpm check:fe` → PASS.
- [x] **Step 5: Commit** `Audience section on the creator profile (#20)`.

### Task 4: PDF drop on the brief intake

**Files:**
- Modify: `frontend/lib/brief-form.ts` (+ `brief-form.test.ts`), `frontend/components/BriefIntake.tsx` (+ `BriefIntake.test.tsx`)

**Interfaces:**
- Produces in `lib/brief-form.ts`:
  - `MAX_PDF_BYTES = 10 * 1024 * 1024`
  - `pdfProblem(file: { name: string; type: string; size: number }): string | null` → `"Upload a PDF"` when `type !== "application/pdf"` and the name does not end in `.pdf` (case-insensitive); `"The PDF is over 10 MB"` when `size > MAX_PDF_BYTES`; else `null`.
  - `parseBody(text: string, file: File | null): FormData` → sets `text` only when non-blank, `file` when given.
- `briefErrorMessage` already shows the backend's `detail` for 413/415/422; add a test that proves it for each.

- [x] **Step 1: Write failing unit tests:** `pdfProblem` for `brief.docx` (type `application/vnd…`) → "Upload a PDF"; `BRIEF.PDF` with empty type → null; 10 MB + 1 byte → "The PDF is over 10 MB"; exactly 10 MB → null. `parseBody("", file)` has no `text` entry and a `file` entry; `parseBody("hi", null)` has `text` and no `file`. `briefErrorMessage(new ApiError(422, {detail: "The PDF has no text layer (is it scanned?)"}))` returns that detail (same for 413, 415).
- [x] **Step 2: Run** → FAIL.
- [x] **Step 3: Implement** the helpers.
- [x] **Step 4: Write failing component tests** (mock `api.POST` as the existing test does):
  - Choosing `brief.pdf` via the "Choose PDF" input (`userEvent.upload`) calls `/api/briefs/parse` once with a `FormData` whose `file` is that file, and then shows the parsed form, as pasted text does.
  - Dropping a `brief.pdf` on the textarea (`fireEvent.drop` with `dataTransfer.files`) does the same.
  - Choosing `brief.docx` shows "Upload a PDF" and makes no request.
  - While parsing, the file name shows ("Reading brief.pdf…").
- [x] **Step 5: Run** → FAIL.
- [x] **Step 6: Implement.** `parse(file: File | null = null)`: check `pdfProblem` first (set `parseError`, return), then send `parseBody(text, file)` through the existing `bodySerializer`. Textarea gets `onDragOver` (preventDefault, highlight ring) / `onDragLeave` / `onDrop` (first file → `parse(file)`); disabled states as Parse. A visually hidden `<input type="file" accept="application/pdf,.pdf">` behind a "Choose PDF" outline `Button` (`FileUp` icon) beside Parse; reset the input value after each pick so the same file can be chosen again. Placeholder becomes "Paste the brand's brief, or drop a PDF here…".
- [x] **Step 7: Run** `pnpm check:fe` → PASS.
- [x] **Step 8: Commit** `PDF briefs: drop or choose a PDF on the intake (#20)`.

### Task 5: Tier 1 / Tier 2 toggle and the Tier 2 cards

**Files:**
- Modify: `frontend/lib/offer-state.ts` (+ `offer-state.test.ts`)
- Create: `frontend/components/TierSwitch.tsx`, `frontend/components/Tier2SlotCard.tsx`, `frontend/components/InternalAssetCard.tsx`, `frontend/components/Tier2Items.test.tsx`
- Modify: `frontend/components/OfferEditor.tsx`, `frontend/components/OfferTotals.tsx` (+ their tests)

**Interfaces:**
- Produces in `lib/offer-state.ts`:
  - `type Tier = 1 | 2`, `type Slot = components["schemas"]["Slot"]`, `type InternalAsset = components["schemas"]["InternalAsset"]`
  - `tier2ExtrasCents(offer: Offer): number` = `offerTotalCents([...offer.tier2.slots.map(s => s.value_eur), ...offer.tier2.internal_assets.map(a => a.price_eur)])`
  - `totals(offer, state, tier: Tier = 1): Totals`; on Tier 2 `totalCents` adds `tier2ExtrasCents(offer)`. `Totals` gains `tier: Tier`.
- Produces: `<TierSwitch value={Tier} onChange={(t: Tier) => void} />`: a `role="radiogroup"` labelled "Offer tier" with two `role="radio"` buttons "Tier 1" / "Tier 2", arrow keys move the selection; `<Tier2SlotCard slot={Slot} />`; `<InternalAssetCard asset={InternalAsset} />`.

- [x] **Step 1: Write failing tests** in `offer-state.test.ts` (mock offer):
  - `totals(offer, initialState(offer), 1).totalCents === toCents(offer.tier1.total_eur)`
  - `totals(offer, initialState(offer), 2).totalCents === toCents(offer.tier2.total_eur)` (66900.00)
  - after `toggle` TUDOR off, Tier 1 and Tier 2 both drop by `priceCents(offer, initialState(offer), TUDOR)`
  - an offer with `tier2.slots = []` and `internal_assets = []`: Tier 2 total equals Tier 1 total
  - `tier2ExtrasCents` sums `[15000, 20000]` → 3500000
- [x] **Step 2: Run** → FAIL.
- [x] **Step 3: Implement** the `offer-state.ts` changes.
- [x] **Step 4: Write failing component tests** (`Tier2Items.test.tsx`, `OfferEditor.test.tsx`):
  - `Tier2SlotCard` on the mock slot: "Weekend la mare", "film", "Scene 6 · EXT. PLAJĂ — NOAPTE", "prop", "€15,000.00", an `img` with the preview URL and the text "Concept preview".
  - A slot with `previews: []` shows "No preview yet" and no `img`.
  - `InternalAssetCard`: name, description, "€20,000.00".
  - `OfferEditor`: Tier 1 is selected at first and no "Vault slots" heading; clicking "Tier 2" shows the creators, "Vault slots · 1", "Owned events · 1", and the totals panel shows "€66,900.00" and "Tier 2"; toggling a creator off on Tier 2 lowers the total; an offer with no extras shows "No Vault slots or owned events fit this brief's Tier 2 budget".
- [x] **Step 5: Run** → FAIL.
- [x] **Step 6: Implement.** `OfferEditor` keeps `const [tier, setTier] = useState<Tier>(1)`; `TierSwitch` under the header; the Tier 1 creator section is shared; on Tier 2 append the two sections (same `GRID`) or the empty note; blocked section shows on both tiers; `OfferTotals` gets `totals(offer, state, tier)` and labels itself "Tier 1 total" / "Tier 2 total". Slot thumbnail: `<img>` 16:9, `object-cover`, `loading="lazy"`, alt "`{brand}` {variant} preview", with a "Concept preview" label over its corner. Integration level shown with `_` → space.
- [x] **Step 7: Run** `pnpm check:fe` → PASS.
- [x] **Step 8: Commit** `Tier 1 / Tier 2 toggle with Vault slots and owned events (#20)`.

### Task 6: Real-data check, audit and PR

> Execution note: unblocked later on 2026-12-12 once YouTube was ingested (8 creators estimated). The live checks ran against this branch on a side port: :8020 backend, :3030 frontend. Real data showed the estimate's `OTHER` country bucket (INNA 44%) becoming the top chip; fixed test-first in `lib/audience.ts` (`shareLabel`, `topShares`, OTHER last). The rendered audit's only finding (white on #ce7106) is the Next.js dev overlay, not app code.

**Files:** none new; the issue checklist.

- [x] **Step 1: Audience data.** `pnpm data:pull`, or in `backend/`: `uv run python -m scripts.audience --roster --watchlist`. Check: `uv run python -c "import sqlite3;print(sqlite3.connect('../data/deal_os.db').execute('select count(*) from creators where estimated_audience_json is not null').fetchone())"` > 0.
- [x] **Step 2: Live check** with `pnpm dev`: `/creators` cards show chips and the estimate's confidence (AC 1); a profile shows the audience section (AC 2); drop a real PDF brief on `/deal-room` and the form fills (AC 3); run it, open the offer, switch tiers: Tier 2 shows owned events (Vault empty), and both totals equal the API's `tier1.total_eur` / `tier2.total_eur` from `GET /api/offers/{id}` (AC 4, 5).
- [x] **Step 3: `/impeccable audit`** on `/creators`, a profile, `/deal-room` and an offer; fix the findings; commit `Audience and Tier 2 polish from the audit (#20)` if anything changed.
- [x] **Step 4: Run** `pnpm check` → all green (AC 6). Tick the plan's checkboxes and commit the plan.
- [ ] **Step 5: PR.** `git fetch` first (Raul's pipeline may commit to the branch), `git push -u origin fe/20-audience-tier2`, `gh pr create` with "Closes #20", the acceptance criteria ticked, and a note that it touches `schemas.py` / `services/creators.py` (agreed with Raul). `gh pr checks --watch`; fix red checks; do not merge.
