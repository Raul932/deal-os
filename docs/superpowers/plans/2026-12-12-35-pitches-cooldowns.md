# Issue #35: pitch generator and cooldown expiry. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development or superpowers:executing-plans to carry out this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **First step when plan mode ends:** this file holds both the design and the plan. Save it into the repo in two parts:
> - The **Design** section goes to `docs/superpowers/specs/2026-12-12-35-pitches-cooldowns-design.md`.
> - The whole plan goes to `docs/superpowers/plans/2026-12-12-35-pitches-cooldowns.md`.
>
> Task 1, Step 1 does this.

**Goal:** Make `POST /api/pitches` and `GET /api/radar/cooldowns` real.
- `POST /api/pitches` turns an offer or a Radar campaign into a validated `PitchEmail`. Every number in it comes from the source, and nothing is ever sent.
- `GET /api/radar/cooldowns` lists roster cooldowns that end within 30 days.

**Architecture:**
- **Strong tier:** a new `ClaudeClient` in `services/llm.py`, built on the `anthropic` SDK with structured JSON output. It sits behind the existing `ModelClient` protocol, so `call_llm` (cache, validation, one retry) is unchanged.
- **Pitch text:** the model writes `{key}` placeholders and never digits. `services/pitches.py` fills in the formatted facts and builds the evidence bullets in code.
- **Cooldowns:** reuse `active_cooldowns`, with a roster filter and a 30-day window.

**Tech stack:** FastAPI, Pydantic v2, SQLite, `anthropic` (Python SDK 1.x, built on `httpx2`), and pytest.

**Spec:** `docs/superpowers/specs/2026-12-12-35-pitches-cooldowns-design.md` (the Design section below).

---

## Design

### Context
Issue #35 (Phase 4, H16–H17, backend lane). Both routes are stubs that return mock data (`backend/app/api/pitches.py`, `backend/app/api/radar.py:40`).
- Gate G4 / AC-10: every number in a generated pitch equals the source offer or campaign.
- The pitch modal is shared by the Deal Room, Radar and Production.
- Humans send every pitch. The backend only returns text.

### Decisions (Raul, 2026-12-12)
- **Strong model: Claude, added now.** An `anthropic` SDK client, model `claude-opus-5-5`, replaces the `client_for("strong")` that currently raises. #26 can reuse it. The key is `ANTHROPIC_API_KEY`, which is already in `.env.example`.
- **AC-10 uses placeholders.** The model never types a digit in the subject or body. It writes `{key}` for any fact, and the backend fills in formatted values.

### Approaches considered for AC-10
1. **Placeholders (chosen).** Correct by construction. A digit in the output fails schema validation, so `call_llm` retries automatically.
2. **Free text plus extracting numbers afterwards.** The prose is more natural, but number formats vary (`12.400`, `12,4k`), which causes false rejections and 502s.
3. **A fixed template where the model writes only reasons.** The safest option, but stiff, and it hardly uses the strong model.

### Behaviour
- **`POST /api/pitches`** takes `PitchRequest`: exactly one of `offer_id` or `campaign_id`.
  - Both, neither, or a `production_id` (that's Phase 5) → 422.
  - An unknown or other-org offer or campaign → 404.
  - Campaign target brand: `brand` from the request, or else the best-scoring opportunity for that campaign. Neither → 422 "brand is required".
- **Offer facts:** sender (org name), brand, category, included tier-1 creators (names), the tier-1 creators' combined median views, tier-1 and tier-2 totals in €, the tier-1 creator count, and the cooldown days.
- **Campaign facts:** sender, the competitor brand (`campaign.brand`), the target brand, category, total views, estimated spend in €, first and last seen dates, creator names, creator count, angle and key messages. When an opportunity matches, also its budget in €.
- **Evidence bullets** are built in code, not by the model:
  - **Campaign:** one line per evidence row: `"{creator_name} · {dd.mm.yyyy} · {evidence_url}"`. The link is copied byte for byte.
  - **Offer:** if it has a `source_campaign_id`, that campaign's evidence lines. Otherwise one line per included tier-1 creator: `"{name} · {median views} vizualizări mediane"`.
- **Language:** Romanian, at most 150 words, with a subject of at most 8 words (prep-pack prompt draft).
- **Number format:** integers like `400.000`, euros like `12.400 €`, dates like `01.12.2026`.
- **`GET /api/radar/cooldowns`:** roster creators (`is_roster = 1`) only. Each row is the latest `paid_ad` per creator and brand, plus that brand's catalog cooldown, or 60 days if the brand isn't in the catalog.
  - Listed when `0 <= days_left <= 30`, sorted by `ends_at`.
  - The cooldown is stored per brand in `sponsor_catalog`. The issue's "category cooldown" means that value.
- **Org scoping:** both routes are org-scoped through `CurrentOrg`.

### Non-goals
- Production + brand pitches (Phase 5).
- PDF output.
- Sending anything.
- Frontend changes.
- Changes to `schemas.py`, `.env.example` or other shared files. `PitchDraft` is internal to `services/pitches.py`.

---

## Global constraints
- Python runs only through `uv run` from `backend/`. Add packages with `uv add`.
- `pyright` strict, `ruff check`, and `ruff format --check` must stay clean (`pnpm check:be`).
- Every LLM call goes through `call_llm`: Pydantic-validated, one retry, and cached under `data/cache/`.
- No LLM arithmetic: every euro figure comes from stored offer, campaign or opportunity values (which come from `pricing.py`).
- Tests never reach a real LLM. The `no_real_llm` autouse fixture enforces this.
- Branch `be/35-pitches-cooldowns`. Open the PR with "Closes #35", get CI green, and **do not merge**. No agent code reviews.
- Claude request rules for `claude-opus-5-5`:
  - Never send `temperature` (it returns 400).
  - Effort is set in `output_config.effort`: `"medium"`.
  - Structured output uses `output_config.format = {"type": "json_schema", "schema": ...}`, and every object in the schema needs `additionalProperties: false`.
  - Use `max_tokens=16000`.

## Review focus
1. **A model answer with a digit** (e.g. writes "400.000" itself). Expected: the retry with the validation error, then 502 if it does it again. Never a 200 with an unsourced number. Test in Task 3 and Task 4.
2. **A placeholder that isn't a fact key** (`{pret}`). Expected: 502 with a readable detail, not a `KeyError` 500. Test in Task 3.
3. **A missing `ANTHROPIC_API_KEY`.** Expected: 503 "ANTHROPIC_API_KEY is not set", the same as Gemini. Test in Task 2 and Task 4.
4. **Another org's offer or campaign ID.** Expected: 404, never another org's data. Test in Task 4.
5. **A cooldown ending today (`days_left == 0`) and a non-roster creator.** Expected: the first is listed and the second is not. Test in Task 5.

---

### Task 1: Branch, docs, and the Claude strong-tier client

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-35-pitches-cooldowns-design.md` and `docs/superpowers/plans/2026-12-12-35-pitches-cooldowns.md` (from this file)
- Modify: `backend/pyproject.toml` and `backend/uv.lock` (via `uv add anthropic`)
- Modify: `backend/app/services/llm.py`, `backend/app/api/deps.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_llm_claude.py`

**Interfaces:**
- Produces: `ClaudeClient(model_id: str, api_key: str | None, sdk: anthropic.Anthropic | None = None)`, which implements `ModelClient`.
- Produces: `client_for("strong")`, which returns a `ClaudeClient` with model `os.environ.get("CLAUDE_STRONG_MODEL") or DEFAULT_STRONG_MODEL` (`"claude-opus-5-5"`) and key `ANTHROPIC_API_KEY`.
- Produces: `deps.strong_llm() -> ModelClient`.
- Produces: the `use_llm` fixture, which now overrides both `fast_llm` and `strong_llm`.

- [ ] **Step 1:** Run `git switch main && git pull && git switch -c be/35-pitches-cooldowns`. Copy the Design section and this whole file to the two doc paths above. Commit them: "docs: #35 design and plan".
- [ ] **Step 2:** Run `uv add anthropic` in `backend/`. Expected: `pyproject.toml` lists `anthropic>=1.…`, and `import anthropic` works via `uv run python -c "import anthropic"`.
- [ ] **Step 3: Write the failing tests** in `tests/test_llm_claude.py`. Build the SDK on a mock transport: `anthropic.Anthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)))`.
  - `test_claude_sends_structured_output_request`. The handler captures the JSON body and returns a message with `content=[{"type":"text","text":'{"name":"Rex","legs":4}'}]` and `stop_reason="end_turn"`. Assert `generate(...) == '{"name":"Rex","legs":4}'`, and that the body has:
    - `model == "claude-opus-5-5"`
    - `"temperature" not in body`
    - `body["output_config"]["format"]["type"] == "json_schema"`
    - `body["output_config"]["format"]["schema"]["additionalProperties"] is False`
    - `body["output_config"]["effort"] == "medium"`
    - `body["system"] == system`
    - `body["fallbacks"] == "default"`
    - the request's `anthropic-beta` header contains `server-side-fallback-2026-07-01`
  - `test_claude_missing_key_raises_config_error`: `ClaudeClient("m", None).generate(...)` raises `LlmConfigError` with the message `"ANTHROPIC_API_KEY is not set"`.
  - `test_claude_rate_limit`: the handler returns 429, which raises `LlmError` with `"Claude rate limit"` in the message.
  - `test_claude_http_error`: the handler returns 500, which raises `LlmError("Claude returned 500")`.
  - `test_claude_refusal`: `stop_reason="refusal"` raises `LlmError`, and the message contains `"refused"`.
  - `test_strong_tier_client`: with the autouse `no_real_llm` patch bypassed by calling the real function, saved as `REAL_CLIENT_FOR = llm.client_for` at import. Monkeypatch `ANTHROPIC_API_KEY="k"`. Assert `REAL_CLIENT_FOR("strong").model_id == "claude-opus-5-5"`.
- [ ] **Step 4:** Run `uv run pytest tests/test_llm_claude.py -q`. Expected: FAIL (`ClaudeClient` is not defined).
- [ ] **Step 5: Implement `ClaudeClient` in `services/llm.py`.**
  - **Key check:** `generate` raises `LlmConfigError` when there is no key, before any request is built.
  - **Request:** call `sdk.beta.messages.create(model=..., max_tokens=16000, system=system, messages=[{"role":"user","content":user}], output_config={"effort":"medium","format":{"type":"json_schema","schema":_strict(schema)}}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")`. The server-side refusal fallback is on by default for Opus 5.5. If a refusal still ends the chain, the request fails as described under **Answer** below.
  - **`_strict(schema)`** returns a deep copy of the schema with `additionalProperties: False` added to every `"type": "object"` node, including those under `$defs`.
  - **Errors** are mapped most specific first:
    - `anthropic.AuthenticationError` → `LlmConfigError("ANTHROPIC_API_KEY was rejected")`
    - `anthropic.RateLimitError` → `LlmError("Claude rate limit: try again in a minute")`
    - `anthropic.APIStatusError` → `LlmError(f"Claude returned {e.status_code}")`
    - `anthropic.APIConnectionError` → `LlmError("Claude request failed: <type name>")`
  - **Answer:** `stop_reason == "refusal"` raises `LlmError("Claude refused the request")`. Otherwise return the joined `text` blocks, and an empty result raises `LlmError("Claude returned no answer")`.
  - **SDK client:** build it lazily, once per key, with `@lru_cache`.
  - **`client_for`:** when `tier == "strong"`, call `load_env()` and return the client.
- [ ] **Step 6:** Add `strong_llm()` to `deps.py`, next to `fast_llm`, with the same docstring style. In `conftest.use_llm`, also set `app.dependency_overrides[strong_llm] = lambda: clients[-1]` and pop it on teardown.
- [ ] **Step 7:** Run `uv run pytest tests/test_llm_claude.py tests/test_llm.py -q`. Expected: PASS.
- [ ] **Step 8:** Commit the backend files: "Claude client for the strong LLM tier (#35)".

### Task 2: Radar lookups for one campaign and its opportunity

**Files:**
- Modify: `backend/app/services/radar.py`
- Test: `backend/tests/test_radar.py` (append)

**Interfaces:**
- Produces: `get_campaign(conn, org_id: int, campaign_id: int, media_base: str) -> Campaign | None`. It reads current campaigns of this org only. `list_campaigns` and `get_campaign` share a new `_campaign_from_row(conn, org_id, row, media_base) -> Campaign`.
- Produces: `campaign_opportunity(conn, org_id: int, campaign_id: int, brand: str | None) -> Opportunity | None`. If `brand` is given, it returns the opportunity for that brand, or `None`. Otherwise it returns the highest-scoring one. It uses the same row mapping as `list_opportunities`; extract `_opportunity_from_row`.

- [ ] **Step 1: Write the failing tests:**
  - `test_get_campaign_is_org_scoped`. After `seed_wolt_campaign` and `run_scan(..., FakeClient([ANSWER]))`:
    - `get_campaign(conn, org.id, cid, "/").brand == "Wolt"`, with 2 evidence rows.
    - For another org, it returns `None`.
    - For `cid + 99`, it returns `None`.
  - `test_campaign_opportunity_picks_best_or_named`:
    - With no brand, the result's brand is `list_opportunities(...)[0].brand`.
    - `brand="Bolt Food"` returns the Bolt Food row.
    - `brand="Pepsi"` returns `None`.
- [ ] **Step 2:** Run `uv run pytest tests/test_radar.py -q -k "get_campaign or campaign_opportunity"`. Expected: FAIL (import error).
- [ ] **Step 3:** Implement both functions. Refactor `list_campaigns` and `list_opportunities` onto the shared row mappers.
- [ ] **Step 4:** Run `uv run pytest tests/test_radar.py tests/test_radar_graph.py tests/test_radar_api.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: "Radar: get one campaign and its opportunity (#35)".

### Task 3: Pitch facts, the placeholder draft and evidence bullets (AC-10 core)

**Files:**
- Create: `backend/app/services/pitches.py`, `backend/app/prompts/pitch_email.md`
- Test: `backend/tests/test_pitches.py`

**Interfaces:**
- Consumes: `get_offer` (`services/offers.py:45`), and `get_campaign` and `campaign_opportunity` (Task 2).
- Produces:
  - `class PitchDraft(BaseModel)`, the LLM schema, with `subject: str` and `body: str`. A `field_validator` on both fields strips `PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")` matches. If any `\d` remains, it raises `ValueError("digits are not allowed: write a {key} placeholder from the facts")`.
  - `@dataclass(frozen=True) class PitchSource` with `facts: dict[str, str]` and `evidence_bullets: list[str]`.
  - `offer_source(offer: Offer, sender: str, campaign: Campaign | None) -> PitchSource`.
  - `campaign_source(campaign: Campaign, target_brand: str, opportunity: Opportunity | None, sender: str) -> PitchSource`.
  - `fill(text: str, facts: Mapping[str, str]) -> str`. It replaces every placeholder, and an unknown key raises `LlmValidationError(f"pitch_email: unknown placeholder {{{key}}}")`.
  - `generate_pitch(source: PitchSource, client: ModelClient) -> PitchEmail`. It calls `call_llm("pitch_email", json.dumps({"facts": source.facts}, ensure_ascii=False, sort_keys=True), PitchDraft, "strong", client=client)`. Then it returns `PitchEmail(subject=fill(...), body=fill(...), evidence_bullets=source.evidence_bullets)`.
  - Formatters: `fmt_int(400000) == "400.000"`, `fmt_eur(12400.0) == "12.400 €"` (rounded to whole euros), `fmt_date(date(2026,12,1)) == "01.12.2026"`.
- **Fact keys:**
  - **Offer:** `sender`, `brand`, `category`, `creators`, `creator_count`, `combined_median_views` (the sum of their medians, named so the model does not call it a median), `tier1_total_eur`, `tier2_total_eur`, `cooldown_days`.
  - **Campaign:** `sender`, `competitor_brand`, `brand`, `category`, `creators`, `creator_count`, `total_views`, `est_spend_eur`, `first_seen`, `last_seen`, `angle`, `key_messages` (joined with `"; "`), and `budget_eur` only when there is an opportunity.
- **Prompt (`pitch_email.md`):** it takes no format variables, so it needs no brace escaping. It is the prep-pack draft (`docs/plan/prep-pack.md:600-606`), adapted:
  - A Romanian sales email from `{sender}` to `{brand}`'s marketing team, using only the facts.
  - Never write a digit: insert any fact as `{key}` exactly as named.
  - Structure: reason now, proposal, why these creators, price, next step.
  - At most 150 words, and a subject of at most 8 words.
  - Never invent names, numbers or results. Don't write links; the evidence is attached separately.
  - What the facts mean: an offer's `creators` are proposed to the brand; a campaign's `creators` are the competitor's and are never proposed (added after the real-data check).
  - Return JSON `{"subject","body"}`.

- [ ] **Step 1: Write the failing tests** in `tests/test_pitches.py`, using `sample_offer()` from `tests/test_offers.py` and a hand-built `Campaign` with two `Exposure`s that have distinct `evidence_url`s:
  - `test_formatters`: the three equalities above.
  - `test_draft_rejects_digits`: `PitchDraft.model_validate({"subject":"Oferta","body":"Pret 400 euro"})` raises `ValidationError`. With `"{tier1_total_eur}"` in the body, it validates.
  - `test_fill_unknown_placeholder`: `fill("{pret}", {})` raises `LlmValidationError`.
  - `test_offer_pitch_numbers_all_come_from_facts` (AC-10):
    - `src = offer_source(offer, "Test Org", None)`.
    - The `FakeClient` answer uses `{tier1_total_eur}`, `{combined_median_views}`, `{creator_count}` and `{cooldown_days}` in the body and `{brand}` in the subject.
    - `pitch = generate_pitch(src, fake)`.
    - `numbers(pitch.subject + pitch.body) <= numbers(" ".join(src.facts.values()))`, where `numbers` is `set(re.findall(r"\d[\d.,]*", s))`.
    - `fmt_eur(offer.tier1.total_eur) in pitch.body`.
  - `test_campaign_pitch_numbers_all_come_from_facts`: the same for `campaign_source(...)` with an `Opportunity`. Also assert `fmt_eur(opportunity.est_budget_eur) == src.facts["budget_eur"]`, and that `"budget_eur" not in campaign_source(c, "Glovo", None, "Org").facts`.
  - `test_evidence_bullets_keep_links_unchanged`: each `exposure.evidence_url` appears verbatim in exactly one of `src.evidence_bullets`, in the same order as `campaign.evidence`.
  - `test_offer_without_campaign_lists_creators`: the bullets equal one line per included tier-1 creator.
  - `test_digit_answer_retries_then_fails`: given `FakeClient([digit_json, digit_json])`, `generate_pitch` raises `LlmValidationError`, and the client saw 2 calls.
  - `test_pitch_uses_strong_tier_prompt`: the fake's recorded `system` contains "Never" and `{key}` guidance, which means the prompt file was loaded, and the `user` JSON has `"facts"`.
- [ ] **Step 2:** Run `uv run pytest tests/test_pitches.py -q`. Expected: FAIL (module not found).
- [ ] **Step 3:** Implement `services/pitches.py` and write `prompts/pitch_email.md` with the interfaces above.
- [ ] **Step 4:** Run `uv run pytest tests/test_pitches.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: "Pitch facts, placeholder drafts and evidence bullets (#35)".

### Task 4: The `POST /api/pitches` route

**Files:**
- Modify: `backend/app/api/pitches.py`, `backend/tests/test_contract.py`
- Test: `backend/tests/test_pitches_api.py`

**Interfaces:**
- Consumes: `strong_llm` and `llm_http_errors` (`deps.py`); `get_offer`; `get_campaign` and `campaign_opportunity`; `offer_source`, `campaign_source` and `generate_pitch`.
- Produces: `create_pitch(body: PitchRequest, org: CurrentOrg, conn: Db, request: Request, llm: Annotated[ModelClient, Depends(strong_llm)]) -> PitchEmail`. The response model is unchanged, so `pnpm types` shows no diff.

Route rules, in this order:
1. `production_id` → 422 "Production pitches arrive in Phase 5".
2. Not exactly one of `offer_id` and `campaign_id` → 422 "Send offer_id or campaign_id".
3. Missing → 404 "Offer not found" or "Campaign not found".
4. For an offer with a `source_campaign_id`, load that campaign for its evidence.
5. A campaign with no `brand` and no opportunity → 422 "brand is required: the campaign has no opportunity".
6. Generate inside `with llm_http_errors():`.

Update the module docstring to say it only returns text and nothing is sent.

- [ ] **Step 1: Write the failing tests** in `tests/test_pitches_api.py`. Use the `client`, `conn`, `org`, `org_headers` and `use_llm` fixtures. Save the offer with `save_offer(conn, org.id, sample_offer())`. Seed the campaign with `seed_wolt_campaign` and `run_scan`.
  - `test_offer_pitch`: a 200 response that validates as `PitchEmail`. AC-10: the numbers in the subject and body are a subset of the numbers in `offer_source(saved, org.name, None).facts`.
  - `test_campaign_pitch_defaults_to_best_opportunity`: a 200 response, and the fake's user JSON has `"brand": "Glovo"` and `budget_eur`. Each `evidence_url` from `GET /api/radar/campaigns` appears unchanged in `evidence_bullets`.
  - `test_campaign_pitch_named_brand`: `brand="Bolt Food"` gives a 200 response whose facts have `"brand": "Bolt Food"`.
  - `test_pitch_request_validation`, parametrized:
    - `{}` → 422
    - `{"offer_id":1,"campaign_id":1}` → 422
    - `{"production_id":1}` → 422
    - `{"offer_id":999}` → 404
  - `test_pitch_is_org_scoped`: another org's headers with this org's `offer_id` or `campaign_id` → 404.
  - `test_pitch_without_key_is_503`: `use_llm.append(NoKey())` gives 503.
  - `test_pitch_digit_answer_is_502`: a fake that answers with digits twice gives 502.
  - `test_pitch_never_sends`: `grep`-style assertion. Neither `app/api/pitches.py` nor `app/services/pitches.py` contains `smtp`, `sendmail` or `requests.post`. This documents the "text only" criterion; the route returns JSON only.
  - `test_pitch_needs_org_header`: no header → 400.
- [ ] **Step 2:** Run `uv run pytest tests/test_pitches_api.py -q`. Expected: FAIL (the stub returns the mock).
- [ ] **Step 3:** Implement the route. In `test_contract.py`, move the `/api/pitches` case from `JSON_CASES` to `REAL_CASES` with status `404`, keeping `json={"offer_id": 1}` and a comment "tested in test_pitches_api.py". Add that file to the comment listing real-route test files.
- [ ] **Step 4:** Run `uv run pytest tests/test_pitches_api.py tests/test_contract.py -q`. Expected: PASS.
- [ ] **Step 5:** Commit: "POST /api/pitches: strong-model pitch from an offer or campaign (#35)".

### Task 5: The `GET /api/radar/cooldowns` route

**Files:**
- Modify: `backend/app/services/creators.py`, `backend/app/api/radar.py`, `backend/tests/test_contract.py`, `backend/tests/test_radar_api.py`
- Test: `backend/tests/test_cooldowns.py`

**Interfaces:**
- Produces: `active_cooldowns(conn, org_id, creator_id, today, *, roster_only: bool = False)`. When `True`, it adds `AND c.is_roster = 1`. Existing callers are unchanged.
- Produces: `expiring_cooldowns(conn, org_id: int, today: date, within_days: int = 30) -> list[Cooldown]`. This is `active_cooldowns(..., None, today, roster_only=True)` filtered to `days_left <= within_days`.
- Produces: `list_cooldowns(org: CurrentOrg, conn: Db) -> list[Cooldown]`, which returns `expiring_cooldowns(conn, org.id, creators_api.today())`. Update the module docstring: only #34 remains a stub.

- [ ] **Step 1: Write the failing tests** in `tests/test_cooldowns.py`.
  - Use `creator(...)` and `paid(...)` from `tests/test_radar.py`, and set `is_roster = 1` with an `UPDATE`.
  - Add a catalog row for Wolt with `cooldown_days=60` via `add_sponsor`.
  - `TODAY = date(2026,12,12)`, so `days_ago = 60 - N` ends in N days.
  - `test_expiring_window`:
    - A roster creator whose paid ad ends in 29 days is listed with `creator_name`, `brand == "Wolt"` and `ends_at == TODAY + 29d`.
    - Ending in 31 days: not listed.
    - Ended 1 day ago (`days_ago=61`): not listed.
    - Ending today (`days_ago=60`): listed, with `days_left == 0`.
  - `test_non_roster_excluded`: the same 29-day case for a creator with `is_roster = 0` → `[]`.
  - `test_latest_paid_ad_wins`: two Wolt ads for one creator, 70 and 40 days ago. The result is only the newer ad's end (20 days).
  - `test_uncatalogued_brand_uses_default`: brand "Pepsi", not in the catalog, posted 35 days ago → ends in 25 days → listed.
  - In `test_radar_api.py`:
    - `test_cooldowns_route_org_scoped`: org A's roster cooldown appears for A's headers and not for org B's.
    - Add `("GET", "/api/radar/cooldowns")` to the parametrized missing-header (400) list.
- [ ] **Step 2:** Run `uv run pytest tests/test_cooldowns.py tests/test_radar_api.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Then, in `test_contract.py`, move the cooldowns case to `REAL_CASES` with status 200 (an empty list on an empty DB) and a comment.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: everything passes.
- [ ] **Step 5:** Commit: "GET /api/radar/cooldowns: roster cooldowns ending in 30 days (#35)".

### Task 6: Full check, real-data smoke test and PR

- [ ] **Step 1:** From the repo root, run `pnpm check`. Expected: backend, frontend and contract are all green, and `pnpm types` gives no diff.
- [ ] **Step 2: Real-data check** (the issue's "Done when").
  - Start `pnpm dev` with `ANTHROPIC_API_KEY` in `.env`. If it isn't set, ask Raul to run `! ant auth login` or set the key; never print it.
  - `POST /api/pitches` with a real saved offer ID, then with a real campaign ID, with `X-Org-Id`.
  - Check by eye that every number in the subject and body matches the offer or campaign.
  - Run `GET /api/radar/cooldowns`.
  - Paste both outputs into the PR.
- [ ] **Step 3:** Tick the issue's checklist (`gh issue edit 35`, one box at a time; never run the sync script). Then `gh pr create` with "Closes #35", the acceptance criteria ticked, and a note that the strong tier is now Claude (`claude-opus-5-5`, via `ANTHROPIC_API_KEY`).
- [ ] **Step 4:** Run `gh pr checks --watch` until green, fixing on the branch if anything is red. **Stop: do not merge.** The review pipeline merges.

## Traceability to the acceptance criteria
| Acceptance criterion | Task |
|---|---|
| `POST /api/pitches` for an offer and a campaign returns a validated `PitchEmail` | 3, 4 |
| AC-10: every number in the subject and body is in the injected facts | 3 (unit), 4 (API) |
| Evidence bullets carry the links unchanged | 3, 4 |
| Returns text only, never sends | 4 |
| Cooldowns at 29 days listed; at 31 days or already ended, not listed | 5 |
| Both endpoints return the org's data only | 4, 5 |
