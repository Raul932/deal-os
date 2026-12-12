# Scene split, opportunities and slot prices (issue #24) — Design

Plan: `docs/superpowers/plans/2026-12-12-24-scenes-opportunities.md`


### Context: what #24 is and why

Phase 3 (Production) starts here. A producer uploads a script, and the app shows where brands could appear in it and what each spot is worth. Publishing those spots to the Vault (#25) makes them appear in inbound offers, which closes the Vault loop at the heart of the pitch. #24 builds the first half of the production graph from the plan (`split_scenes → detect_opportunities → price_slots`) and the upload endpoint. The analyze endpoint, saving slots, review and publishing are #25. Cast conflicts and sponsors are #26. Rewrites, previews and internal slots are #26 and #27.

### Decisions (Raul, 2026-12-12)

1. **Cast reach follows the slot's character.** A slot's price uses the median views of the creator cast as that slot's character. A slot with no character, or with a character no cast member plays, uses the cast member with the most views. With no cast, or no views known, the factor is 1.0.
2. **A risky spot in a safe scene is kept, flagged.** It stays as a slot with `safety_flag` true and its reason, priced like any other. It is never offered: #18's `query_vault` already skips flagged slots. An **unsafe scene** (scene 5, drunk driving) gets no slots at all; the scene itself carries the flag and reason.

### My calls (correct me)

- **Regex first, LLM only as fallback.** `ProductionType` has no "outline" value, so the splitter decides by content: one or more `INT.` / `EXT.` / `INT./EXT.` headings → regex split; none → Gemini with `SceneList`. Title lines before the first heading are not a scene. The scene number is the heading's own number (`1. INT. …`), else its position.
- **Scene-level safety verdict.** The opportunity call returns a safety verdict for every scene in the batch as well as the spots, through a backend-only wrapper model (`OpportunityBatch`, in `graphs/production.py`). The plan's prompt draft only has per-spot flags, and those cannot flag a scene that has no spot. A flagged scene must carry a reason; the wrapper validates that, so a missing reason triggers `call_llm`'s one retry.
- **Validation after the model:** a spot is dropped when its scene is not in the batch, its category is not in `config/categories.yaml`, or any of its `source_lines` is not found in its scene. Lines are compared with whitespace collapsed on both sides, so a dialogue line wrapped across two lines still matches. The number dropped is logged by the CLI.
- **The categories come from the shared list** (`load_categories()`), not the organization's sponsor catalog: a spot is real whether or not the org has a sponsor for it yet.
- **Character matching** for cast reach folds case and accents and ignores a trailing `(CONT'D)` or `(V.O.)`.
- **Upload:** a PDF (by magic bytes) is read with #17's `pdf.pdf_text`; anything else must decode as UTF-8 text. Over 10 MB → 413; neither PDF nor UTF-8 → 415; no text → 422; a cast creator or entity outside the organization → 422 and nothing saved. The production's `raw_text` holds the extracted text. `GET /api/productions/{id}` stays a stub until #25.
- **No shared files change.** `schemas.py` already has `Scene`, `SceneList`, `SceneOpportunity`, `SceneAnalysis` and the upload form. Only the route's docstring changes, so `pnpm types` regenerates `contracts/openapi.json` and nothing else.
- **Script A and Script B** are stored verbatim from `docs/plan/prep-pack.md` as `backend/tests/fixtures/scripts/script_a.txt` and `script_b.txt`. Tests and the CLI both use them.

### Non-goals

Saving slots and the SSE analyze run (#25), cast conflicts and sponsor matching (#26), rewrites (#26), previews and internal slots (#27), the 15 s target of AC-06 (Gate G3).

### Acceptance criteria → tasks

| AC (issue #24) | Task |
|---|---|
| `test_scenes.py`: Script A splits into exactly 7 scenes by regex, no LLM call | 1 |
| Script B splits into its 6 segments through Gemini Flash with `SceneList` | 2, 6 |
| `POST /api/productions` (PDF or text, type, entity, cast, budget) saves for the org in `X-Org-Id` and returns `production_id` | 3, 6 |
| Script A: ≥ 4 validated `SceneOpportunity` slots; `source_lines` found in the scene; catalog category, level, fit 1–10 with reason | 4, 6 |
| Scene 5 has `safety_flag` true with a reason and gets no placement | 4, 6 |
| The slots include the food-delivery spot of scene 1 | 6 |
| Every slot price from `pricing.py` (base × level × cast reach); one checked by hand | 5, 6 |
| `pnpm check:be` passes | every task |
