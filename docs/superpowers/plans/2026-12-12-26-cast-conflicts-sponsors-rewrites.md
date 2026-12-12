# Cast conflicts, sponsor matching and rewrites (issue #26) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** Every slot of a production run carries the rival brands its cast blocks (with the paid post as evidence), up to 3 catalog sponsors with affinity brands first, and a Subtle / Hero rewrite from Claude that keeps the original lines verbatim and the speaker names. On Script A, AC-06 must hold: at least 4 slots, 1 real cast conflict and Before / After rewrites in under 15 s.

**Architecture:** Three plain functions in `graphs/production.py`, after #24's `price_opportunities`:
- `cast_conflict_check`: one SQL query over the cast's paid exposures.
- `sponsor_match`: pure, over the org's catalog.
- `generate_rewrites`: parallel strong-tier calls, validated after the model.

`services/llm.py` gets a `ClaudeClient` behind the `strong` tier, using the `anthropic` SDK with structured JSON output. The last task wires the three steps into #25's analyze graph and slot save, so `POST /api/productions/{id}/analyze` and `GET /api/productions/{id}` return `blocked_brands`, `suggested_brands` and `rewrite` per slot.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, LangGraph (#25's graph), SQLite, `anthropic` Python SDK (Claude Opus 5.5) for the strong tier, Gemini Flash unchanged for the fast tier.

**Spec:** `docs/superpowers/specs/2026-12-12-26-cast-conflicts-sponsors-rewrites-design.md` (the text is the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-26-cast-conflicts-sponsors-rewrites.md` (Task 1 copies this plan there).
**Branch / worktree:** #25 had no branch when the build started, so (Raul, 2026-12-12) Tasks 1–5 are built from `main`, unpushed; once #25 has a branch, rebase onto it and do Task 6. Originally planned as:

```
git worktree add ../deal-os-26 -b be/26-cast-conflicts-rewrites <#25's branch>
```

Once #25 is merged, run `git rebase --onto origin/main <#25's branch>` (CLAUDE.md, Task flow step 7). #25 builds on #24 (`be/24-scenes-opportunities`), so both are in the base. One agent per working tree.

---

## Design (saved as the spec in Task 1)

### Context: what #26 is and why

The cast conflict is the Production demo moment. Theo Zeciu (Global Records Group, org 1) has a real Wolt `paid_ad` from 2026-12-09, inside Wolt's 60-day cooldown. When he is in Script A's cast, the scene 1 food-delivery slot shows Glovo, Bolt Food and Uber Eats as blocked, with his post as proof. Wolt is proposed as the incumbent, High-Conversion match. Selly's Coca-Cola post (2026-12-08) gives a second conflict that blocks Pepsi. Rewrites show the director the scene with the brand in it, Before / After, so they can approve on the spot.

#24 built split → detect → price. #25 builds the analyze SSE run, `save_slots`, review and publish. #26 adds the next three graph steps from the plan (`price_slots → cast_conflict_check → sponsor_match → generate_rewrites`) and wires them into #25's graph. #27 runs alongside `generate_rewrites` with previews and internal slots.

### Decisions (Raul, 2026-12-12)

1. **Wait for #25, then wire in.** #26 branches from #25's branch. It adds its steps to #25's analyze graph and slot save in the same PR, so AC-06 is measured on the real analyze endpoint.
2. **The strong tier is Claude, through `ANTHROPIC_API_KEY`.** A new `ClaudeClient` sits behind `client_for("strong")`. Its model is `claude-opus-5-5`, overridable with `CLAUDE_STRONG_MODEL`.

### My calls (correct me)

- **Conflicts block a whole production category.** A cast member's active paid deal blocks the incumbent's rivals on every slot in the incumbent's category, whichever character the slot belongs to. This follows the acceptance criterion: "the slots in that brand's category list its competitors as blocked".
- **Rivals** are the incumbent's catalog `competitors` plus every catalog brand that lists the incumbent as a competitor, resolved to canonical catalog names. The incumbent itself is never blocked.
- **Cooldown** is the incumbent's catalog `cooldown_days`, or 60 (`DEFAULT_COOLDOWN_DAYS`) if the brand is not in the catalog. Age is `severity.age_days`, so the count matches the creator profile and the inbound audit. A post on the last cooldown day still blocks.
- **Affinity** means a cast `paid_ad` in the last 180 days (`AFFINITY_WINDOW_DAYS`), so every in-cooldown incumbent is an affinity brand. Organic mentions don't count.
- **One SQL query** reads the whole cast's paid exposures (`EXPOSURE_SELECT … WHERE c.org_id = ? AND b.creator_id IN (…) AND b.exposure_type = 'paid_ad'`). The catalog is read once with `list_sponsors` and matched in memory with `fold` on brand and name variants.
- **Sponsor ranking (top 3 per slot):**
  - Which brands: catalog brands whose `category` equals the slot's, minus the blocked ones.
  - Order: affinity first, then budget tier (high, mid, low), then brand name.
  - Audience fit is left out: no catalog brand has a `target_audience` (0 of 68 in org 1), so there is nothing to compare the cast against. Phase 5 can add it.
  - Each `SuggestedBrand.reason` is one plain line: the affinity post, or "{category} sponsor, {tier} budget".
- **One rewrite per slot, for its top suggested brand.** A slot gets no rewrite (`rewrite` is None) when:
  - it has no suggested brand;
  - its spot is safety-flagged;
  - the model call fails (`LlmError`, logged).
- **Rewrite validation, after the model.** A rewrite is rejected (the slot gets no rewrite) when:
  - any `original_lines` entry is not found in the scene (whitespace collapsed with #24's `normalize_ws`, as #24 matches source lines);
  - the speaker cue lines in `original_lines` are not all in `subtle_lines` and in `hero_lines`, in the same order.

  A speaker cue is a line that is only an upper-case name, with an optional trailing parenthetical such as `(CONT'D)`.
- **Rewrites run in parallel**, `ThreadPoolExecutor(max_workers=8)`, one strong call per slot.
- **Claude request:**
  - `max_tokens` 16000;
  - `output_config.format` is a `json_schema`, with `additionalProperties: false` added to every object in the Pydantic schema;
  - `output_config.effort` is `"low"`: short rewrites, and the 15 s budget of AC-06;
  - server-side refusal fallback (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`);
  - `stop_reason == "refusal"` raises `LlmError`.

  Answers are cached by `call_llm` as usual: `model_id` is part of the key.
- **No shared files change.** `Slot` already has `suggested_brands`, `blocked_brands` and `rewrite`. `placement_slots` already has their JSON columns. `ANTHROPIC_API_KEY` is already in `.env.example`, and `CLAUDE_STRONG_MODEL` stays optional and undocumented, like `GEMINI_FAST_MODEL`. Only `backend/pyproject.toml` and `backend/uv.lock` change (`uv add anthropic`), which is Dev 1's lane.

### Non-goals

- Previews and internal slots (#27).
- Audience fit in sponsor ranking (no data).
- "Move the prop to another character" suggestions.
- The frontend chips, banner and Before / After view (Dev 2).

### Acceptance criteria → tasks

| AC (issue #26) | Task |
|---|---|
| A cast member's real `paid_ad` inside the cooldown blocks its competitors on that category's slots, each with the exposure as evidence; the whole cast is read in one SQL query | 3, 6 |
| Brands that recently worked with the cast come back as affinity brands, the conflict's incumbent among them | 3 |
| `sponsor_match` test: at most 3 brands per slot, all from the org's catalog in the slot's category, none blocked | 4 |
| `generate_rewrites` test: a rewrite whose original lines are not in the scene is rejected, and the slot has no rewrite | 5 |
| An accepted `SceneRewrite` keeps the speaker names in its subtle and hero lines | 5 |
| AC-06: Script A with the demo creator gives ≥ 4 slots, 1 real cast conflict with evidence, Before / After rewrites in < 15 s; duration logged in the issue | 6 |

---

## Global Constraints

- Python only through `uv run` from `backend/`. Backend lane only. `schemas.py`, `contracts/mocks/` and `.env.example` are not touched. `contracts/openapi.json` and `frontend/lib/types.ts` change only through `pnpm types`.
- Every LLM call goes through `call_llm` (cached under `data/cache/llm`, one retry on validation failure). Tests inject fake clients, and the autouse `NoLlm` fixture fails any test that reaches a real model.
- No euro arithmetic in #26: prices stay `#24`'s `slot_price` values.
- Every DB read is scoped to the request's `org_id`.
- Secrets: never print `ANTHROPIC_API_KEY`. A missing credential surfaces as `LlmConfigError("ANTHROPIC_API_KEY is not set")` at `generate`.
- Romanian text stays as written (UTF-8 everywhere).
- `pnpm check:be` green after every task; `pnpm check` before the PR.

## Review Focus

1. **The cast member's paid post is for a brand that is not in the catalog.** Rivals can't be known, so nothing is blocked. The brand is still an affinity brand under its ledger spelling. Test in Task 3 (`test_conflict_brand_outside_catalog_blocks_nothing`).
2. **Two cast members are in the cooldown for rival brands in one category** (Wolt and Glovo). Each blocks the other's rivals, so both incumbents end up blocked by each other, each with its own evidence. Sponsor match then suggests neither and falls back to the remaining brands. Test in Task 3 (`test_conflict_two_incumbents_block_each_other`).
3. **The ledger spells the brand differently from the catalog** ("WOLT", "Wolt România" as a name variant). It still resolves to the catalog entry. Test in Task 3 (`test_conflict_matches_name_variant`).
4. **The model returns the original lines with a changed speaker cue** (`ANDA (CONT'D)` dropped, or a name translated). The rewrite is rejected. Test in Task 5 (`test_rewrite_rejected_when_speaker_dropped`).
5. **One rewrite call fails (refusal or HTTP error) while the others succeed.** Only that slot loses its rewrite, and the run continues. Test in Task 5 (`test_rewrite_failure_is_per_slot`).

---

### Task 1: Branch, docs and the Claude strong-tier client

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-26-cast-conflicts-sponsors-rewrites-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-26-cast-conflicts-sponsors-rewrites.md` (this plan)
- Modify: `backend/pyproject.toml`, `backend/uv.lock` (`uv add anthropic`), `backend/app/services/llm.py`
- Test: `backend/tests/test_llm.py`

**Interfaces:**
- Produces, in `services/llm.py`:
  - `DEFAULT_STRONG_MODEL = "claude-opus-5-5"`.
  - `strict_schema(schema: dict[str, JsonValue]) -> dict[str, JsonValue]`: a deep copy with `"additionalProperties": False` on every object schema, including those under `$defs`.
  - `class ClaudeClient` implementing `ModelClient`: `__init__(self, model_id: str, sdk: anthropic.Anthropic | None = None)`; `model_id` property; `generate(system, user, schema) -> str` returns the text block's JSON string.
  - `client_for("strong")` returns `ClaudeClient(os.environ.get("CLAUDE_STRONG_MODEL") or DEFAULT_STRONG_MODEL)` after `load_env()`.

- [ ] **Step 1:** Create the worktree from `main` (see header). Save the spec and this plan. Commit: `Plan issue #26: cast conflicts, sponsor matching and rewrites`.
- [ ] **Step 2: Write the failing tests** in `test_llm.py`. Use a fake SDK object whose `beta.messages.create(**kwargs)` records `kwargs` and returns a stub message (`stop_reason`, `content=[SimpleNamespace(type="text", text=...)]`).
  - `test_strict_schema_closes_every_object`: `strict_schema(SceneRewrite.model_json_schema())["additionalProperties"] is False`. A nested model's `$defs` entry also has it. The input dict is unchanged.
  - `test_claude_generate_sends_structured_request`: `generate("SYS", "USER", schema)` returns the stub's text. The recorded kwargs have:
    - `model == "claude-opus-5-5"`, `system == "SYS"`, `messages == [{"role": "user", "content": "USER"}]`, `max_tokens == 16000`;
    - `output_config == {"format": {"type": "json_schema", "schema": strict_schema(schema)}, "effort": "low"}`;
    - `betas == ["server-side-fallback-2026-07-01"]`, `fallbacks == "default"`.
  - `test_claude_refusal_raises`: stub `stop_reason="refusal"` → `LlmError`.
  - `test_claude_auth_error_is_config_error`: the fake raises `anthropic.AuthenticationError` → `LlmConfigError`. A rate limit → `LlmError` whose message says to retry. The key never appears in either message.
  - `test_client_for_strong_is_claude`: with `CLAUDE_STRONG_MODEL` unset, `client_for("strong").model_id == "claude-opus-5-5"`. Set it, and the model id follows. This test overrides the autouse `no_real_llm` patch of `client_for` for itself only; check `tests/conftest.py`'s fixture for the way to reach the real function.
- [ ] **Step 3:** Run `uv run pytest tests/test_llm.py -v` → the new tests FAIL.
- [ ] **Step 4:** `uv add anthropic` in `backend/`, then implement. The real SDK is built lazily as `anthropic.Anthropic()`, which reads `ANTHROPIC_API_KEY` or an `ant auth login` profile. Map the SDK errors:
  - `AuthenticationError` → `LlmConfigError("ANTHROPIC_API_KEY is not set or invalid")`;
  - `RateLimitError` → `LlmError("Claude rate limit: try again in a minute")`;
  - `APIStatusError` → `LlmError(f"Claude returned {status}")`;
  - `APIConnectionError` → `LlmError("Claude request failed")`.

  No text block → `LlmError("Claude returned no answer")`. If pyright rejects a parameter name, check it against the installed SDK's `beta.messages.create` signature and fix it there. Don't guess.
- [ ] **Step 5:** Tests pass; `pnpm check:be` green. Commit: `Add the Claude client behind the strong tier (#26)`.

### Task 2: Test data helpers for the cast

**Files:**
- Create: `backend/tests/production_fixtures.py`

**Interfaces:**
- Produces:
  - `add_paid_exposure(conn, creator_id: int, brand: str, category: str, posted_at: str, *, post_url: str = "https://www.tiktok.com/@x/video/1") -> int` inserts a `brand_exposures` row with `exposure_type='paid_ad'` and returns its id.
  - `seed_food_and_drinks(conn, org_id: int) -> None` adds Wolt, Glovo, Bolt Food, Uber Eats (`food_delivery`; competitors as in `seed/brands.csv`; Wolt has name variant "Wolt România"; tiers high, high, high, mid), Coca-Cola and Pepsi (`soft_drinks`, high), and Lidl (`retail`), all through `orgs.add_sponsor`.
  - `TODAY = date(2026, 12, 12)`.

- [ ] **Step 1:** Write the helpers. Check that `add_sponsor` accepts the fields without an LLM call: it shouldn't, given the `NoLlm` fixture. If it does call one, insert the rows with SQL instead.
- [ ] **Step 2:** `pnpm check:be` green. Commit with Task 3.

### Task 3: `cast_conflict_check`

**Files:**
- Modify: `backend/app/graphs/production.py`
- Test: `backend/tests/test_cast_conflicts.py`

**Interfaces:**
- Consumes: `EXPOSURE_SELECT`, `exposure_from_row` (`services/creators.py`), `list_sponsors`, `fold`, `severity.age_days`, `DEFAULT_COOLDOWN_DAYS`, `BlockedBrand`, `Sponsor`.
- Produces, in `graphs/production.py`:
  - `AFFINITY_WINDOW_DAYS = 180`.
  - `@dataclass(frozen=True) class AffinityBrand`: `brand: str` (the catalog name, else the ledger spelling), `reason: str`, `exposure: Exposure`.
  - `@dataclass(frozen=True) class CastConflicts`: `blocked: dict[str, list[BlockedBrand]]` (category → blocked brands, at most one entry per brand: the newest exposure wins); `affinity: dict[str, AffinityBrand]` (folded brand → its newest post); `incumbents: dict[str, list[str]]` (category → incumbent brand names).
  - `cast_conflict_check(conn, org_id: int, creator_ids: Sequence[int], today: date, media_base: str, sponsors: Sequence[Sponsor] | None = None) -> CastConflicts`: `sponsors` defaults to `list_sponsors(conn, org_id)`. With no cast it returns empty maps and runs no query.
  - `BlockedBrand.reason` format: `"{creator} posted a paid {incumbent} ad {age} days ago, inside the {cooldown}-day cooldown"`. `AffinityBrand.reason`: `"Paid {brand} post by {creator} {age} days ago"`.

- [ ] **Step 1: Write the failing tests** (the `conn` and `org` fixtures, creators made with `create_creator`, Task 2's helpers):
  - `test_conflict_blocks_rivals_with_evidence`: Theo has paid Wolt on 2026-12-09. `blocked["food_delivery"]` has the brands `{"Glovo", "Bolt Food", "Uber Eats"}`. Each `exposure.id` is the Wolt row and each reason contains `"3 days ago"` and `"60-day"`. `incumbents["food_delivery"] == ["Wolt"]`. `"wolt"` is in `affinity`.
  - `test_conflict_reads_cast_in_one_query`: three cast members, each with paid posts. Count the statements that mention `brand_exposures` with `conn.set_trace_callback` → exactly 1.
  - `test_conflict_outside_cooldown_is_affinity_only`: paid Wolt 61 days before `TODAY` → no `food_delivery` key in `blocked`, `"wolt"` in `affinity`. At 60 days → blocked. At 181 days → neither.
  - `test_conflict_ignores_organic_and_other_orgs`: an `organic_visual` Wolt row, and a paid Wolt row of a creator in another org whose id is passed in → nothing blocked, no affinity.
  - `test_conflict_brand_outside_catalog_blocks_nothing` (Review Focus 1): paid "Foodpanda" → `blocked == {}`, `"foodpanda"` in `affinity` with brand "Foodpanda".
  - `test_conflict_two_incumbents_block_each_other` (Review Focus 2): Theo paid Wolt, Selly paid Glovo, both in cooldown. Blocked `food_delivery` brands are `{"Wolt", "Glovo", "Bolt Food", "Uber Eats"}`. Wolt's evidence is Selly's Glovo post and Glovo's is Theo's Wolt post. Both are incumbents.
  - `test_conflict_matches_name_variant` (Review Focus 3): ledger brand "Wolt România" → same result as the first test, with incumbent "Wolt".
  - `test_conflict_reverse_competitor_listing`: a catalog brand "Tazz" in `food_delivery` that lists Wolt as a competitor, while Wolt's list doesn't name Tazz → Tazz is blocked too.
- [ ] **Step 2:** Run `uv run pytest tests/test_cast_conflicts.py -v` → FAIL.
- [ ] **Step 3:** Implement it. The query is ordered newest first, so the first exposure seen per (category, rival) and per affinity brand is the newest.
- [ ] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Check the cast's paid deals for conflicts and affinity (#26)`.

### Task 4: `sponsor_match`

**Files:**
- Modify: `backend/app/graphs/production.py`
- Test: `backend/tests/test_sponsor_match.py`

**Interfaces:**
- Consumes: `CastConflicts`, `Sponsor`, `SuggestedBrand`, `fold`.
- Produces: `SPONSORS_PER_SLOT = 3`; `TIER_ORDER: dict[BudgetTier, int] = {"high": 0, "mid": 1, "low": 2}`; `sponsor_match(category: str, sponsors: Sequence[Sponsor], conflicts: CastConflicts, limit: int = SPONSORS_PER_SLOT) -> list[SuggestedBrand]`.
  - Candidates: sponsors whose `category` equals `category`, minus those whose folded brand is in `conflicts.blocked[category]`.
  - Order: affinity first (`is_affinity=True`; reason = the `AffinityBrand.reason` + `"; High-Conversion Sponsor Match"`), then `TIER_ORDER`, then `fold(brand)`.
  - The reason for the rest: `f"{category} sponsor, {tier} budget"`.

- [ ] **Step 1: Write the failing tests** (pure, with `Sponsor` objects built in the test):
  - `test_sponsor_match_top_three_from_catalog_category`: 5 `food_delivery` sponsors and 2 `soft_drinks` sponsors, no conflicts → 3 results, all names among the `food_delivery` sponsors, high tier before mid.
  - `test_sponsor_match_drops_blocked_and_puts_incumbent_first`: Task 3's Wolt conflict shape → `[s.brand for s in result] == ["Wolt"]`, `is_affinity` true, reason contains `"High-Conversion"`.
  - `test_sponsor_match_never_returns_blocked` (property over the two-incumbent case): no result's brand is in `blocked`. When every `food_delivery` sponsor is blocked, the result is empty.
  - `test_sponsor_match_empty_category`: a category with no sponsors → `[]`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** PASS, `pnpm check:be`. Commit: `Match catalog sponsors to slots around cast conflicts (#26)`.

### Task 5: `generate_rewrites`

**Files:**
- Create: `backend/app/prompts/scene_rewrite.md`
- Modify: `backend/app/graphs/production.py`
- Test: `backend/tests/test_rewrites.py`

**Interfaces:**
- Consumes: `call_llm` (tier `"strong"`), `normalize_ws` (`services/scenes.py`), `Scene`, `SceneOpportunity`, `SuggestedBrand`, `SceneRewrite`, `LlmError`.
- Produces:
  - `SPEAKER_RE`: a full line of upper-case letters (Romanian diacritics included), spaces, `.` and `'`, optionally followed by one parenthetical.
  - `speakers(lines: Sequence[str]) -> list[str]`: the speaker cue names in order, without the parenthetical.
  - `valid_rewrite(rewrite: SceneRewrite, scene: Scene) -> bool`: every `original_lines` entry is found in the scene after `normalize_ws` on both sides, and `speakers(original_lines)` is a subsequence of `speakers(subtle_lines)` and of `speakers(hero_lines)`.
  - `@dataclass(frozen=True) class RewriteJob`: `key: int` (the caller's slot index), `scene: Scene`, `opportunity: SceneOpportunity`, `brand: SuggestedBrand | None`.
  - `generate_rewrites(jobs: Sequence[RewriteJob], *, client: ModelClient | None = None) -> dict[int, SceneRewrite | None]`: a job with no brand, or with `opportunity.safety_flag`, gets None without a call. The others run through `call_llm("scene_rewrite", user, SceneRewrite, "strong", client=client, variables={"brand": ..., "category": ...})` in a `ThreadPoolExecutor(max_workers=8)`. An invalid rewrite → None (logged). An `LlmError` → None (logged). The user text is `SCENE {n}: {heading}\n{text}\n\nLINES TO REWRITE:\n` + the source lines, one per line.

- [ ] **Step 1: Write the failing tests.** Use Script A's scene 1 from `tests/fixtures/scripts/script_a.txt` via `split_by_headings`, and a fake client that answers per brand from the system prompt.
  - `test_rewrite_accepted_keeps_speakers`: the original is `["ANDA", "Am comandat mic dejun din aplicație."]`. Subtle is `["ANDA", "Am comandat mic dejun."]`; hero is `["ANDA", "Am comandat mic dejun din Wolt."]`. The result equals the fake's `SceneRewrite`. The system prompt contains `"Wolt"` and `"food_delivery"`.
  - `test_rewrite_rejected_when_original_not_in_scene`: original `["ANDA", "Mergem la mare cu BMW-ul."]` → `{0: None}`.
  - `test_rewrite_rejected_when_speaker_dropped` (Review Focus 4): the hero lines have no `ANDA` cue → None. Subtle with `"ANDA (CONT'D)"` where the original has `"ANDA"` → accepted.
  - `test_rewrite_skips_flagged_and_unsponsored`: a flagged opportunity and a `brand=None` job → None for both, and the fake records 0 calls.
  - `test_rewrite_failure_is_per_slot` (Review Focus 5): two jobs; the fake raises `LlmError` for the first brand → `{0: None, 1: <rewrite>}`.
  - `test_valid_rewrite_collapses_whitespace`: an original line split across two script lines is found.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Write `prompts/scene_rewrite.md` from the prep-pack draft (`docs/plan/prep-pack.md` → "scene_rewrite.md"), with `{brand}` and `{category}`, and add:
  - `original_lines` is copied verbatim from LINES TO REWRITE, speaker cue lines included;
  - keep every speaker cue line, in order, in both rewrites;
  - Romanian stays Romanian;
  - JSON only.

  Then implement the functions above.
- [ ] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Write Before / After rewrites with Claude, validated against the scene (#26)`.

### Task 6: Wire into #25's analyze run, real data, PR

**Files:**
- Modify: `backend/app/graphs/production.py` (#25's graph and state), #25's slot save and slot read, wherever #25 put them (expected `services/productions.py`)
- Test: #25's analyze test module (expected `backend/tests/test_productions_api.py`)

**Interfaces:**
- Consumes: everything above plus #25's graph. Before writing, read #25's `production.py` graph, its state `TypedDict`, its SSE step list and its `save_slots` / slot-to-`Slot` mapping.
- Produces:
  - three graph nodes after #25's price step and before its save step, named `cast_conflict_check`, `sponsor_match` and `generate_rewrites`, each an SSE step with a one-line detail ("1 conflict: Glovo, Bolt Food, Uber Eats blocked in food_delivery", "3 sponsors for 6 slots", "5 rewrites, 1 rejected");
  - `save_slots` writes `blocked_brands_json` (the slot category's `BlockedBrand` list), `suggested_brands_json` and `rewrites_json` (the `SceneRewrite` dump or NULL);
  - the slot read fills `Slot.blocked_brands`, `suggested_brands` and `rewrite` from them.

  The cast ids come from the production's `cast_json`, `today` from the same clock #25 uses, and `media_base` the way `graphs/inbound.py` gets it.
- [ ] **Step 1: Write the failing test** `test_analyze_returns_conflicts_sponsors_rewrites`. Set up: Task 2's seed, a creator with paid Wolt 3 days ago cast as ANDA, a production from Script A, and fakes for both tiers: #25's detection fake plus a strong fake returning a valid rewrite.
  - The analyze SSE stream includes the three new steps.
  - The final analysis's `food_delivery` slot has `blocked_brands` `{"Glovo", "Bolt Food", "Uber Eats"}` with the exposure's `post_url`, `suggested_brands[0].brand == "Wolt"` with `is_affinity`, and a `rewrite`.
  - A following `GET /api/productions/{id}` returns the same three fields.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** PASS; `pnpm types` (only description changes are expected; any other diff means a response model changed: stop and tell Raul); `pnpm check:be`. Commit: `Run cast conflicts, sponsors and rewrites in the production analysis (#26)`.
- [ ] **Step 5: Real data, AC-06.**
  - Needs `GEMINI_API_KEY` and a Claude credential. `ANTHROPIC_API_KEY` is not set in `.env` today: ask Raul to add it, or to run `ant auth login`, before this step.
  - Run `pnpm dev`. Upload Script A for org 1 (`X-Org-Id: 1`) with type film, entity Vidra Productions, budget 250000 and cast `ANDA` = Theo Zeciu, `TUDOR` = Selly. Then call `POST /api/productions/{id}/analyze`, timing it with `curl -w "%{time_total}"`.

  Expected:
  - ≥ 4 slots;
  - the food-delivery slot blocks Glovo, Bolt Food and Uber Eats with Theo's Wolt post (2026-12-09) as clickable evidence, and Wolt is first and affinity;
  - a soft-drinks slot, if detected, blocks Pepsi;
  - Before / After rewrites on the sponsored slots;
  - total < 15 s.

  Record the cold and the cached durations. If the cold run exceeds 15 s, report the step timings from the SSE events to Raul before tuning anything (effort, `max_workers`). Check one rewrite by hand: speakers kept, the brand named only in Hero. Post the output, the durations and the hand check to issue #26 and tick its AC boxes.
- [ ] **Step 6:** `git fetch`, then rebase onto `origin/main` if #25 is merged (`git rebase --onto origin/main <#25's branch>`); `pnpm types`; `pnpm check` green. Update this plan file with anything the build changed (same PR).
- [ ] **Step 7:** Push, then `gh pr create` with `Closes #26` and the AC ticked in the PR template. If #25 is still open, target #25's branch and say so in the body. Run `gh pr checks --watch` until all three checks are green, fixing on the branch if one is red. **Stop: do not merge.**

---

## Build notes (changes made while building Tasks 1–5)

- Task 1: `anthropic` 2.20.0. `output_config` is typed as the SDK's `BetaOutputConfigParam`. A refusal raises `LlmError("Claude declined the request")`.
- Task 2: `production_fixtures.py` also has `make_creator`, `add_exposure` (any `exposure_type`, for the organic test) and `MEDIA_BASE`. Lidl is `grocery_retail`, as in `seed/brands.csv`.
- Task 3: a competitor name that is not in the catalog is still blocked, under the name the incumbent lists. Reasons say "today" / "1 day ago" / "N days ago". Extra tests: no cast runs no query; the newest post is the evidence.
- Task 5: rewrites are matched against the scene with `normalize_match` (#24's matcher: whitespace, NFKC and ş/ș folded), not only `normalize_ws`. In Script A the line "Am comandat mic dejun din aplicație." is TUDOR's, so the tests use TUDOR. The prompt asks for `original_lines` to include the speaker cue line above the lines to rewrite, because #24's `source_lines` usually have no cue.
- Task 6: branch rebased onto `be/25-vault-loop` (PR #87). A `strong_llm` dependency (and a `use_strong_llm` test fixture) gives the analyze route its Claude client; the route passes `creators.today()` and the request's base URL. `PricedOpportunity` carries `blocked_brands`, `suggested_brands` and `rewrite`, which `save_analysis` writes. #25's Vault loop test gets a strong fake that fails, as with no key.
- AC-06 (2026-12-12, org 1, Script A, ANDA = Theo Zeciu, TUDOR = Selly): 6 slots; Wolt conflict blocks Glovo, Bolt Food, Uber Eats with Theo's 2026-12-09 post; Coca-Cola conflict blocks Pepsi with Selly's 2026-12-08 post; 6 rewrites, 0 rejected. Fully cold 31.4 s (Gemini detection 22.2 s, Claude rewrites 9.1 s); detection cached 6.4 s; fully cached 2.1 s. Raul's decision: AC-06 is measured on the cached demo run (Script A is cached before the demo); the cold detection time is #24's step.
