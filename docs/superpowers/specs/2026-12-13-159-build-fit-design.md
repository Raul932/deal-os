# #159 Radar R2: Pitch this brand and counter-campaign that fit (design)

Base: `fe/158-radar-real-numbers` (PR #186, R1: estimated views, spend floor per budget tier,
score parts). Why: `docs/plan/radar-improvements.md`, "Why Build works poorly".

## Problem

The Borotalco "Pitch this brand" build (opportunity kind `same_brand`, campaign by Adela
Popescu, ~224k estimated views, est. spend €1,120.58, budget tier `mid`) gives:

1. An empty target audience. `_counter_target` (`graphs/radar.py`) averages the campaign
   creators' audiences. Adela Popescu is a watchlist creator with no audience data, so
   there is nothing to average. (R1 already gives her views, so view weighting now works.)
2. A €5,000 budget: `counter_budget` takes the smallest step of `counter_budget_steps`
   (`[5000, ...]`), so every spend under €5,000 becomes €5,000.
3. A flat match: with no target, every roster creator gets audience fit 0.5 and Tier 1
   fills in rank order that is close to random, so price decides. The campaign's key
   messages never reach the match. The brand's catalog entry (category, adjacent
   categories, target audience text) is not in the affinity query.
4. No reason on a Tier 1 card for why that creator was picked.
5. The assemble step says "35 creators in Tier 1": it counts `offer.tier1.creators`,
   which also holds the over-budget creators (`included = false`).

## Approach

**Target audience (AC 1).** Keep the view-weighted average of the campaign creators'
audiences (views come from R1, estimated views included). New file
`backend/config/category_audience.yaml`: for each category in `categories.yaml`, the
default `age_bands` and `countries`. New loader `load_category_audience()` in
`app/config.py` (Pydantic, `AgeBand` literals, `extra="forbid"`); a validator fails if a
category is missing or unknown. `_counter_target` takes the brief's category: when the
averaged bands are empty it uses the category's bands, and the same for countries. A brand
with no known category (a scan can give `uncategorized`) gets the file's `default` target. The
build's first-step detail says which one it used ("target 18-24, 25-34 · RO from the
beauty default" or "from 1 creator's audience").

**Budget (AC 1).** `pricing.py` gets `build_budget(spend, tier, cfg)`: the smallest step of
`counter_budget_steps` at or above `max(spend, radar_spend_floor_eur[tier])`. The ladder in
`pricing.yaml` gets two low steps: `[1000, 2500, 5000, 10000, 25000, 50000, 100000]`.
`counter_budget` stays (same ladder) for the step rounding. The tier is the opportunity's
`budget_tier` (the counter brand's tier). Borotalco: max(1,120.58, 2,500) = €2,500.
Unknown spend (`None`) gives the tier floor. The first-step detail adds "· mid-tier floor"
when the floor decided the budget. No euro figure comes from an LLM.

**Match on angle, key messages and brand (AC 2).** The match already has category
affinity (Chroma, query = `brief_query(brief)` = the objectives) and tone fit (one cached
fast-tier LLM call over the objectives and mandatory messages). Both briefs
(`build_counter_brief`, `_same_brand_brief`) get more objective lines:
- `Key messages: <campaign key_messages_json, joined>` (same-brand only; a competitor
  build keeps "Differentiate from <rival>'s angle" and gets no rival messages).
- Brand factor: `<brand> is a <category> brand` plus the catalog `target_audience` text
  and adjacent categories when the catalog entry has them. A new catalog brand with no
  adjacent categories still puts its category into the query.
So two campaigns with different angles give different affinity queries and a different
tone-fit prompt, and so different ranks. No change to `match_score` weights, the inbound
brief path or `brief_query`.

**Why this creator (AC 3).** New pure function `why_reasons(parts, audience, target_bands,
target_countries)` in `app/services/match_score.py`: up to 2 reasons, the score parts in
order of weighted points (weight × value), each with a value > 0. Texts:
- audience: "Audience fit 82%: 25-34, RO" (the target bands and countries where the
  creator's share passes the target thresholds of `combined_target`)
- momentum: "Momentum 74%: posting and engaging recently"
- category: "Talks about the brief's topics: 61% affinity"
- tone: "Tone fits the brief: 90%"
When no part has a value > 0 (all unknown), one reason: "Ranked #k of N candidates".
So every included creator has at least one reason. `OfferCreator` gets
`why: list[str] = []` (empty on offers saved before #159 and on blocked or excluded
creators). `assemble_offer` fills it for picked and over-budget creators. Percentages are
scores, not euros.

**Progress text (AC 3).** `_assemble_detail` counts included creators:
"10 creators in Tier 1 · 25 over budget · 3 excluded · total €2,480.00". The inbound run
uses the same step, so the inbound text is fixed too.

**Speed (AC 4).** No new LLM call. The tone-fit prompt changes, so the first Borotalco
build makes one fresh fast-tier call (then cached under `data/cache/`). Category defaults
are a YAML read. Measured with `scripts/build_counter.py` (fails at ≥ 60 s).

## Data and API changes

- `backend/config/category_audience.yaml` (new), `pricing.yaml` ladder (two low steps).
- `OfferCreator.why: list[str]` (default `[]`): response model change, so `pnpm types`,
  `contracts/openapi.json`, `frontend/lib/types.ts`, and `contracts/mocks/offer.json`
  (`why` on its Tier 1 creators). `events_radar_build.json`: the new detail texts.
- No DB migration: offers are stored as JSON; old offers read with `why = []`.
- No endpoint change.

## UI

`frontend/components/OfferCreatorCard.tsx`: under the header, for a creator that is not
blocked and has reasons, a short list "Why: <reason>" (at most 2, `text-sm`,
`text-muted-foreground` label, same style as `MatchParts`). Plain text, no new controls,
so nothing new to reach by keyboard. Old offers (empty `why`) show nothing.

## Assumptions

- "Floor per budget tier" means the R1 floors in `radar_spend_floor_eur`
  (low €1,000, mid €2,500, high €5,000). Borotalco's build budget is €2,500, not €5,000.
- "Brand factor for new catalog brands" means putting the catalog entry (category,
  adjacent categories, target audience text) into the match query. The pricing brand
  factor (#117) does not change.
- Category defaults are Romanian-market guesses (mostly RO; ages per category) marked as
  defaults in the YAML header. They are config, not data presented as measured.
- Reasons come from the stored score parts, not from an LLM.

## Rejected

- A new match weight for the angle: tone fit and category affinity already read the
  objectives; a fifth part would change every inbound ranking.
- Reasons computed in the frontend from `score_parts`: no target bands there, and the
  backend test is simpler. Old offers would gain reasons, but no AC needs that.
- An LLM-written "why": one more call per build and harder to keep under 60 s.
- Changing `brief_query` for every brief: it would change inbound rankings too.
