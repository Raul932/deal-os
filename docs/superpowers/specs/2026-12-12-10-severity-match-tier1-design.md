# Severity, audit, first match score and Tier 1 (issue #10) — design

Plan: `docs/superpowers/plans/2026-12-12-10-severity-match-tier1.md`

## Context

Issue #10 (S2, H4–H5) is the second backend step of Slice 2. #9 (parse brief, `expand_competitors`, `pricing.py`) is being built on `be/9-parse-expand-price` (Task 2 of 8 at the time of planning). #11 (run endpoint, offer) builds on #10.

What's true today (found while planning):
- `Severity`, `Finding(severity, reason, exposure)`, `ScoreParts` and `OfferCreator` already exist in `app/models/schemas.py`. #10 changes **no shared file**: its own result types are internal dataclasses.
- `creators.list_exposures` (`app/services/creators.py`) already maps a ledger row and its post to `Exposure`. `posts_per_week(conn, creator_id)` exists there too. `DEFAULT_COOLDOWN_DAYS = 60` lives there.
- Real data (org 1, "Global Records Group"): 7 of 27 creators are indexed (have `median_views_10`): INNA, Carla's Dreams, Erika Isac, Selly, Costi Max, Theo Zeciu, Albert NBN. The ledger has 4 `paid_ad` rows. **Selly → Coca-Cola, 2026-12-08** (`https://www.tiktok.com/@selly/video/7716977966730759446`) is the demo story for Brief 3 (Pepsi). Theo Zeciu → Wolt, 2026-12-09, does the same for Brief 2 (Glovo).
- The `parse_brief` prompt turns exclusions into short tags: `alcohol, gambling, explicit_language, crypto, driving, minors_on_screen` (prep pack). The catalog categories that can carry them are `beer` and `betting`.


## Design (→ spec file)

**Intent.** The Deal Room's promise is "never pitch a creator who just did a paid post for a competitor". The Hard Block has to be right and has to show its proof. The ranking is crude on purpose, until audience fit arrives in 2c (#17).

**Goals:** the 6 acceptance criteria of #10. **Non-goals:** LangGraph wiring, SSE and saving the offer (#11); audience fit and the 18+ rule (#17); category affinity and tone fit (#56); Tier 2 (#18). **Anti-goals:** a hard-blocked creator in Tier 1; a Tier 1 total above the budget; a ranking that changes between two identical runs; a creator with no audit silently treated as clean; a ledger read for another organization.

**Approaches.** Match and audit are two independent nodes, as the plan's graph has them (`[match_creators | audit_exposures]` in parallel), and `select_tier1` joins their results. The other way (audit first, then match reads the audit) saves one small query but breaks the parallel graph #11 is specified to stream. There is one sensible way, so this is the design.

**Decisions** (Raul's where marked, otherwise my calls)

1. **Engagement momentum (Raul: "engaged + active").** `momentum = 0.5 × er/max_er + 0.5 × ppw/max_ppw`, where `er = comments_to_views` and `ppw = posts_per_week(...)`. Each is scaled by the best value in the candidate pool. A missing value counts as 0, and a max of 0 gives 0 for that half. The result is rounded to 4 decimals. First version: `match_score = momentum`, with `score_parts = ScoreParts(engagement_momentum=momentum)` and the other parts `None`. The ranking order is `(-match_score, name.casefold(), creator_id)`, so it is deterministic.
2. **Candidate pool.** The org's creators with `median_views_10 IS NOT NULL` (they can be priced), roster or not. The rest are reported as `not_indexed` names and never priced.
3. **Exclusion filter (hard).** `EXCLUSION_CATEGORIES = {"alcohol": {"beer", "spirits", "wine"}, "gambling": {"betting"}, "crypto": {"crypto"}}`. A tag also matches a category with its own name (`"beer"` → beer). Comparison is case-insensitive. A creator with a ledger exposure (any type) whose category matches, posted within 180 days, is not a candidate; a `safety_risk` below confidence 0.8 is the exception: it stays a candidate and the audit rates it a Soft Warning. They go to `excluded`, with the tag and the exposure. Free-text exclusions match nothing. The same matcher serves the `safety_risk` severity rule.
4. **Severity rules** (plan table; `age = (today − posted_at.date()).days`, and a negative age counts as 0):
   | Exposure | Relation | Age | Result |
   |---|---|---|---|
   | `paid_ad` | same brand (brand or `name_variants`) | any | `prior_partner` |
   | `paid_ad` | competitor | ≤ cooldown | `hard_block` |
   | `paid_ad` | competitor | > cooldown | `clean`, with a note |
   | `organic_visual`, `audio_mention` | competitor | ≤ 90 | `soft_warning` |
   | `safety_risk` | category matches an exclusion | ≤ 180 | `hard_block` if confidence ≥ 0.8, else `soft_warning` |
   | anything else | | | not relevant (`None`) |
   "Competitor" means listed in the run's competitor list (catalog or the user's chips). Same-category brands that are not listed do not count. Brand names are compared case- and diacritic-insensitively, with #9's fold helper. A missing confidence counts as 0.
5. **Creator severity** = the worst of its findings, in the order `hard_block > soft_warning > prior_partner > clean`. With no findings it is `clean`. Findings are sorted the same way, newest first within a level.
6. **Unknown brand.** `expand_competitors` returns `None`, which gives no competitors and a 60-day cooldown (`DEFAULT_COOLDOWN_DAYS`). A brief with `brand = None` raises `ValueError("the brief needs a brand")`. #11 turns it into an error event.
7. **Tier 1 (greedy, skip-and-continue).** Go through candidates in rank order. A `hard_block` goes to `blocked`. Otherwise the creator is priced (`creator_cpm` + `creator_price`). If `offer_total(picked + [price]) ≤ budget_eur` they go to `picked`, otherwise to `over_budget`, and the walk continues so a cheaper creator can still fit. Soft Warning and Prior partner creators can be picked. A candidate with no audit raises `KeyError`: never "clean by default".
8. **Real-data check** is a script, `scripts/audit.py`, in the same style as `scripts/detect.py`. Its output is pasted into the spec under "Real runs".



## Real runs (2026-12-12, org "Global Records Group")

AC-04: the Pepsi audit marks Selly as Hard Block, with the paid Coca-Cola post as evidence. The same exposure makes Selly a Prior partner for Coca-Cola. Running the Pepsi command twice prints the same output.

`uv run python -m scripts.audit Pepsi --budget 40000 --exclude alcohol`

```text
Pepsi (catalog) | today 2026-12-12 | cooldown 60 days
competitors: Coca-Cola
exclusions: alcohol

SEVERITY
  INNA: clean
  Costi Max: clean
  Theo Zeciu: clean
  Erika Isac: clean
  Carla's Dreams: clean
  Selly: hard_block
    hard_block | Paid Coca-Cola post 4 days ago, inside the 60-day cooldown | https://www.tiktok.com/@selly/video/7716977966730759446
  Albert NBN: clean

EXCLUDED

RANKING
  1. INNA | 1.0000 | €548.50
  2. Costi Max | 0.5309 | €83.06
  3. Theo Zeciu | 0.4684 | €1,299.37
  4. Erika Isac | 0.4630 | €935.50
  5. Carla's Dreams | 0.3299 | €139.20
  6. Selly | 0.2673 | €861.50
  7. Albert NBN | 0.0510 | €18,481.97

TIER 1 (budget €40,000.00)
  picked: INNA €548.50, Costi Max €83.06, Theo Zeciu €1,299.37, Erika Isac €935.50, Carla's Dreams €139.20, Albert NBN €18,481.97
  blocked: Selly €861.50
  over budget: (none)
  total: €21,487.60
  not indexed: 20
```

`uv run python -m scripts.audit Glovo --budget 60000 --exclude alcohol gambling`

```text
Glovo (catalog) | today 2026-12-12 | cooldown 60 days
competitors: Bolt Food, Wolt, Uber Eats
exclusions: alcohol, gambling

SEVERITY
  INNA: clean
  Costi Max: clean
  Theo Zeciu: hard_block
    hard_block | Paid Wolt post 3 days ago, inside the 60-day cooldown | https://www.tiktok.com/@theozeciu/video/7717343289766153494
  Erika Isac: clean
  Carla's Dreams: clean
  Selly: clean
  Albert NBN: clean

EXCLUDED

RANKING
  1. INNA | 1.0000 | €548.50
  2. Costi Max | 0.5309 | €83.06
  3. Theo Zeciu | 0.4684 | €1,299.37
  4. Erika Isac | 0.4630 | €935.50
  5. Carla's Dreams | 0.3299 | €139.20
  6. Selly | 0.2673 | €861.50
  7. Albert NBN | 0.0510 | €18,481.97

TIER 1 (budget €60,000.00)
  picked: INNA €548.50, Costi Max €83.06, Erika Isac €935.50, Carla's Dreams €139.20, Selly €861.50, Albert NBN €18,481.97
  blocked: Theo Zeciu €1,299.37
  over budget: (none)
  total: €21,049.73
  not indexed: 20
```

`uv run python -m scripts.audit Coca-Cola --budget 40000`

```text
Coca-Cola (catalog) | today 2026-12-12 | cooldown 60 days
competitors: Pepsi
exclusions: (none)

SEVERITY
  INNA: clean
  Costi Max: clean
  Theo Zeciu: clean
  Erika Isac: clean
  Carla's Dreams: clean
  Selly: prior_partner
    prior_partner | Paid Coca-Cola post 4 days ago: prior partner | https://www.tiktok.com/@selly/video/7716977966730759446
  Albert NBN: clean

EXCLUDED

RANKING
  1. INNA | 1.0000 | €548.50
  2. Costi Max | 0.5309 | €83.06
  3. Theo Zeciu | 0.4684 | €1,299.37
  4. Erika Isac | 0.4630 | €935.50
  5. Carla's Dreams | 0.3299 | €139.20
  6. Selly | 0.2673 | €861.50
  7. Albert NBN | 0.0510 | €18,481.97

TIER 1 (budget €40,000.00)
  picked: INNA €548.50, Costi Max €83.06, Theo Zeciu €1,299.37, Erika Isac €935.50, Carla's Dreams €139.20, Selly €861.50, Albert NBN €18,481.97
  blocked: (none)
  over budget: (none)
  total: €22,349.10
  not indexed: 20
```
