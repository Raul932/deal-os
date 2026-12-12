# Future Stars Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Per CLAUDE.md, no reviewer subagents and no final branch review: verify with tests and `pnpm check`.

**Goal:** `POST /api/radar/future-stars/run` ranks an org's outside creators by deterministic momentum, rates each `yes`/`caution`/`no` for brand safety with evidence, and stores the snapshot; `GET /api/radar/future-stars` serves it.

**Architecture:** One service module `backend/app/services/future_stars.py` (momentum, ledger reasons, the cached LLM check, run assembly and storage), wired into `backend/app/api/radar.py`. The LLM returns only flags (post URL, quote, kind, severity); code verifies every quote and computes every number.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, `call_llm` (Gemini fast tier), pytest.

**Spec:** `docs/superpowers/specs/2026-12-12-96-future-stars-design.md` (Part 2 below).

## Global Constraints

- Branch `be/96-future-stars` from fresh `main`. Never merge; open the PR, get CI green, stop.
- `schemas.py` and `contracts/` are shared: Raul tells Marcu before Task 1's PR changes land.
- After changing response models run `pnpm types` and commit `contracts/openapi.json` and `frontend/lib/types.ts`.
- Python only through `uv run` from `backend/`. Checks: `pnpm check:be` (ruff, pyright strict, pytest).
- Safety window and hard confidence come from `severity.py`: `SAFETY_WINDOW_DAYS` (180), `SAFETY_HARD_CONFIDENCE` (0.8). Do not copy the values.
- Roster creators (`is_roster = 1`) never appear in any list.
- No number in the response comes from the LLM; the LLM schema has no numeric fields.
- Tests never reach the real LLM (`conftest.py` `NoLlm`); inject `tests.test_llm.FakeClient`.

## Review Focus

1. Posts with `views IS NULL` or `posted_at IS NULL` (e.g. ledger-only posts from `add_exposure`) are ignored by momentum, not counted as 0 views → test in Task 3.
2. A creator with both YouTube and TikTok posts: momentum uses only the main platform, so platform view scales never fake growth → test in Task 3.
3. The model quotes with different case or line breaks than the post → accepted; quote taken from a different post than its `post_url` → rejected and retried → tests in Task 5.
4. Older five posts with median 0 views → not enough data, never a division error → test in Task 3.
5. GET before any run, or an org with no outside creators → `200` with empty lists and `ran_at: null` → test in Task 7.

## File map

- Create `backend/app/services/future_stars.py`: config-driven momentum, ledger reasons, LLM check, `run_future_stars`, snapshot save/load.
- Create `backend/app/prompts/ad_friendliness.md`: the brand-safety prompt.
- Create `contracts/mocks/future_stars.json`; `backend/tests/test_future_stars.py`.
- Modify `backend/app/models/schemas.py` (response models), `backend/app/api/radar.py` (routes), `backend/app/models/db.py` (table `future_star_runs`, not in `TABLES`, like `oauth_states`), `backend/app/config.py` + `backend/config/pricing.yaml` (config), `backend/tests/registry.py` + `backend/tests/test_mocks.py` (fixture count 28 → 29), `backend/tests/test_config.py`, `backend/tests/test_radar_api.py`.

---

### Task 1: Contract first — schemas, mock, stub routes

**Files:** Modify `backend/app/models/schemas.py`, `backend/app/api/radar.py`, `backend/tests/registry.py`, `backend/tests/test_mocks.py`; Create `contracts/mocks/future_stars.json`; Test `backend/tests/test_radar_api.py`.

**Interfaces — Produces** (in `schemas.py`, radar section):
```python
AdRating = Literal["yes", "caution", "no"]
AdReasonKind = Literal["safety_risk", "restricted_paid", "content_flag", "not_checked", "paid_brand"]
AdReasonLevel = Literal["no", "caution", "favour"]

class AdReason(BaseModel):
    kind: AdReasonKind
    level: AdReasonLevel
    text: str
    post_url: str | None = None
    quote: str | None = None
    exposure_id: int | None = None
    brand: str | None = None

class Momentum(BaseModel):
    score: float
    growth_pct: float
    newest_median_views: int
    previous_median_views: int
    posts_per_week: float | None = None
    comments_to_views: float | None = None

class FutureStar(BaseModel):
    creator: CreatorSummary
    platform: Platform
    momentum: Momentum
    rating: AdRating
    reasons: list[AdReason] = []
    in_favour: list[AdReason] = []
    model_checked: bool

class NotEnoughData(BaseModel):
    creator: CreatorSummary
    posts_count: int
    needed: int

class FutureStars(BaseModel):
    ran_at: datetime | None = None
    recommended: list[FutureStar] = []
    not_recommended: list[FutureStar] = []
    not_enough_data: list[NotEnoughData] = []
```
Routes (stubs this task): `GET /radar/future-stars` and `POST /radar/future-stars/run`, both `response_model=FutureStars`, returning `mock("future_stars", FutureStars)`.

- [ ] **Step 1:** Tell Raul to notify Marcu that `schemas.py` and `contracts/` change for #96.
- [ ] **Step 2: Failing test** in `test_radar_api.py`: `test_future_stars_stub_matches_mock` — GET and POST with `org_headers` both return 200 and a body equal to `contracts/mocks/future_stars.json`.
- [ ] **Step 3:** Run `uv run pytest tests/test_radar_api.py -k future_stars -v` → FAIL (404).
- [ ] **Step 4:** Add the models; write `future_stars.json` with one `yes`, one `caution` (a `restricted_paid` reason and a `paid_brand` in favour), one `no` (a `content_flag` with quote and post URL) and one not-enough-data entry, real-looking https URLs (no placeholder hosts: `test_mocks.py` rejects `example.com`/`placehold.co`); register `"future_stars": (FutureStars, False)` in `registry.py`; bump the count in `test_mocks.py` to 29; add the stub routes.
- [ ] **Step 5:** Run `uv run pytest tests/test_radar_api.py tests/test_mocks.py tests/test_contract.py -v` → PASS; run `pnpm types` from the repo root.
- [ ] **Step 6: Commit** `git add` the files above plus `contracts/openapi.json frontend/lib/types.ts`; message "Future Stars contract and mock (#96)".

### Task 2: Config

**Files:** Modify `backend/config/pricing.yaml`, `backend/app/config.py`, `backend/tests/test_config.py`.

**Interfaces — Produces:** `PricingConfig.future_stars: FutureStarsConfig` with
```python
class FutureStarsWeights(BaseModel):  # extra="forbid"
    growth: float; cadence: float; engagement: float
class FutureStarsConfig(BaseModel):  # extra="forbid"
    window_posts: int; min_posts: int; min_post_age_days: int; max_llm_creators: int
    check_posts: int; cadence_target_per_week: float; engagement_target: float
    weights: FutureStarsWeights; restricted_categories: list[str]
```
YAML values: `window_posts: 5, min_posts: 10, min_post_age_days: 3, max_llm_creators: 15, check_posts: 20, cadence_target_per_week: 3, engagement_target: 0.01, weights: {growth: 0.6, cadence: 0.2, engagement: 0.2}, restricted_categories: [betting, beer]`, with a comment line like the other Radar keys.

- [ ] **Step 1: Failing test** `test_future_stars_config`: `load_pricing().future_stars.min_posts == 10`, `window_posts * 2 <= min_posts`, weights sum to 1.0, and every `restricted_categories` entry is in `load_categories()`.
- [ ] **Step 2:** Run `uv run pytest tests/test_config.py -v` → FAIL.
- [ ] **Step 3:** Add the models and YAML block.
- [ ] **Step 4:** Run → PASS. **Commit** "Future Stars config (#96)".

### Task 3: Momentum

**Files:** Create `backend/app/services/future_stars.py`; Test `backend/tests/test_future_stars.py`.

**Interfaces:**
- Consumes: `posts_per_week(conn, creator_id)` from `app.services.creators`; `FutureStarsConfig` (Task 2); `Momentum`, `Platform` (Task 1).
- Produces:
  - `PLATFORM_ORDER: tuple[Platform, ...] = ("youtube", "tiktok", "instagram")` (tie-break).
  - `momentum_views(conn, creator_id: int, today: date, cfg: FutureStarsConfig) -> tuple[Platform | None, list[int]]` — views of the main platform's eligible posts (dated, `views IS NOT NULL`, local day ≤ today − `min_post_age_days`, use `local_day` from `creators.py`), newest first. Main platform = most eligible posts, ties by `PLATFORM_ORDER`. `None, []` when there are none.
  - `compute_momentum(views: Sequence[int], posts_per_week: float | None, comments_to_views: float | None, cfg: FutureStarsConfig) -> Momentum | None` — `None` when `len(views) < cfg.min_posts` or the previous median is 0. Medians via `statistics.median` over `views[:w]` and `views[w:2w]`, rounded to int. `growth = newest / previous − 1`; `growth_pct = round(growth * 100, 1)`; `score = round(wg*growth + wc*min(ppw/target, 1) + we*min(ctv/target, 1), 4)` with a `None` ppw/ctv counting 0.

- [ ] **Step 1: Failing tests** (pure, no DB unless stated):
  - `test_momentum_hand_calculation`: views `[200_000]*5 + [100_000]*5`, ppw `None`, ctv `None` → `growth_pct == 100.0`, `newest_median_views == 200_000`, `previous_median_views == 100_000`, `score == 0.6`.
  - `test_momentum_full_score`: same views, ppw 6.0, ctv 0.02 → `score == 1.0` (both capped at 1).
  - `test_fewer_than_min_posts_is_none`: 9 views → `None`.
  - `test_previous_median_zero_is_none`: `[10]*5 + [0]*5` → `None`.
  - DB (`conn`, `org` fixtures; a local `add_item(conn, creator_id, platform, day, views)` helper): `test_momentum_views_skips_fresh_and_viewless_posts` — a post 1 day old and a post with `views NULL` are absent; `test_momentum_views_uses_main_platform` — 12 TikTok posts + 3 YouTube posts → `("tiktok", 12 views)`.
- [ ] **Step 2:** Run `uv run pytest tests/test_future_stars.py -v` → FAIL (import error).
- [ ] **Step 3:** Implement both functions.
- [ ] **Step 4:** Run → PASS. **Commit** "Future Stars momentum (#96)".

### Task 4: Ledger reasons

**Files:** Modify `future_stars.py`, `test_future_stars.py`.

**Interfaces:**
- Consumes: `EXPOSURE_SELECT`, `exposure_from_row` (`creators.py`); `SAFETY_WINDOW_DAYS`, `SAFETY_HARD_CONFIDENCE`, `age_days` (`severity.py`).
- Produces: `ledger_reasons(conn, org_id: int, creator_id: int, today: date, cfg: FutureStarsConfig) -> tuple[list[AdReason], list[AdReason]]` → (reasons against, in favour).
  - `safety_risk` within the window: level `no` if confidence ≥ hard threshold else `caution`; text `f"Safety risk ({category}) in a post {age} days ago"`; `post_url`, `exposure_id`, `quote = matched_text`.
  - `paid_ad` in `restricted_categories` within the window: `caution`, kind `restricted_paid`, text `f"Paid {brand} post ({category}) {age} days ago"`, `brand`, `post_url`, `exposure_id`.
  - `paid_ad` outside restricted categories, any age: one `paid_brand` / `favour` per distinct brand (newest post), text `f"Already paid by {brand}"`.

- [ ] **Step 1: Failing tests** using `tests.test_inbound.add_exposure`: `test_hard_safety_risk_is_no` (0.9 → level `no`, carries post_url and exposure_id); `test_low_safety_risk_is_caution` (0.5); `test_old_safety_risk_ignored` (200 days); `test_paid_betting_is_caution`; `test_paid_brands_in_favour_once_per_brand` (two Vodafone posts → one reason).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Commit** "Future Stars ledger reasons (#96)".

### Task 5: The brand-safety model check

**Files:** Create `backend/app/prompts/ad_friendliness.md`; Modify `future_stars.py`, `test_future_stars.py`.

**Interfaces:**
- Consumes: `call_llm`, `LlmValidationError`, `ModelClient` (`llm.py`).
- Produces (backend-only LLM schema, in `future_stars.py`, like `graphs/production.py`):
  ```python
  FlagKind = Literal["explicit_language", "sexual_content", "hate", "drugs", "violence", "gambling", "alcohol", "other"]
  class ContentFlag(BaseModel): post_url: str; quote: str; kind: FlagKind; severity: Literal["severe", "mild"]
  class AdFriendlinessCheck(BaseModel): flags: list[ContentFlag]
  @dataclass(frozen=True)
  class PostText: url: str; text: str
  ```
  - `check_source(conn, creator_id: int, cfg) -> list[PostText]`: newest `check_posts` posts (any platform) with title, caption, hashtags (`#tag`), `transcript_summary`, joined by newlines; posts with no text skipped.
  - `render_source(posts: Sequence[PostText]) -> str`: blocks `"[{url}]\n{text}"` separated by blank lines.
  - `quote_check(posts) -> Callable[[AdFriendlinessCheck], None]`: raises `ValueError` if a flag's `post_url` was not shown, its quote is blank, or `fold(quote)` is not in `fold(text)` of that post, where `fold` = casefold + collapse whitespace.
  - `check_creator(conn, creator_id: int, cfg, client: ModelClient) -> list[AdReason] | None`: no posts → `[]` with no call; otherwise `call_llm("ad_friendliness", render_source(posts), AdFriendlinessCheck, client=client, check=quote_check(posts))`; `LlmValidationError` → `None`. Each flag → `AdReason(kind="content_flag", level="no" if severe else "caution", text=f"{KIND_LABEL[kind]} in a post", post_url, quote)`. `KIND_LABEL` maps each kind to plain words ("Explicit language", "Sexual content", …).
- Prompt: Romanian/English social posts; flag only what a brand-safety reviewer would; `severe` only for sexual content, hate, hard drugs, graphic violence; `mild` for swearing, gambling, alcohol and other; quote copied verbatim from the post; `post_url` exactly as in the brackets; return no numbers; empty `flags` when clean.

- [ ] **Step 1: Failing tests** (FakeClient answers as JSON strings):
  - `test_flag_with_quote_becomes_reason` — severe flag → level `no`, quote and post_url carried.
  - `test_quote_matches_ignoring_case_and_whitespace`.
  - `test_quote_not_in_text_is_rejected_and_retried` — answers `[bad, good]` → `len(client.calls) == 2`, result from `good`.
  - `test_quote_from_another_post_is_rejected` — answers `[wrong_post, wrong_post]` → `None`.
  - `test_second_check_is_a_cache_hit` — same creator twice with `FakeClient([answer])` → one call.
  - `test_no_numeric_fields_in_llm_schema` — walk `AdFriendlinessCheck.model_json_schema()`: no `"integer"`/`"number"` type.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement + prompt. **Step 4:** Run → PASS. **Commit** "Future Stars brand-safety check (#96)".

### Task 6: Run, rating, lists and storage

**Files:** Modify `backend/app/models/db.py`, `future_stars.py`, `test_future_stars.py`.

**Interfaces:**
- Consumes: Tasks 3–5; `creator_summary` (`creators.py`); `load_pricing`.
- Produces:
  - Table in `SCHEMA` (not `TABLES`): `future_star_runs (org_id INTEGER PRIMARY KEY REFERENCES organizations(id), ran_at TEXT NOT NULL, result_json TEXT NOT NULL)`.
  - `rating(reasons: Sequence[AdReason]) -> AdRating`: any `no` → `no`; any `caution` → `caution`; else `yes`.
  - `run_future_stars(conn, org_id: int, today: date, now: datetime, client: ModelClient, cfg: FutureStarsConfig | None = None) -> FutureStars`: outside creators of the org only (`is_roster = 0`); split ranked vs not-enough-data (`posts_count = len(views)`, `needed = min_posts`); sort ranked by score desc then name; model check on the first `max_llm_creators` ranked; others and `None` results get one `not_checked` / `caution` reason "Not checked by the brand-safety model yet" and `model_checked=False`; `no` → `not_recommended`, else `recommended` (order kept); saves the snapshot (replace) and returns it. Other `LlmError`s propagate.
  - `load_future_stars(conn, org_id: int) -> FutureStars` — stored snapshot or `FutureStars()`.

- [ ] **Step 1: Failing tests:**
  - `test_flagged_top_momentum_creator_is_never_recommended` — creator A has the highest momentum and a severe flag; B lower, clean → `recommended == [B]`, `not_recommended == [A]` with its quote and post_url.
  - `test_fewer_than_ten_posts_listed_as_not_enough_data` — 9 posts → in `not_enough_data` with `posts_count == 9`, `needed == 10`, in no other list.
  - `test_roster_creators_never_listed` — a roster creator with great momentum appears nowhere.
  - `test_creators_past_the_cap_are_caution_not_checked` — cfg with `max_llm_creators=1`, two clean creators → second has `model_checked False`, rating `caution`; client called once.
  - `test_numbers_match_deterministic_momentum` — every `momentum` equals `compute_momentum` on the same inputs.
  - `test_second_run_makes_no_llm_call` — two runs, `FakeClient` with answers for the first run only → second run succeeds, identical lists.
  - `test_run_is_stored_and_replaced` — `load_future_stars` equals the last run; before any run returns empty lists and `ran_at is None`.
  - `test_runs_are_org_scoped` — another org's load is empty.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run `uv run pytest tests/test_future_stars.py tests/test_db.py -v` → PASS. **Commit** "Future Stars run and snapshot (#96)".

### Task 7: API

**Files:** Modify `backend/app/api/radar.py`, `backend/tests/test_radar_api.py`.

**Interfaces — Consumes:** `run_future_stars`, `load_future_stars`; `fast_llm`, `llm_http_errors`, `CurrentOrg`, `Db` (`deps.py`); `creators_api.today()`.

- [ ] **Step 1: Failing tests** (replace the Task 1 stub test): `test_future_stars_before_run_is_empty` (GET → 200, `ran_at` null, empty lists); `test_run_then_get` (seed one ranked outside creator with posts + `use_llm.append(FakeClient([...]))`; POST 200 equals GET); `test_future_stars_org_scoped`; `test_run_without_key_is_503` (reuse `NoKey` from `tests.test_radar_graph`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Replace the stubs: POST calls `run_future_stars(conn, org.id, creators_api.today(), datetime.now(UTC), llm)` inside `with llm_http_errors():`; GET returns `load_future_stars`. Docstrings state the 503/502 cases. Run `pnpm types` (docstrings reach `openapi.json`).
- [ ] **Step 4:** Run `pnpm check:be` → PASS. **Commit** "Future Stars endpoints (#96)", including regenerated types.

### Task 8: Real data, PR

Needs #92 merged (Global Records has 0 outside creators until then). If #92 is not merged, open the PR with this item unticked and say so in the PR body.

- [ ] **Step 1:** With `pnpm dev` running, `curl -X POST -H "X-Org-Id: <Global Records id>" http://localhost:8000/api/radar/future-stars/run` (≤ 15 Gemini calls; mind the 20/day quota). Run it again → no new LLM calls (cache hit).
- [ ] **Step 2:** Raul checks the top 3 and every `no` against their post URLs and quotes; note at least one fast-growing creator held back with proof in the PR.
- [ ] **Step 3:** `pnpm check` → green. Commit spec and plan, push, `gh pr create` with "Closes #96" and ticked criteria, `gh pr checks --watch`. Stop: never merge.

## Acceptance criteria → tasks

| Criterion | Task / test |
|---|---|
| Momentum hand calc (+100%) | 3 · `test_momentum_hand_calculation` |
| < 10 posts → not enough data | 3, 6 · `test_fewer_than_ten_posts_listed_as_not_enough_data` |
| `no` never recommended, top momentum flagged | 6 · `test_flagged_top_momentum_creator_is_never_recommended` |
| Flags carry post URL + quote/ledger row; bad quote rejected and retried | 4, 5 · `test_quote_not_in_text_is_rejected_and_retried` |
| No number from the LLM | 5, 6 · `test_no_numeric_fields_in_llm_schema`, `test_numbers_match_deterministic_momentum` |
| Roster never listed | 6 · `test_roster_creators_never_listed` |
| Second run no LLM call | 5, 6 · `test_second_run_makes_no_llm_call` |
| Real watchlist checked by hand | 8 (needs #92) |
| `pnpm check:be` passes | 7, 8 |

## Verification

`uv run pytest tests/test_future_stars.py tests/test_radar_api.py -v`, then `pnpm check`; on real data, Task 8.


## Build notes (rulings made during the build)

- **Task 1, mock URLs:** the plan had the rule inverted. `test_mocks.py` requires every mock
  URL to use a placeholder host (`example.com`, `placehold.co`), so `future_stars.json` uses
  `https://example.com/...` post URLs.
- **Task 1, contract test:** `tests/test_contract.py` was not in the file map but counts the
  operations. The stubs were added to `JSON_CASES` in Task 1 (37 → 39 operations) and moved
  to `REAL_CASES` in Task 7.
- **Task 5, `drugs` label:** a `drugs` flag can be `mild` (soft drugs mentioned in passing),
  so its reason text is "Drugs in a post", not "Hard drugs" (mock updated to match).
- **Task 8:** #92 is still open, so Global Records has no outside creators yet: the real-data
  check is left unticked in the PR.
