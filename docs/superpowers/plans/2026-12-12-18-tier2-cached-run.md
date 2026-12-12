# Tier 2, test briefs and the cached run (issue #18) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** Every brief run returns a real Tier 2: Tier 1 plus published Vault slots in the brief's category (or an adjacent one) and the organization's owned events, up to 2.2 × budget. Then the five test briefs (and a Coca-Cola brief) run on real data, and one demo run works with the network off as the fallback for the draft.

**Architecture:** A new `query_vault` graph step runs beside `match_creators` and `audit_exposures`, which is where the plan's graph already puts it (`docs/plan/implementation-plan.md` → Pipeline specs). It reads published slots through a new `services/vault.py`, and the organization's owned events through a new `services/internal_assets.py` from `config/internal_assets.yaml` (keyed by org slug). `select_tiers` then builds Tier 2 greedily: slots first, then events, within the cap. `assemble_offer` fills `offer.tier2`. No response shape changes: `OfferTier.slots`, `OfferTier.internal_assets` and `InternalAsset` already exist, and the `query_vault` step is already in `contracts/mocks/events_brief_run.json`.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, LangGraph, SQLite, PyYAML.

**Spec:** `docs/superpowers/specs/2026-12-12-18-tier2-cached-run-design.md` (the text is in the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-18-tier2-cached-run.md` (Task 1 copies this plan there).
**Branch / worktree:** `git worktree add ../deal-os-18 -b be/18-tier2-cached-run origin/main` (one agent per working tree; `deal-os-17` belongs to the #17 agent). Tasks 1–5 do not need #17. **Do not push until Task 6.** Task 6 starts after #17 has merged: `git fetch && git rebase origin/main`, then the first push. This way the branch never needs a force-push. Expect conflicts with #17 in `graphs/inbound.py` (`InboundState`, `assemble_offer` parameters, `_match_node`) and in `tests/test_inbound*.py`. Keep both sides.

---

## Design (saved as the spec in Task 1)

### Context: what #18 is and why

A brief run today returns Tier 1 only. `assemble_offer` in `graphs/inbound.py` always sets `tier2` to an empty tier ("Tier 2 stays empty until #18"). Tier 2 is the cross-empire upsell from the feature structure: the same creators, plus the group's own inventory, meaning Vault slots in its films and shows and its owned events. That turns a creator deal into a bigger one. #18 (Phase 2c, H9–H10, Gate G2) builds it. It also proves the inbound run on the five test briefs (AC-03: a two-tier offer in under 60 s) and prepares an offline fallback run for the draft presentation at 20:00. The Vault fills in Phase 3, so until then Tier 2 shows owned events only, from config, never mock slots.

### Decisions (Raul, 2026-12-12)

1. **Festival partner rule.** Each owned event lists its partner brands. An event is left out of Tier 2 when one of its partners is a competitor of the asking brand. Example: Coca-Cola is a partner of Beach, Please! and NIBIRU, so a Pepsi brief gets no festival.
2. **Event prices sit per event** in `config/internal_assets.yaml` (`base_price_eur`). `pricing.py` turns them into euro figures. They are placeholders, like `pricing.yaml`.
3. **Demo organization events:** Beach, Please! and NIBIRU, the organizer's own festivals (prep pack, "Organiser" and the sponsor research table).
4. **Cached run = rerun offline.** Warm the caches with one full run of the demo brief, then prove the same run works with `DEMO_MODE=1` (every external call must hit the cache) and the offer opens. Record-and-replay and the full offline demo stay in #47 and #49.
5. **Keep Pepsi, add Coca-Cola.** The five test briefs stay as written. Brief 3 (Pepsi) proves the Hard Block on the only real paid soft-drink post (a creator's Coca-Cola ad, 8 Dec 2026), and its Tier 2 correctly has no festival. A sixth, fictional brief for Coca-Cola shows the festivals in Tier 2. The Pepsi run is the cached fallback.

### My calls (correct me)

- **Order inside Tier 2:** Vault slots first, then owned events, so a slot published during the demo is sure to appear (demo script, 1:45–3:15). Slots in the brief's own category come before adjacent ones. Within each group the order is fit score high to low (none last), then value high to low, then id. Events keep their file order. The walk is greedy: anything that would push the total over the cap is skipped, and the walk goes on, the same as `select_tier1`.
- **Cap and total:** cap = `cents(tier2_budget_multiplier × budget)`. Tier 2 total = `offer_total([Tier 1 total, *slot values, *event prices])`. Tier 2's creators are exactly Tier 1's list (included and over-budget, same flags).
- **Slots never offered:** a slot with `safety_flag` set (Brief 4: "Script A scene 5 must never be offered"), and a slot whose `blocked_brands` names the asking brand (folded). Only `status = 'published'` slots of productions in the run's organization are read.
- **Slot price = the stored `value_eur`.** Phase 3 sets it with `pricing.slot_price`, and a sales edit (`SlotUpdate.value_eur`) is the agreed price.
- **No category on the brief** (a brand outside the catalog whose suggested category is not in the catalog): only adjacent categories are searched. With neither, no slots are offered.
- **An organization with no entry** in `internal_assets.yaml` (every UI-created one) gets no events. Its Tier 2 equals Tier 1: no mock, no error.
- **Events fit every category.** There is no category filter on events: festivals sell to any consumer brand, and only the partner rule removes them. YAGNI until someone asks.
- **`slot_from_row` lives in `services/vault.py`,** so Phase 3 (#25, #27) reuses and extends it. Previews read `preview_paths_json` only if it already holds `SlotPreview` objects; otherwise they are `[]`, and #27 decides that format.
- **`offer_ids` on slots is not written here.** Tracking which offers carried a slot belongs to the Vault loop (#25).

### Non-goals

Music sync and cameo assets in Tier 2 (the AC names Vault slots and owned events only); a UI for editing owned events (out of scope in the plan); the `/api/vault` endpoint (stays a stub until #25); record-and-replay (#47 and #49); concepts (`generate_concepts`, Phase 5).

### Acceptance criteria → tasks

| AC (issue #18) | Task |
|---|---|
| Test for `query_vault`: only published slots of the org, category equal or adjacent; drafts, other categories and other orgs left out | 2 |
| Tier 2 = Tier 1 + Vault slots + owned events from the org's `internal_assets.yaml`; total ≤ multiplier × budget; every price from `pricing.py` | 1, 3, 4 |
| Until Phase 3 fills the Vault, Tier 2 shows owned events only; no mock slot served | 4, 6 |
| 5 test briefs on the demo org + 1 on a UI-created org; durations logged in the issue | 5, 6 |
| AC-03: a real brief → two-tier offer in under 60 s with a cached index | 5, 6 |
| Brief 3 (Pepsi) hard-blocks every creator with a Coca-Cola paid post inside 60 days; Brief 5 (Revolut) parses the English brief with its exclusions | 6 |
| By 19:30 the demo-story brief replays from the cache with the network off, and the offer opens with all its data | 6 |
| After 19:30 the inbound response shapes do not change before the draft: `pnpm check:types` shows no diff | 6 |

---

## Global Constraints

- Python only through `uv run` from `backend/`. Backend lane only. **No shared files are touched**: `schemas.py`, `contracts/` and `.env.example` stay as they are, so there is nothing to tell Dev 2 except the 19:30 freeze.
- No euro figure is computed outside `services/pricing.py`. Use `cents`, `offer_total` and the two new functions. No float sums in `inbound.py`.
- Every DB read is scoped to the run's `org_id` (slots through `productions.org_id`).
- Never present mock data as live. Nothing in this issue reads `contracts/mocks/`.
- Brand names compare through `fold` from `services/orgs.py`, the same as the rest of the run.
- `pnpm check:be` green after every task; `pnpm check` (includes `check:types`) before the PR.

## Review Focus

1. **An organization with no entry in `internal_assets.yaml`** (UI-created): no events, no error, Tier 2 = Tier 1. Test in Task 1 (`test_owned_events_unknown_org_is_empty`) and Task 4 (`test_run_tier2_without_events_equals_tier1`).
2. **A partner spelled differently** from the competitor ("Coca Cola", a name variant): the event is still left out. Test in Task 1 (`test_owned_events_partner_matches_any_spelling`).
3. **Only a later, cheaper item fits under the cap:** the first event is too big, the second fits. It is skipped, not stopped. Test in Task 3 (`test_select_tier2_skips_what_does_not_fit`).
4. **A brief with no category and no adjacent categories:** `query_vault` returns `[]` and runs no query with an empty `IN ()`. Test in Task 2 (`test_query_vault_no_categories_is_empty`).
5. **Category case differs** between the slot ("Soft_Drinks") and the brief ("soft_drinks"): still matched. Test in Task 2 (`test_query_vault_category_case_insensitive`).

---

### Task 1: Owned events from config; spec and plan in the repo

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-18-tier2-cached-run-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-18-tier2-cached-run.md` (this plan)
- Create: `backend/config/internal_assets.yaml`, `backend/app/services/internal_assets.py`
- Modify: `backend/app/config.py` (`INTERNAL_ASSETS_PATH = BACKEND_ROOT / "config" / "internal_assets.yaml"`), `backend/app/services/pricing.py`
- Test: `backend/tests/test_internal_assets.py`, `backend/tests/test_pricing.py`

**Interfaces:**
- Consumes: `InternalAsset`, `InternalKind` (`schemas.py`); `AskingBrand` (`services/severity.py`, `.competitors` holds every spelling); `fold` (`services/orgs.py`); `cents`.
- Produces:
  - `pricing.internal_asset_price(base_price_eur: float) -> float` = `cents(base_price_eur)`.
  - `pricing.tier2_cap(budget_eur: float, cfg: PricingConfig | None = None) -> float` = `cents(budget_eur × cfg.tier2_budget_multiplier)`.
  - `internal_assets.AssetEntry` (Pydantic, `extra="forbid"`): `id: str`, `kind: InternalKind`, `name: str`, `description: str`, `base_price_eur: float` (`gt=0`), `partners: list[str] = []`.
  - `internal_assets.load_internal_assets(path: Path | None = None) -> dict[str, list[AssetEntry]]`, keyed by org slug. It reads the file on every call (so an edit needs no restart) and raises `ValueError` on a duplicate `id` within an org.
  - `internal_assets.owned_events(org_slug: str, asking: AskingBrand, path: Path | None = None) -> OwnedEvents` where `@dataclass(frozen=True) class OwnedEvents: offered: list[InternalAsset]; left_out: list[tuple[str, str]]` holds (event name, the competitor partner). Only `kind == "owned_event"` entries are returned. Price via `internal_asset_price`. An event is left out when `fold(partner)` equals `fold` of any name in `asking.competitors`, with spaces and punctuation also ignored (so "Coca Cola" matches "Coca-Cola"; `fold` alone keeps the hyphen).

- [ ] **Step 1: Failing tests** (YAML written to `tmp_path`):
  - `test_internal_asset_price_rounds_half_up`: `internal_asset_price(2.675) == 2.68`. `test_tier2_cap`: budget 40000 with multiplier 2.2 gives `88000.0`; budget 333.33 gives `cents(733.326) == 733.33`.
  - `test_owned_events_offered_with_prices`: an org with two events (base 25000 and 20000), no partner conflict → both offered, in file order, `price_eur` 25000.0 and 20000.0, `kind == "owned_event"`.
  - `test_owned_events_left_out_for_competitor_partner`: an event with partners `["Coca-Cola"]` and asking competitors `("Coca-Cola",)` → `offered == []`, `left_out == [("Beach, Please!", "Coca-Cola")]`.
  - `test_owned_events_partner_matches_any_spelling`: partner `"Coca Cola"`, asking competitors `("Pepsi-Co", "Coca-Cola")` → left out (fold matches).
  - `test_owned_events_own_partner_is_offered`: asking brand `"Coca-Cola"` (partner, not competitor) → offered.
  - `test_owned_events_unknown_org_is_empty`, `test_owned_events_skips_other_kinds` (a `music_sync` entry is not returned).
  - `test_load_internal_assets_rejects_duplicate_id` and `test_load_internal_assets_rejects_unknown_kind` → `ValueError` / `ValidationError`.
  - `test_shipped_internal_assets_file_loads`: the real `config/internal_assets.yaml` loads, and `global-records-group` has the two festivals.
- [ ] **Step 2:** `uv run pytest tests/test_internal_assets.py tests/test_pricing.py -v` → new tests FAIL.
- [ ] **Step 3: Implement.** The shipped file:
  ```yaml
  # Owned events, catalog tracks and cameos per organization slug (plan: internal_assets.yaml).
  # base_price_eur values are placeholders, like pricing.yaml: tune in Phase 6.
  # partners: brands with a deal at the event; a competitor of one of them gets no offer.
  global-records-group:
    - id: owned-event-beach-please
      kind: owned_event
      name: "Beach, Please!"
      description: "Stage branding and sampling at the group's own summer festival"
      base_price_eur: 25000
      partners: [Coca-Cola, eMAG]
    - id: owned-event-nibiru
      kind: owned_event
      name: "NIBIRU"
      description: "Brand activation and on-site presence at the group's own festival"
      base_price_eur: 20000
      partners: [Coca-Cola, eMAG, KFC]
  ```
  The partners come from `docs/plan/prep-pack.md` (the sponsor research table: Coca-Cola's festival promotion with both festivals; eMAG's partnership with both; KFC inside NIBIRU). If the prep pack names Lidl's festival, add it there. Spell each partner as the sponsor catalog does.
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** spec, plan, config, service, pricing, tests: `Owned events config and Tier 2 prices; spec and plan for #18 (#18)`.

### Task 2: `query_vault`: published slots in the brief's categories

**Files:**
- Create: `backend/app/services/vault.py`
- Test: `backend/tests/test_vault.py`

**Interfaces:**
- Consumes: `Slot`, `SuggestedBrand`, `BlockedBrand`, `SceneRewrite`, `SlotPreview` (`schemas.py`); `fold`.
- Produces:
  - `vault.slot_from_row(row: sqlite3.Row) -> Slot`. The row comes from `placement_slots s JOIN productions p ON p.id = s.production_id`, selecting `s.*`, `p.title AS production_title`, `p.type AS production_type`. JSON columns are parsed. `rewrites_json` NULL → `rewrite=None`. `preview_paths_json` is parsed as `list[SlotPreview]` if valid, else `[]`.
  - `vault.query_vault(conn, org_id: int, category: str | None, adjacent: Sequence[str], brand: str) -> list[Slot]`. Published, `safety_flag = 0`, not blocked for `brand`, `LOWER(category)` in the folded category set. Ordered: own category first, then adjacent; then `fit_score DESC` (NULL last), `value_eur DESC`, `id`.

- [ ] **Step 1: Failing tests.** A helper `_slot(conn, production_id, category, *, status="published", fit=3, value=5000.0, safety=False, blocked=())` inserts a row; `_production(conn, org_id, title, type="film")` inserts a production (`budget_eur`, `created_at` required).
  - `test_query_vault_returns_only_published_org_slots_in_categories` (**the AC test**): org A has a published `soft_drinks` slot, a published `energy_drinks` slot (adjacent), a `draft` `soft_drinks` slot, an `approved` one, a published `banking` slot; org B has a published `soft_drinks` slot. `query_vault(conn, A, "soft_drinks", ["energy_drinks"], "Pepsi")` returns exactly the two published A slots, `soft_drinks` first.
  - `test_query_vault_orders_by_fit_then_value`: three own-category slots (fit 2 / €9000, fit 3 / €1000, fit 3 / €4000) → ids in the order fit 3 €4000, fit 3 €1000, fit 2 €9000.
  - `test_query_vault_leaves_out_unsafe_and_blocked`: a `safety_flag=1` slot, and a slot whose `blocked_brands_json` names `"pepsi"` → both left out for brand `"Pepsi"`. The blocked one is still returned for `"Fanta"`.
  - `test_query_vault_category_case_insensitive` (slot `"Soft_Drinks"`), `test_query_vault_no_categories_is_empty` (`category=None, adjacent=[]` → `[]`).
  - `test_slot_from_row_maps_production_fields`: `production_title`, `production_type`, `source_lines`, `is_internal`, `offer_ids` round-trip.
- [ ] **Step 2:** `uv run pytest tests/test_vault.py -v` → FAIL.
- [ ] **Step 3:** Implement. Build the `IN (...)` placeholders from the folded category set. Return early when it is empty. Filter `blocked_brands` in Python after the query (it is JSON).
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `query_vault: published slots in the brief's categories (#18)`.

### Task 3: Select Tier 2 and put it in the offer

**Files:**
- Modify: `backend/app/graphs/inbound.py` (`select_tier2`, `Tier2Pick`, `assemble_offer`)
- Test: `backend/tests/test_inbound.py`

**Interfaces:**
- Consumes: `tier2_cap`, `offer_total` (`pricing.py`); `Slot`, `InternalAsset`; `Tier1Pick` (existing).
- Produces:
  - `@dataclass class Tier2Pick: slots: list[Slot]; internal_assets: list[InternalAsset]; total_eur: float; cap_eur: float`
  - `select_tier2(tier1_total: float, slots: Sequence[Slot], events: Sequence[InternalAsset], budget_eur: float, cfg: PricingConfig | None = None) -> Tier2Pick`. Greedy over slots (in the given order) and then events. An item is added when `offer_total([tier1_total, *picked prices, item price]) <= cap`, otherwise skipped. `total_eur` = that sum; with nothing picked, it equals `tier1_total`.
  - `assemble_offer(..., tier2: Tier2Pick, ...)` (new keyword parameter): `tier2=OfferTier(creators=<Tier 1's creators list>, slots=tier2.slots, internal_assets=tier2.internal_assets, total_eur=tier2.total_eur)`. Update its docstring (drop "Tier 2 stays empty until #18").

- [ ] **Step 1: Failing tests** (budget 10000, multiplier 2.2 → cap 22000; Tier 1 total 9000):
  - `test_select_tier2_slots_then_events_within_cap`: slots €6000, €5000; event €2000 → all three are picked (total 22000.0 = cap).
  - `test_select_tier2_skips_what_does_not_fit`: events €15000, €4000 → the €15000 one is skipped and the €4000 one is picked; total 13000.0.
  - `test_select_tier2_nothing_fits_equals_tier1`: one event €20000 → nothing picked; total 9000.0.
  - `test_select_tier2_total_is_cent_exact`: Tier 1 total 0.1, items 0.2 and 0.3 (budget 100) → total `0.6`, not `0.6000000000000001`.
  - `test_assemble_offer_fills_tier2`: Tier 2's `creators` equals Tier 1's; slots and assets as picked; `tier2.total_eur == offer_total([tier1.total_eur, *values])`; Tier 1 unchanged.
- [ ] **Step 2:** `uv run pytest tests/test_inbound.py -k "tier2" -v` → FAIL.
- [ ] **Step 3:** Implement. Existing `assemble_offer` callers in tests pass an empty `Tier2Pick(slots=[], internal_assets=[], total_eur=tier1.total_eur, cap_eur=...)`. Add a small `_empty_tier2` test helper if more than two tests need it.
- [ ] **Step 4:** `uv run pytest tests/test_inbound.py -v` → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Tier 2: Tier 1 plus slots and owned events within 2.2 × budget (#18)`.

### Task 4: The `query_vault` step in the run

**Files:**
- Modify: `backend/app/graphs/inbound.py` (`STEPS`, `InboundState`, `_vault_node`, `_vault_detail`, `_select_node`, `_select_detail`, `_assemble_node`, `build_inbound_graph`)
- Test: `backend/tests/test_inbound_graph.py`

**Interfaces:**
- Consumes: `query_vault` (Task 2), `owned_events`, `OwnedEvents` (Task 1), `select_tier2`, `Tier2Pick` (Task 3); the org's slug (`SELECT slug FROM organizations WHERE id = ?`, or the existing getter in `services/orgs.py` if there is one).
- Produces: `STEPS = ("parse_brief", "expand_competitors", "match_creators", "audit_exposures", "query_vault", "select_tiers", "compute_pricing", "assemble_offer", "save_offer")`. `InboundState` gains `vault_slots: list[Slot]`, `events: OwnedEvents`, `tier2: Tier2Pick`. Edges: `expand_competitors → query_vault`; `[match_creators, audit_exposures, query_vault] → select_tiers`.
- `_vault_node` calls `query_vault(conn, org_id, brief.category, expansion.adjacent_categories if expansion else [], asking.brand)` and `owned_events(slug, asking)`.
- Details (exact copy):
  - `query_vault`: `f"{n} Vault slots · {m} owned events"`, plus `f" · {k} left out: a competitor is a partner"` when `k > 0`.
  - `select_tiers`: the existing text, plus `f" · Tier 2: {len(slots)} slots, {len(assets)} events"`.
  - `compute_pricing`: `f"Tier 1 {_eur(t1)} of {_eur(budget)} · Tier 2 {_eur(t2)} of {_eur(cap)}"`.

- [ ] **Step 1: Failing tests** (`internal_assets` path monkeypatched to a `tmp_path` YAML keyed by the test org's slug):
  - `test_run_has_query_vault_step`: the event steps, in order, match `STEPS` (running/done pairs); `query_vault` is done before `select_tiers` starts.
  - `test_run_tier2_owned_events_only_until_vault_fills` (AC: no mock slot): no slots in the DB, one event in the YAML → the saved offer has `tier2.slots == []`, one internal asset, `tier2.total_eur == offer_total([tier1.total_eur, event price])`.
  - `test_run_tier2_includes_published_slot`: one published slot in the brief's category → it is in `tier2.slots`.
  - `test_run_tier2_without_events_equals_tier1`: the org is absent from the YAML → `tier2.creators == tier1.creators`, `tier2.total_eur == tier1.total_eur`.
  - `test_run_pepsi_gets_no_coke_festival`: event partners `[Coca-Cola]`, Pepsi brief with Coca-Cola as a catalog competitor → no internal assets, and the `query_vault` detail says `1 left out`.
  - Update any existing test that asserts the old step list or the old details.
- [ ] **Step 2:** `uv run pytest tests/test_inbound_graph.py -v` → new tests FAIL.
- [ ] **Step 3:** Implement. The node opens its own connection (`with closing(connect())`), like the others.
- [ ] **Step 4:** `uv run pytest -q` → PASS; `pnpm check:be`; from the root, `pnpm check:types` → no diff (no shape changed).
- [ ] **Step 5: Commit** `query_vault step: Tier 2 in every brief run (#18)`.

### Task 5: Test briefs and a timed, Tier 2–aware `run_brief`

**Files:**
- Create: `backend/scripts/briefs/brief1_bolt_food.txt` (verbatim from `docs/plan/prep-pack.md` → "Five test briefs", BRIEF 1), `backend/scripts/briefs/brief6_coca_cola.txt` (below)
- Modify: `backend/scripts/run_brief.py`
- Test: the file that imports `scripts.run_brief` (`grep -l "scripts.run_brief" backend/tests`), or a new `backend/tests/test_run_brief.py`

Briefs 4 and 5 arrive with #17 (`brief4_ursus.txt`, `brief5_revolut.txt`). Do not add them here, or the rebase conflicts.

`brief6_coca_cola.txt` (fictional, like the others; never presented as a real brief):
```text
BRIEF 6 — Coca-Cola (test, fictiv)
Buget: 45.000 EUR. Activare de vară în jurul festivalurilor și al muzicii live.
Public țintă: 18–30 de ani, România.
Obiectiv: Coca-Cola prezentă în momentele de petrecere și de festival ale verii.
Mesaje obligatorii: „Gustul care adună prietenii”.
Interdicții: fără alcool în cadru, fără pariuri.
```

**Interfaces:**
- `recompute(offer: Offer) -> str` also checks Tier 2: `tier2.total_eur == offer_total([tier1.total_eur, *slot values, *asset prices])`, and `tier2.total_eur <= tier2_cap(budget)`. The message on failure is `"MISMATCH tier2 total: ..."` / `"OVER CAP tier2: ..."`.
- `main` times the `POST /api/briefs/run` call (`time.perf_counter`) and prints `run: {seconds:.1f} s`. It prints a `TIER 2` section: every slot (`production · scene · category · €value`) and asset (`name · €price`), then `total: €X of €cap`.

- [ ] **Step 1: Failing tests:** `test_recompute_checks_tier2_total` (an `Offer` built from `contracts/mocks/offer.json` via `Offer.model_validate`, used only as a test fixture: `OK`; set `tier2.total_eur` off by 0.01 → `MISMATCH tier2 total`), and `test_recompute_flags_tier2_over_cap`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Test briefs 1 and 6; run_brief checks Tier 2 and times the run (#18)`.

### Task 6: Real data: the briefs, the offline fallback, the freeze, PR

**Starts after #17 has merged.** Needs Raul's laptop (`.env`, `data/`). Before 19:30.

- [ ] **Step 1: Rebase and check.** `git fetch && git rebase origin/main`; resolve the `inbound.py` conflicts (keep #17's audience matching and this Tier 2). Then `pnpm check` → green.
- [ ] **Step 2: Six briefs on the demo org**, each run twice so the second one is on a warm cache: `uv run python -m scripts.run_brief scripts/briefs/<file>` for brief1 … brief6. Expected for each: `recompute: OK`, `run:` under 60 s (AC-03), and Tier 2 present. Brief 3 (Pepsi): every creator with a Coca-Cola paid post inside 60 days is in `EXCLUDED` as `hard_block` with evidence, and Tier 2 has **no** festival. Brief 5 (Revolut): the English brief parses, and its exclusions (crypto, gambling, get-rich-quick) are in `parsed_brief.exclusions`. Brief 6 (Coca-Cola): Tier 2 lists Beach, Please! and NIBIRU within the cap. Fix any matching or audit error found (failing test first), then commit `Fix <what> found by the test briefs (#18)`.
- [ ] **Step 3: An org created in the UI.** With `pnpm dev`, create an org in the Setup screens if Dev 2's are merged (#53, #54). Otherwise use the same API calls the UI makes (`POST /api/orgs`, sponsor, creator) and say so in the issue. Add one sponsor and two creators, then `run_brief scripts/briefs/brief2_glovo.txt --org <slug>` → a priced offer whose Tier 2 equals Tier 1 (no events for that org, no mock).
- [ ] **Step 4: Durations in the issue.** `gh issue comment 18` with a table: brief, org, cold and warm `run:` seconds, Tier 1 and Tier 2 totals, Hard Blocks.
- [ ] **Step 5: Offline fallback (by 19:30).** After the warm Pepsi run, turn the network off (Wi-Fi off). Run `DEMO_MODE=1 uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt` → `recompute: OK`, same Hard Block, no `CacheMissError`. With `DEMO_MODE=1 pnpm dev`, open the new offer in the Deal Room → creators, evidence frames, Tier 1/Tier 2 load. Note anything that needs the network (for example remote avatars) in the issue for #49. Record the offer id and the command in the issue.
- [ ] **Step 6: Freeze at 19:30.** `pnpm check:types` → no diff. Raul tells Dev 2 the inbound shapes are frozen until the draft. Any later inbound PR must keep `pnpm check:types` clean.
- [ ] **Step 7: PR.** Tick the issue's checklist and acceptance criteria that passed. `git push -u origin be/18-tier2-cached-run` (the first push), then `gh pr create` with "Closes #18", the ticked AC and the durations table. `gh pr checks --watch`; fix red checks. **Stop: do not merge.** Report the PR link.

---

## Verification (end to end)

- `pnpm check` green (ruff, pyright strict, pytest, frontend, `check:types` with no diff).
- `run_brief` on briefs 1–6: `recompute: OK` (Tier 1 and Tier 2), every run under 60 s, Pepsi without festivals, Coca-Cola with both festivals, and the UI-created org with Tier 2 = Tier 1.
- `DEMO_MODE=1` Pepsi run with the network off succeeds, and the offer opens in the Deal Room.
- Issue #18 holds the durations table, the offline-run note and the ticked AC.
