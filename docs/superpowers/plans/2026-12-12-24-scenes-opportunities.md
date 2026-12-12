# Scene split, opportunities and slot prices (issue #24) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** A script uploaded as PDF or text becomes scenes (regex for screenplays, Gemini for outlines), each scene gets a safety verdict, and the safe scenes give validated, priced placement opportunities. On Script A that means 7 scenes, at least 4 priced slots, scene 5 flagged with no placement, and the food-delivery spot in scene 1.

**Architecture:** `services/scenes.py` turns file bytes into text and text into `Scene`s. `graphs/production.py` holds the first three steps of the production graph as plain functions: `split_scenes`, `detect_opportunities` (batches of up to 4 scenes, in parallel, through `call_llm`) and `price_opportunities` (through `pricing.slot_price`). #25 wires them into the LangGraph, the SSE analyze endpoint and `save_slots`. `POST /api/productions` stops being a stub and saves the production. `scripts/analyze_script.py` runs the three steps on a real file, for the real-data checks.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, PyMuPDF (via #17's `services/pdf.py`), Gemini Flash through `services/llm.py`, SQLite.

**Spec:** `docs/superpowers/specs/2026-12-12-24-scenes-opportunities-design.md` (the text is the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-24-scenes-opportunities.md` (Task 1 copies this plan there).
**Branch / worktree:** `git worktree add ../deal-os-24 -b be/24-scenes-opportunities origin/main` (#17's PR #76, which brings `services/pdf.py`, was merged before the build started, so no rebase is needed). One agent per working tree.

---

## Design (saved as the spec in Task 1)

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

---

## Global Constraints

- Python only through `uv run` from `backend/`. Backend lane only; `schemas.py`, `contracts/mocks/` and `.env.example` are not touched. `contracts/openapi.json` and `frontend/lib/types.ts` change only through `pnpm types`.
- Every LLM call goes through `call_llm` (cached under `data/cache/llm`, one retry). Tests inject fakes; the autouse `NoLlm` fixture fails any test that reaches the real model.
- No euro arithmetic outside `services/pricing.py`: prices come from `slot_price`.
- Every DB read and write is scoped to the request's `org_id`.
- Romanian text stays as written (UTF-8 everywhere; the CLI reconfigures stdout to UTF-8 like `scripts/run_brief.py`).
- `pnpm check:be` green after every task; `pnpm check` before the PR.

## Review Focus

1. **Script A with Windows line endings** (`\r\n`, as a pasted or Windows-saved file arrives): still 7 scenes with the same headings. Test in Task 1 (`test_split_regex_crlf`).
2. **A source line wrapped across two lines in the script** (e.g. scene 4's "Tudor aruncă în el pachete de chips / cu o precizie de baschetbalist.") returned by the model as one line: kept. Test in Task 4 (`test_detect_accepts_wrapped_source_line`).
3. **The model flags scene 5 unsafe but still returns a spot in it** (the gas station): no slot from scene 5 survives. Test in Task 4 (`test_detect_unsafe_scene_drops_its_spots`).
4. **The slot's character is written differently from the cast entry** ("Anda", "ANDA (CONT'D)" vs "ANDA"): still priced with that creator's reach. Test in Task 5 (`test_price_matches_character_loosely`).
5. **A cast creator from another organization in the upload:** 422 and no production row. Test in Task 3 (`test_create_production_rejects_foreign_creator`).

---

### Task 1: Branch, docs, fixtures and the regex scene splitter

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-24-scenes-opportunities-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-24-scenes-opportunities.md` (this plan)
- Create: `backend/tests/fixtures/scripts/script_a.txt`, `backend/tests/fixtures/scripts/script_b.txt` (verbatim from `docs/plan/prep-pack.md`, the two ```text blocks under "Demo Script A" and "Demo Script B"; UTF-8, LF)
- Create: `backend/app/services/scenes.py`
- Test: `backend/tests/test_scenes.py`

**Interfaces:**
- Produces: `split_by_headings(text: str) -> list[Scene]` (empty list when the text has no heading); `HEADING_RE: re.Pattern[str]`; `normalize_ws(text: str) -> str` (collapses every whitespace run to one space and strips).

- [x] **Step 1:** Create the worktree (see header), save the spec and the plan, create the two fixture files. Commit: `Plan issue #24: scenes, opportunities and slot prices`.
- [x] **Step 2: Write the failing tests**

```python
SCRIPT_A = (FIXTURES / "scripts" / "script_a.txt").read_text(encoding="utf-8")

def test_split_script_a_into_seven_scenes():
    scenes = split_by_headings(SCRIPT_A)
    assert [s.scene_number for s in scenes] == [1, 2, 3, 4, 5, 6, 7]
    assert scenes[0].heading == "INT. APARTAMENT STUDENȚESC — DIMINEAȚĂ"
    assert scenes[4].heading == "INT. MAȘINA LUI DRAGOȘ — NOAPTE"
    assert "WEEKEND LA MARE" not in scenes[0].text   # title lines are not a scene
    assert scenes[0].text.startswith("Un apartament cu două camere")
    assert scenes[6].text.rstrip().endswith("FADE OUT.")

def test_split_regex_crlf():
    assert [s.heading for s in split_by_headings(SCRIPT_A.replace("\n", "\r\n"))] == \
           [s.heading for s in split_by_headings(SCRIPT_A)]

def test_split_accepts_int_ext_and_unnumbered_headings():
    text = "INT./EXT. MAȘINĂ — ZI\nA.\n\nEXT. PLAJĂ — NOAPTE\nB.\n"
    scenes = split_by_headings(text)
    assert [(s.scene_number, s.heading) for s in scenes] == [(1, "INT./EXT. MAȘINĂ — ZI"), (2, "EXT. PLAJĂ — NOAPTE")]

def test_split_outline_has_no_headings():
    assert split_by_headings((FIXTURES / "scripts" / "script_b.txt").read_text(encoding="utf-8")) == []
```

- [x] **Step 3:** Run `uv run pytest tests/test_scenes.py -v` → FAIL (module missing).
- [x] **Step 4:** Implement in `scenes.py`. `HEADING_RE` is multiline: an optional leading number with `.` or `)`, then `INT./EXT.`, `INT.` or `EXT.` (in that order), then the rest of the line. `heading` = the line without the number, stripped. `text` = the lines up to the next heading, stripped. Normalize `\r\n` to `\n` first.
- [x] **Step 5:** Tests pass; `pnpm check:be` green. Commit: `Split screenplays into scenes by their headings (#24)`.

### Task 2: LLM split for outlines

**Files:**
- Create: `backend/app/prompts/split_scenes.md`, `backend/app/graphs/production.py`
- Test: `backend/tests/test_production_graph.py`

**Interfaces:**
- Consumes: `split_by_headings`, `call_llm`, `ModelClient`, `Scene`, `SceneList`.
- Produces: `split_scenes(text: str, *, client: ModelClient | None = None) -> list[Scene]` in `graphs/production.py`: the regex result when it is not empty, else `call_llm("split_scenes", text, SceneList, client=client).scenes`, sorted by `scene_number`. A `SceneList` with no scenes, or with duplicate numbers, raises `LlmValidationError`.

- [x] **Step 1: Write the failing tests** (a `FakeClient` like `tests/test_briefs_api.py`'s, which also records its calls):
  - `test_split_scenes_screenplay_makes_no_llm_call`: Script A, client `FakeClient` whose `generate` raises. 7 scenes.
  - `test_split_scenes_outline_uses_scene_list`: Script B with a fake answering 6 segments (`scene_number` 1–6, headings `"SEGMENT 1 — INTRO (00:00–02:30)"` …). Returns 6 scenes in order; one call; the system prompt contains `"SceneList"` or the prompt's own marker text; the user text is Script B.
  - `test_split_scenes_rejects_duplicate_numbers`: the fake answers two scenes numbered 1 → `LlmValidationError`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Write `prompts/split_scenes.md`: split an outline or treatment into its segments in order; `heading` is the segment's own title line, `text` its body copied verbatim (no summary, no translation); a preamble (title, format notes) is not a segment; JSON only. Implement `split_scenes`.
- [x] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Split outlines into segments through Gemini (#24)`.

### Task 3: `POST /api/productions` saves the production

**Files:**
- Modify: `backend/app/services/scenes.py` (add `script_text`), `backend/app/api/productions.py` (`create_production`)
- Create: `backend/app/services/productions.py`
- Test: `backend/tests/test_productions_api.py`, `backend/tests/test_scenes.py`

**Interfaces:**
- Consumes: `pdf.is_pdf`, `pdf.pdf_text`, `pdf.PdfError`, `pdf.MAX_PDF_BYTES` (from #17); `CurrentOrg`, `Db`.
- Produces: `script_text(data: bytes) -> str` in `scenes.py` (raises `ScriptFileError(status: int, message: str)`: 413 over `MAX_PDF_BYTES`, 415 for bytes that are neither a readable PDF nor UTF-8, 422 for no text); `create_production(conn, org_id: int, *, title: str, type: ProductionType, budget_eur: float, entity_id: int | None, cast: list[CastMemberInput], raw_text: str) -> int` in `services/productions.py` (raises `ValueError` naming the unknown creator or entity; inserts with `created_at` as UTC ISO, `cast_json` as the `CastMemberInput` dumps).

- [x] **Step 1: Write the failing tests**
  - `test_script_text_reads_utf8_and_pdf`: Script A bytes → the same text; a PDF built in the test with `pymupdf` (`page.insert_text` with ASCII text `"1. INT. ROOM - DAY\nHello."`) → text containing `"INT. ROOM"`.
  - `test_create_production_from_text_file`: `POST /api/productions` with `file=("script_a.txt", bytes)`, `title`, `type="film"`, `budget_eur=250000`, `entity_id` of an entity added with `add_entity`, `cast='[{"creator_id": <id>, "character": "ANDA"}]'` (creator made with `create_creator` in the same org) → 201, body `{"production_id": n}`; the row has the org's id, `raw_text` equal to Script A, `cast_json` with the creator and character.
  - `test_create_production_from_pdf`: same with the PDF → 201, `raw_text` contains `"INT. ROOM"`.
  - `test_create_production_rejects_foreign_creator`: creator of another org → 422; `SELECT COUNT(*) FROM productions` is 0.
  - `test_create_production_rejects_foreign_entity`: → 422, nothing saved.
  - `test_create_production_rejects_binary_file`: `b"\xff\xfe\x00garbage"` → 415.
  - `test_create_production_requires_org`: no `X-Org-Id` → 400.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implement `script_text`, `create_production`, and the route: read at most `MAX_PDF_BYTES + 1` bytes, parse `cast` with `TypeAdapter(list[CastMemberInput])` (invalid JSON → 422), map `ScriptFileError` to its status and `ValueError` to 422. Update the module and route docstrings (the module is no longer all stub: `GET` and `publish` stay stubs until #25).
- [x] **Step 4:** Tests pass; `pnpm types` (only `contracts/openapi.json` descriptions may change), `pnpm check:be`. Commit: `Save uploaded productions for the organization (#24)`.

### Task 4: `detect_opportunities` with scene safety and validation

**Files:**
- Create: `backend/app/prompts/scene_opportunities.md`
- Modify: `backend/app/graphs/production.py`
- Test: `backend/tests/test_production_graph.py`

**Interfaces:**
- Consumes: `call_llm`, `load_categories`, `normalize_ws`, `Scene`, `SceneOpportunity`, `SceneAnalysis`.
- Produces, in `graphs/production.py`:
  - `class SceneSafety(BaseModel)`: `scene_number: int`, `safety_flag: bool`, `safety_reason: str | None = None`; a model validator rejects `safety_flag` true with an empty reason.
  - `class OpportunityBatch(BaseModel)`: `scenes: list[SceneSafety]`, `opportunities: list[SceneOpportunity]` (the LLM schema; backend only).
  - `BATCH_SIZE = 4`; `batches(scenes: list[Scene], size: int = BATCH_SIZE) -> list[list[Scene]]` (7 scenes → sizes [4, 3]).
  - `@dataclass(frozen=True) class Detection`: `scenes: list[SceneAnalysis]`, `opportunities: list[SceneOpportunity]`, `dropped: int`.
  - `detect_opportunities(scenes: list[Scene], *, client: ModelClient | None = None) -> Detection`: one `call_llm("scene_opportunities", <batch text>, OpportunityBatch, variables={"categories": ", ".join(load_categories())})` per batch, batches in a `ThreadPoolExecutor(max_workers=4)`. Batch text: per scene `SCENE {n}: {heading}\n{text}`, separated by blank lines. A scene the model gave no verdict for counts as safe. Opportunities are returned sorted by scene number, then fit score high to low.

- [x] **Step 1: Write the failing tests** (a fake that answers per batch by the scene numbers in the user text):
  - `test_batches_sizes`: 7 scenes → `[4, 3]`; 3 scenes → `[3]`.
  - `test_detect_returns_validated_spots`: Script A scenes; the fake answers a food-delivery prop spot in scene 1 with source line `"Am comandat mic dejun din aplicație."` and fit 9 → it is in `opportunities`; `scenes` has 7 `SceneAnalysis`.
  - `test_detect_unsafe_scene_drops_its_spots`: verdict scene 5 `safety_flag=True, safety_reason="Drunk driving"` plus a spot in scene 5 → no opportunity with `scene_number == 5`; `scenes[4].safety_flag` is true with that reason; `dropped == 1`.
  - `test_detect_keeps_flagged_spot_in_safe_scene`: a spot in safe scene 4 with `safety_flag=True` (energy drink) → kept, flag and reason intact.
  - `test_detect_drops_lines_not_in_scene`: a spot in scene 1 quoting a line from scene 2 → dropped.
  - `test_detect_accepts_wrapped_source_line`: scene 4, `"Tudor aruncă în el pachete de chips cu o precizie de baschetbalist."` → kept.
  - `test_detect_drops_unknown_category_and_foreign_scene`: category `"jewelry"` → dropped; `scene_number` 6 in the batch of scenes 1–4 → dropped.
  - `test_scene_safety_requires_reason`: `SceneSafety(scene_number=5, safety_flag=True)` raises `ValidationError`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Write `prompts/scene_opportunities.md` from the prep-pack draft (`docs/plan/prep-pack.md` → "scene_opportunities.md"), adding:
  - a verdict for every scene in `scenes`, with `safety_flag` true only when the scene itself shows drunk driving, drugs, violence, minors with alcohol, self-harm or sexual content, and a one-line reason;
  - no spots in an unsafe scene;
  - a spot-level `safety_flag` for a risky product in a safe scene (e.g. energy drinks offered to minors);
  - `source_lines` copied verbatim;
  - categories only from `{categories}`;
  - JSON only, Romanian kept as written.

  Implement the functions above.
- [x] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Detect placement opportunities with scene safety verdicts (#24)`.

### Task 5: Slot prices with cast reach by character

**Files:**
- Modify: `backend/app/graphs/production.py`
- Test: `backend/tests/test_production_graph.py`

**Interfaces:**
- Consumes: `pricing.slot_price`, `orgs.fold`, `SceneOpportunity`, `CastMemberInput`.
- Produces:
  - `@dataclass(frozen=True) class CastReach`: `character: str | None`, `median_views_10: int | None`.
  - `load_cast_reach(conn, org_id: int, cast: list[CastMemberInput]) -> list[CastReach]` (reads `creators.median_views_10`, org-scoped).
  - `@dataclass(frozen=True) class PricedOpportunity`: `opportunity: SceneOpportunity`, `value_eur: float`, `cast_median_views: int | None`.
  - `price_opportunities(opportunities: list[SceneOpportunity], production_type: ProductionType, cast: list[CastReach]) -> list[PricedOpportunity]`.
  - Views rule: a cast entry whose folded character (trailing parenthetical removed) equals the spot's and has views → its views; else the most views in the cast; else `None` (factor 1.0). Flagged spots are priced too.

- [x] **Step 1: Write the failing tests** (`pricing.yaml` values: film 6000, prop 2.0, 0.25 per million, cap 2.0):
  - `test_price_uses_character_reach`: cast `[CastReach("ANDA", 1_320_141), CastReach("TUDOR", 129_937)]`, film prop spot for `ANDA` → `value_eur == 15960.42`, `cast_median_views == 1_320_141`. The same spot for `TUDOR` → `cents(12000 × (1 + 0.25 × 0.129937)) == 12389.81`.
  - `test_price_matches_character_loosely`: character `"Anda"` and `"ANDA (CONT'D)"` → both 15960.42.
  - `test_price_unknown_character_uses_biggest_cast`: character `"CURIER"` → 15960.42; `None` → 15960.42.
  - `test_price_without_cast_is_base_times_level`: no cast → film hero 24000.0, youtube_show subtle 2500.0.
  - `test_price_skips_member_without_views`: `[CastReach("ANDA", None), CastReach("TUDOR", 129_937)]`, ANDA spot → 12389.81.
  - `test_load_cast_reach_is_org_scoped`: a creator of another org → `ValueError`.
- [x] **Step 2:** Run → FAIL.
- [x] **Step 3:** Implement. Every price is a `slot_price(...)` call: no arithmetic here.
- [x] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Price slots by integration level and the character's cast reach (#24)`.

### Task 6: CLI, real-data checks, PR

**Files:**
- Create: `backend/scripts/analyze_script.py`
- Test: `backend/tests/test_analyze_script_cli.py`

**Interfaces:**
- Consumes: `script_text`, `split_scenes`, `detect_opportunities`, `load_cast_reach`, `price_opportunities`, `get_org_by_slug`.
- Produces: `uv run python -m scripts.analyze_script <file> --type film [--cast "ANDA=<creator name>" ...] [--org SLUG]`. It prints:
  - the split method (regex or LLM) and the scene count;
  - every scene with its safety flag and reason;
  - every slot (scene, category, level, character, fit and reason, source lines, flag, `value_eur` with base × multiplier × factor);
  - the dropped count.

  `main(argv, *, client=None) -> int`; an unknown creator name or org → exit 2 with a message.

- [x] **Step 1: Write the failing test** `test_cli_prints_priced_slots` (fake client as in Task 4, a temp DB with one creator named in `--cast`): exit 0; output contains `"7 scenes (regex)"`, the scene 1 food-delivery slot and its price, and `"scene 5"` with its reason.
- [x] **Step 2:** Run → FAIL. **Step 3:** Implement (stdout reconfigured to UTF-8 as in `scripts/run_brief.py`). **Step 4:** PASS; commit `Add scripts.analyze_script for real scripts (#24)`.
- [x] **Step 5: Real data (needs `GEMINI_API_KEY` in `.env`).** Run:
  - Script A, with `--type film --cast "ANDA=<demo creator with the real paid post>" --cast "TUDOR=<second demo creator>" --org global-records-group`.
  - Script B, with `--type youtube_show`.

  Expected:
  - Script A: 7 scenes by regex; ≥ 4 slots; every slot's lines found in its scene (enforced in code); scene 5 flagged with a reason and no slot; a `food_delivery` slot in scene 1.
  - Script B: 6 segments by LLM.

  If a Script A check fails, tune `scene_opportunities.md`, then rerun with the cache refreshed for that call. Check one slot price by hand (write the formula with its numbers). Post both outputs, the hand check and the durations to issue #24, and tick the AC boxes there.
- [x] **Step 6: Upload on the real backend.** `pnpm dev`, then send the Script A file to `POST /api/productions` with `X-Org-Id: 1` through `curl -F`. Expected: 201 with `production_id`, and the row in `data/deal_os.db` has `org_id` 1. Note it in the issue.
- [x] **Step 7:** `git fetch && git rebase origin/main` if main moved; `pnpm types`; `pnpm check` green. Update this plan file with anything the build changed (same PR).
- [ ] **Step 8:** Push, then `gh pr create` with `Closes #24` and the AC ticked in the PR template. Run `gh pr checks --watch` until all three checks are green, fixing on the branch if one is red. **Stop: do not merge.**

---

## Build notes (what changed against this plan)

- **Branch:** #76 was merged before the build started, so the worktree was cut from `origin/main` and no rebase was needed.
- **Task 2:** the duplicate / empty check is a validator on `SegmentSplit` (a `SceneList` subclass in `graphs/production.py`), so a bad answer gets `call_llm`'s one retry before `LlmValidationError`.
- **Task 3:** `tests/test_contract.py` moved `POST /api/productions` from the stub cases to the real ones (422 on the empty test database: creator 1 is absent). `pnpm types` also changed `frontend/lib/types.ts` (the route docstring as JSDoc). Text uploads are decoded as `utf-8-sig`, so a BOM is dropped.
- **Task 4:** a source line may also match the scene heading; a spot with no source line is dropped.
- **Task 6:** the CLI prints the split and detection durations; it takes no `--refresh`.

### Real-data results (2026-12-12, Gemini Flash)

- Script A, `--type film --cast "ANDA=Albert NBN" --cast "TUDOR=Theo Zeciu"`: 7 scenes by regex; detection 11.9 s; scene 5 flagged ("Conducere sub influența alcoolului.") with no slot; 7 slots, 0 dropped, including `food_delivery` in scene 1.
- Hand check, scene 1 food delivery (hero, TUDOR, 129,937 views): 6000 × 4.0 × (1 + 0.25 × 0.129937) = 24000 × 1.03248425 = 24,779.622 → €24,779.62, as printed.
- Script B, `--type youtube_show`: 6 segments by LLM (9.3 s); detection 15.8 s; 8 slots; the energy-drink spot in segment 3 is flagged (minors).
- `POST /api/productions` on a local backend with `X-Org-Id: 1` and Script A: 201, `production_id` 1, row with `org_id` 1.
