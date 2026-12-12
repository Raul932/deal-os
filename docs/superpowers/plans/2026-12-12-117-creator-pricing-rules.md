# Creator pricing rules (new issue #117, follows #89 / #90) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every creator gets editable pricing rules (base fee or CPM, and per category: default, own multiplier or never), each organization gets editable default multipliers, and the offer card shows how each price was built.

**Architecture:** Own multipliers are stored on the creator next to the "never" list; the organization's defaults are stored on the organization and fall back to `backend/config/pricing.yaml`. One function prices a creator for offers, the Radar and the editor's preview. The offer sends the build-up and an effective CPM, so `frontend/lib/pricing.ts` and the slider are untouched.

**Tech Stack:** FastAPI, Pydantic v2, SQLite (backend); Next.js 16 App Router, TypeScript strict, Tailwind 4, shadcn/ui, vitest (frontend).

**Spec:** the "Design" section below. Task 1 copies it to `docs/superpowers/specs/2026-12-12-117-creator-pricing-rules-design.md` and this plan to `docs/superpowers/plans/2026-12-12-117-creator-pricing-rules.md`.

**Mockups:** https://claude.ai/artifact/LKuF33edWVEnvTaMr6QaQm (private to Raul; four screens).

## Context

The founder of We Believe in Talent wants an artist's price to move with the brand asking.
#89 (PR #107) built the first half: a fixed base fee per creator, a "never" list per creator
and one table of category multipliers in `backend/config/pricing.yaml`. Nothing on screen
edits any of it, the multipliers are the same for every creator, and they only apply to
creators with a base fee.

Raul wants this for the demo: open INNA from the Creators page, set betting to ×5, open
Selly, set betting to "never", rerun a Betano brief and see the offer move, with the reason
on the card. Real data today: all 26 Global Records roster creators have a base fee (INNA
€25,000, Selly €12,000), nobody refuses a category.

## Global Constraints

- Every euro figure comes from `backend/app/services/pricing.py`. The frontend computes no
  price: the editor shows what the preview endpoint returns. `frontend/lib/pricing.ts` and
  `frontend/lib/pricing.test.ts` are not changed.
- **No test runs locally** (Raul, 2026-12-12): write the code and the tests, commit, stop.
  The review pipeline runs and fixes them. No `pnpm check`, no `pytest`, no `pnpm test`,
  no `next build`. `pnpm types` does run when a Pydantic response model changes, and its
  output is committed in the same PR.
- No reviewer subagents, no `/code-review`, no final whole-branch review.
- An agent opens the PR and stops: no merge, no CI watching, no conflict fixing.
- Wait for Raul's go before starting, and do only the tasks he names.
- Python runs through `uv run` from `backend/`. Read `frontend/AGENTS.md` and the relevant
  guide in `frontend/node_modules/next/dist/docs/` before writing frontend code.
- Shared files (`backend/app/models/schemas.py`, `contracts/`) change in this work: Raul
  tells Marcu before Task 3 starts.
- Multipliers are above 0 and at most 10 (`Factor` in `backend/app/config.py`).
- Real-data checks run on a copy of `data/deal_os.db` with `DATA_DIR`, never the shared DB.
- Category names on screen: `energy_drinks` → "Energy drinks" (underscores to spaces, first
  letter upper-case).

## Review Focus

1. A views × CPM creator that is not indexed yet (no median views): the profile's Pricing
   section shows no prices, never €0.00 and never an error. Test in Task 5.
2. A multiplier or fee typed as `""`, `"5,"`, `"0"` or `"11"`: Save is disabled with a
   message and no request is sent. Tests in Tasks 6 and 7.
3. A category sent both as refused and with its own multiplier: 422, nothing saved. Test
   in Task 3.
4. An offer saved before this change (it has `premium`, no `price_build`): it still loads
   and its card shows the price with no build-up. Tests in Tasks 4 and 8.
5. Preview answers arriving out of order while typing: the editor shows the answer to the
   latest draft only. Test in Task 7.

## Design

### Decided by Raul (2026-12-12)

- The editor is a section on the creator's **profile page** (the card click keeps opening
  the profile). The same editor is reachable from **Setup's creator row**.
- Editable per creator: name, agency, roster or watchlist, fixed base fee or views × CPM,
  the CPM, and per category: default, own multiplier or never. **Handles stay read-only.**
- Editable per **organization**: the default multiplier per category, the default for all
  other categories, and the ecosystem-partner discount.
- The rules apply to **every creator**, base fee or CPM.
- The **offer card shows the build-up** of the price. Its slider is not changed, including
  the effective-CPM label a base-fee creator's slider already shows.
- The Pricing section lists only the categories that have a rule, plus "Add a category":
  25 rows are too many for a demo.
- One new issue for all of it; Raul's agents also build the Setup creator row and the
  offer-card build-up that #90 gave to Marcu.

### The price, for every creator

```
base     = base_fee_eur                          fixed base fee on
         = median_views_10 / 1000 × cpm_eur      otherwise (own CPM, else the tier's CPM)
category = the creator's own multiplier for the brief's category, if set
           else the organization's default for that category
           else the organization's default for all other categories (also with no category)
partner  = the organization's partner discount if the brand is an ecosystem partner, else 1
price    = base × category × partner, exact decimals, rounded to cents half-up once
```

- A creator's own multiplier **replaces** the default: INNA × betting = 25,000 × 5 = €125,000.
- "Never" for a category: the creator is left out of an offer in that category, listed
  under excluded with "INNA does not work with betting brands" and the price they would
  have cost. Works for any creator.
- A category is default, own multiplier or never: never both of the last two.
- Rules are per category, not per brand.
- An organization that never edited its defaults uses the values of `pricing.yaml`.
- Edits change the next offer run. Saved offers keep their prices.
- At ×1 and no partner, a CPM creator's price and CPM are what they are today.
- The Radar's spend estimate uses the same function, so a creator has one price.

### What the screens do

**Creator profile, new "Pricing" section under the header**

```
Pricing
Price starts from [ Fixed base fee | Views × CPM ]   Base fee [ 25000 ]        €25,000.00

Category            Rule                              Multiplier    INNA's price
Betting             ( Default | Own | Never )         × [5]         €125,000.00
Beer                ( Default | Own | Never )         × 1.4          €35,000.00
Energy drinks       ( Default | Own | Never )         × 1.15         €28,750.00
Another category  [ Add a category v ]

                                   1 unsaved change   [ Discard ]  [ Save changes ]
```

- The table lists only the categories that have a rule: the organization's own defaults
  plus this creator's own multipliers and nevers. "Add a category" brings any of the other
  shared categories in. The shared category list itself is not shortened: sponsors and the
  Vault match on it.
- Prices in the table come from the backend, also while typing (a preview request with
  the unsaved values).
- With "Views × CPM": a CPM field; empty means the tier's CPM, shown as the placeholder.
  Switching off the fixed fee keeps the stored fee.
- One Save, with a count of unsaved changes. A refused value shows the backend's message.
- "Edit details" in the header opens a dialog: name, agency (the organization's own
  brands), roster or watchlist. Handles are explained as read-only.

**Setup**

- Creator row: a one-line pricing summary ("Base fee €25,000 · Betting × 5") and an Edit
  button that opens the same editor in a side sheet.
- New "Pricing rules" section: one row per category that has its own default (betting,
  beer, energy drinks today), "Add a category", "All other categories", and the
  ecosystem-partner discount. One Save.

**Offer card**, under the price:

```
€125,000.00
€25,000.00           base fee
× 5 betting          INNA's own rule
```
or `55.8K views × €10.00 CPM` / `× 1.8 betting  organization default`, plus
`× 0.9 ecosystem partner  partner discount` when it applies. An offer saved before this
change shows the price alone. While a card's slider is moved off the offer's CPM, the
build-up is replaced by "Price edited with the slider".

### Approaches

1. **Picked: rules on the creator, defaults on the organization, one price function.**
2. Slider moves the base with the multipliers on top (#90 as written): rejected, it changes
   the mirrored price maths in `pricing.py` and `pricing.ts`, and Raul chose the build-up
   without it.
3. A euro price per creator per category: rejected, the founder's model is a fee and
   multipliers (#89's spec rejected it too).

### Not in this work

Per-brand multipliers (#89's sponsor `price_factor`); a brief that cannot run without a
category (#89, revised); the offer slider moving the base fee (#90); editing handles;
deleting a creator.

## Acceptance criteria (the new issue's body)

- [ ] Unit tests check the formula by hand: 25,000 × 5 = 125,000.00 (own rule, betting);
      25,000 × 5 × 0.9 = 112,500.00 (own rule, partner); 200,000 views at €10 × 1.8 =
      3,600.00 (CPM creator, organization default); 19,709 views at €8 × 1.8 = 283.81;
      a category with no rule uses the default for all other categories
- [ ] A CPM creator priced at ×1 with no partner has the same price and CPM as before
- [ ] A creator, base fee or CPM, whose "never" list holds the brief's category is in the
      offer's `excluded` with "<name> does not work with <category> brands" and in no total
- [ ] `PATCH /api/creators/{id}` sets name, agency, roster, base fee on/off, base fee, CPM,
      refused categories and own multipliers; it answers 422 for an unknown category, a
      multiplier outside (0, 10], a category both refused and multiplied, a fixed fee
      without a fee above 0, and 409 for a name another creator of the organization has
- [ ] `POST /api/creators/{id}/pricing/preview` returns the prices for unsaved values and
      saves nothing
- [ ] `GET` / `PUT /api/pricing-rules` read and set the organization's defaults; another
      organization's prices do not move; an organization that never saved gets the values
      of `pricing.yaml`
- [ ] Every `OfferCreator` of a new offer carries `price_build`; an offer saved earlier
      still loads
- [ ] The profile page has the Pricing section; choosing Own × 5 for betting shows the
      backend's price before saving; Save, Discard and a refused value work (component test)
- [ ] The offer card shows the build-up lines for a base-fee card with an own rule, a CPM
      card with an organization default and a partner brand (component test)
- [ ] Setup has the Pricing rules section and each creator row has the summary and the
      Edit sheet; a saved rule survives a reload
- [ ] On a copy of the real data: INNA betting Own × 5 and Selly betting Never; a Betano
      brief gives INNA €125,000.00 with the build-up and leaves Selly out with the reason;
      a Coca-Cola brief gives INNA €22,500.00 (25,000 × 1 × 0.9) and includes Selly
- [ ] `contracts/mocks/offer.json` and `creator_profile.json` hold the new fields; the
      `pnpm types` output is committed

## File structure

| File | Responsibility |
|---|---|
| `backend/app/services/pricing.py` | adds `category_part`, `offer_price` (pure) |
| `backend/app/services/creator_pricing.py` (new) | one creator's price and build-up; the organization's rules; the editor's pricing view |
| `backend/app/services/creators.py` | `CreatorTerms`, `creator_terms`, `update_creator` |
| `backend/app/models/schemas.py` | `PriceBuild`, `CreatorPricing`, `CategoryPrice`, `CreatorPricingDraft`, `PricingRules`; wider `CreatorUpdate` |
| `backend/app/models/db.py` | `creators.category_factors_json`, `organizations.pricing_rules_json` |
| `backend/app/api/creators.py`, `backend/app/api/pricing_rules.py` (new) | endpoints |
| `backend/app/graphs/inbound.py`, `backend/app/graphs/radar.py` | call `price_creator` with `org_pricing` |
| `frontend/lib/creator-pricing.ts` (new) | editor draft, validation, request bodies, labels, row summary |
| `frontend/components/CreatorPricingEditor.tsx` (new) | the editor (profile and Setup sheet) |
| `frontend/lib/offer-build.ts` (new), `frontend/components/OfferCreatorCard.tsx` | build-up lines |
| `frontend/lib/pricing-rules.ts`, `frontend/components/setup/PricingRules*.tsx` (new) | Setup's Pricing rules |
| `frontend/components/CreatorDetailsDialog.tsx` (new) | Edit details |

---

## PR 1 · backend · branch `be/117-creator-pricing-rules` from fresh `main`

### Task 1: Issue, branch, spec and plan in the repo

- [ ] **Step 1:** `gh issue create --title "Creator pricing rules: own multipliers, organization defaults and the editor" --assignee "@me"` with a body holding a one-paragraph summary, the mockup link and the "Acceptance criteria" section above under `## Acceptance criteria`. Its number is `117` everywhere below.
- [ ] **Step 2:** Edit #90 with `gh issue edit 90 --body-file` (never `fresh-repo/create-issues.mjs`): remove the items "Setup, creator row…" and "`OfferCreatorCard`, every creator: the price build-up…" and their two acceptance criteria, and add the line "Taken over by #117 (Raul, 2026-12-12)". Keep everything else of the body as it is.
- [ ] **Step 3:** `git switch main && git pull && git switch -c be/117-creator-pricing-rules`.
- [ ] **Step 4:** Write the "Design" section of this file to `docs/superpowers/specs/2026-12-12-117-creator-pricing-rules-design.md` and this whole file to `docs/superpowers/plans/2026-12-12-117-creator-pricing-rules.md`. Commit both by path: `docs: spec and plan for creator pricing rules (#117)`.

### Task 2: The formula in `pricing.py`

**Files:** Modify `backend/app/services/pricing.py`; Test `backend/tests/test_pricing.py`

**Interfaces — Produces:**
```python
FactorSource = Literal["creator", "org", "default"]

def category_part(
    category: str | None, own_factors: Mapping[str, float], cfg: PricingConfig | None = None
) -> tuple[float, FactorSource]: ...
# own_factors[category] → "creator"; cfg.brand_factor.by_category[category] → "org";
# else cfg.brand_factor.default → "default" (also for category None, own_factors ignored)

def offer_price(base_eur: float, category_factor: float, partner_factor: float) -> float: ...
# Decimal(repr(base_eur)) × Decimal(repr(category_factor)) × Decimal(repr(partner_factor)),
# quantized to 0.01 half-up. premium_price() becomes a call to it; its tests stay.
```

- [ ] **Step 1: Tests**
```python
def test_offer_price_hand_calculations() -> None:
    assert offer_price(25000, 5.0, 1.0) == 125000.00
    assert offer_price(25000, 5.0, 0.9) == 112500.00
    assert offer_price(200000 / 1000 * 10, 1.8, 1.0) == 3600.00
    assert offer_price(19709 / 1000 * 8, 1.8, 1.0) == 283.81

@pytest.mark.parametrize("base", [55750 / 1000 * 10, 2.675, 1.005, 19709 / 1000 * 8])
def test_offer_price_at_one_is_cents(base: float) -> None:
    assert offer_price(base, 1.0, 1.0) == cents(base)

def test_category_part_sources() -> None:
    cfg = load_pricing()
    assert category_part("betting", {"betting": 5.0}, cfg) == (5.0, "creator")
    assert category_part("betting", {}, cfg) == (1.8, "org")
    assert category_part("soft_drinks", {"betting": 5.0}, cfg) == (1.0, "default")
    assert category_part(None, {"betting": 5.0}, cfg) == (1.0, "default")
```
- [ ] **Step 2:** Implement both functions; update the module docstring (the premium functions paragraph now names `category_part` and `offer_price`).
- [ ] **Step 3:** Commit `pricing: one formula for every creator (#117)`.

### Task 3: Rules and details on the creator

**Files:** Modify `backend/app/models/db.py`, `backend/app/models/schemas.py`, `backend/app/services/creators.py`, `backend/app/api/creators.py`; Test `backend/tests/test_creators_api.py`

**Interfaces — Produces:**
```python
# db.py: creators.category_factors_json TEXT NOT NULL DEFAULT '{}' (SCHEMA and ADDED_COLUMNS)

# schemas.py
class CreatorSummary: ... category_factors: dict[str, float] = {}
class CreatorUpdate(BaseModel):
    """A field that is not sent keeps the stored value. `entity_id` and `default_cpm_eur`
    sent as null are cleared (read `model_fields_set`); null on any other field keeps it."""
    name: str | None = Field(default=None, min_length=1)
    entity_id: int | None = None
    is_roster: bool | None = None
    is_premium: bool | None = None
    base_fee_eur: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    default_cpm_eur: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    refused_categories: list[str] | None = None
    category_factors: dict[str, Factor] | None = None      # Factor from app.config

# services/creators.py  (PremiumTerms / premium_terms / update_creator_pricing are replaced)
@dataclass(frozen=True)
class CreatorTerms:
    base_fee_eur: float | None            # None: priced by views × CPM
    refused_categories: tuple[str, ...]   # count for every creator
    category_factors: Mapping[str, float]
def creator_terms(row: sqlite3.Row) -> CreatorTerms: ...   # fee only when is_premium and fee > 0
class NameTakenError(ValueError): ...
def update_creator(conn, org_id: int, creator_id: int, body: CreatorUpdate, today: date) -> CreatorSummary | None: ...
```
`update_creator` raises `ValueError` with these messages (the API answers 422 with them): `"A premium creator needs a base fee above 0"` (kept), `"Unknown category: <name>"` (refused or multiplied), `"<category> cannot be both refused and have its own multiplier"`, `"Unknown own brand"` (an `entity_id` outside the organization). `NameTakenError` (name equal, case ignored, to another creator of the organization) → 409 `"<name> already exists"`. The name is stripped before saving.

- [ ] **Step 1: Tests** (same `client` / `world` / `_h` helpers as the existing `test_patch_*` tests)
```python
def test_patch_sets_own_multipliers(client, world):
    r = client.patch(f"/api/creators/{world.selly}", json={"category_factors": {"betting": 5}}, headers=_h(world.org_a))
    assert r.status_code == 200 and r.json()["category_factors"] == {"betting": 5.0}

@pytest.mark.parametrize("factors", [{"casino": 2}, {"betting": 0}, {"betting": 11}, {"betting": "NaN"}])
def test_patch_bad_multiplier_is_422(client, world, factors): ...   # status 422, GET unchanged

def test_patch_refused_and_multiplied_is_422(client, world):        # Review Focus 3
    body = {"refused_categories": ["betting"], "category_factors": {"betting": 5}}
    r = client.patch(f"/api/creators/{world.selly}", json=body, headers=_h(world.org_a))
    assert r.status_code == 422
    assert r.json()["detail"] == "betting cannot be both refused and have its own multiplier"

def test_patch_refusal_against_stored_multiplier_is_422(client, world): ...  # multiplier saved first, then refused alone → 422
def test_patch_refusal_works_without_premium(client, world): ...     # is_premium False, refused ["betting"] → 200 and listed
def test_patch_details(client, world): ...       # name "  Selly 2 ", is_roster False → name "Selly 2", is_roster False
def test_patch_taken_name_is_409(client, world): ...                 # another creator's name, other letter case → 409
def test_patch_clears_cpm_and_agency_with_null(client, world): ...   # set 12.5 then null → None; entity_id null → None
def test_patch_unknown_agency_is_422(client, world): ...             # an entity id of the other organization
```
Update `test_patch_null_fields_keep_stored_values` to the new docstring rule.
- [ ] **Step 2:** Implement. `PATCH /api/creators/{creator_id}` calls `update_creator` and maps `NameTakenError` to 409 before `ValueError` to 422.
- [ ] **Step 3:** Commit `creators: own multipliers and editable details (#117)`.

### Task 4: Price every creator in offers and the Radar, with the build-up

**Files:** Create `backend/app/services/creator_pricing.py`; Modify `backend/app/models/schemas.py`, `backend/app/graphs/inbound.py`, `backend/app/graphs/radar.py`, `contracts/mocks/offer.json`; Test `backend/tests/test_inbound_graph.py`, `backend/tests/test_inbound.py`, `backend/tests/test_radar.py`

**Interfaces — Consumes:** `category_part`, `offer_price` (Task 2); `CreatorTerms`, `creator_terms` (Task 3).

**Interfaces — Produces:**
```python
# schemas.py — PremiumPrice and OfferCreator.premium are removed
class PriceBuild(BaseModel):
    mode: PricingMode                  # "premium" = fixed base fee
    base_eur: float                    # the base fee, or cents(views / 1000 × CPM)
    base_cpm_eur: float | None = None  # the CPM behind base_eur, cpm mode only
    category: str | None
    category_factor: float
    factor_source: FactorSource        # "creator" | "org" | "default"
    partner_factor: float
class OfferCreator: ... price_build: PriceBuild | None = None   # pricing_mode stays

# services/creator_pricing.py — BrandPricing, NO_BRAND, brand_pricing, CreatorPrice and
# price_creator move here from graphs/inbound.py; inbound and radar import them
def org_pricing(conn: sqlite3.Connection, org_id: int) -> PricingConfig: ...
# PR 1: returns load_pricing(). Task 9 makes it read the organization's own rules.
@dataclass(frozen=True)
class CreatorPrice:
    cpm_eur: float
    price_eur: float
    build: PriceBuild
def price_creator(views: int, default_cpm_eur: float | None, terms: CreatorTerms,
                  brand: BrandPricing, cfg: PricingConfig) -> CreatorPrice: ...
```
`price_creator`: base is `terms.base_fee_eur`, else the float `views / 1000 × creator_cpm(views, default_cpm_eur, cfg)`; price is `offer_price(base, category factor, partner factor)`. `cpm_eur` is the creator's CPM when the mode is cpm and category factor × partner factor is 1, else `effective_cpm(price, views)`.

In `inbound.py`: `Candidate.premium`, `RefusedCreator.premium` and the `Priced*.premium` fields become `terms` / `build`; `RefusedCreator` gains `default_cpm_eur`; `match_creators` refuses for any creator whose `terms.refused_categories` holds the category; both creator SELECTs add `category_factors_json`; `refusal_reason` returns `f"{name} does not work with {category} brands"`; every node that prices passes `org_pricing(conn, org_id)` as `cfg` (the calls near lines 1163, 1261 and 1327–1337). In `radar.py`, `creator_spend` takes `terms: CreatorTerms` and returns `price_creator(...).price_eur` on the views it already picks; `describe_campaign`'s callers pass `org_pricing`.

- [ ] **Step 1: Tests** (rewrite the existing premium tests to `terms` / `build`; add these)
```python
def test_price_creator_cpm_with_org_default():      # views 200000, cpm 10, betting
    p = price_creator(200000, 10.0, CreatorTerms(None, (), {}), BrandPricing("betting", False), load_pricing())
    assert (p.price_eur, p.cpm_eur) == (3600.00, 18.00)
    assert (p.build.mode, p.build.base_eur, p.build.base_cpm_eur, p.build.category_factor, p.build.factor_source) == ("cpm", 2000.00, 10.0, 1.8, "org")

def test_price_creator_own_rule_and_partner():      # 25000 × 5 × 0.9
    p = price_creator(55750, None, CreatorTerms(25000.0, (), {"betting": 5.0}), BrandPricing("betting", True), load_pricing())
    assert p.price_eur == 112500.00 and p.build.factor_source == "creator" and p.build.partner_factor == 0.9

def test_price_creator_cpm_at_one_is_unchanged():   # soft_drinks, no partner
    p = price_creator(55750, None, CreatorTerms(None, (), {}), BrandPricing("soft_drinks", False), load_pricing())
    assert (p.price_eur, p.cpm_eur) == (creator_price(55750, 10.0), 10.0)

def test_refusal_counts_for_a_cpm_creator(conn, org): ...            # replaces test_refusal_counts_only_while_premium
def test_run_refused_creator_reason_has_no_premium_wording(...): ... # reason == "<name> does not work with betting brands"
def test_offer_saved_with_premium_field_still_loads(): ...           # Review Focus 4: Offer.model_validate of an offer dict whose creators carry "premium": {...} and no price_build → loads, price_build is None
def test_radar_spend_uses_the_creators_own_rule(...): ...            # in test_radar.py: equals price_creator(...).price_eur
```
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** `contracts/mocks/offer.json`: replace every `premium` block with `price_build`; the refusal reason loses "(premium refusal)"; make one creator a cpm creator with an organization default and one a base-fee creator with `factor_source: "creator"`.
- [ ] **Step 4:** Commit `offers and radar: price every creator with their rules (#117)`.

### Task 5: The editor's pricing view and preview

**Files:** Modify `backend/app/models/schemas.py`, `backend/app/services/creator_pricing.py`, `backend/app/services/creators.py`, `backend/app/api/creators.py`, `contracts/mocks/creator_profile.json`; Test `backend/tests/test_creators_api.py`

**Interfaces — Produces:**
```python
class CategoryPrice(BaseModel):
    category: str
    default_factor: float            # the organization's factor for it
    own_factor: float | None = None
    refused: bool = False
    price_eur: float | None = None   # None when refused or when there is no base

class CreatorPricing(BaseModel):
    mode: PricingMode
    base_eur: float | None           # None: cpm mode and no median views yet
    cpm_eur: float | None            # cpm mode: the CPM in use (own, else the tier's)
    tier_cpm_eur: float | None       # the tier's CPM, for the placeholder; None without views
    other_factor: float              # the organization's default for all other categories
    partner_factor: float
    listed: list[CategoryPrice]      # organization defaults ∪ own ∪ refused ∪ extra, in categories.yaml order
    categories: list[str]            # every shared category

class CreatorPricingDraft(BaseModel):
    is_premium: bool
    base_fee_eur: float | None = Field(default=None, gt=0, le=1_000_000, allow_inf_nan=False)
    default_cpm_eur: float | None = Field(default=None, gt=0, le=1000, allow_inf_nan=False)
    refused_categories: list[str] = []
    category_factors: dict[str, Factor] = {}
    extra_categories: list[str] = []   # rows the editor added that have no rule yet

class CreatorProfile: ... pricing: CreatorPricing

# services/creator_pricing.py
def pricing_view(views: int | None, default_cpm_eur: float | None, terms: CreatorTerms,
                 extra: Sequence[str], cfg: PricingConfig) -> CreatorPricing: ...
```
`POST /api/creators/{creator_id}/pricing/preview` (body `CreatorPricingDraft`, response `CreatorPricing`): 404 outside the organization; 422 for an unknown category, a category both refused and multiplied, or `is_premium` without a fee; saves nothing. `get_creator_profile` fills `pricing` from the stored values. Prices in `listed` carry no partner discount.

- [ ] **Step 1: Tests**
```python
def test_profile_pricing_lists_rules_and_defaults(client, world):
    # selly: is_premium, base_fee 25000, category_factors {"betting": 5}, refused ["spirits"]
    p = client.get(f"/api/creators/{world.selly}", headers=_h(world.org_a)).json()["pricing"]
    rows = {r["category"]: r for r in p["listed"]}
    assert [r["category"] for r in p["listed"]] == ["energy_drinks", "beer", "betting", "spirits"]
    assert (rows["betting"]["own_factor"], rows["betting"]["price_eur"]) == (5.0, 125000.0)
    assert (rows["beer"]["default_factor"], rows["beer"]["price_eur"]) == (1.4, 35000.0)
    assert rows["energy_drinks"]["price_eur"] == 28750.0
    assert (rows["spirits"]["refused"], rows["spirits"]["price_eur"]) == (True, None)
    assert (p["mode"], p["base_eur"], p["other_factor"], p["partner_factor"]) == ("premium", 25000.0, 1.0, 0.9)
    assert len(p["categories"]) == 25

def test_preview_prices_a_draft_and_saves_nothing(client, world): ...
    # draft {"is_premium": False, "category_factors": {"betting": 2}, "extra_categories": ["cars"]} on a creator with 200000 views
    # → mode "cpm", cpm_eur 10.0, betting price 4000.0, cars price 2000.0; GET afterwards is unchanged
def test_preview_without_views_has_no_prices(client, world): ...   # Review Focus 1: base_eur None, every price_eur None, 200
def test_preview_bad_draft_is_422(client, world): ...               # unknown category; refused and multiplied; premium without fee
def test_preview_other_orgs_creator_is_404(client, world): ...
```
- [ ] **Step 2:** Implement; add `pricing` to `contracts/mocks/creator_profile.json`.
- [ ] **Step 3:** From the repo root: `pnpm types`. Commit code, mocks, `contracts/openapi.json` and `frontend/lib/types.ts`: `creators: pricing view and preview (#117)`.
- [ ] **Step 4:** `git push -u origin HEAD`, then `gh pr create` titled `Creator pricing rules: backend (#117)`, body with "Refs #117" and the acceptance criteria this PR covers ticked. Report the link and stop.

---

## PR 2 · frontend · branch `fe/117-creator-pricing-editor` from PR 1's branch

### Task 6: Editor state in `lib/creator-pricing.ts`

**Files:** Create `frontend/lib/creator-pricing.ts`; Test `frontend/lib/creator-pricing.test.ts`

**Interfaces — Produces:**
```ts
export type CreatorPricing = components["schemas"]["CreatorPricing"];
export type Rule = { kind: "own"; own: string } | { kind: "never" };
export interface PricingDraft {
  mode: "premium" | "cpm";
  fee: string;                      // as typed
  cpm: string;                      // "" = the tier's CPM
  rules: Record<string, Rule>;      // a category not in it is "default"
  extra: string[];                  // rows added with "Add a category"
}
export function draftFromCreator(c: CreatorSummary): PricingDraft;
export function changeCount(saved: PricingDraft, draft: PricingDraft): number; // mode, fee, cpm and each category whose rule differs; `extra` never counts
export function draftError(d: PricingDraft): string | null;
export function toPreviewBody(d: PricingDraft): CreatorPricingDraft;   // call only when draftError is null
export function toUpdateBody(d: PricingDraft): CreatorUpdate;          // same; cpm "" → default_cpm_eur: null
export function categoryLabel(key: string): string;                    // "energy_drinks" → "Energy drinks"
export function pricingSummary(c: CreatorSummary): string;
```
`draftError` messages: `"Enter a base fee above 0."` (premium mode, fee not a number above 0), `"Enter a CPM above 0, or leave it empty for the tier's."`, `"Multipliers go from 0.01 to 10."` (an own rule that is not a number in (0, 10]). Numbers are read with `Number(text.trim())`; `""` and `"5,"` are not numbers. `pricingSummary`: `"Base fee €25,000"` or `"Views × CPM"`, then `"Betting × 5"` per own multiplier and `"never betting"` per refusal, joined by `" · "`.

- [ ] **Step 1: Tests**: `draftFromCreator` for a premium creator with `category_factors {betting: 5}` and `refused_categories ["spirits"]`; `changeCount` 0 for equal drafts, 1 after an own rule changes, 2 after mode and fee change, 0 after only `extra` grows; `draftError` for fee `""`, `"0"`, `"5,"` (Review Focus 2), multiplier `"11"`, and null for a valid draft; `toUpdateBody` gives `{ is_premium: true, base_fee_eur: 25000, default_cpm_eur: null, refused_categories: ["spirits"], category_factors: { betting: 5 } }`; `categoryLabel("quick_service_restaurants") === "Quick service restaurants"`; `pricingSummary` for INNA is `"Base fee €25,000 · Betting × 5"`.
- [ ] **Step 2:** Implement. **Step 3:** Commit `creator pricing: editor state (#117)`.

### Task 7: `CreatorPricingEditor` on the profile page

**Files:** Create `frontend/components/CreatorPricingEditor.tsx`; Modify `frontend/components/CreatorProfileView.tsx`; Test `frontend/components/CreatorPricingEditor.test.tsx`, `frontend/components/CreatorProfileView.test.tsx`

**Interfaces — Consumes:** Task 6; `api`, `unwrap` (`frontend/lib/api.ts`); `actionErrorMessage` (`frontend/lib/setup.ts`); `formatEur`, `toCents` (`frontend/lib/pricing.ts`, display only).

**Interfaces — Produces:**
```tsx
"use client";
export function CreatorPricingEditor(props: {
  creator: CreatorSummary;
  initial: CreatorPricing;
  onSaved?(creator: CreatorSummary): void;
}): JSX.Element;
```
Behaviour, matching the mockup's first screen:
- "Price starts from" is two `aria-pressed` buttons (Fixed base fee, Views × CPM); the fee or CPM field under it; the base figure from the latest pricing view.
- One table row per `listed` category: label, three `aria-pressed` buttons (Default, Own, Never) in a group named `Rule for <label>`, the multiplier (`× <default_factor>`, an input named `Own multiplier for <label>`, or "No ads"), and the price (`formatEur`, or "Left out of offers"). Choosing Own starts from the default factor.
- "Add a category": a `<select>` of `categories` not listed; choosing one adds it to `extra`.
- 200 ms after the draft changes and `draftError` is null: `POST /api/creators/{creator_id}/pricing/preview`. Only the answer to the latest request is shown. With a `draftError`, the message shows, Save is disabled and the last prices stay.
- The save bar shows when `changeCount > 0`: "`n` unsaved change(s)", Discard, "Save changes". Save sends `PATCH /api/creators/{creator_id}` with `toUpdateBody`; on success it shows "Saved. The next offer run uses these rules.", calls `onSaved` and `router.refresh()`; on failure it shows `actionErrorMessage(error)` in a `role="alert"`.
- Controls are at least 44 px high and use the tokens the other components use (`border-border`, `bg-card`, `text-muted-foreground`, `text-severity-hard`, `bg-primary`).

`CreatorProfileView` renders `<Region id="pricing" title="Pricing">` with the editor between the header and Metrics.

- [ ] **Step 1: Tests** (`vi.mock("@/lib/api")` with `POST` / `PATCH` spies; fake timers for the 200 ms)
  - lists the rows of `initial.listed` with their prices (`"€35,000.00"` for beer)
  - Own on Betting then typing `5` posts a preview whose body has `category_factors: { betting: 5 }`, and the row shows the mocked answer's `"€125,000.00"`
  - Never on Betting shows "Left out of offers" and the preview body has `refused_categories: ["betting"]`
  - typing `11` shows "Multipliers go from 0.01 to 10.", disables Save and sends no preview (Review Focus 2)
  - two previews answered in reverse order leave the second draft's prices on screen (Review Focus 5)
  - Save sends `PATCH` with the `toUpdateBody` shape, then shows the Saved line and hides the bar
  - a 422 with `detail` shows that detail in an alert; the draft is kept
  - Discard restores the rows and hides the bar
  - "Add a category" → Cars adds a Cars row and it counts as no change
  - `CreatorProfileView.test.tsx`: the profile fixture gains `pricing`; a "Pricing" heading renders before "Metrics"
- [ ] **Step 2:** Implement. **Step 3:** Commit `creator profile: Pricing section (#117)`.

### Task 8: The build-up on the offer card

**Files:** Create `frontend/lib/offer-build.ts`; Modify `frontend/components/OfferCreatorCard.tsx`; Test `frontend/lib/offer-build.test.ts`, `frontend/components/OfferCreatorCard.test.tsx`

**Interfaces — Produces:**
```ts
export interface BuildLine { what: string; why: string; own: boolean }
export function buildLines(c: OfferCreator): BuildLine[];   // [] without price_build
```
Lines: 1) `{ what: "€25,000.00", why: "base fee" }` or `{ what: "55.8K views × €10.00 CPM", why: "views × CPM" }` (`formatViews`, `formatEur`); 2) `{ what: "× 5 betting", why: "INNA's own rule", own: true }`, or why `"organization default"` for both `org` and `default`, with the category through `categoryLabel` in lower case; with no category: `{ what: "× 1", why: "no category on the brief" }`; 3) only when `partner_factor !== 1`: `{ what: "× 0.9 ecosystem partner", why: "partner discount" }`.

`OfferCreatorCard` renders `<ul aria-label="How the price is built">` under the price in both variants when there are lines. In the editable variant, while `edit.cpmEur !== creator.cpm_eur`, it renders the text "Price edited with the slider" instead.

- [ ] **Step 1: Tests**: `buildLines` for a premium creator with `factor_source: "creator"`, a cpm creator with `"org"`, a partner brand (three lines) and a creator without `price_build` (`[]`, Review Focus 4); the card shows "INNA's own rule" for the first, no list for the last, and "Price edited with the slider" after `edit.cpmEur` differs.
- [ ] **Step 2:** Implement. **Step 3:** Commit `offer card: price build-up (#117)`.
- [ ] **Step 4:** Push, `gh pr create` titled `Creator pricing rules: profile editor and offer build-up (#117)`, "Refs #117". Report the link and stop.

### Task 8b: Real-data check (when Raul asks for it; needs PR 2's branch)

- [ ] Copy `D:\Hackstage\deal-os\data\deal_os.db` to a scratch folder; start the app from the branch with `DATA_DIR` set to that folder, in its own window (an orphaned `next dev` gives worker exit 3221225794).
- [ ] Creators → INNA → Betting Own × 5 → Save. Creators → Selly → Betting Never → Save.
- [ ] Run a Betano brief: INNA's card reads €125,000.00 with "€25,000.00 base fee / × 5 betting, INNA's own rule"; Selly is under excluded with "Selly does not work with betting brands".
- [ ] Run a Coca-Cola brief: INNA reads €22,500.00 with the partner line; Selly is included at €10,800.00.
- [ ] A brief run calls Gemini, and the key allows 20 requests a day per model: use briefs whose run is cached where possible, and report a 429 instead of retrying.

---

## PR 3 · organization defaults · branch `be/117-org-pricing-rules` from PR 2's branch

### Task 9: The organization's rules in the backend

**Files:** Create `backend/app/api/pricing_rules.py`; Modify `backend/app/models/db.py`, `backend/app/models/schemas.py`, `backend/app/services/creator_pricing.py`, the API router that includes the others, `contracts/mocks/` (new `pricing_rules.json`); Test `backend/tests/test_pricing_rules_api.py`

**Interfaces — Produces:**
```python
# db.py: organizations.pricing_rules_json TEXT (SCHEMA and ADDED_COLUMNS); NULL = pricing.yaml
class PricingRules(BaseModel):
    other_factor: Factor                  # all other categories
    partner_factor: Factor                # ecosystem partner discount
    category_factors: dict[str, Factor]   # categories with their own default
class PricingRulesView(PricingRules):
    categories: list[str]                 # every shared category, for "Add a category"
def get_pricing_rules(conn, org_id: int) -> PricingRules: ...
def set_pricing_rules(conn, org_id: int, rules: PricingRules) -> PricingRules: ...   # ValueError("Unknown category: x")
def org_pricing(conn, org_id: int) -> PricingConfig: ...   # load_pricing() with brand_factor from the stored rules
```
`GET /api/pricing-rules` and `PUT /api/pricing-rules` (body `PricingRules`), both answering `PricingRulesView` for the current organization; 422 for an unknown category or a factor outside (0, 10].

- [ ] **Step 1: Tests**
```python
def test_get_defaults_come_from_the_config(client, world):
    got = client.get("/api/pricing-rules", headers=_h(world.org_a)).json()
    assert (got["other_factor"], got["partner_factor"]) == (1.0, 0.9)
    assert got["category_factors"] == {"betting": 1.8, "beer": 1.4, "energy_drinks": 1.15}
    assert len(got["categories"]) == 25
def test_put_then_get_and_other_org_is_untouched(client, world): ...   # org_a betting 2.0 → org_b still 1.8
def test_put_bad_rules_is_422(client, world): ...                      # {"casino": 2}; betting 0; partner 11
def test_org_rules_move_the_profile_prices(client, world): ...         # after betting 2.0, a 15000 base-fee creator's betting price is 30000.0
def test_org_rules_move_an_offer_price(conn, org): ...                 # price_creator with org_pricing(conn, org.id) → 30000.00
def test_removed_category_falls_back_to_other(client, world): ...      # PUT without betting, other 1.2 → betting price uses 1.2
```
- [ ] **Step 2:** Implement. **Step 3:** `pnpm types`; commit `pricing rules per organization (#117)`.

### Task 10: "Pricing rules" in Setup

**Files:** Create `frontend/lib/pricing-rules.ts`, `frontend/components/setup/PricingRules.tsx` (client), `frontend/components/setup/PricingRulesSection.tsx` (server loader, like `SetupCreatorList.tsx`); Modify `frontend/app/(console)/setup/page.tsx`; Test `frontend/lib/pricing-rules.test.ts`, `frontend/components/setup/PricingRules.test.tsx`

**Interfaces — Produces:**
```ts
export interface RulesDraft { rows: { category: string; value: string }[]; other: string; partner: string }
export function rulesDraft(rules: PricingRules): RulesDraft;
export function rulesError(d: RulesDraft): string | null;    // "Multipliers go from 0.01 to 10."
export function toRulesBody(d: RulesDraft): PricingRules;
```
The section sits between the sponsors and the creators, as in the mockup's second screen: one row per category with its own default (label, `×` input, a Remove button named `Remove <label>`), "Add a category" (a `<select>` of `PricingRulesView.categories` not listed; a new row starts at the "All other categories" value), "All other categories", "Ecosystem partner discount", and "Save pricing rules" with "Saved. The next offer run uses these rules." or the backend's message.

- [ ] **Step 1: Tests**: draft round-trip; `rulesError` for `"0"`, `""`, `"11"`; the component renders three rows from the fixture, Remove drops one, Save sends `PUT` with `toRulesBody`, a 422 shows its detail.
- [ ] **Step 2:** Implement. `PricingRulesSection` loads `GET /api/pricing-rules` and passes the whole view to `PricingRules`; `rulesDraft` takes the view.
- [ ] **Step 3:** Commit; push; `gh pr create` titled `Creator pricing rules: organization defaults (#117)`, "Refs #117". Report and stop.

---

## PR 4 · frontend · branch `fe/117-creator-details-setup-editor` from PR 3's branch

### Task 11: "Edit details" dialog

**Files:** Create `frontend/components/CreatorDetailsDialog.tsx`; Modify `frontend/components/CreatorProfileView.tsx`; Test `frontend/components/CreatorDetailsDialog.test.tsx`

**Interfaces — Produces:**
```tsx
"use client";
export function CreatorDetailsDialog(props: {
  creator: CreatorSummary; entities: Entity[]; onSaved?(creator: CreatorSummary): void;
}): JSX.Element;   // renders the "Edit details" button and the dialog (frontend/components/ui/dialog.tsx)
```
Fields: Name (required), Agency (`<select>`: the entities, plus "No agency" → `entity_id: null`), List (Roster / Watchlist buttons), and the read-only note: "YouTube, TikTok and Instagram handles can't be changed here: the posts, metrics and ledger belong to the account. To use another account, add the creator again in Setup." "Save details" sends `PATCH` with only the fields that changed; 409 and 422 show `actionErrorMessage`; success closes, calls `onSaved` and `router.refresh()`. `CreatorProfileView` loads `GET /api/entities` with the profile and puts the button at the right of the header.

- [ ] **Step 1: Tests**: opens with the creator's values; changing the name sends `{ name: "…" }` only; "No agency" sends `{ entity_id: null }`; a 409 shows "<name> already exists"; an empty name disables Save.
- [ ] **Step 2:** Implement. **Step 3:** Commit `creator profile: edit details (#117)`.

### Task 12: The editor in Setup's creator row

**Files:** Modify `frontend/components/setup/SetupCreators.tsx`; Test `frontend/components/setup/SetupCreators.test.tsx`

**Interfaces — Consumes:** `pricingSummary` (Task 6), `CreatorPricingEditor` (Task 7), `CreatorDetailsDialog` (Task 11), `frontend/components/ui/sheet.tsx`.

Each row gains a third line with `pricingSummary(c)` and an Edit button named `Edit <name>`. Edit opens a sheet titled with the creator's name; it loads `GET /api/creators/{creator_id}` and renders `CreatorPricingEditor` with `profile.pricing`, plus the `CreatorDetailsDialog` button. While loading it shows "Loading pricing…"; a failed load shows `actionErrorMessage`. `onSaved` replaces the row in `rows` (after `markLocalChange()`, as `retry` does) so the summary updates.

- [ ] **Step 1: Tests**: a row shows "Base fee €25,000 · Betting × 5"; Edit loads the profile and shows the Pricing table; saving in the sheet updates the row's summary; a failed load shows the message.
- [ ] **Step 2:** Implement. **Step 3:** Commit; push; `gh pr create` titled `Creator pricing rules: details and the Setup editor (#117)`, body "Closes #117" with the acceptance criteria ticked. Report and stop.

## Verification

- The tests named in each task are the checks; CI and the review pipeline run them on each PR (they are not run locally, see Global Constraints).
- `pnpm types` after Tasks 5 and 9 must leave no diff once committed (CI's `contract` check).
- Task 8b is the end-to-end check on real data, on a DB copy, when Raul asks for it.

## For Raul

- Tell Marcu before Task 3: this takes the Setup creator row and the offer-card build-up
  from #90 and changes `backend/app/models/schemas.py` and `contracts/`.
- Four PRs will not all merge before the 20:00 draft slot. PR 1 and PR 2 carry the demo
  story; PR 3 and PR 4 can follow.
- Execution: say when to start and which tasks. Tasks 2–5 are sequential (each uses the one
  before); Tasks 6–8 depend on Task 5's types; reviews are the pipeline's.
