# R1 (#158) Radar real numbers — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Steps use `- [ ]`.
> Saved after approval to `docs/superpowers/plans/2026-12-12-158-radar-real-numbers.md` and committed with the spec.

## Context

On real data (org 1) most Radar campaigns show 0 views, €0 spend and a 0% score: no follower
file exists, unknown spend is stored as 0, and the score is a product relative to the scan's
top campaign. R1 makes every campaign carry a real number or a labelled estimate, and every
opportunity a weighted-sum score whose parts the card shows ("Why 64%").

**Goal:** weighted-sum opportunity score with stored parts, a spend floor per budget tier, reel plays on import, and a "Why N%" disclosure on the card.
**Architecture:** score parts computed in `app/graphs/radar.py` from config in `pricing.yaml`; euro floor in `services/pricing.py`; parts stored as JSON on `opportunities`; contract via `schemas.py` + `pnpm types`; card disclosure in `frontend/components/radar/`.
**Tech stack:** FastAPI, Pydantic v2, SQLite, pytest; Next.js 16, vitest, Tailwind.
**Spec:** `docs/superpowers/specs/2026-12-12-158-radar-real-numbers-design.md`
**Branch:** `fe/158-radar-real-numbers` (exists, spec committed).

AC = acceptance criteria of #158: AC1 IG campaigns with followers show "~N views (estimate)" and spend > €0 · AC2 no score 0 with a paid post · AC3 card shows parts, pytest per part, weights from pricing.yaml · AC4 euros only in pricing.py.

## Global constraints

- Only named test files run: `uv run pytest tests/<file>.py -q` from `backend/`; `pnpm --dir frontend test <path>`; ruff/pyright/eslint on touched files; `pnpm --dir frontend typecheck`. Never `pnpm check*`, bare pytest, `next build`.
- `pnpm types` after schema changes; commit `contracts/openapi.json` + `frontend/lib/types.ts`.
- Unknown is never shown or stored as 0; every estimate/floor says "(estimate)".
- No euro arithmetic outside `services/pricing.py`; no LLM numbers.
- `ScorePartKey` lives in `app/config.py` (schemas imports config; config must not import schemas) and is re-exported from `schemas.py`.

## Review focus (each pinned by a test in the owning task)

1. Opportunity rows saved before this change (`score_parts_json = '[]'`) → card shows plain "Score N%", no button. (Task 6)
2. Campaign mixing one priced creator and one unknown → summed known price, `spend_is_floor` False. (Task 3)
3. `pricing.yaml` weights missing a key or not summing to 1 → `load_pricing` raises. (Task 1)
4. Last post dated after `today` (timezone) → recency clamps to 1, never > 1. (Task 2)
5. Views unknown → views part +0 with `estimated` False; estimated views → `estimated` True. (Task 2)

---

### Task 1: Config — score weights and spend floor (AC3, AC4)

**Files:** Modify `backend/config/pricing.yaml`, `backend/app/config.py`, `backend/app/services/pricing.py`. Test `backend/tests/test_pricing.py`.
**Produces:** `ScorePartKey = Literal["recency","paid_posts","creators","views","budget_tier","contact"]` and `SCORE_PART_KEYS: tuple[ScorePartKey, ...]` (that order) in `app/config.py`; `OpportunityScoreConfig(weights: dict[ScorePartKey, float], paid_posts_cap: int, creators_cap: int, views_reference: int)`; `PricingConfig.opportunity_score`, `PricingConfig.radar_spend_floor_eur: dict[str, float]`; `pricing.spend_floor(tier: str, cfg: PricingConfig | None = None) -> float`.

- [ ] Tests in `test_pricing.py`: `test_spend_floor_per_tier` (low 1000.0, mid 2500.0, high 5000.0 from `load_pricing()`); `test_score_weights_sum_to_one` (sum of `CFG.opportunity_score.weights.values()` ≈ 1, keys == set(SCORE_PART_KEYS)); `test_score_weights_must_sum_to_one` (model_validate of yaml dict with recency 0.5 → `ValidationError`); `test_score_weights_need_every_key` (drop `contact` → `ValidationError`); `test_paid_posts_weight_must_be_positive` (paid_posts 0, recency +0.20 → `ValidationError`).
- [ ] Run `uv run pytest tests/test_pricing.py -q` → new tests FAIL.
- [ ] Add the two yaml blocks exactly as in the spec §2/§3 (with their comments). Add `OpportunityScoreConfig` (`extra="forbid"`, caps and reference `Field(gt=0)`, validator: keys == all six, each ≥ 0, `paid_posts` > 0, |sum − 1| ≤ 1e-6). Add `spend_floor` next to `counter_budget` in `pricing.py`, returning `cents(cfg.radar_spend_floor_eur[tier])`.
- [ ] Run `uv run pytest tests/test_pricing.py -q` → PASS. Commit.

### Task 2: Score parts in the scan (AC2, AC3)

**Files:** Modify `backend/app/models/schemas.py`, `backend/app/services/radar.py` (drafts), `backend/app/graphs/radar.py`. Test `backend/tests/test_radar.py`.
**Consumes:** Task 1. `best_contact(conn, org_id, brand)` from `app/services/brand_contacts.py`.
**Produces:**
- `schemas.ScorePart(BaseModel)`: `key: ScorePartKey; label: str; value: float; points: float; estimated: bool = False`. Labels: Recency, Paid posts, Creators, Views, Budget tier, Contact found.
- `CampaignDraft.post_count: int = 0` (set to `len(cluster.posts)` in `describe_campaign`).
- `OpportunityDraft.score_parts: list[ScorePart] = field(default_factory=list)`.
- `score_parts(*, post_count: int, creator_count: int, total_views: int | None, views_estimated: bool, days_since_last_post: int, budget_tier: BudgetTier, has_contact: bool, cfg: PricingConfig) -> list[ScorePart]` in `graphs/radar.py`, parts in `SCORE_PART_KEYS` order, `value` and `points` rounded to 4 decimals.
- `opportunity_score(parts: Sequence[ScorePart], cfg: PricingConfig) -> float` = round(Σ weight × value, 4) using the unrounded weight × value per part.

Part values (spec §2): recency `exp(-max(days,0)/opportunity_decay_days)`; paid_posts `min(n/paid_posts_cap,1)`; creators `min(n/creators_cap,1)`; views `min(log10(1+v)/log10(1+views_reference),1)`, unknown → 0; budget_tier `budget_tier_weight[tier]`; contact 1.0/0.0. `estimated` = True only on views when `views_estimated` and views known.

- [ ] Replace `test_score_matches_hand_calculation`, `test_zero_max_views_scores_zero`, and the `opportunity_score(...)` asserts in `test_opportunities_sorted_by_score` / `test_same_brand_score_uses_the_campaign` with:
  - `test_score_one_post_unknown_views` — post_count 1, creators 1, views None, days 0, mid, no contact → score `0.4525` (0.25 + 0.04 + 0.05 + 0.1125); views part points 0.0, `estimated` False.
  - `test_score_full_marks` — 5 posts, 3 creators, 500 000 views, days 0, high, contact → `1.0`.
  - `test_score_parts_values` — 50 000 views → views value `0.8245`; 10 posts → paid_posts value 1.0; days 14 → recency `0.3679`; future day (days −2) → recency 1.0.
  - `test_score_weights_come_from_config` — config with weights recency 0.9999, paid_posts 0.0001, others 0 (valid per Task 1); 1 post, days 0 → score `0.9999` (0.9999 + 0.0001 × 0.2, rounded).
  - `test_estimated_views_part_is_marked` — views_estimated True, views 10 000 → views part `estimated` True.
  - `test_contact_part_counts_a_usable_contact` (conn, org) — insert a contact for Glovo via `brand_contacts.import_contacts`; Glovo opportunity has contact value 1.0, Bolt Food 0.0.
  - `test_campaign_with_unknown_views_scores_above_zero` (conn, org) — `draft(views=None, post_count=1)` (helper sets `total_views=None`) → every opportunity score > 0 (AC2).
  - `test_opportunities_sorted_by_score` keeps its sort assert; Glovo's score equals `opportunity_score(glovo.score_parts, CFG)`.
- [ ] `draft()` helper gains `post_count: int = 2` and accepts `views: int | None`. Run `uv run pytest tests/test_radar.py -q` → new tests FAIL.
- [ ] Implement; in `score_opportunities` drop `max_views`, build parts per opportunity (campaign-level inputs from the draft, tier and `best_contact` per opportunity brand), store on `OpportunityDraft`. Sorting unchanged.
- [ ] Run `uv run pytest tests/test_radar.py -q` → PASS. Commit.

### Task 3: Spend floor (AC1, AC4)

**Files:** Modify `backend/app/graphs/radar.py` (`describe_campaign`), `backend/app/services/radar.py` (`CampaignDraft.spend_is_floor: bool = False`). Test `backend/tests/test_radar.py`.
**Consumes:** `spend_floor` (Task 1), `find_sponsor` (already imported in graphs/radar.py).

- [ ] Tests: rewrite `test_instagram_campaign_with_no_views_shows_spend_unknown` → `test_instagram_campaign_with_no_views_gets_the_floor`: `est_spend_eur == 2500.0` (Wolt, catalog tier mid), `spend_is_floor` True, `total_views` None, same_brand `est_budget_eur == 2500.0`; after `save_scan`, `list_campaigns` shows 2500.0 (the save/list part moves to Task 4 once columns exist — keep only draft asserts here). Add `test_floor_uses_the_brand_tier` (sponsor tier high → 5000.0; brand outside catalog → 2500.0) and `test_one_known_price_means_no_floor` (one creator with views, one without → summed known price, `spend_is_floor` False).
- [ ] Run → FAIL. Implement: when `known_prices` is empty, `spend = spend_floor(tier, cfg)`, `spend_is_floor=True`. Run `uv run pytest tests/test_radar.py -q` → PASS. Commit.

### Task 4: Storage, API contract, types (AC1, AC3)

**Files:** Modify `backend/app/models/db.py`, `backend/app/services/radar.py` (`save_scan`, `_campaign_from_row`, `_opportunity_from_row`), `backend/app/models/schemas.py`, `contracts/mocks/opportunities.json`, `contracts/mocks/campaigns.json`; generated `contracts/openapi.json`, `frontend/lib/types.ts`. Tests `backend/tests/test_radar_store.py`, `test_radar_api.py`, `test_radar.py`, `test_radar_counter.py`, `test_radar_graph.py`.
**Produces:** `Opportunity.score_parts: list[ScorePart] = []`, `Opportunity.budget_is_floor: bool = False`, `Campaign.spend_is_floor: bool = False`.

- [ ] Tests: `test_score_parts_round_trip` and `test_spend_is_floor_round_trip` in `test_radar_store.py` (save a draft with parts/floor, list → same parts, `budget_is_floor` True, `spend_is_floor` True); `test_old_rows_have_no_parts` (insert opportunity row without `score_parts_json` → `score_parts == []`); `test_scan_then_feed` in `test_radar_api.py` asserts every opportunity JSON has 6 `score_parts` and a `budget_is_floor` key. Restore the save/list asserts dropped in Task 3.
- [ ] Run those files → FAIL. Implement: migrations `("opportunities","score_parts_json","TEXT NOT NULL DEFAULT '[]'")`, `("campaigns","spend_is_floor","INTEGER NOT NULL DEFAULT 0")` and the same columns in `SCHEMA`; write/read them (TypeAdapter `list[ScorePart]` for JSON); `budget_is_floor` from the joined campaign's `spend_is_floor` (add `c.spend_is_floor AS campaign_spend_is_floor` to `_OPPORTUNITY_SELECT`).
- [ ] Add the new fields to both mocks (realistic parts summing to each mock score ±0.01). `pnpm types` from repo root.
- [ ] Run `uv run pytest tests/test_radar_store.py tests/test_radar_api.py tests/test_radar.py tests/test_radar_counter.py tests/test_radar_graph.py -q` → PASS; `uv run ruff check`, `ruff format --check`, `pyright` on touched files. Commit (incl. generated files).

### Task 5: Reel plays on import and Chrome prompts (AC1)

**Files:** Modify `backend/app/services/instagram_import.py` (line ~76), `docs/plan/radar-chrome-prompts.md`. Test `backend/tests/test_instagram_import.py`.

- [ ] Tests: `test_reel_plays_used_when_no_view_count` (`videoPlayCount` 12000, `videoViewCount` null → views 12000); `test_view_count_wins_over_plays` (both → `videoViewCount`).
- [ ] FAIL → implement `views = as_int(videoViewCount)`, else `as_int(videoPlayCount)` → PASS.
- [ ] Prompts: Session A item schema adds `"videoPlayCount": number|null` with "for reels write the play count Instagram shows"; Session B: "`playCount` is required when TikTok shows it". Commit.

### Task 6: Card "Why N%" (AC3)

**Files:** Create `frontend/components/radar/ScoreWhy.tsx`, `frontend/components/radar/OpportunityCard.test.tsx`. Modify `frontend/lib/radar.ts`, `frontend/components/radar/OpportunityCard.tsx`, `frontend/components/radar/CampaignCard.tsx`.
**Produces:** `export type ScorePart = components["schemas"]["ScorePart"]`; `sortedParts(parts: ScorePart[]): ScorePart[]` (points desc, stable); `formatPoints(points: number): string` → `+${Math.round(points*100)}`; `budgetLabel(o: Opportunity): string` (`Budget unknown` / `~€N budget (estimate)` / `~€N budget floor (estimate)`, euros via existing `formatEurWhole(toCents(...))`).

- [ ] Tests in `OpportunityCard.test.tsx` (render with `contracts/mocks/opportunities.json[0]`): button named `Why 95%` with `aria-expanded="false"`; click → list items in points order, first `Recency +…`; views item shows "(estimate)" when `estimated`; `budget_is_floor` → text "budget floor (estimate)"; `score_parts: []` → text "Score 95%" and no button. Unit tests for `sortedParts`/`formatPoints` in the same file.
- [ ] `pnpm --dir frontend test components/radar/OpportunityCard.test.tsx` → FAIL.
- [ ] `ScoreWhy` ("use client"): `<button type="button" aria-expanded aria-controls>` with `min-h-11` (44 px), focus ring like `SpendEstimate`, chevron icon `aria-hidden`; panel is a `<ul>` under the card header. OpportunityCard uses it in place of the score span; budget text via `budgetLabel`. CampaignCard: `spend floor (estimate)` label when `c.spend_is_floor`.
- [ ] Run the new test plus `components/radar/RadarFeed.test.tsx` → PASS; `pnpm --dir frontend exec eslint` on touched files; `pnpm --dir frontend typecheck`. Commit.
- [ ] Run `/impeccable audit` on the Radar screen; fix P0–P2 findings in the touched components (contrast, 44 px, keyboard). Commit.

### Task 7: Real data, issue, PR (AC1–AC4)

- [ ] Emanuel runs "Backfill: follower counts" (`docs/plan/radar-chrome-prompts.md`) → `data/imports/chrome/profiles/instagram.json` exists. Wait for it if missing; do not fake the file.
- [ ] From `backend/`: `uv run python -m scripts.ingest <org-1 watchlist names> --org global-records-group`, `uv run python -m scripts.detect`, `uv run python -m scripts.cluster_campaigns --org global-records-group --save`.
- [ ] Scratchpad SQL check (`python -I` on `data/deal_os.db`): every current org-1 campaign with an Instagram post by a creator listed in the profiles file has `total_views > 0`, `views_estimated = 1`, `est_spend_eur > 0` (AC1); `SELECT COUNT(*) FROM opportunities WHERE org_id=1 AND score = 0` → 0 (AC2); every row has 6 parts (AC3).
- [ ] `pnpm dev`, open Radar: each card shows "Why N%", opens its parts; screenshot for the PR (AC3).
- [ ] AC4: `git diff main -- backend/app | grep -n "€\|_eur"` shows euro math only in `services/pricing.py`.
- [ ] Copy this plan to `docs/superpowers/plans/2026-12-12-158-radar-real-numbers.md`, link spec + plan in #158, tick passing criteria. `gh pr create` with "Closes #158", criteria ticked, a line naming the `schemas.py` change for Raul. Report the link and stop. No `data:push` without asking.

## Verification summary

Backend: `uv run pytest tests/test_pricing.py tests/test_radar.py tests/test_radar_store.py tests/test_radar_api.py tests/test_radar_counter.py tests/test_radar_graph.py tests/test_instagram_import.py -q`. Frontend: `pnpm --dir frontend test components/radar/OpportunityCard.test.tsx components/radar/RadarFeed.test.tsx`, eslint, typecheck. Real data: Task 7 queries and the Radar screen.
