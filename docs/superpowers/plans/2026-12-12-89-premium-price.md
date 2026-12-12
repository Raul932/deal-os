# Premium Price Implementation Plan

> **For agentic workers:** Execute with superpowers:executing-plans (native, in this session).
> Per `CLAUDE.md` and Raul's rule: no reviewer subagents and no final whole-branch review. The
> review pipeline reviews the PR. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Premium creators are priced base fee × category factor × partner discount, can refuse
categories, and the offer shows how each price was built.

**Architecture:** The factors and `premium_price` are pure functions in `pricing.py`, fed by a
new `brand_factor` block in `pricing.yaml`. The inbound graph works out the brand's pricing
context (category, partner) once in `match_creators`. One helper, `price_creator`, then prices
every candidate and excluded creator. CPM creators go through the existing `creator_price`;
premium creators go through `premium_price`.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, LangGraph, pytest, `uv`, `pnpm`.

**Spec:** `docs/superpowers/specs/2026-12-12-89-premium-price-design.md`

## Global Constraints

- Branch `be/89-premium-price` from fresh `main` (`git switch main && git pull` first: the
  checkout was 4 commits behind when this was planned).
- Python only through `uv run` from `backend/`. Run `pnpm check` from the repo root before the PR.
- `schemas.py` and `contracts/` are shared. Before Task 2 is committed, Raul tells Marcu. Ask
  Raul when you reach it.
- Never edit `contracts/openapi.json` or `frontend/lib/types.ts` by hand: `pnpm types`.
- `frontend/lib/pricing.ts` is not changed. The new pricing functions are not mirrored, so say
  so in the `pricing.py` module docstring.
- Every euro figure comes from `pricing.py`. Totals stay `offer_total`.
- Placeholder factors: betting 1.8, beer 1.4, energy_drinks 1.15, default 1.0,
  ecosystem_partner 0.9.
- Refusal reason copy, exactly: `f"{name} does not work with {category} brands (premium refusal)"`.
- Agents never merge: open the PR, get CI green, stop.

## Review Focus

1. A creator flagged premium whose stored base fee is NULL (an old row or a manual DB edit) is
   priced by CPM, not by €0. Test in Task 3.
2. A brief with no category (an unknown brand with no suggestion) prices a premium creator at
   their base fee, with no refusal applied. Test in Task 4.
3. A brief brand spelled as a variant ("coca cola") still gets the partner discount. Test in Task 4.
4. A premium creator who is both ledger-excluded and refusing the category shows once in
   `excluded`. Test in Task 5.
5. An offer saved before this change (no `pricing_mode` or `premium`) still loads as `"cpm"`.
   Test in Task 2.

---

### Task 1: Brand factors and `premium_price`

AC: unit hand calculations; a category with no factor uses the default.

**Files:**
- Modify: `backend/config/pricing.yaml`, `backend/app/config.py`, `backend/app/services/pricing.py`
- Test: `backend/tests/test_pricing.py`

**Interfaces:**
- Produces, in `app.config`: `class BrandFactorConfig(BaseModel)` (`extra="forbid"`) with
  `default: float`, `ecosystem_partner: float`, `by_category: dict[str, float]`, and
  `PricingConfig.brand_factor: BrandFactorConfig`.
- Produces, in `app.services.pricing`:
  - `category_factor(category: str | None, cfg: PricingConfig | None = None) -> float`
  - `partner_factor(is_partner: bool, cfg: PricingConfig | None = None) -> float`
  - `brand_factor(category: str | None, is_partner: bool, cfg: PricingConfig | None = None) -> float` (their product, unrounded)
  - `premium_price(base_fee_eur: float, category: str | None, is_partner: bool, cfg: PricingConfig | None = None) -> float`
  - `effective_cpm(price_eur: float, median_views_10: int) -> float` (`cents(price / views × 1000)`; 0.0 when views ≤ 0)

- [ ] **Step 1: Write the failing tests** in `test_pricing.py`

```python
def test_premium_price_hand_calculations() -> None:
    assert premium_price(15000, "betting", False) == 27000.00
    assert premium_price(15000, "energy_drinks", False) == 17250.00
    assert premium_price(15000, "soft_drinks", True) == 13500.00  # 15000 × 1.0 × 0.9
    assert premium_price(15000, "coffee", False) == 15000.00  # no factor: default
    assert premium_price(15000, None, False) == 15000.00

def test_brand_factor_combines_category_and_partner() -> None:
    assert category_factor("beer") == 1.4
    assert partner_factor(False) == 1.0
    assert brand_factor("betting", True) == pytest.approx(1.62)

def test_premium_price_multiplies_in_decimals() -> None:
    cfg = load_pricing()
    cfg = cfg.model_copy(update={"brand_factor": cfg.brand_factor.model_copy(
        update={"by_category": {"beer": 1.005}})})
    assert premium_price(1, "beer", False, cfg) == 1.01  # float math gives 1.00

def test_brand_factor_categories_are_shared_categories() -> None:
    assert set(load_pricing().brand_factor.by_category) <= set(load_categories())

def test_effective_cpm() -> None:
    assert effective_cpm(15000, 100_000) == 150.0
    assert effective_cpm(15000, 55_750) == 269.06
    assert effective_cpm(100, 0) == 0.0
```

- [ ] **Step 2: Run them to see them fail.** `cd backend && uv run pytest tests/test_pricing.py -q`.
  Expected: ImportError on `premium_price`.
- [ ] **Step 3: Add the config.** In `pricing.yaml`, add a commented line and
  `brand_factor: { default: 1.0, ecosystem_partner: 0.9, by_category: { betting: 1.8, beer: 1.4, energy_drinks: 1.15 } }`.
  The comment says these are placeholders until the founder's values. Add `BrandFactorConfig` to `config.py`.
- [ ] **Step 4: Implement the functions.** `premium_price` multiplies
  `Decimal(repr(x))` of the fee and both factors, then quantizes to `0.01` with
  `ROUND_HALF_UP`. Extend the module docstring: the premium functions are not mirrored in
  `frontend/lib/pricing.ts`, because the frontend never reprices a premium creator.
- [ ] **Step 5: Run the tests.** `uv run pytest tests/test_pricing.py -q`. Expected: pass.
- [ ] **Step 6: Commit.** `git commit -m "Premium price: brand factors and premium_price (#89)"`

### Task 2: Contract: schemas and fixtures first

AC: mock holds one premium and one refused premium creator; `pnpm types` committed.

**Files:**
- Modify: `backend/app/models/schemas.py`, `contracts/mocks/offer.json`, `contracts/mocks/creators.json`,
  `backend/tests/test_mocks.py`, generated `contracts/openapi.json` and `frontend/lib/types.ts`
- Possibly modify: count assertions in `frontend/components/OfferEditor.test.tsx` and
  `frontend/lib/offer-state.test.ts` (see Step 6)

**Interfaces:**
- Produces, in `schemas.py`:
  - `PricingMode = Literal["cpm", "premium"]`
  - `class PremiumPrice(BaseModel)`: `base_fee_eur: float`, `category: str | None`,
    `category_factor: float`, `partner_factor: float`
  - `OfferCreator`: gains `pricing_mode: PricingMode = "cpm"` and `premium: PremiumPrice | None = None`
  - `CreatorSummary`: gains `is_premium: bool = False`, `base_fee_eur: float | None = None`,
    `refused_categories: list[str] = []`
  - `class CreatorUpdate(BaseModel)`, with a docstring saying `None` leaves the stored value:
    `is_premium: bool | None = None`, `base_fee_eur: float | None = Field(default=None, gt=0)`,
    `refused_categories: list[str] | None = None`

- [ ] **Step 1: Ask Raul to tell Marcu** that `schemas.py` and `contracts/mocks/offer.json` are changing.
- [ ] **Step 2: Write the failing tests** in `test_mocks.py`

```python
def test_offer_fixture_has_premium_and_refused_premium() -> None:
    offer = mock("offer", Offer)
    premium = [c for c in offer.tier1.creators if c.pricing_mode == "premium"]
    assert len(premium) == 1 and premium[0].premium is not None
    assert premium[0].included is False  # over budget: the totals stay 31900 / 66900
    refused = [c for c in offer.excluded if c.pricing_mode == "premium"]
    assert len(refused) == 1
    assert "premium refusal" in refused[0].findings[0].reason

def test_offer_creator_saved_before_premium_loads_as_cpm() -> None:  # Review Focus 5
    raw_creator = {k: v for k, v in raw("offer")["tier1"]["creators"][0].items()
                   if k not in ("pricing_mode", "premium")}
    assert OfferCreator.model_validate(raw_creator).pricing_mode == "cpm"
```

  In `test_offer_prices_add_up_to_the_cent`, change the excluded-severities assertion to
  `["hard_block", "hard_block"]`.
- [ ] **Step 3: Run them to see them fail.** `uv run pytest tests/test_mocks.py -q`.
- [ ] **Step 4: Add the schema types** listed above.
- [ ] **Step 5: Edit the fixtures.**
  - `offer.json`: add to *both* `tier1.creators` and `tier2.creators` a fictional premium
    creator, named "… (mock)", with the next unused `creator_id`. Use `median_views_10: 100000`,
    `cpm_eur: 150.0`, `price_eur: 15000.0`, `included: false`, a `match_score` lower than every
    other creator's, severity `clean`, `pricing_mode: "premium"`, and
    `premium: {base_fee_eur: 15000, category: "soft_drinks", category_factor: 1.0, partner_factor: 1.0}`.
    These numbers keep `frontend/lib/pricing.test.ts`'s mirror check true (100000 × 150 / 1000 = 15000).
  - `offer.json`: add to `excluded` a fictional refused premium creator, after the existing
    entry. Use severity `hard_block`, one finding
    `{severity: "hard_block", reason: "<name> does not work with soft_drinks brands (premium refusal)", exposure: null}`,
    `median_views_10: 200000`, `cpm_eur: 100.0`, `price_eur: 20000.0`, `included: false`,
    `pricing_mode: "premium"`, and a `premium` block with base fee 20000 and factors 1.0.
  - `creators.json`: on one existing `ready` roster creator, set `is_premium: true`,
    `base_fee_eur: 15000`, `refused_categories: ["betting"]`. Keep 7 entries.
- [ ] **Step 6: Run the checks.** Run `uv run pytest tests/test_mocks.py tests/test_contract.py -q`
  (pass), then `pnpm types` from the root, then `pnpm --dir frontend test`. Expected: the
  frontend tests that count tier 1 rows fail, such as `OfferEditor.test.tsx`
  `getAllByRole("switch")` 4 → 5 and `offer-state.test.ts` `split.editable` 4 → 5. Change only
  those counts, list them in the PR for Marcu, and run again until it passes.
- [ ] **Step 7: Commit** schemas, mocks, `test_mocks.py`, the generated files and any count fixes:
  `git commit -m "Premium price contract: OfferCreator build-up, CreatorUpdate, fixtures (#89)"`

### Task 3: Creator premium fields and `PATCH /api/creators/{id}`

AC: PATCH sets the three fields and `CreatorSummary` returns them; 422 for premium without a
fee above 0 or an unknown refused category.

**Files:**
- Modify: `backend/app/models/db.py`, `backend/app/services/creators.py`, `backend/app/api/creators.py`
- Test: `backend/tests/test_creators_api.py` (the API tests and the `premium_terms` test)

**Interfaces:**
- Consumes: `CreatorUpdate` and the `CreatorSummary` fields (Task 2).
- Produces, in `app.services.creators`:
  - `@dataclass(frozen=True) class PremiumTerms`: `base_fee_eur: float`, `refused_categories: tuple[str, ...]`
  - `premium_terms(row: sqlite3.Row) -> PremiumTerms | None`. It reads `is_premium`,
    `base_fee_eur` and `refused_categories_json`, and returns None unless the creator is
    premium and the fee is above 0.
  - `update_creator_pricing(conn, org_id: int, creator_id: int, body: CreatorUpdate, today: date) -> CreatorSummary | None`.
    It returns None outside the org. It raises `ValueError("A premium creator needs a base fee above 0")`
    after merging the body with the stored row, and `ValueError(f"Unknown category: {name}")`
    for a category not in `load_categories()`. It removes duplicate refused categories and
    keeps their order.
- DB: in the `creators` CREATE TABLE and in `ADDED_COLUMNS`, add
  `is_premium INTEGER NOT NULL DEFAULT 0`, `base_fee_eur REAL` and
  `refused_categories_json TEXT NOT NULL DEFAULT '[]'`.
- API: `@router.patch("/creators/{creator_id}", response_model=CreatorSummary)`. A `ValueError`
  returns 422 with its message; None returns 404 "Creator not found".

- [ ] **Step 1: Write the failing tests**, following the file's existing `world` and client fixtures

```python
def test_patch_sets_premium_fields(...):  # PATCH {"is_premium": true, "base_fee_eur": 15000, "refused_categories": ["betting"]}
    # 200; body has is_premium True, base_fee_eur 15000.0, refused_categories ["betting"]; GET /creators shows the same
def test_patch_premium_without_fee_is_422(...):  # {"is_premium": true} → 422, detail "A premium creator needs a base fee above 0"
def test_patch_zero_fee_is_422(...):  # {"is_premium": true, "base_fee_eur": 0} → 422
def test_patch_unknown_refused_category_is_422(...):  # {"refused_categories": ["casino"]} → 422, "Unknown category: casino"
def test_patch_null_fields_keep_stored_values(...):  # set all three; then {"is_premium": false} → fee and refusals kept
def test_patch_other_orgs_creator_is_404(...):
def test_premium_flag_without_fee_has_no_terms(conn, org):  # Review Focus 1: UPDATE is_premium=1, fee NULL → premium_terms(row) is None
```

- [ ] **Step 2: Run them to see them fail.** `uv run pytest tests/test_creators_api.py -q -k patch`.
- [ ] **Step 3: Implement** the columns, `PremiumTerms`, `premium_terms`, `update_creator_pricing`,
  the three fields in `creator_summary`, and the route.
- [ ] **Step 4: Run the tests.** `uv run pytest -q` (the new columns touch every creator query). Expected: pass.
- [ ] **Step 5: Commit.** `git commit -m "Creators: premium fields and PATCH /creators/{id} (#89)"`

### Task 4: Premium pricing in the inbound graph

AC: the same roster through two briefs; every non-premium price is equal in both; the premium
price differs and equals the hand calculation; totals still come from `offer_total`.

**Files:**
- Modify: `backend/app/graphs/inbound.py`
- Test: `backend/tests/test_inbound.py` (helper only), `backend/tests/test_inbound_graph.py`

**Interfaces:**
- Test helper `make_premium(conn, creator_id: int, fee: float, refused: Sequence[str] = ()) -> None`
  goes in `tests/test_inbound.py`, next to `add_exposure`. `test_inbound_graph.py` already imports
  from that module, so importing the other way would be circular.
- Consumes: `premium_price`, `category_factor`, `partner_factor`, `effective_cpm` (Task 1);
  `PremiumPrice` (Task 2); `PremiumTerms`, `premium_terms` (Task 3).
- Produces, in `app.graphs.inbound`:
  - `@dataclass(frozen=True) class BrandPricing`: `category: str | None`, `is_partner: bool`;
    and `NO_BRAND = BrandPricing(None, False)`
  - `brand_pricing(conn, org_id: int, brand: str | None, category: str | None) -> BrandPricing`.
    It sets `is_partner` from `find_sponsor(...).is_ecosystem_partner`, False when there is no sponsor.
  - `@dataclass(frozen=True) class CreatorPrice`: `cpm_eur: float`, `price_eur: float`, `premium: PremiumPrice | None`
  - `price_creator(median_views_10: int, default_cpm_eur: float | None, premium: PremiumTerms | None, brand: BrandPricing, cfg: PricingConfig) -> CreatorPrice`.
    Premium: `premium_price`, `cpm_eur = effective_cpm(price, views)`, and the build-up.
    Otherwise: `creator_cpm` and `creator_price` as today, with `premium=None`.
  - `Candidate` gains a last field `premium: PremiumTerms | None = None`. `PricedCandidate`,
    `PricedExclusion` and `PricedAudienceExclusion` gain a last field `premium: PremiumPrice | None = None`.
  - `select_tier1(..., cfg=None, *, brand: BrandPricing = NO_BRAND)`;
    `price_excluded(..., cfg=None, *, brand: BrandPricing = NO_BRAND)`;
    `price_audience_excluded(..., cfg=None, *, brand: BrandPricing = NO_BRAND)`. All three go through `price_creator`.
  - `InboundState` gains `pricing: BrandPricing`, set in `_match_node` from
    `brief.brand` and `brief.category or (expansion.category if expansion else None)`, and
    passed by `_select_node` and `_price_node`.
- `match_creators` and the two exclusion pricers' SQL add `is_premium`, `base_fee_eur` and
  `refused_categories_json`. `assemble_offer`'s three `from_*` builders set
  `pricing_mode="premium" if x.premium else "cpm"` and `premium=x.premium`.

- [ ] **Step 1: Write the failing tests**

```python
def test_select_tier1_prices_premium_with_the_brand(...):
    # Candidate(..., premium=PremiumTerms(15000, ())), brand=BrandPricing("betting", False)
    # picked price 27000.0; premium == PremiumPrice(base_fee_eur=15000, category="betting", category_factor=1.8, partner_factor=1.0)
    # cpm_eur == effective_cpm(27000.0, views); a CPM candidate next to it keeps creator_price(views, cpm)

def test_premium_price_without_category_is_the_base_fee(...):  # Review Focus 2: price_creator(..., BrandPricing(None, False)) → 15000.0

def test_brand_pricing_partner_by_any_spelling(conn, org):  # Review Focus 3
    # add_sponsor Coca-Cola soft_drinks is_ecosystem_partner=True, name_variants ["Coca Cola"]
    # brand_pricing(conn, org.id, "coca cola", "soft_drinks").is_partner is True; unknown brand → False

def test_price_excluded_prices_a_premium_creator(...):  # premium row → PricedExclusion.price_eur == premium_price(...)

def test_two_briefs_same_roster(conn, org):  # AC 2 and AC 5
    # seed_run; make_premium(Alpha, 15000); add sponsors Betano (betting) and Coca-Cola (soft_drinks, partner)
    # run Betano and Coca-Cola briefs, budget 100000, exclusions []
    # price map over tier1.creators + excluded: every non-Alpha price equal across both offers
    # Alpha: 27000.00 (Betano), 13500.00 (Coca-Cola, partner_factor 0.9), pricing_mode "premium"
    # each offer: tier1.total_eur == offer_total(c.price_eur for c in tier1.creators if c.included)
```

- [ ] **Step 2: Run them to see them fail.** `uv run pytest tests/test_inbound_graph.py -q -k "premium or brand_pricing or two_briefs"`.
- [ ] **Step 3: Implement** the interfaces above. Existing callers keep working through the defaults.
- [ ] **Step 4: Run the inbound tests.** `uv run pytest tests/test_inbound.py tests/test_inbound_graph.py tests/test_run_brief.py -q`. Expected: pass, the old tests unchanged.
- [ ] **Step 5: Commit.** `git commit -m "Inbound: price premium creators by brand (#89)"`

### Task 5: Refused categories

AC: a premium creator whose refused categories hold the brief brand's category is in
`excluded` with a reason naming the category, and is in no tier total.

**Files:**
- Modify: `backend/app/graphs/inbound.py`
- Test: `backend/tests/test_inbound.py` (match), `backend/tests/test_inbound_graph.py` (run)

**Interfaces:**
- Consumes: `BrandPricing`, `price_creator`, `CreatorPrice` (Task 4); `PremiumTerms` (Task 3).
- Produces, in `app.graphs.inbound`:
  - `@dataclass(frozen=True) class RefusedCreator`: `creator_id: int`, `name: str`,
    `category: str`, `median_views_10: int`, `premium: PremiumTerms`, `audience: Audience | None = None`
  - `MatchResult.refused: list[RefusedCreator]` (default empty)
  - `match_creators(..., category: str | None = None)`. After the ledger hits, an indexed
    premium creator whose refusals hold `category` goes to `refused`. They are not in the pool
    and not checked for the under-18 limit. A ledger hit wins, so the creator appears once.
  - `@dataclass(frozen=True) class PricedRefusal`: `refused: RefusedCreator`, `price: CreatorPrice`
  - `price_refused(refused: Sequence[RefusedCreator], brand: BrandPricing, cfg: PricingConfig | None = None) -> list[PricedRefusal]`
  - `refusal_reason(name: str, category: str) -> str`, using the exact copy from Global Constraints.
  - `assemble_offer(..., refusals: Sequence[PricedRefusal] = ())`. The refused creators go into
    `excluded` after the brief's exclusion hits and before the under-18 creators: severity
    `hard_block`, the finding with `exposure=None` first, then the audit's findings,
    `pricing_mode="premium"`, `included=False`.
  - `InboundState` gains `refusals: list[PricedRefusal]`. `_match_node` passes
    `category=state["pricing"].category`, `_price_node` computes the refusals, and
    `_assemble_node` passes them. `_match_detail` adds `· N refused the category` only when N > 0.

- [ ] **Step 1: Write the failing tests**

```python
# test_inbound.py, with _indexed and make_premium (Task 4)
def test_match_premium_refusal_is_not_a_candidate(conn, org):
    # refused ["betting"]; category="betting" → not in candidates; refused[0].category == "betting"
    # category="beer" → a candidate
def test_refusal_counts_only_while_premium(conn, org):  # is_premium 0 with refused ["betting"] → candidate
def test_ledger_exclusion_wins_over_refusal(conn, org):  # Review Focus 4: in excluded, not in refused

# test_inbound_graph.py
def test_run_refused_premium_is_excluded_with_the_reason(conn, org):
    # seed_run; make_premium(Alpha, 15000, ["betting"]); Betano brief, budget 100000
    # Alpha in offer.excluded only: severity hard_block,
    #   findings[0].reason == "Alpha does not work with betting brands (premium refusal)",
    #   price_eur 27000.0, pricing_mode "premium"
    # Alpha not in tier1.creators or tier2.creators; tier1.total_eur == offer_total(included prices)
```

- [ ] **Step 2: Run them to see them fail.** `uv run pytest tests/test_inbound.py tests/test_inbound_graph.py -q -k "refus"`.
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run all the backend checks.** `pnpm check:be` from the root. Expected: pass.
- [ ] **Step 5: Commit.** `git commit -m "Inbound: premium creators refuse categories (#89)"`

### Task 6: Real data, full check, PR

AC: on real data, three INNA prices checked by hand; `pnpm check:be` passes. Done when INNA's
price in a real offer changes with the brand.

- [ ] **Step 1: Run the full check.** `pnpm check`. Expected: all green, and `check:types` shows no diff.
- [ ] **Step 2: Start the backend** (`pnpm dev`). Find INNA's and Selly's ids with
  `GET /api/creators` and header `X-Org-Id: 1` (Global Records Group). Then PATCH INNA to
  `{"is_premium": true, "base_fee_eur": 15000}` and Selly to `{"is_premium": true, "base_fee_eur": 20000}`.
  Fees are placeholders, so say so in the PR.
- [ ] **Step 3: Run three briefs** with `POST /api/briefs/run` and a `BriefRunRequest`:
  Coca-Cola (soft_drinks), Red Bull (energy_drinks) and Betano (betting), each with
  `budget_eur: 100000` and `exclusions: []`. A run with a catalog brand makes no LLM call
  (Gemini free tier is 20 requests a day). Take `result_id` from the last event and read
  `GET /api/offers/{id}`.
- [ ] **Step 4: Check by hand.** INNA must be 13,500.00 (Coca-Cola is a partner: 15000 × 1.0 × 0.9),
  17,250.00 (15000 × 1.15) and 27,000.00 (15000 × 1.8). Selly must be 18,000.00, 23,000.00 and
  36,000.00. Every other creator's price must be the same in all three offers. Put the table in the PR.
- [ ] **Step 5: Save the spec and the plan with the work.**
  `git add -- docs/superpowers/specs/2026-12-12-89-premium-price-design.md docs/superpowers/plans/2026-12-12-89-premium-price.md`, then commit.
- [ ] **Step 6: Open the PR.** `git push -u origin be/89-premium-price`, then `gh pr create`
  with "Closes #89", the ticked acceptance criteria, the real-data table and the frontend count
  changes for Marcu. Run `gh pr checks --watch` until green, then stop. Do not merge.

## Verification

- Unit: `uv run pytest tests/test_pricing.py tests/test_creators_api.py tests/test_inbound.py tests/test_inbound_graph.py tests/test_mocks.py -q`
- Everything CI runs: `pnpm check` (backend, frontend, contract).
- Real data: Task 6, Steps 2–4. INNA at three brand-dependent prices that match the hand
  calculations in the Global Records org.
