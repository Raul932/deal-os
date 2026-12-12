# R1 (#158) · Radar real numbers: views, spend and score — design

Issue: #158. Plan source: `docs/plan/radar-improvements-plan.md` → R1. Why: `docs/plan/radar-improvements.md`.

## Intent

On real data (org 1, Global Records Group) most Market Radar campaigns show 0 views, €0 spend
and a 0% score, so a rep cannot tell a hot brand from a dead one. R1 gives every campaign a
real number or an honest estimate, and every opportunity a score the rep can read ("why 64%").
R2 (Build budget and audience) and R9 (feed order) build on these numbers.

## Goals

- Every Instagram campaign of a creator with a follower count shows "~N views (estimate)" and a
  spend > €0.
- No opportunity scores 0 when its campaign has a paid post in the window.
- The score is a sum of named parts; each part is stored and shown on the card.
- Every euro figure comes from `services/pricing.py`; every weight from `config/pricing.yaml`.

## Non-goals

- Feed order (R9), Build budget/audience (R2), contact channels (R3).
- New Chrome automation: the Chrome sessions stay manual; R1 only edits their prompts.

## Anti-goals (a failure even if it works)

- An estimate shown as a measured number. Every estimate and every floor says so on screen.
- A score of 0 for a live campaign, or a score that one large campaign flattens for all others.
- A euro figure computed outside `pricing.py`, or a guessed number from an LLM.
- Unknown spend stored or shown as €0.

## Constraints

- `backend/app/models/schemas.py` changes, so `pnpm types` runs and its output is committed in
  the same PR. (Emanuel works end to end since 2026-12-12; schemas.py is still a shared file,
  so the PR body names the change for Raul.)
- Only the named test files run locally (CLAUDE.md → Rules).
- Real data check: org 1 after `scripts.ingest … --org global-records-group`, `scripts.detect`,
  `scripts.cluster_campaigns --org global-records-group --save`.
- `/impeccable audit` after the card change; Apple HIG contrast and 44 px targets.

## What exists today

- Views estimate: `_post_views` in `app/graphs/radar.py` uses `estimated_post_views`
  (followers × `instagram_reach_rate`) when an Instagram item has no views and the creator has
  `instagram_followers`.
- Followers: `ingest.py` reads `profile_followers` from `data/imports/chrome/profiles/instagram.json`.
  The file does not exist, so 0 of 43 org-1 creators have followers. This is the main reason
  for 0 views.
- Instagram import reads only `videoViewCount` (`instagram_import.py:76`); reel plays are lost.
- TikTok import already reads `playCount` (`tiktok_apify.py:68`).
- Score: `opportunity_score` = views / max views × tier weight × e^(−days/14). Product: any 0
  factor gives 0; relative to the scan's top campaign.
- Spend: `creator_spend` per creator (CPM × median views, or a fixed base fee), summed with
  `offer_total`; `None` when unknown. `save_scan` writes `est_budget_eur or 0.0` (column is
  `NOT NULL`), so unknown reads back as 0 in the DB.

## Approaches considered

- **A. Weighted sum of parts (picked by Emanuel).** Six parts, each 0–1, weights in
  `pricing.yaml` summing to 1. Score = Σ weight × value. Explainable as "+N points" per part;
  one paid post always gives a score > 0; views on a fixed log scale, not relative to the scan.
- B. Keep the product and add factors. Smaller change, but any missing factor still zeroes the
  score and a product cannot be shown as additive parts. Rejected.
- C. LLM-judged score. Not reproducible, not testable, against "no LLM arithmetic". Rejected.

## Design

### 1. Data: follower backfill and reel plays

- Emanuel runs the Chrome prompt "Backfill: follower counts" (`docs/plan/radar-chrome-prompts.md`).
  It writes `data/imports/chrome/profiles/instagram.json`. Re-ingest org 1 picks it up with no
  code change.
- `instagram_import.py`: views = `videoViewCount`, else `videoPlayCount` (reel plays). A test in
  `tests/test_instagram_import.py` covers both fields and the precedence.
- Prompt edits in `radar-chrome-prompts.md`: Session A writes `videoPlayCount` for reels (the
  play count Instagram shows); Session B keeps `playCount` and says it is required when shown.

### 2. Score (`app/graphs/radar.py`, weights in `pricing.yaml`)

New `pricing.yaml` block (placeholder values, tune later):

```yaml
# Market Radar score (#158): score = Σ weight × part, each part 0..1; weights sum to 1
opportunity_score:
  weights: { recency: 0.25, paid_posts: 0.20, creators: 0.15, views: 0.15, budget_tier: 0.15, contact: 0.10 }
  paid_posts_cap: 5        # posts at which the part reaches 1
  creators_cap: 3          # distinct creators at which the part reaches 1
  views_reference: 500000  # campaign views at which the part reaches 1 (log scale)
```

`PricingConfig` gets a typed `OpportunityScoreConfig` with a validator: the six weight keys are
exactly these, each ≥ 0, sum = 1 (±1e-6). Existing `opportunity_decay_days` and
`budget_tier_weight` are reused.

Parts, each a float in 0..1:

| key | label on card | value |
|---|---|---|
| `recency` | Recency | e^(−days since last post / `opportunity_decay_days`) |
| `paid_posts` | Paid posts | min(paid posts in the campaign / `paid_posts_cap`, 1) |
| `creators` | Creators | min(distinct creators / `creators_cap`, 1) |
| `views` | Views | min(log10(1 + views) / log10(1 + `views_reference`), 1); estimated views count; unknown → 0 |
| `budget_tier` | Budget tier | `budget_tier_weight[tier]` of the opportunity's brand |
| `contact` | Contact found | 1 if `best_contact(conn, org_id, brand)` is not None, else 0 |

`score_parts(...) -> list[ScorePart]` returns the six parts in a fixed order; `opportunity_score`
becomes `round(Σ weight × value, 4)`. Each `ScorePart` holds `key`, `label`, `value` (0..1, 4
decimals) and `points` (weight × value, 4 decimals). Campaign-level parts (recency, posts,
creators, views) are the same for every opportunity of a campaign; budget tier and contact are
per opportunity brand. `max_views` and the old function are removed.

Score > 0 whenever the campaign has a paid post in the window: paid posts ≥ 1 gives
`paid_posts` ≥ 1/cap, and the weight is > 0 (validator requires `paid_posts` weight > 0).

### 3. Spend floor (`services/pricing.py`, values in `pricing.yaml`)

```yaml
# Radar spend floor per budget tier (#158): a campaign whose creators have no known views,
# no followers and no fixed fee gets this estimate instead of "unknown"; shown as a floor
radar_spend_floor_eur: { low: 1000, mid: 2500, high: 5000 }
```

- `pricing.spend_floor(tier, cfg) -> float` returns the floor.
- `describe_campaign`: when no creator has a known price, `est_spend_eur = spend_floor(tier)`
  where tier = the campaign brand's catalog `budget_tier`, else `mid`; `spend_is_floor = True`.
  A campaign with at least one known creator price keeps the summed prices (no floor mixing).
- Campaign spend is therefore never `None` after a scan. `est_spend_is_estimate` stays True.
- Opportunity `est_budget_eur` stays the campaign's spend; `budget_is_floor` mirrors
  `spend_is_floor`.

### 4. Storage

- `opportunities.score_parts_json TEXT NOT NULL DEFAULT '[]'` and
  `campaigns.spend_is_floor INTEGER NOT NULL DEFAULT 0`, added to the column migration list in
  `db.py`. `save_scan` writes both. The `or 0.0` fallback for `est_budget_eur` stays only as a
  guard; with the floor it no longer triggers.
- Old rows (before a rescan) read back with `[]` parts; the card then shows the score without
  the "why" control.

### 5. API contract (`schemas.py`, then `pnpm types`)

- New `ScorePart { key: ScorePartKey; label: str; value: float; points: float; estimated: bool = False }`
  (`estimated` is True only on the `views` part when the campaign's views are estimated),
  `ScorePartKey = Literal["recency","paid_posts","creators","views","budget_tier","contact"]`.
- `Opportunity.score_parts: list[ScorePart] = []`, `Opportunity.budget_is_floor: bool = False`.
- `Campaign.spend_is_floor: bool = False`.
- `contracts/mocks/opportunities.json` gets the new fields (and campaigns in it get
  `spend_is_floor`) so the frontend tests keep the real shape. It stays a fixture for tests:
  never shown as live data.

### 6. Card (`frontend/components/radar/OpportunityCard.tsx`, `CampaignCard.tsx`)

```
 Borotalco  [Same brand]                     [ Why 64% ▾ ]
 ● Active now · Mid budget · ~€2,500 budget floor (estimate)
 Borotalco paid Alina Ceușan for paid posts on 11 Dec; …
 ┌ Why 64% ─────────────────────────────┐
 │ Recency        +25                   │
 │ Budget tier    +11                   │
 │ Contact found  +10                   │
 │ Views           +9  (estimate)       │
 │ Paid posts      +4                   │
 │ Creators        +5                   │
 └──────────────────────────────────────┘
```

- The "Score 64%" text becomes a disclosure button "Why 64%" (`aria-expanded`, `aria-controls`),
  min height 44 px, keyboard operable. It opens an inline list (not a hover tooltip: it must work
  on touch and keyboard), parts sorted by points, largest first, each as whole points
  (`Math.round(points × 100)`), zero-point parts shown last as "+0".
- "(estimate)" after Views when the campaign's views are estimated.
- Budget text: `~€N budget (estimate)` as today, or `~€N budget floor (estimate)` when
  `budget_is_floor`. Campaign card spend label likewise ("spend floor (estimate)").
- With empty `score_parts` (old rows) the card shows "Score 64%" as plain text, as today.
- Formatting helpers in `frontend/lib/radar.ts` (`SCORE_PART_LABEL`, `sortedParts`); no euro
  arithmetic in the frontend.

### 7. Tests (only these files run locally)

- `backend/tests/test_radar.py`: each part (value at 0, mid, cap), weights read from
  `pricing.yaml` (a test config with other weights changes the score), score > 0 with one post
  and unknown views, views log scale and unknown → 0, contact part with and without a contact.
- `backend/tests/test_pricing.py`: `spend_floor` per tier; config validator rejects weights that
  do not sum to 1 or miss a key.
- `backend/tests/test_radar_store.py`: `score_parts_json` and `spend_is_floor` round-trip.
- `backend/tests/test_instagram_import.py`: `videoPlayCount` fallback.
- `backend/tests/test_radar_api.py`: opportunity JSON carries `score_parts`, `budget_is_floor`.
- `frontend/components/radar/RadarFeed.test.tsx` (or a new `OpportunityCard.test.tsx`): the
  "Why N%" button toggles the parts list, parts sorted by points, floor label shown.

### 8. Real-data check (acceptance criteria)

1. Emanuel runs the follower backfill; then ingest → detect → cluster for org 1.
2. A script query lists every Instagram campaign whose creators are in `profiles/instagram.json`:
   each has `total_views` > 0 with `views_estimated`, and `est_spend_eur` > 0. (AC1)
3. No opportunity in org 1 has score 0. (AC2)
4. The Radar screen shows "Why N%" with parts on every card; the tests above pass. (AC3)
5. `grep` shows no euro arithmetic outside `pricing.py` in the touched files. (AC4)

## Decided by Emanuel

- Approach A, the weighted sum, with the six parts above.

## Builder's calls (marked as mine, open to change)

- Weights, caps, log reference and floor values: placeholders above; all in `pricing.yaml`.
- Floor applies per campaign, only when no creator has a known price.
- Floor tier = campaign brand's catalog tier, else `mid`.
- "Why" is an inline disclosure, not a tooltip (touch + keyboard).
- Org-level pricing overrides do not cover the new keys: `org_pricing` only replaces
  `brand_factor` (`services/creator_pricing.py`), so the score and floor always come from
  `pricing.yaml`. No Setup editor change in R1.
- "Paid posts" counts the cluster's posts (one per content item and brand, as `PaidPost`
  already groups them), not ledger rows.
- The floor tier needs the catalog lookup in `describe_campaign`; it already receives `conn`
  and `org_id`, so `find_sponsor` is called there.
