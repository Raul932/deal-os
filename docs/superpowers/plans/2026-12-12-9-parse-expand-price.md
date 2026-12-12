# LLM wrapper, brief parsing, competitor lookup and pricing (issue #9) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (no reviewer subagents and no final review: the repo's pipeline reviews PRs). Steps use checkbox (`- [ ]`) syntax for tracking. Raul says when to start and which tasks to run.

## Context

Issue #9 (S2, H3–H4) is the first backend step of Slice 2: a pasted brief becomes a
`ParsedBrief`, the brand's competitors come from the org's catalog, and prices come from one
module. #10 (severity, match, Tier 1) and #11 (run endpoint, offer) build on it.

Where #5 stands: Tasks 1–6 of `docs/superpowers/plans/2026-12-12-5-layer1-ledger.md` are
committed on `be/5-layer1-ledger`. Tasks 7–8 (real-data run, hand-check, PR) are still open.
#9 does not need #5's code, only `main` (#2 and #4 are merged).

What's true today (found while planning):
- `ParsedBrief` (`app/models/schemas.py`) requires `brand`, `category` and
  `budget_eur: float`. AC 3 ("not stated → null, a budget is never guessed") needs them
  nullable. `schemas.py` and `contracts/` are shared files: **Raul tells Marcu before Task 2.**
- The mocks use `"Romania"` and `"16-24"`. The audience mocks already use the bands
  `13-17, 18-24, 25-34, 35+`, and the prompt draft asks for ISO codes.
- `pricing.yaml` has CPM tiers micro/mid/top, but no rule says which creator is which.
  `PricingConfig` is `extra="forbid"`, and `tests/test_config.py` pins its seven keys.
- `.env` has neither `GEMINI_API_KEY` nor `ANTHROPIC_API_KEY`. LangGraph is not installed.
- `services/youtube.py` is the pattern for external clients: raw REST over `httpx2`, the
  key added at send time, every call wrapped in `cache.cached()`.
- `POST /api/briefs/parse` is a mock under the `scoped` router. `tests/test_contract.py`
  covers it as a fixture case. Its "37 operations" test counts `JSON_CASES + REAL_CASES`.
  #5's branch also adds two `REAL_CASES`, so whichever PR merges second has a small conflict
  there.

**Files the executor writes first (Task 1):** this whole file goes to
`docs/superpowers/plans/2026-12-12-9-parse-expand-price.md`, and Context + Design + Keys go
to `docs/superpowers/specs/2026-12-12-9-parse-expand-price-design.md`.

**Goal:** `POST /api/briefs/parse` turns a pasted Romanian or English brief into a real
`ParsedBrief` through Gemini Flash (cached, validated, one retry). `expand_competitors` reads
the org's catalog. `services/pricing.py` computes every euro figure from `pricing.yaml`.

**Architecture:** `services/llm.py` holds a `ModelClient` protocol, a `GeminiClient` over
REST, and `call_llm()`, which caches, validates and retries once. `graphs/inbound.py` holds
the first two graph nodes as plain functions. LangGraph wiring comes in #11.
`services/pricing.py` is pure and has no I/O.

**Tech Stack:** Python 3.11, `uv`, FastAPI, Pydantic v2, `httpx2` (`MockTransport` in
tests), stdlib `decimal`, pytest, ruff, pyright strict.

**Spec:** `docs/superpowers/specs/2026-12-12-9-parse-expand-price-design.md` (the Design
section below).

---

## Design (→ spec file)

**Intent.** The Deal Room's first screen: paste a brief and get an editable form that is
right when read against the text, with nothing invented. A wrong guess here (a budget, a
category) flows into the offer's totals and blocks.

**Goals:** the 7 acceptance criteria of #9. **Non-goals:** PDF input (#18), the LLM fallback
for unknown brands (#51, `/api/sponsors/suggest`), LangGraph wiring and `/api/briefs/run`
(#11), the strong tier's client (first used in #26). **Anti-goals:** a guessed budget, a
budget the LLM converted or computed, a category outside the org's catalog, an API key in a
cache file, error or log, a cached invalid answer.

**Approaches**

| Option | Trade-off | Picked |
|---|---|---|
| A. Raw REST to Gemini over `httpx2`, JSON schema from Pydantic (`responseJsonSchema`), behind a `ModelClient` protocol | Same pattern as `youtube.py`, no new dependency, `MockTransport` tests, pyright-clean. Request body written by hand | **Yes (my call)** |
| B. `google-genai` SDK | Official, accepts Pydantic models directly. Adds a dependency, its own `httpx`, and less control over what reaches the cache key | No |
| C. LangChain chat models | Matches "LangGraph" in the stack, but heavy, and validation/retry/cache would be its way, not the rule in CLAUDE.md | No |

**Decisions (my calls unless marked)**

1. **Models.** Fast tier = Gemini Flash on the **free tier** (Raul: Gemini + Anthropic,
   free where possible). The model ID defaults to `gemini-3.8-flash` (prep pack) and is
   overridable with the env var `GEMINI_FAST_MODEL`. Task 7 checks the ID against the live
   model list. The strong tier is Claude. `client_for("strong")` raises
   `LlmError("strong tier: no client yet")` until #26 adds the Anthropic client. No #9 step
   uses it.
2. **Cache.** `call_llm` wraps the call, validation and retry in one `cached("llm", request,
   fetch)`. The request is `{model, prompt, system, user, schema}`, where `system` is the
   rendered prompt and `schema` the model's JSON schema. Only a validated answer is stored:
   `fetch` raises before `cached()` writes. `DEMO_MODE=1` plus a miss raises `CacheMissError`.
3. **Retry.** If the answer fails `schema.model_validate_json` (bad JSON counts), it is sent
   once more. The user text gets `"\n\nYour previous answer:\n<answer>\n\nIt failed
   validation:\n<error>\n\nReturn corrected JSON only."` appended. A second failure raises
   `LlmValidationError`.
4. **Contract change (shared, Raul tells Marcu).** In `ParsedBrief`, `brand: str | None`,
   `category: str | None` and `budget_eur: float | None`. A new
   `AgeBand = Literal["13-17", "18-24", "25-34", "35+"]` is used by `target_age_bands`. In
   `target_countries`, ISO 3166-1 alpha-2 codes are uppercased by `parse_brief`. The mocks
   `parsed_brief.json` and `offer.json` move to `"RO"` and `["13-17", "18-24"]`. `pnpm types`
   regenerates the frontend types.
5. **No LLM arithmetic in the brief.** The prompt asks for `budget_eur` only when the brief
   states an amount in euros. Any other currency gives null, and the user fills it in the
   form. There is no conversion rate and no LLM math.
6. **Category.** The prompt lists the org's distinct catalog categories. After parsing, a
   brand found in the catalog (by name or a `name_variants` entry, case- and
   diacritic-insensitive) takes the catalog's spelling and category. Otherwise a category
   that is not in the list becomes null.
7. **`expand_competitors`** is a catalog lookup only. A found brand gives a
   `CompetitorExpansion` built from its row. An unknown or null brand gives `None`, never an
   error. #11 treats `None` as "no competitors" and #51 adds the LLM fallback.
8. **Pricing** (placeholders, tuned in Phase 6):
   - CPM: the creator's own `default_cpm_eur` if set. Otherwise the tier comes from
     `median_views_10` with the new key `creator_tier_min_views: { mid: 50000, top: 500000 }`
     (micro below 50k, mid below 500k, top from 500k).
   - creator price = `median_views_10 / 1000 × CPM`.
   - cast reach factor = `min(1 + per_million_median_views × cast_median_views / 1e6, max)`.
     A slot with no cast gets 1.0.
   - slot price = `slot_base_eur[type] × integration_multiplier[level] × factor`.
   - every result is rounded to cents **half-up** (`Decimal`), and a total is the sum rounded
     the same way. Marcu's `lib/pricing.ts` must round the same way (`Math.round(x * 100) /
     100` on positive values) for Gate S2's "to the cent".
9. **The endpoint.** `POST /api/briefs/parse` stays multipart and org-scoped. Text is
   required for now: a file with no text gives 400 `"Paste the brief text: PDF upload comes
   in #18"`. No text and no file still gives 400 `"Send text or a file"`. `LlmError` gives 502
   with its message. A missing key gives 503 `"GEMINI_API_KEY is not set"`. The client comes
   from the dependency `fast_llm()`, so tests override it.

**Keys (Raul does this before Task 7; never paste a key into chat)**

- **Gemini (free).** Open https://aistudio.google.com, sign in with a Google account, and
  click **Get API key → Create API key**. Let it create a project; no card is needed. Add
  `GEMINI_API_KEY=<key>` to `D:\Hackstage\deal-os\.env`. The free tier has low per-minute and
  per-day limits (check the live table in AI Studio), and Google may use free-tier prompts to
  improve its products. That is fine for fictional test briefs. The disk cache means each
  brief costs one call. Before demo day, either enable billing on the same project (the
  implementation plan asks for it) or rely on `DEMO_MODE=1` with a warm cache.
- **Anthropic (no free tier).** As of December 2026 the Claude API has no free tier, and new
  accounts reportedly no longer get trial credits. Create a key at
  https://platform.claude.com, under **Settings → API keys** (it needs prepaid credits, $5
  minimum), and add `ANTHROPIC_API_KEY=<key>` to `.env`. #9 does not use it, so this can
  wait until #26. Until then, a free alternative for the strong tier is a Gemini Pro-class
  model on the same free key, if AI Studio lists one as free.
- Ask Marcu to add the same keys to his `.env` through the password manager.

---

## Global Constraints

- Python only through `uv run` from `backend/`. `ruff`, `pyright` strict and `pytest` stay green.
- Never commit, print or log a key. The key is added only at send time, in the
  `x-goog-api-key` header, never in the URL, the cache request or an error message.
- Every LLM call goes through `call_llm` and returns a Pydantic-validated object, with exactly
  one retry.
- No euro figure is computed outside `services/pricing.py`.
- Shared files touched: `app/models/schemas.py`, `contracts/mocks/*.json`, and the
  generated `contracts/openapi.json` and `frontend/lib/types.ts`. Task 2 starts only after
  Raul confirms he has told Marcu.
- Tests never touch the network: a fake `ModelClient` or `httpx2.MockTransport`, and
  `DATA_DIR` in `tmp_path`.

## Review Focus

1. **A 429 from the free tier** (rate limit) → 502 with `"Gemini rate limit: try again in a
   minute"`, and nothing cached. Test in Task 3.
2. **Gemini answers with no text** (a safety block, an empty `candidates`) → `LlmError`, not a
   `KeyError`. Test in Task 3.
3. **A brand spelled differently from the catalog** (`pepsi`, `PEPSI`, a `name_variants`
   entry) → found, with the catalog's spelling. Test in Task 4.
4. **A Romanian number format** (`40.000 EUR`) and a RON budget → 40000.0 and null
   respectively. These come from the prompt and are checked on real data in Task 7, Step 3.
5. **A key in the cache** → a test asserts the cache file has no `GEMINI_API_KEY` value in
   it. Task 3.

---

## File Structure

| File | Responsibility |
|---|---|
| `backend/app/services/llm.py` (new) | `ModelClient`, `GeminiClient`, `client_for`, `load_prompt`, `call_llm`, errors |
| `backend/app/prompts/parse_brief.md` (new) | System prompt, with a `{categories}` placeholder |
| `backend/app/graphs/__init__.py`, `inbound.py` (new) | `parse_brief`, `expand_competitors` nodes |
| `backend/app/services/orgs.py` | + `find_sponsor`, `catalog_categories` |
| `backend/app/services/pricing.py` (new) | Pure pricing functions |
| `backend/config/pricing.yaml`, `app/config.py` | + `creator_tier_min_views` |
| `backend/app/api/briefs.py`, `app/api/deps.py` | Real parse route, `fast_llm` dependency |
| `backend/app/models/schemas.py`, `contracts/mocks/{parsed_brief,offer}.json` | Contract change |
| Tests | `test_llm.py`, `test_inbound.py`, `test_pricing.py`, `test_briefs_api.py` (new); `test_config.py`, `test_contract.py`, `test_mocks.py` (modified) |

---

### Task 1: Branch and docs

- [ ] **Step 1:** `git switch main && git pull && git switch -c be/9-parse-expand-price`
      (from `D:\Hackstage\deal-os`; stash nothing, since #5's tree is clean).
- [ ] **Step 2:** Write the plan file and the spec file named above. Commit:
      `Plan issue #9: LLM wrapper, parse, expand, price`.

### Task 2: Contract — nullable brief fields and age bands (AC 3)

Starts only after Raul confirms Marcu knows.

**Files:** Modify `backend/app/models/schemas.py`, `contracts/mocks/parsed_brief.json`,
`contracts/mocks/offer.json`, `backend/tests/test_schemas.py`, `backend/tests/test_mocks.py`.
Generated: `contracts/openapi.json`, `frontend/lib/types.ts`.

**Interfaces — Produces:** `AgeBand` (Literal), and `ParsedBrief` with `brand`, `category`
and `budget_eur` optional (default `None`). The list fields keep their types, with
`target_age_bands: list[AgeBand]`.

- [ ] **Step 1: Failing test** in `test_schemas.py`:
  `test_parsed_brief_allows_unstated_fields`: `ParsedBrief.model_validate({"brand": None,
  "category": None, "budget_eur": None, "target_age_bands": [], "target_countries": [],
  "objectives": [], "mandatory_messages": [], "exclusions": []})` succeeds and
  `.budget_eur is None`. `test_parsed_brief_rejects_unknown_age_band`: `"16-24"` raises
  `ValidationError`.
- [ ] **Step 2:** `uv run pytest tests/test_schemas.py -q`. Expected: both FAIL.
- [ ] **Step 3:** Change `ParsedBrief` and add `AgeBand`. In both mocks set
      `"target_age_bands": ["13-17", "18-24"]` and `"target_countries": ["RO"]`. In
      `test_mocks.py:89` guard the comparison with `assert offer.parsed_brief.budget_eur is
      not None` first.
- [ ] **Step 4:** `uv run pytest -q` → PASS. Then from the repo root run `pnpm types` and
      check that `git diff frontend/lib/types.ts` shows `budget_eur?: number | null` (or the
      generator's equivalent).
- [ ] **Step 5:** Commit: `Let a parsed brief leave unstated fields null; fixed age bands (#9)`.

### Task 3: `services/llm.py` (AC 1)

**Files:** Create `backend/app/services/llm.py` and `backend/tests/test_llm.py`.

**Interfaces — Produces:**
```python
Tier = Literal["fast", "strong"]
class LlmError(RuntimeError): ...
class LlmConfigError(LlmError): ...            # missing key
class LlmValidationError(LlmError): ...        # two invalid answers
class ModelClient(Protocol):
    @property
    def model_id(self) -> str: ...
    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str: ...
class GeminiClient:  # implements ModelClient
    def __init__(self, model_id: str, api_key: str | None, http: httpx2.Client | None = None) -> None
def client_for(tier: Tier) -> ModelClient
def load_prompt(name: str, **variables: str) -> str      # app/prompts/<name>.md, str.format_map
def call_llm(prompt: str, user: str, schema: type[M], tier: Tier = "fast", *,
             client: ModelClient | None = None, variables: Mapping[str, str] | None = None,
             refresh: bool = False) -> M                 # M bound to BaseModel
```

- [ ] **Step 1: Failing tests** in `test_llm.py`. Use a `FakeClient(answers: list[str])` that
  records `(system, user)` per call and has `model_id = "fake"`, a tiny `Pet(BaseModel)`
  schema (`name: str`, `legs: int`), a `tmp_path` prompt dir monkeypatched over
  `llm.PROMPTS_DIR`, and `DATA_DIR` set to `tmp_path`.
  - `test_valid_answer_returns_the_model`: `'{"name":"Rex","legs":4}'` gives `Pet(name="Rex",
    legs=4)` with 1 call.
  - `test_invalid_first_answer_retries_once_with_the_error`: answers `['{"name":"Rex"}',
    valid]` give a Pet with 2 calls. The second `user` contains `"failed validation"` and
    `"legs"`.
  - `test_two_invalid_answers_raise`: `['nope', '{"legs":"x"}']` raises `LlmValidationError`
    after 2 calls. A third `call_llm` with a valid fake makes a call, which shows nothing was
    cached.
  - `test_second_identical_call_is_cached`: two identical calls give 1 model call.
    `cache.stats.hits == 1`.
  - `test_demo_mode_miss_raises`: `DEMO_MODE=1` with an empty cache raises `CacheMissError`
    and makes 0 calls.
  - `test_gemini_request_shape_and_no_key_in_cache` (`MockTransport`): the POST goes to
    `.../v1beta/models/gemini-x:generateContent`, the header `x-goog-api-key == "k-secret"`,
    and the body has `systemInstruction`, `generationConfig.responseMimeType ==
    "application/json"` and `generationConfig.responseJsonSchema`. The answer text is
    `candidates[0].content.parts[0].text`. After `call_llm`, no file under
    `tmp_path/cache` contains `"k-secret"`.
  - `test_gemini_429_and_empty_answer_raise_llm_error`: 429 gives `LlmError` with `"rate
    limit"` in its message. `{"candidates": []}` gives `LlmError`. Neither message contains
    the key.
  - `test_missing_key_raises_config_error`: `GeminiClient("m", None).generate(...)` raises
    `LlmConfigError("GEMINI_API_KEY is not set")`.
- [ ] **Step 2:** `uv run pytest tests/test_llm.py -q`. Expected: FAIL on import.
- [ ] **Step 3:** Implement. `GeminiClient` follows `YouTubeClient`: the base URL is
  `https://generativelanguage.googleapis.com/v1beta`, the timeout 60 s, `temperature: 0`,
  and non-2xx gives `LlmError(f"Gemini returned {status}")` (429: `"Gemini rate limit: try
  again in a minute"`). `client_for("fast")` does `load_env()`, reads `GEMINI_API_KEY`, and
  takes the model from `GEMINI_FAST_MODEL` or `"gemini-3.8-flash"`. `client_for("strong")`
  raises `LlmError("strong tier: no client yet")`. `call_llm` follows Decisions 2–3, with
  the schema from `schema.model_json_schema()`.
- [ ] **Step 4:** `uv run pytest tests/test_llm.py -q && uv run pyright app/services/llm.py`
      → PASS, 0 errors.
- [ ] **Step 5:** Commit: `Add the LLM wrapper: Gemini over REST, cache, one retry (#9)`.

### Task 4: `parse_brief` and `expand_competitors` (AC 3, AC 4)

**Files:** Create `backend/app/prompts/parse_brief.md`, `backend/app/graphs/__init__.py`,
`backend/app/graphs/inbound.py` and `backend/tests/test_inbound.py`. Modify
`backend/app/services/orgs.py`.

**Interfaces:**
- Consumes: `call_llm`, `ModelClient` (Task 3), and `ParsedBrief` (Task 2).
- Produces:
  - `orgs.find_sponsor(conn, org_id: int, brand: str) -> Sponsor | None`: a casefold +
    diacritic-folded equality on `brand` or any `name_variants` entry.
  - `orgs.catalog_categories(conn, org_id: int) -> list[str]`: distinct, sorted.
  - `inbound.parse_brief(conn, org_id: int, text: str, *, client: ModelClient | None =
    None) -> ParsedBrief`
  - `inbound.expand_competitors(conn, org_id: int, brand: str | None) ->
    CompetitorExpansion | None`

- [ ] **Step 1: Prompt.** Write `parse_brief.md` from the prep-pack draft (`prep-pack.md`
  line 520), with these changes. Age bands come from `13-17, 18-24, 25-34, 35+`, and a range
  maps to every band it overlaps ("16–24" → 13-17 and 18-24). `target_countries` are ISO
  alpha-2 codes, with diaspora countries included (Italy → IT). `budget_eur` is set only when
  the amount is stated in euros: read `40.000 EUR` as 40000, and any other currency gives
  null. No arithmetic. `category` comes from `{categories}` or is null. Any unstated field is
  null, and an unstated list is `[]`. Keep the three shared rules (JSON only, never invent
  numbers, Romanian text stays Romanian).
- [ ] **Step 2: Failing tests** in `test_inbound.py` (use the `conn` and `org` fixtures, and
  add Pepsi via `add_sponsor` with `competitors=["Coca-Cola"]`, `cooldown_days=60`,
  `name_variants=["Pepsi Max"]`):
  - `test_expand_known_brand_from_catalog`: `expand_competitors(conn, org.id, "pepsi")`
    gives `competitors == ["Coca-Cola"]`, `cooldown_days == 60` and
    `category == "soft_drinks"`. `"Pepsi Max"` also gives a result.
  - `test_expand_unknown_or_missing_brand_is_none`: `"Zzz Cola"` and `None` both give `None`.
  - `test_expand_is_org_scoped`: a second org gets `None` for `"Pepsi"`.
  - `test_parse_uses_catalog_spelling_and_category`: a fake answer with `brand: "PEPSI"`,
    `category: "beverages"` gives `brand == "Pepsi"` and `category == "soft_drinks"`.
  - `test_parse_drops_category_outside_catalog`: an unknown brand with `category:
    "beverages"` gives `category is None`. `"soft_drinks"` is kept.
  - `test_parse_uppercases_countries_and_keeps_nulls`: `["ro", "it"]` gives `["RO", "IT"]`,
    and `budget_eur: null` stays `None`.
  - `test_parse_prompt_lists_org_categories`: the fake's recorded `system` contains
    `"soft_drinks"` and no `{categories}`.
- [ ] **Step 3:** `uv run pytest tests/test_inbound.py -q`. Expected: FAIL.
- [ ] **Step 4:** Implement per Decisions 6–7. Reuse `orgs._sponsor` for row mapping. Put the
      diacritic fold in one small helper in `orgs.py`.
- [ ] **Step 5:** `uv run pytest -q` → PASS. Commit: `Add parse_brief and the catalog
      competitor lookup (#9)`.

### Task 5: `services/pricing.py` (AC 5, AC 6)

**Files:** Create `backend/app/services/pricing.py` and `backend/tests/test_pricing.py`.
Modify `backend/config/pricing.yaml`, `backend/app/config.py` and
`backend/tests/test_config.py`.

**Interfaces — Produces** (every function takes `cfg: PricingConfig` last, default
`load_pricing()`):
`cents(x: float) -> float`, `creator_tier(median_views_10: int, cfg) -> str`,
`creator_cpm(median_views_10: int, default_cpm_eur: float | None, cfg) -> float`,
`creator_price(median_views_10: int, cpm_eur: float) -> float`,
`cast_reach_factor(cast_median_views: int | None, cfg) -> float`,
`slot_price(production_type: str, integration_level: str, cast_median_views: int | None, cfg) -> float`,
`offer_total(prices: Iterable[float]) -> float`.

- [ ] **Step 1: Failing tests** (all values come from `pricing.yaml` via `load_pricing()`):
  - `test_creator_price_by_tier`: 30,000 views gives micro, CPM 8, **€240.00**. 85,000 gives
    mid, 10, **€850.00**. 600,000 gives top, 14, **€8,400.00**.
  - `test_creator_own_cpm_wins_and_rounds_half_up`: 1,234,567 views at CPM 12.5 gives
    1234.567 × 12.5 = 15432.0875, so **€15,432.09**. Also `cents(0.125) == 0.13` and
    `cents(2.675) == 2.68`.
  - `test_slot_price`: film, hero, 2,000,000 cast views gives factor 1.5, so 6000 × 4 × 1.5 =
    **€36,000.00**.
  - `test_slot_price_reach_factor_is_capped`: youtube_show, prop, 6,000,000 gives factor 2.5,
    capped at 2.0, so 2500 × 2 × 2 = **€10,000.00**. music_video, subtle, no cast gives
    **€3,000.00**.
  - `test_offer_total`: [850.00, 15432.09, 36000.00] gives **€52,282.09**.
  - `test_unknown_production_type_raises_key_error`.
  - In `test_config.py`: the key set gains `creator_tier_min_views`, and
    `p.creator_tier_min_views == {"mid": 50000, "top": 500000}`.
- [ ] **Step 2:** `uv run pytest tests/test_pricing.py tests/test_config.py -q` → FAIL.
- [ ] **Step 3:** Add `creator_tier_min_views: { mid: 50000, top: 500000 }` to the yaml, with
      a comment, and `creator_tier_min_views: dict[str, int]` to `PricingConfig`. Implement
      the formulas of Decision 8. `cents` = `float(Decimal(repr(x)).quantize(Decimal("0.01"),
      ROUND_HALF_UP))`.
- [ ] **Step 4:** Run the same tests → PASS. Commit: `Add pricing.py: creator and slot
      prices from pricing.yaml (#9)`.

### Task 6: `POST /api/briefs/parse` on the real parser (AC 2, AC 3)

**Files:** Modify `backend/app/api/briefs.py`, `backend/app/api/deps.py` and
`backend/tests/test_contract.py`. Create `backend/tests/test_briefs_api.py`.

**Interfaces:**
- Consumes: `inbound.parse_brief`, `client_for`, `LlmError` and `LlmConfigError`.
- Produces: `deps.fast_llm() -> ModelClient` (returns `client_for("fast")`, which never
  raises: a missing key surfaces at `generate`).

- [ ] **Step 1: Failing tests** in `test_briefs_api.py` (override `app.dependency_overrides[
  fast_llm]` with a fake, and clear it in teardown):
  - `test_parse_returns_the_parsed_brief`: the fake answers with the `parsed_brief.json`
    fixture. The org has Pepsi in its catalog, so 200 is returned with `brand == "Pepsi"`,
    `budget_eur == 40000` and `target_countries == ["RO"]`.
  - `test_parse_file_without_text_is_400`: the detail is `"Paste the brief text: PDF upload
    comes in #18"`.
  - `test_parse_llm_error_is_502` and `test_parse_missing_key_is_503` (a fake that raises
    `LlmError` / `LlmConfigError`). The detail of the 503 is `"GEMINI_API_KEY is not set"`.
  - `test_parse_is_org_scoped_catalog`: the same fake on an org with an empty catalog gives
    `category is None`.
- [ ] **Step 2:** In `test_contract.py`, move the `/api/briefs/parse` case from `JSON_CASES` to
      `REAL_CASES` with `fixture=None`, so the 37-operation count holds.
      `test_parse_brief_needs_text_or_file` stays as it is.
- [ ] **Step 3:** `uv run pytest tests/test_briefs_api.py tests/test_contract.py -q` → FAIL.
- [ ] **Step 4:** Implement per Decision 9. The route signature gains `org: CurrentOrg`,
      `conn: Db` and `llm: Annotated[ModelClient, Depends(fast_llm)]`. Drop the mock import
      if it is unused.
- [ ] **Step 5:** `uv run pytest -q` → PASS. Run `pnpm types` and check for no diff (the
      response model is unchanged since Task 2). Commit: `Serve POST /api/briefs/parse from
      Gemini (#9)`.

### Task 7: Real briefs (AC 2, AC 3, AC 6)

Needs `GEMINI_API_KEY` in `.env` (see Keys).

- [ ] **Step 1: Model ID.** From `backend/`, run `uv run python -c` with a short script that
  GETs `https://generativelanguage.googleapis.com/v1beta/models` with the key from `.env` in
  the header and prints only the model names that contain `flash`. If `gemini-3.8-flash` is
  missing, set the default in `llm.py` to the newest listed stable Flash, and record it in
  the spec. Never print the key.
- [ ] **Step 2:** `uv run python -m scripts.seed_org` (the demo org has Pepsi and Glovo), then
  `pnpm dev`.
- [ ] **Step 3:** For Briefs 3, 2 and 5 (prep pack lines 478–512, saved to
  `$SCRATCH/brief3.txt` etc.), run `curl -s -H "X-Org-Id: <demo id>" -F
  "text=<$SCRATCH/brief3.txt" localhost:8000/api/briefs/parse`. Read each field against the
  text:
  - Brief 3: Pepsi, `soft_drinks`, 40000, bands `["13-17","18-24"]`, `["RO"]`, exclusions
    including `alcohol`, timeline null or "vară".
  - Brief 2: Glovo, `food_delivery`, 60000, `["18-24","25-34","35+"]` (18–35 overlaps 35+),
    `["RO","IT","ES"]`, and the
    supermarket message.
  - Brief 5: Revolut in English. Its category is null unless the demo catalog has finance.
    35000, `["18-24"]`, exclusions crypto and gambling.
  - Also a variant of Brief 3 with the budget line removed (`budget_eur` null) and one with
    `Buget: 200.000 RON` (`budget_eur` null, AC 6: no conversion).
  If a field is wrong, fix the prompt, not the parser, and rerun with `refresh`, meaning the
  cache file is deleted for that request only.
- [ ] **Step 4:** Paste the five JSON results into `docs/superpowers/specs/…-design.md` under
  "Real runs". Commit: `Record real brief parses (#9)`, including any prompt fixes.

### Task 8: Acceptance and PR

- [ ] **Step 1:** `pnpm check` from the repo root. Expected: backend, frontend and contract
      are green.
- [ ] **Step 2:** Tick #9's checklist and criteria (`gh issue view 9 --json body`, then
      `gh issue edit 9 --body-file`; this issue only). Update this plan if anything changed.
- [ ] **Step 3:** If #5 merged first, `git merge origin/main` and resolve `REAL_CASES` in
      `test_contract.py` by keeping both sides. Never rebase a pushed branch with
      force-push.
- [ ] **Step 4:** Push and run `gh pr create` with "Closes #9", the Task 7 results, and a
      note for Marcu: `ParsedBrief` fields are nullable, there are fixed age bands and ISO
      countries, and pricing rounds half-up to cents.
- [ ] **Step 5:** `gh pr checks --watch`, fix any red check, then stop. Agents never merge:
      the review pipeline reviews and merges the PR.

## AC trace

| AC | Task |
|---|---|
| 1 LLM wrapper unit tests (valid, one retry, two fail, cache) | 3 |
| 2 Demo-story brief parses correctly | 6, 7 |
| 3 RO + EN briefs; unstated → null; budget never guessed | 2, 4, 7 |
| 4 `expand_competitors` from the catalog, no LLM; unknown brand doesn't fail | 4 |
| 5 ≥3 hand-calculated pricing cases from `pricing.yaml` | 5 |
| 6 No euro figure from an LLM | 5, 7 (RON case), Decision 5 |
| 7 `pnpm check:be` passes | 8 |

## Verification (end to end)

1. `uv run pytest -q` (offline) and `pnpm check` are green, and `pnpm types` gives no diff.
2. `curl -F "text=<brief3.txt"` with the demo org returns Pepsi / `soft_drinks` / 40000 / RO.
   Running it again returns the same answer with no new Gemini call: `data/cache/llm/` has
   one new file.
3. The Brief 3 variant with no budget returns `"budget_eur": null`, and the RON variant
   also returns null.
4. `grep -r "<first 6 chars of key>" data/cache/llm` finds nothing.
5. With `GEMINI_API_KEY` removed, the endpoint returns 503 `"GEMINI_API_KEY is not set"`.
