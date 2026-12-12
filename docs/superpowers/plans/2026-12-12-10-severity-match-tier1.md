# Severity, audit, first match score and Tier 1 (issue #10) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Per repo rules: no agent code reviews (skip any "final review" step), never merge (open the PR, get CI green, stop).

**Goal:** For a parsed brief and its competitor set, give every indexed creator of the org a severity with its evidence, rank the creators on engagement momentum, and pick a Tier 1 within budget.

**Architecture:** One pure module `services/severity.py` decides an exposure's severity for the asking brand. `graphs/inbound.py` gets three node functions: `audit_exposures` (one SQL query), `match_creators` (exclusion filter + momentum) and `select_tier1` (greedy, priced by `services/pricing.py`). These are plain functions; #11 wires them into LangGraph and the offer.

**Tech Stack:** Python 3.11, `uv`, SQLite, Pydantic v2, pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-10-severity-match-tier1-design.md` (written in Task 1 from the Design section below)

## Context

Issue #10 (S2, H4–H5) is the second backend step of Slice 2. #9 (parse brief, `expand_competitors`, `pricing.py`) is being built on `be/9-parse-expand-price` (Task 2 of 8 at the time of planning). #11 (run endpoint, offer) builds on #10.

What's true today (found while planning):
- `Severity`, `Finding(severity, reason, exposure)`, `ScoreParts` and `OfferCreator` already exist in `app/models/schemas.py`. #10 changes **no shared file**: its own result types are internal dataclasses.
- `creators.list_exposures` (`app/services/creators.py`) already maps a ledger row and its post to `Exposure`. `posts_per_week(conn, creator_id)` exists there too. `DEFAULT_COOLDOWN_DAYS = 60` lives there.
- Real data (org 1, "Global Records Group"): 7 of 27 creators are indexed (have `median_views_10`): INNA, Carla's Dreams, Erika Isac, Selly, Costi Max, Theo Zeciu, Albert NBN. The ledger has 4 `paid_ad` rows. **Selly → Coca-Cola, 2026-12-08** (`https://www.tiktok.com/@selly/video/7716977966730759446`) is the demo story for Brief 3 (Pepsi). Theo Zeciu → Wolt, 2026-12-09, does the same for Brief 2 (Glovo).
- The `parse_brief` prompt turns exclusions into short tags: `alcohol, gambling, explicit_language, crypto, driving, minors_on_screen` (prep pack). The catalog categories that can carry them are `beer` and `betting`.

---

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

---

## Global Constraints

- Python only through `uv run` from `backend/`. `ruff`, `pyright` strict and `pytest` stay green.
- No euro figure outside `services/pricing.py`: `select_tier1` only calls `creator_cpm`, `creator_price` and `offer_total`.
- Every ledger read is scoped by `creators.org_id = ?`.
- No shared files change. If one has to, stop and ask Raul to tell Marcu first.
- Tests never touch the network or the real `data/`: `conn` / `org` fixtures (`tests/conftest.py`), with dates pinned through a `today` argument.

## Review Focus

1. **The cooldown's last day**: age == `cooldown_days` → `hard_block`, and the day after → `clean`. This matches `active_cooldowns` (active while `days_left >= 0`). Test in Task 2.
2. **A post dated after "today"** (timezones, clock skew) → age 0, so it is still blocked. Test in Task 2.
3. **Brand spelling** (`COCA-COLA`, `coca-cola`, a `name_variants` entry for the asking brand) → found. Test in Task 2.
4. **A cheap creator after an expensive one that does not fit** is still picked (skip-and-continue), and a budget of 0 picks nobody. Test in Task 4.
5. **Another org's exposure** for the same creator id range never reaches the audit. Test in Task 3.

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/services/severity.py` (new) | `AskingBrand`, constants, `excluded_categories`, `matching_exclusion`, `severity`, `creator_severity` |
| `backend/app/services/creators.py` | Extract `EXPOSURE_SELECT` + `exposure_from_row` from `list_exposures` (reused by the audit) |
| `backend/app/graphs/inbound.py` | + `asking_brand`, `audit_exposures`, `match_creators`, `select_tier1` and their dataclasses |
| `backend/scripts/audit.py` (new) | Real-data check: severity, ranking, Tier 1 for one brand |
| Tests | `test_severity.py` (new); `test_inbound.py`, `test_creators_api.py` (must stay green) |

---

### Task 1: Branch and docs

- [ ] **Step 1:** If #9 has merged: `git switch main && git pull && git switch -c be/10-severity-match-tier1`. If not, branch from `be/9-parse-expand-price` (its tasks 4–5 must be committed: `graphs/inbound.py`, `pricing.py`), and once #9 merges run `git rebase --onto origin/main be/9-parse-expand-price` **before the first push** (never force-push).
- [ ] **Step 2:** Write `docs/superpowers/plans/2026-12-12-10-severity-match-tier1.md` (this plan) and the spec `docs/superpowers/specs/2026-12-12-10-severity-match-tier1-design.md` (Context + Design sections). Commit: `Plan issue #10: severity, audit, match, Tier 1`.

### Task 2: `services/severity.py` (AC 1, AC 2)

**Files:** Create `backend/app/services/severity.py`, `backend/tests/test_severity.py`.

**Interfaces — Produces:**
```python
ORGANIC_WINDOW_DAYS = 90
SAFETY_WINDOW_DAYS = 180
SAFETY_HARD_CONFIDENCE = 0.8
EXCLUSION_CATEGORIES: dict[str, frozenset[str]]       # Decision 3
SEVERITY_RANK: dict[Severity, int]                    # hard_block 3, soft_warning 2, prior_partner 1, clean 0

@dataclass(frozen=True)
class AskingBrand:
    brand: str
    name_variants: tuple[str, ...]
    competitors: tuple[str, ...]
    cooldown_days: int
    exclusions: tuple[str, ...]

def excluded_categories(exclusions: Iterable[str]) -> frozenset[str]
def matching_exclusion(category: str, exclusions: Iterable[str]) -> str | None   # the tag that matched
def severity(exposure: Exposure, asking: AskingBrand, today: date) -> Finding | None
def creator_severity(findings: Sequence[Finding]) -> Severity
```
`Finding.exposure` is set to the exposure it judged. The reason copy is:
- hard block: `"Paid {brand} post {age} days ago, inside the {cooldown}-day cooldown"`
- the note: `"Paid {brand} post {age} days ago; the {cooldown}-day cooldown has ended"`
- prior partner: `"Paid {brand} post {age} days ago: prior partner"`
- organic: `"{brand} visible in a post {age} days ago"` / `"{brand} mentioned in a post {age} days ago"`
- safety: `"Safety risk matching the exclusion '{tag}', {age} days ago"`

- [ ] **Step 1: Failing tests.** Use a helper `exp(type, brand, category, days_ago, confidence=None) -> Exposure` with `TODAY = date(2026, 12, 12)` and `PEPSI = AskingBrand("Pepsi", ("Pepsi Max",), ("Coca-Cola",), 60, ("alcohol",))`:
  - `test_competitor_paid_inside_cooldown_is_hard_block`: days 0, 59 and **60** → `hard_block`, and `finding.exposure` is the input.
  - `test_competitor_paid_after_cooldown_is_clean_with_note`: day **61** → `clean`, `"cooldown has ended" in reason`.
  - `test_same_brand_paid_is_prior_partner`: Pepsi at day 400 → `prior_partner`. `"pepsi max"` at day 3 → `prior_partner`.
  - `test_competitor_organic_or_audio_within_90_is_soft_warning`: `organic_visual` and `audio_mention` at day **90** → `soft_warning`. Day 91 → `None`.
  - `test_safety_risk_matching_exclusion`: category `beer`, confidence 0.8, day **180** → `hard_block`. Confidence 0.79 → `soft_warning`. Confidence `None` → `soft_warning`. Day 181 → `None`. Category `betting` → `None` (alcohol only).
  - `test_unrelated_brand_is_not_relevant`: a Glovo `paid_ad` → `None`.
  - `test_one_exposure_differs_by_asking_brand`: Coca-Cola `paid_ad` at day 4 → Pepsi gets `hard_block`; `AskingBrand("Coca-Cola", (), ("Pepsi",), 60, ())` gets `prior_partner`; `AskingBrand("Glovo", (), ("Bolt Food", "Wolt"), 60, ())` gets `None`.
  - `test_brand_names_fold`: `"COCA-COLA"` and `"coca-cola"` → `hard_block`.
  - `test_future_dated_post_counts_as_today`: `days_ago=-1` → `hard_block`, with `"0 days ago"` in the reason.
  - `test_creator_severity_takes_the_worst`: `[]` → `clean`; `[prior, soft]` → `soft_warning`; `[clean_note, hard, prior]` → `hard_block`.
  - `test_excluded_categories`: `["Alcohol", "gambling", "beer", "explicit_language"]` → `{"beer", "spirits", "wine", "betting", "explicit_language"}`.
- [ ] **Step 2:** `uv run pytest tests/test_severity.py -q`. Expected: FAIL on import.
- [ ] **Step 3:** Implement per Decisions 3–5. Fold brand names with #9's diacritic/casefold helper in `orgs.py`. If it is private, make it public as `fold_name(s: str) -> str` (one rename, update #9's call sites). `severity.py` must not import `orgs.py`'s DB functions, only the helper.
- [ ] **Step 4:** `uv run pytest tests/test_severity.py -q && uv run pyright app/services/severity.py` → PASS, 0 errors.
- [ ] **Step 5:** Commit: `Add severity(): Hard Block, Soft Warning, Clean, Prior partner per asking brand (#10)`.

### Task 3: `audit_exposures` in one query (AC 3, AC 1)

**Files:** Modify `backend/app/services/creators.py`, `backend/app/graphs/inbound.py` and `backend/tests/test_inbound.py`.

**Interfaces:**
- Consumes: `AskingBrand`, `severity`, `creator_severity` (Task 2); `CompetitorExpansion` and `expand_competitors` (#9).
- Produces:
  ```python
  # creators.py
  EXPOSURE_SELECT: str   # the SELECT ... FROM brand_exposures b JOIN creators c JOIN content_items ci, no WHERE
  def exposure_from_row(row: sqlite3.Row, media_base: str) -> Exposure
  # inbound.py
  @dataclass
  class CreatorAudit:
      creator_id: int
      severity: Severity
      findings: list[Finding]
  def asking_brand(brief: ParsedBrief, expansion: CompetitorExpansion | None,
                   competitors: Sequence[str] | None = None) -> AskingBrand
  def audit_exposures(conn: sqlite3.Connection, org_id: int, creator_ids: Sequence[int],
                      asking: AskingBrand, today: date, media_base: str) -> dict[int, CreatorAudit]
  ```
  `asking_brand`: `competitors` (the user's chips) overrides `expansion.competitors`. `name_variants` and `cooldown_days` come from the expansion, or `()` and `DEFAULT_COOLDOWN_DAYS` when it is `None`. `exclusions` come from `brief.exclusions`. `brand is None` raises `ValueError("the brief needs a brand")`.
  `audit_exposures` returns an entry for **every** id in `creator_ids` (`clean`, `[]` when there are no findings).

- [ ] **Step 1: Refactor** `list_exposures` to use `EXPOSURE_SELECT` + `exposure_from_row`. Run `uv run pytest tests/test_creators_api.py -q` → still PASS.
- [ ] **Step 2: Failing tests** in `test_inbound.py`. Add a local helper `add_exposure(conn, creator_id, brand, category, type, posted_at, confidence=0.95) -> int`, which inserts a `content_items` row and a `brand_exposures` row and returns the exposure id. Creators are made with `add_creator`.
  - `test_audit_marks_competitor_paid_post_as_hard_block`: Selly-like creator with a Coca-Cola `paid_ad` 4 days before `today` → `audits[id].severity == "hard_block"`, and `findings[0].exposure.id` == the inserted id, with `evidence_url` set.
  - `test_audit_returns_every_creator`: a creator with no exposures → `clean`, `[]`.
  - `test_audit_is_one_query`: wrap `conn` with `conn.set_trace_callback` collecting statements. Auditing 3 creators runs exactly **1** `SELECT` on `brand_exposures`.
  - `test_audit_is_org_scoped`: org B's creator with a Coca-Cola paid post, passed in `creator_ids` for org A → `clean`, `[]`.
  - `test_asking_brand_from_expansion_override_and_unknown`: the expansion gives competitors and cooldown 60. The override `["Wolt"]` replaces the competitors. `None` gives `()` and 60. `brand=None` raises `ValueError`.
- [ ] **Step 3:** `uv run pytest tests/test_inbound.py -q` → FAIL.
- [ ] **Step 4:** Implement. One query: `EXPOSURE_SELECT + " WHERE c.org_id = ? AND b.creator_id IN (...)"`. Skip the query when `creator_ids` is empty.
- [ ] **Step 5:** `uv run pytest -q` → PASS. Commit: `Add audit_exposures: every candidate's ledger in one query (#10)`.

### Task 4: `match_creators` and `select_tier1` (AC 4, AC 5)

**Files:** Modify `backend/app/graphs/inbound.py` and `backend/tests/test_inbound.py`.

**Interfaces:**
- Consumes: `matching_exclusion`, `SAFETY_WINDOW_DAYS`, `SEVERITY_RANK` (Task 2); `CreatorAudit` (Task 3); `posts_per_week` (`creators.py`); `creator_cpm`, `creator_price`, `offer_total` and `PricingConfig` (#9).
- Produces:
  ```python
  @dataclass(frozen=True)
  class Candidate:
      creator_id: int
      name: str
      median_views_10: int
      default_cpm_eur: float | None
      match_score: float
      score_parts: ScoreParts
  @dataclass(frozen=True)
  class ExcludedCreator:
      creator_id: int
      name: str
      exclusion: str          # the tag that matched
      exposure_id: int
  @dataclass
  class MatchResult:
      candidates: list[Candidate]        # ranked
      excluded: list[ExcludedCreator]
      not_indexed: list[str]             # names
  @dataclass(frozen=True)
  class PricedCandidate:
      candidate: Candidate
      audit: CreatorAudit
      cpm_eur: float
      price_eur: float
  @dataclass
  class Tier1Pick:
      picked: list[PricedCandidate]
      blocked: list[PricedCandidate]
      over_budget: list[PricedCandidate]
      total_eur: float                   # offer_total of picked
  def match_creators(conn: sqlite3.Connection, org_id: int, exclusions: Sequence[str],
                     today: date) -> MatchResult
  def select_tier1(candidates: Sequence[Candidate], audits: Mapping[int, CreatorAudit],
                   budget_eur: float, cfg: PricingConfig | None = None) -> Tier1Pick
  ```

- [ ] **Step 1: Failing tests.** Build creators with `add_creator`, then set `median_views_10` and `comments_to_views` with an `UPDATE`. Use dated `content_items` for posts per week: 3 posts over 7 days gives 2.0/week, and 5 posts over 7 days gives 4.0/week.
  - `test_match_scores_engagement_and_activity`: A has er 0.002 and 2 posts/week; B has er 0.001 and 4 posts/week → A = 0.5·1 + 0.5·0.5 = **0.75**, B = 0.5·0.5 + 0.5·1 = **0.75**. The tie is broken by name. C has er 0.002 and 4 posts/week → **1.0**, ranked first. Every `score_parts` has only `engagement_momentum` set.
  - `test_match_is_deterministic`: two calls give equal `candidates` lists.
  - `test_match_skips_unindexed_creators`: a creator with `median_views_10` NULL is in `not_indexed`, not in `candidates`.
  - `test_exclusion_hit_is_not_a_candidate`: a creator with a `beer` `paid_ad` 10 days old, with exclusions `["alcohol"]` → in `excluded`, with `exclusion == "alcohol"` and the exposure id. The same exposure 181 days old → a candidate. Exclusions `[]` → a candidate.
  - `test_tier1_adds_in_score_order_within_budget`: three clean candidates priced €300, €500 and €400 (in rank order), budget **€800** → the first two are picked (300 + 500 = 800 ≤ 800, exactly at the budget) and the third goes to `over_budget`. Total **€800.00**.
  - `test_tier1_skips_and_continues`: prices €700, €500, €100, budget €850 → picked first and third, total **€800.00**, second in `over_budget`.
  - `test_tier1_never_picks_hard_block`: the top candidate is `hard_block` → in `blocked`, not in `picked`, and not in `total_eur`. A `soft_warning` candidate can be picked.
  - `test_tier1_zero_budget_and_missing_audit`: budget 0 → `picked == []`. A candidate missing from `audits` raises `KeyError`.
  For the Tier 1 tests, set the prices through `median_views_10` with `default_cpm_eur = 10` (30,000 views → €300.00), so every euro still comes from `pricing.py`.
- [ ] **Step 2:** `uv run pytest tests/test_inbound.py -q` → FAIL.
- [ ] **Step 3:** Implement per Decisions 1–3 and 7. `match_creators`: one query for the indexed creators, one query for the exclusion hits (exposures of the org whose category is in `excluded_categories`, inside 180 days), and then `posts_per_week` per candidate.
- [ ] **Step 4:** `uv run pytest -q && uv run pyright` → PASS. Commit: `Add match_creators (engagement momentum) and greedy Tier 1 (#10)`.

### Task 5: Real data — AC-04 (AC 6)

**Files:** Create `backend/scripts/audit.py`.

`uv run python -m scripts.audit BRAND [--budget EUR] [--exclude TAG ...] [--org SLUG]`. It builds a `ParsedBrief` with that brand (no LLM call), runs `expand_competitors → asking_brand → match_creators → audit_exposures → select_tier1` with `date.today()` and `media_base=""`, and prints:
- per creator: the severity, then each finding as `reason | evidence_url`
- the ranking: name, `match_score`, price
- Tier 1: picked, blocked, over budget, total, and the `not_indexed` count.
Follow `scripts/detect.py` (argparse, the stdout utf-8 reconfigure, `load_env`, the demo org slug by default).

- [ ] **Step 1:** Write the script. Run `uv run python -m scripts.audit Pepsi --budget 40000 --exclude alcohol`.
  Expected: **Selly → `hard_block`**, `"Paid Coca-Cola post N days ago, inside the 60-day cooldown" | https://www.tiktok.com/@selly/video/7716977966730759446`. Selly is in `blocked`, not in Tier 1. The total is ≤ 40000.
- [ ] **Step 2:** `uv run python -m scripts.audit Glovo --budget 60000 --exclude alcohol gambling`. Expected: **Theo Zeciu → `hard_block`** on the Wolt post.
- [ ] **Step 3:** `uv run python -m scripts.audit Coca-Cola --budget 40000`. Expected: Selly → `prior_partner` (the same exposure, a different asking brand).
- [ ] **Step 4:** Paste the three outputs into the spec under "Real runs". Commit: `Add scripts.audit and record AC-04 on real data (#10)`.

### Task 6: Acceptance and PR

- [ ] **Step 1:** `pnpm check` from the repo root → backend, frontend and contract green. `pnpm types` gives no diff (no response model changed).
- [ ] **Step 2:** Tick #10's checklist and criteria (`gh issue view 10 --json body`, then `gh issue edit 10 --body-file`, this issue only). Update the plan file if anything changed.
- [ ] **Step 3:** Push and run `gh pr create` with "Closes #10", the Task 5 outputs, and a note for #11 / Marcu: hard-blocked creators come back in `Tier1Pick.blocked` with their `Finding` and evidence. No contract change.
- [ ] **Step 4:** `gh pr checks --watch`. Fix any red check on the branch. When all checks are green, **stop and report the PR link**. The review pipeline merges.

## AC trace

| AC | Task |
|---|---|
| 1 `test_severity.py` covers every row of the Severity table | 2 |
| 2 Boundary days (cooldown's last day, 90, 180); one exposure, different results per brand | 2 |
| 3 `audit_exposures`: one SQL query, scoped to the org | 3 |
| 4 `match_creators`: momentum only, deterministic, exclusion hits not candidates | 4 |
| 5 Tier 1 in score order within `budget_eur`; no hard-blocked creator | 4 |
| 6 AC-04 on real data: the demo creator Hard Block with the paid exposure as evidence | 5 |

## Verification (end to end)

1. `uv run pytest -q` (offline) and `pnpm check` are green. `pnpm types` gives no diff.
2. `uv run python -m scripts.audit Pepsi --budget 40000 --exclude alcohol` shows Selly as `hard_block` with the real TikTok URL. Selly is not in Tier 1, and the total is ≤ €40,000.
3. The same command for Coca-Cola shows Selly as `prior_partner`. For Glovo, it shows Theo Zeciu as `hard_block`.
4. Running the Pepsi command twice prints an identical ranking.

## Changes made while building

- `orgs.fold` was already public, so there was no rename.
- A post's age counts from its local calendar day (as in `active_cooldowns`), not `posted_at.date()`. `severity.age_days` is public: the exclusion filter uses it too.
- `excluded_categories`: a group tag (`alcohol`) maps to its categories only, and any other tag maps to itself.
- `match_creators` takes the momentum maxima over the pool after exclusion. Only indexed creators are reported as `excluded`.
- `audit_exposures` orders its rows, so findings come out in the same order on every run. Extra tests: finding order, missing metrics count as 0, an old exclusion hit, org-scoped exclusions, an aware timestamp's local day.
- #9 merged before the first push: the branch was rebased onto `main`.
