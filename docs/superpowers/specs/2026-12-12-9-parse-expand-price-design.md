# Design: LLM wrapper, brief parsing, competitor lookup and pricing (issue #9)

Plan: `docs/superpowers/plans/2026-12-12-9-parse-expand-price.md`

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


## Real runs (2026-12-12, gemini-3.8-flash, demo org)

`gemini-3.8-flash` is in the live model list, so the default stands. Briefs from `docs/plan/prep-pack.md`; each read against its text.

**Brief 3 (Pepsi, RO)**

```json
{
  "brand": "Pepsi",
  "category": "soft_drinks",
  "budget_eur": 40000.0,
  "target_age_bands": [
    "13-17",
    "18-24"
  ],
  "target_countries": [
    "RO"
  ],
  "objectives": [
    "asociere cu momente de petrecere și muzică live"
  ],
  "mandatory_messages": [],
  "exclusions": [
    "competitor_deals",
    "alcohol"
  ],
  "timeline": "vară"
}
```

**Brief 2 (Glovo, RO)**

```json
{
  "brand": "Glovo",
  "category": "food_delivery",
  "budget_eur": 60000.0,
  "target_age_bands": [
    "18-24",
    "25-34",
    "35+"
  ],
  "target_countries": [
    "RO",
    "IT",
    "ES"
  ],
  "objectives": [
    "Lansare campanie de iarnă"
  ],
  "mandatory_messages": [
    "comenzi de la supermarket în sub 30 de minute"
  ],
  "exclusions": [
    "alcohol",
    "gambling",
    "competitor_deals"
  ],
  "timeline": "în următoarele 3 săptămâni"
}
```

**Brief 5 (Revolut, EN)**

```json
{
  "brand": "Revolut",
  "category": "banking",
  "budget_eur": 35000.0,
  "target_age_bands": [
    "18-24"
  ],
  "target_countries": [
    "RO"
  ],
  "objectives": [
    "student account sign-ups before the spring semester"
  ],
  "mandatory_messages": [
    "split bills and save for trips in one app"
  ],
  "exclusions": [
    "crypto",
    "gambling",
    "get_rich_quick"
  ],
  "timeline": "before the spring semester"
}
```

**Brief 3 without the budget line (budget null)**

```json
{
  "brand": "Pepsi",
  "category": "soft_drinks",
  "budget_eur": null,
  "target_age_bands": [
    "13-17",
    "18-24"
  ],
  "target_countries": [
    "RO"
  ],
  "objectives": [
    "asociere cu momente de petrecere și muzică live"
  ],
  "mandatory_messages": [],
  "exclusions": [
    "competitor_deals",
    "alcohol"
  ],
  "timeline": null
}
```

**Brief 3 with `Buget: 200.000 RON` (budget null, no conversion)**

```json
{
  "brand": "Pepsi",
  "category": "soft_drinks",
  "budget_eur": null,
  "target_age_bands": [
    "13-17",
    "18-24"
  ],
  "target_countries": [
    "RO"
  ],
  "objectives": [
    "asociere cu momente de petrecere și muzică live"
  ],
  "mandatory_messages": [],
  "exclusions": [
    "competitor_deals",
    "alcohol"
  ],
  "timeline": "vară"
}
```

Notes: Brief 2's "18–35" gives `35+` too, because 35 falls in that band (the overlap rule); the plan's expected list omitted it. Brief 5's category is `banking` because the demo catalog lists Revolut. A repeat Brief 3 call added no cache file, and no file in `data/cache/llm` contains the key. Gemini answered 503 (overloaded) twice on the first try; nothing was cached, and a retry succeeded.
