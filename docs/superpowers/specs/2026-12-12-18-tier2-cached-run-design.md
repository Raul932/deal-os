# Tier 2, test briefs and the cached run (issue #18) — Design

## Context: what #18 is and why

A brief run today returns Tier 1 only. `assemble_offer` in `graphs/inbound.py` always sets `tier2` to an empty tier ("Tier 2 stays empty until #18"). Tier 2 is the cross-empire upsell from the feature structure: the same creators, plus the group's own inventory, meaning Vault slots in its films and shows and its owned events. That turns a creator deal into a bigger one. #18 (Phase 2c, H9–H10, Gate G2) builds it. It also proves the inbound run on the five test briefs (AC-03: a two-tier offer in under 60 s) and prepares an offline fallback run for the draft presentation at 20:00. The Vault fills in Phase 3, so until then Tier 2 shows owned events only, from config, never mock slots.

## Decisions (Raul, 2026-12-12)

1. **Festival partner rule.** Each owned event lists its partner brands. An event is left out of Tier 2 when one of its partners is a competitor of the asking brand. Example: Coca-Cola is a partner of Beach, Please! and NIBIRU, so a Pepsi brief gets no festival.
2. **Event prices sit per event** in `config/internal_assets.yaml` (`base_price_eur`). `pricing.py` turns them into euro figures. They are placeholders, like `pricing.yaml`.
3. **Demo organization events:** Beach, Please! and NIBIRU, the organizer's own festivals (prep pack, "Organiser" and the sponsor research table).
4. **Cached run = rerun offline.** Warm the caches with one full run of the demo brief, then prove the same run works with `DEMO_MODE=1` (every external call must hit the cache) and the offer opens. Record-and-replay and the full offline demo stay in #47 and #49.
5. **Keep Pepsi, add Coca-Cola.** The five test briefs stay as written. Brief 3 (Pepsi) proves the Hard Block on the only real paid soft-drink post (a creator's Coca-Cola ad, 8 Dec 2026), and its Tier 2 correctly has no festival. A sixth, fictional brief for Coca-Cola shows the festivals in Tier 2. The Pepsi run is the cached fallback.

## My calls (correct me)

- **Order inside Tier 2:** Vault slots first, then owned events, so a slot published during the demo is sure to appear (demo script, 1:45–3:15). Slots in the brief's own category come before adjacent ones. Within each group the order is fit score high to low (none last), then value high to low, then id. Events keep their file order. The walk is greedy: anything that would push the total over the cap is skipped, and the walk goes on, the same as `select_tier1`.
- **Cap and total:** cap = `cents(tier2_budget_multiplier × budget)`. Tier 2 total = `offer_total([Tier 1 total, *slot values, *event prices])`. Tier 2's creators are exactly Tier 1's list (included and over-budget, same flags).
- **Slots never offered:** a slot with `safety_flag` set (Brief 4: "Script A scene 5 must never be offered"), and a slot whose `blocked_brands` names the asking brand (folded). Only `status = 'published'` slots of productions in the run's organization are read.
- **Slot price = the stored `value_eur`.** Phase 3 sets it with `pricing.slot_price`, and a sales edit (`SlotUpdate.value_eur`) is the agreed price.
- **No category on the brief** (a brand outside the catalog whose suggested category is not in the catalog): only adjacent categories are searched. With neither, no slots are offered.
- **An organization with no entry** in `internal_assets.yaml` (every UI-created one) gets no events. Its Tier 2 equals Tier 1: no mock, no error.
- **Events fit every category.** There is no category filter on events: festivals sell to any consumer brand, and only the partner rule removes them. YAGNI until someone asks.
- **`slot_from_row` lives in `services/vault.py`,** so Phase 3 (#25, #27) reuses and extends it. Previews read `preview_paths_json` only if it already holds `SlotPreview` objects; otherwise they are `[]`, and #27 decides that format.
- **`offer_ids` on slots is not written here.** Tracking which offers carried a slot belongs to the Vault loop (#25).

## Non-goals

Music sync and cameo assets in Tier 2 (the AC names Vault slots and owned events only); a UI for editing owned events (out of scope in the plan); the `/api/vault` endpoint (stays a stub until #25); record-and-replay (#47 and #49); concepts (`generate_concepts`, Phase 5).

## Acceptance criteria → tasks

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
