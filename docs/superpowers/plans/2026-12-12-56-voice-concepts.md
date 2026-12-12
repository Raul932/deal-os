# #56 Voice profiles, full match score and in-voice concepts — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each creator with transcripts gets a voice profile; the match score adds category affinity and tone fit; each offer shows 3 in-voice concepts per Tier 1 creator, each quoting a stored snippet.

**Architecture:** An offline script builds voice profiles from the ChromaDB transcript chunks (fast tier: tone summary plus the 10 chunk IDs that best show the voice; the snippet text is copied from the chunks, never written by the model). In the run, `match_creators` gets two new score parts: category affinity (Chroma similarity between the brief's objectives and the creator's chunks) and tone fit (one batched fast-tier call that rates every profiled creator against the brief). A new `generate_concepts` node runs beside `compute_pricing`. It makes one Claude call per Tier 1 creator, in parallel, and drops any concept that quotes an unknown snippet or names a price.

**Tech Stack:** Python 3.11, FastAPI, LangGraph, SQLite, ChromaDB, Gemini (fast tier), Anthropic Python SDK with `claude-opus-5-5` (strong tier), pytest.

**Spec:** `docs/superpowers/specs/2026-12-12-56-voice-concepts-design.md` (Task 0 writes it from the Design section below).

---

## Context

Issue #56 (P5, priority 5, milestone G5, lane backend). The offer's concept accordion (Dev 2) needs real concepts. The match score has used only audience fit and momentum since Phase 2c. The plan (`docs/plan/implementation-plan.md:348, 495, 524, 542`) fixes the weights, the parallel node and the `InVoiceConcept` schema. The contract already has `ScoreParts.category_affinity/tone_fit`, `OfferCreator.concepts` and `creators.tone_summary`, so `schemas.py` does not change and neither does `pnpm types`.

## Design (copied to the spec file in Task 0)

**Intent:** the jury sees concepts it can trace to the creator's real words, and the ranking reflects what the creator talks about and how they talk.

**Goals:** the six acceptance criteria of #56. **Non-goals:** voice profiles inside on-demand indexing or the Live URL Analyzer; the frontend accordion (Dev 2); exposing snippets in the creator API. **Anti-goals:** a concept that quotes words the creator never said; a price in a concept; a run that fails because the concept model is down; LLM arithmetic.

**Approaches (Raul's picks, 2026-12-12):**
- Tone fit: **LLM rating per run** (picked) over embedding similarity or tone tags. My call: **one** batched fast-tier call per run rates every candidate with a tone summary, which keeps it to 1 Gemini request per brief (free tier: 20/day per model). It is cached by request.
- Strong tier: **Claude via the Anthropic API** (picked) over Gemini Pro or Flash. `claude-opus-5-5`, structured JSON output, with server-side refusal fallback `"default"`.
- Voice profiles: built by an **offline script** after `scripts.transcripts`, not in the run (the run must stay under 60 s, and Gemini quota is limited).

**Decisions:**
1. **Score.** `score = Σ wᵢ·partᵢ / Σ wᵢ` over the parts in use. The weights are audience 0.40, momentum 0.25, affinity 0.20 and tone 0.15. Audience unknown → 0.5, as today. Affinity or tone `None` → that part is left out of both sums, so a creator without transcripts is scored on audience and momentum as today. Rounded to 4 places.
2. **Voice profile.** Table `voice_snippets(id TEXT PRIMARY KEY, creator_id, content_item_id, start_sec, text, rank)`. The ID is `snippet-{creator_id}-{n}`, n = 1..10, as in `contracts/mocks/offer.json`. The fast tier gets up to 60 of the creator's chunks, round-robin across videos and labelled `c1…cN`. It returns `tone_summary` and exactly 10 chunk labels, constrained to a `Literal` of the labels. The snippet text is the chunk's own text. A creator with fewer than 10 chunks gets all of them and no selection. A creator with no chunks gets no profile: old snippets are deleted and `tone_summary` is set to NULL. A rebuild replaces the profile.
3. **Category affinity.** Chroma `transcripts.query(query_texts=[" ".join(objectives) or brand+category], where={"creator_id": id}, n_results=5)`. The affinity is the mean of `max(0, 1 − d/2)` over the top 3 (squared L2 on normalized embeddings). `None` when the creator has no chunks or the collection cannot be read. Known limit: Chroma's default embedding model is English-centric, so Romanian transcripts score weaker. Accepted, since it is 0.20 of the score.
4. **Tone fit.** The `tone_fit` prompt (fast tier) receives the brief (brand, category, objectives, mandatory messages, exclusions) and `[{creator_id, tone_summary}]` sorted by id. It returns `[{creator_id, tone_fit ∈ [0,1]}]`. Unknown IDs are ignored. An `LlmError` or `CacheMissError` leaves all values `None`, and the match step detail says "tone fit unavailable". A creator without a summary gets `None`. No call is made when no candidate has a summary.
5. **Concepts.** `generate_concepts` runs after `select_tiers` and in parallel with `compute_pricing`. It makes one strong-tier call per picked Tier 1 creator with a profile, in a `ThreadPoolExecutor`. The per-creator answer schema is `{concepts: [3 × InVoiceConcept]}` with `quoted_snippet_id: Literal[that creator's IDs]`, plus a validator that rejects prices, so `call_llm`'s one retry covers a bad answer. `valid_concepts()` filters again after the call (defense, and what the rejection test pins). A failure for one creator gives that creator `[]` and a note in the step detail. The run never fails on concepts. Creators that are over budget, blocked or without a profile get `[]`.
6. **Price rule.** A concept field contains a price when a currency marker (`€ $ £`, `eur`, `euro`, `lei`, `ron`, `usd`, case-insensitive, word-bounded) sits within 3 characters of a digit, or when the words `preț|pret|price|cost` are followed by a digit within 10 characters. Digits on their own ("Top 3 momente") are allowed.
7. **Claude client.** `ClaudeClient(ModelClient)` in `llm.py` uses `anthropic.Anthropic(timeout=50, max_retries=1)`. It calls `client.beta.messages.create(model, max_tokens=16000, system, messages=[user], output_config={"effort": "medium", "format": {"type": "json_schema", "schema": claude_schema(schema)}}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")` and returns the first text block. `stop_reason == "refusal"` → `LlmError("Claude declined the request")`. SDK errors map to `LlmError` / `LlmConfigError` (missing credentials) with the status only, never the key. The model comes from `CLAUDE_STRONG_MODEL` (default `claude-opus-5-5`). `claude_schema()` sets `additionalProperties: false` on every object and drops `minItems > 1`, `maxItems`, `minimum`/`maximum`/`exclusive*`/`multipleOf` and `minLength`/`maxLength` (Claude's structured output rejects them); Pydantic still enforces them.

---

## Global Constraints

- Every LLM call goes through `call_llm` (cached, Pydantic-validated, one retry). No euro figure from an LLM.
- Weights: `AUDIENCE_FIT_WEIGHT = 0.40`, `MOMENTUM_WEIGHT = 0.25`, `CATEGORY_AFFINITY_WEIGHT = 0.20`, `TONE_FIT_WEIGHT = 0.15`.
- 10 snippets per profile, IDs `snippet-{creator_id}-{n}`. 3 concepts per Tier 1 creator.
- `schemas.py` is not changed. `.env.example` is not changed either: it already has `ANTHROPIC_API_KEY=`, and `CLAUDE_STRONG_MODEL` defaults to `claude-opus-5-5` in code (changed during the build, to avoid a shared-file edit).
- Python only through `uv run` from `backend/`. `uv add anthropic` in `backend/`.
- No agent code reviews. Never merge. `pnpm check` must pass before the PR.

## Review Focus

1. **Creator with transcripts but the profile script never run:** no tone summary and no snippets. Expect affinity scored, tone `None`, concepts `[]`, and no crash. → test in Task 6.
2. **The Claude key is missing at run time:** expect the offer to be saved with empty concepts and the detail to say "concepts unavailable: ANTHROPIC_API_KEY is not set". → test in Task 6.
3. **The model quotes a snippet ID from another creator:** expect the concept to be rejected. → test in Task 5 (`valid_concepts` with a foreign ID).
4. **A price written Romanian-style ("1.500 lei", "€2k"):** expect rejection. → parametrized cases in Task 5.
5. **The tone-fit answer leaves out a creator or rates one outside [0,1]:** expect the missing one to be `None`; out of range fails validation, and after the retry all values are `None`. → test in Task 3.

---

### Task 0: Branch and docs

- [ ] `git switch main && git pull && git switch -c be/56-voice-concepts`
- [ ] Write `docs/superpowers/specs/2026-12-12-56-voice-concepts-design.md` (Context + Design above) and copy this plan to `docs/superpowers/plans/2026-12-12-56-voice-concepts.md`.
- [ ] Commit both by path: `git commit -m "docs: #56 spec and plan" -- docs/superpowers/specs/2026-12-12-56-voice-concepts-design.md docs/superpowers/plans/2026-12-12-56-voice-concepts.md`

### Task 1: Full match score (AC2)

**Files:** Create `backend/app/services/match_score.py`. Modify `backend/app/services/audience.py` (move the two weights out; keep re-exports or update imports) and `backend/app/graphs/inbound.py` (`match_creators`). Test: `backend/tests/test_match_score.py`, plus the existing `test_inbound*.py` stays green.

**Interfaces — Produces:**
- `AUDIENCE_FIT_WEIGHT, MOMENTUM_WEIGHT, CATEGORY_AFFINITY_WEIGHT, TONE_FIT_WEIGHT` in `match_score.py`
- `match_score(parts: ScoreParts) -> float`: decision 1. `parts.audience_fit is None` counts as `UNKNOWN_FIT`.
- `match_creators(..., affinities: Mapping[int, float] | None = None, tone_fits: Mapping[int, float] | None = None)`: fills `ScoreParts.category_affinity/tone_fit` and scores with `match_score`.

- [ ] Write the failing tests:
  - `test_full_score_matches_hand_calculation`: `ScoreParts(audience_fit=0.8, engagement_momentum=0.5, category_affinity=0.6, tone_fit=0.9)` → `0.40*0.8 + 0.25*0.5 + 0.20*0.6 + 0.15*0.9 = 0.70` (`== 0.7`).
  - `test_missing_parts_drop_out_of_weights`: affinity and tone `None`, fit 0.8, momentum 0.4 → `round((0.32+0.10)/0.65, 4) == 0.6462`.
  - `test_unknown_audience_counts_half`: fit `None`, momentum 1.0, affinity 1.0, tone `None` → `round((0.2+0.25+0.2)/0.85, 4)`.
  - `test_match_creators_uses_affinity_and_tone` (in `tests/test_inbound.py`): two creators equal on audience and momentum; `tone_fits={b: 1.0}` ranks b first, and `score_parts.tone_fit == 1.0`.
- [ ] Run `uv run pytest tests/test_match_score.py -v` → FAIL (module missing).
- [ ] Implement, then run `uv run pytest tests/test_match_score.py tests/test_inbound.py tests/test_inbound_graph.py -v` → PASS (existing scores unchanged when both maps are empty).
- [ ] Commit.

### Task 2: Voice profiles (AC1)

**Files:** Modify `backend/app/models/db.py` (table `voice_snippets` + index on `creator_id`). Create `backend/app/services/voice.py`, `backend/app/prompts/voice_profile.md`, `backend/scripts/voice_profiles.py`. Test: `backend/tests/test_voice.py`, using `FakeEmbedding` and a temp Chroma as in `tests/test_vectors_transcripts.py`, and a fake `ModelClient` as in the existing LLM tests.

**Interfaces — Produces:**
- `@dataclass(frozen=True) VoiceSnippet(id: str, creator_id: int, content_item_id: int, start_sec: int, text: str)`
- `build_voice_profile(conn, org_id: int, creator_id: int, collection: Collection, *, client: ModelClient | None = None) -> list[VoiceSnippet]`: decision 2; writes `creators.tone_summary` and replaces the rows; `[]` when there are no chunks (and clears both).
- `load_snippets(conn, creator_id: int) -> list[VoiceSnippet]` ordered by `rank`.
- Script: `uv run python -m scripts.voice_profiles [names…] [--org SLUG] [--refresh]`. Prints `name: N snippets · tone: <first 80 chars>` or `name: no transcripts, no profile`. One failing creator does not stop the rest (same pattern as `scripts/transcripts.py:103-120`).

- [ ] Failing tests:
  - `test_profile_has_tone_and_ten_snippets_with_ids`: 15 chunks; fake answers 10 labels → 10 rows, IDs `snippet-{cid}-1..10`, each `text` equal to the chunk's document, and `tone_summary` saved.
  - `test_creator_without_chunks_gets_no_profile`: an earlier profile exists → after the rebuild, no rows and `tone_summary IS NULL`. Asserts the fake LLM was never called.
  - `test_fewer_than_ten_chunks_takes_all`: 4 chunks → 4 snippets.
  - `test_rebuild_replaces_snippets`.
  - `test_script_reports_each_creator` (CLI with an injected collection and client).
- [ ] Run → FAIL. Implement. Run `uv run pytest tests/test_voice.py -v` → PASS. Commit.

### Task 3: Category affinity and tone fit in the run

**Files:** Modify `backend/app/services/voice.py`. Create `backend/app/prompts/tone_fit.md`. Modify `backend/app/graphs/inbound.py` (`_match_node`, `_match_detail`). Test: `backend/tests/test_voice.py`, `backend/tests/test_inbound_graph.py`.

**Interfaces — Produces:**
- `category_affinity(collection: Collection | None, creator_id: int, query: str) -> float | None`: decision 3.
- `brief_query(brief: ParsedBrief) -> str`: the objectives joined, else `"{brand} {category}"`.
- `tone_fits(brief: ParsedBrief, summaries: Mapping[int, str], *, client: ModelClient) -> dict[int, float] | None`: decision 4; `None` on an LLM failure, `{}` when `summaries` is empty (no call).
- `_match_node` reads the summaries of the indexed creators, calls both, and passes `affinities` and `tone_fits` to `match_creators`. The detail appends `· tone fit unavailable` when `tone_fits` returned `None`. The collection comes from `vectors.transcripts_collection()`, wrapped so that any exception becomes `None`.

- [ ] Failing tests:
  - `test_affinity_higher_for_matching_chunks` (a fake embedding where the same words give the same vector) and `test_affinity_none_without_chunks`.
  - `test_tone_fits_ignores_unknown_ids_and_missing_is_none`.
  - `test_tone_fit_out_of_range_fails_to_none` (the fake answers 1.5 twice → `None`).
  - `test_tone_fit_no_call_without_summaries`.
- [ ] Run → FAIL. Implement. Run → PASS. Commit.

### Task 4: Strong tier on Claude

**Files:** `uv add anthropic` (backend lockfile). Modify `backend/app/services/llm.py` and `backend/app/api/deps.py` (`strong_llm()`). `.env.example` stays as it is (see Global Constraints). Test: `backend/tests/test_llm_claude.py`.

**Interfaces — Produces:**
- `ClaudeClient(model_id: str, sdk: anthropic.Anthropic | None = None)` implementing `ModelClient`: decision 7.
- `claude_schema(schema: dict[str, JsonValue]) -> dict[str, JsonValue]`
- `client_for("strong")` → `ClaudeClient(os.environ.get("CLAUDE_STRONG_MODEL") or "claude-opus-5-5")`
- `deps.strong_llm() -> ModelClient`

- [ ] Failing tests (the SDK is stubbed through an `httpx2.MockTransport` `http_client` or a fake `sdk` object; no real call):
  - `test_claude_schema_closes_objects_and_drops_min_items`: nested objects get `additionalProperties: False`; `minItems: 3` and `maxItems` are removed.
  - `test_claude_client_sends_structured_output_and_fallback`: the request body has `output_config.format.type == "json_schema"`, `fallbacks == "default"` and the beta header `server-side-fallback-2026-07-01`; returns the text block.
  - `test_claude_refusal_raises_llm_error`.
  - `test_claude_error_message_never_contains_key` (401 → `LlmConfigError` or `LlmError`; the key string is not in `str(err)`).
- [ ] Run → FAIL. Implement. Run → PASS. Commit.

### Task 5: Concept generation and rejection (AC3 partial, AC4, AC5)

**Files:** Create `backend/app/services/concepts.py` and `backend/app/prompts/in_voice_concepts.md` (from `docs/plan/prep-pack.md:585-592`: placeholders `{creator}`, `{brand}`, `{brief}`, `{snippets}`; "Return exactly 3 concepts. No prices or numbers."). Test: `backend/tests/test_concepts.py`.

**Interfaces — Produces:**
- `has_price(text: str) -> bool`: decision 6.
- `valid_concepts(concepts: Sequence[InVoiceConcept], snippet_ids: Collection[str]) -> list[InVoiceConcept]`: drops unknown `quoted_snippet_id` or any field (title, hook, format, beats) with a price.
- `concepts_for(creator_name: str, brand: str, brief: ParsedBrief, snippets: Sequence[VoiceSnippet], *, client: ModelClient) -> list[InVoiceConcept]`: builds the per-creator schema (`create_model` with `Literal[*ids]`, `concepts` list of exactly 3, a validator that applies `has_price`), calls `call_llm("in_voice_concepts", …, tier="strong")` and returns `valid_concepts(...)`.
- `generate_concepts(conn, picked: Sequence[tuple[int, str]], brand: str, brief: ParsedBrief, *, client: ModelClient, max_workers: int = 6) -> tuple[dict[int, list[InVoiceConcept]], list[str]]`: (concepts by creator id, failure notes). Runs in parallel; a creator without snippets is skipped with no note.

- [ ] Failing tests:
  - `test_concept_with_unknown_snippet_is_rejected`: `valid_concepts([c(quoted="snippet-9-1")], {"snippet-2-1"})` → `[]`, and a foreign creator's real ID is rejected too.
  - `test_has_price` parametrized: True for `"doar 49 lei"`, `"€500"`, `"1.500 lei"`, `"€2k"`, `"price 20"`, `"20 EUR"`; False for `"Top 3 momente"`, `"Europa"`, `"leii din parc"`.
  - `test_concepts_for_returns_three_valid`: the fake answers 3 valid concepts → 3.
  - `test_concepts_for_retries_on_price_then_valid`: the first answer has a price, the second is clean → 3, and the fake was called twice.
  - `test_generate_concepts_runs_in_parallel`: a fake whose `generate` waits on a `threading.Barrier(2)` with a timeout of 2 s for two creators. This passes only if the calls overlap.
  - `test_generate_concepts_one_failure_does_not_stop_others`.
- [ ] Run → FAIL. Implement. Run `uv run pytest tests/test_concepts.py -v` → PASS. Commit.

### Task 6: Wire concepts into the run (AC3, AC5)

**Files:** Modify `backend/app/graphs/inbound.py` (`STEPS`, `InboundState.concepts`, `InboundState.strong`, `_concepts_node`, `_concepts_detail`, edges, `assemble_offer(..., concepts: Mapping[int, list[InVoiceConcept]] = {})`, `run_inbound(..., strong: ModelClient)`) and `backend/app/api/briefs.py` (`Depends(strong_llm)`). Update `backend/tests/conftest.py` (`use_strong_llm` fixture overriding `strong_llm`). Test: `backend/tests/test_inbound_graph.py`.

**Interfaces — Consumes:** `generate_concepts`, `load_snippets` and `deps.strong_llm`.
- Edges: `select_tiers → generate_concepts`, `select_tiers → compute_pricing`, `["generate_concepts", "compute_pricing"] → assemble_offer`. `STEPS` puts `generate_concepts` before `compute_pricing` (as in `contracts/mocks/events_brief_run.json`).
- Detail: `"{n} concepts for {k} Tier 1 creators"`, plus `" · {m} without a voice profile"` and `" · unavailable: {note}"` when present.
- `from_pick(p, True)` gets `concepts.get(cid, [])`; over-budget and excluded creators keep `[]`.

- [ ] Failing tests:
  - `test_offer_has_three_concepts_per_tier1_creator`: seed profiles for the picked creators; the fake strong client returns 3 valid concepts → every `included` creator in `offer.tier1.creators` has 3 concepts, each `quoted_snippet_id` in its stored snippets.
  - `test_generate_concepts_step_streams` (running/done pair present, and the step order matches `STEPS`).
  - `test_run_saves_offer_when_strong_llm_fails` (`NoLlm`-style client raising `LlmConfigError("ANTHROPIC_API_KEY is not set")` → offer saved, concepts empty, detail contains "unavailable").
  - `test_creator_without_profile_gets_no_concepts`.
  - Existing step-list assertions (`test_inbound_graph.py:622`) are updated to the new `STEPS`.
- [ ] Run → FAIL. Implement. Run `uv run pytest -q` → all PASS. Commit.

### Task 7: Real data and the PR (AC1, AC6)

- [ ] Add `ANTHROPIC_API_KEY` to `.env` (or `ant auth login`, which the SDK picks up with no key).
- [ ] `uv run python -m scripts.voice_profiles` → every creator with transcripts prints 10 snippets and a tone; creators without them print "no transcripts, no profile". Check in SQLite: `SELECT creator_id, COUNT(*) FROM voice_snippets GROUP BY 1` → 10 each (or the creator's chunk count if below 10).
- [ ] Start `pnpm dev`, then run the demo-story brief (Brief 3 Pepsi or Brief 2 Glovo, whichever hits the demo story) through `POST /api/briefs/run`, timed. Expect `save_offer` done in under 60 s, and in `GET /api/offers/{id}` every included Tier 1 creator with a profile has 3 concepts whose `quoted_snippet_id` is in that creator's `voice_snippets`, with no price. Rerun once: it is cached and fast.
- [ ] `pnpm check` → green. Tick the issue's checklist and AC. Update this plan if anything changed.
- [ ] `gh pr create` ("Closes #56", AC ticked). `gh pr checks --watch` until green, then stop. Do not merge.

## Verification

- Unit: `uv run pytest tests/test_match_score.py tests/test_voice.py tests/test_llm_claude.py tests/test_concepts.py tests/test_inbound_graph.py -v`.
- Full: `pnpm check` (ruff, pyright strict, pytest, frontend, contract; no type regeneration expected).
- Real data: Task 7, with timing and the SQLite and offer checks above.

## AC trace

| AC | Tasks |
|---|---|
| Voice profile: tone + 10 snippets with IDs; none without transcripts | 2, 7 |
| Hand-calc unit test of the full score | 1 |
| 3 validated concepts per Tier 1 creator, in parallel | 4, 5, 6 |
| Unknown `quoted_snippet_id` rejected (test) | 5 |
| No concept contains a price | 5 |
| Demo brief: 3 concepts each quoting a stored snippet, run < 60 s | 6, 7 |
