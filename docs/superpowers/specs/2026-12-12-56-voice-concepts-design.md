# #56 Voice profiles, full match score and in-voice concepts — Design

Issue #56. Plan: `docs/superpowers/plans/2026-12-12-56-voice-concepts.md`.

## Context

Issue #56 (P5, priority 5, milestone G5, lane backend). The offer's concept accordion (Dev 2) needs real concepts. The match score has used only audience fit and momentum since Phase 2c. The plan (`docs/plan/implementation-plan.md:348, 495, 524, 542`) fixes the weights, the parallel node and the `InVoiceConcept` schema. The contract already has `ScoreParts.category_affinity/tone_fit`, `OfferCreator.concepts` and `creators.tone_summary`, so `schemas.py` does not change and neither does `pnpm types`.

## Design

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
7. **Claude client.** `ClaudeClient(ModelClient)` in `llm.py` uses `anthropic.Anthropic(timeout=50, max_retries=1)`. It calls `client.beta.messages.create(model, max_tokens=16000, system, messages=[user], output_config={"effort": "medium", "format": {"type": "json_schema", "schema": claude_schema(schema)}}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")` and returns the first text block. `stop_reason == "refusal"` → `LlmError("Claude declined the request")`. SDK errors map to `LlmError` / `LlmConfigError` (missing credentials) with the status only, never the key. The model comes from `CLAUDE_STRONG_MODEL` (default `claude-opus-5-5`). `claude_schema()` sets `additionalProperties: false` on every object and drops `minItems > 1`/`maxItems`; Pydantic still enforces both.

---
