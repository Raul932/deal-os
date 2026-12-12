# Script-to-Sponsors background analysis (issue #116) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Per CLAUDE.md and Raul's standing rules: no reviewer subagents, no final branch review, and **no test runs while building** (write the code and its tests, commit, stop; the review pipeline runs them). `pnpm types` still runs.

**Goal:** Dropping a script on Script-to-Sponsors starts an analysis that runs on the server and survives navigation; title, type and "Made by" are filled from the script; budget and cast are optional and set on the results page.

**Architecture:** The upload saves the production as `analyzing` and a FastAPI background task drives the existing `run_analyze` generator, writing each step event to the production's row. Pages read that state by polling (`GET /api/productions` every 2 s while anything is analyzing), the same pattern as creator indexing (`backend/app/services/indexing.py`, `frontend/lib/use-creator-polling.ts`). Changing the type or the cast re-runs the analysis: model answers are cached by exact request (`call_llm`), so only rewrites whose sponsor changed are new calls.

**Tech Stack:** Python 3.11, FastAPI `BackgroundTasks`, Pydantic v2, LangGraph, SQLite; Next.js 16, TypeScript strict, Tailwind 4, base-ui menus, vitest.

**Spec:** `docs/superpowers/specs/2026-12-12-116-script-background-design.md`. **Mockup:** https://claude.ai/artifact/XAywXf9jmJ22r8RYUR1BU2 (five screens; the screen copy in the spec wins where they differ).

## Global Constraints

- One branch, one PR: `be/116-script-background` from fresh `main`, backend and frontend together (the old intake cannot work against the new API, and CI's `frontend` check must stay green). Open the PR with "Closes #116" and stop: no merge, no CI watching, no conflict fixing.
- Read `frontend/AGENTS.md` and the relevant guide under `frontend/node_modules/next/dist/docs/` before frontend code.
- No new dependency and no lockfile change, in either folder. The message and the picker are built from what exists (`frontend/components/ui/`: button, dialog, dropdown-menu, sheet, tooltip).
- No money arithmetic in the frontend and none by a model: every euro figure and every percent comes from `backend/app/services/pricing.py` through the API.
- Python only through `uv run` from `backend/`. Never the shared `data/deal_os.db` for a real-data check: copy it and set `DATA_DIR` (Task 11).
- The app never guesses a pronoun: copy names the character ("Choose who plays ANDA").
- Statuses: `analyzing`, `ready`, `failed`. Step names and order are `app.graphs.production.STEPS` (8 steps); never copy the list into another backend module.
- A budget of `0` in `productions.budget_eur` means "not set" (the column is `NOT NULL` and SQLite cannot drop that); the API shows it as `null`.
- Published, reserved and sold slots are never changed or deleted by anything in this plan.

## Review Focus

1. A second upload while the first still analyzes: both rows progress, neither run writes the other's events → test in Task 3.
2. Retry or a cast change while a run is going (double click, two tabs): the second start is refused with 409, one run only → tests in Tasks 3 and 5.
3. The server restarts mid-run: the row is `failed` with the restart reason at next start, and Retry works → test in Task 3.
4. A PDF whose first line is a page number or a scene heading: the title falls back to the file name, never "1" or "INT. ROOM - DAY" → test in Task 2.
5. Cast set after slots were approved: an approved slot whose price or sponsors change goes back to draft; a published one is untouched → test in Task 4.

## File map

Backend
- Modify `backend/app/models/schemas.py`: run, summary, update, cast and budget models (Task 1).
- Modify `backend/app/models/db.py`: six `productions` columns in `ADDED_COLUMNS` (Task 2).
- Modify `backend/app/services/productions.py`: auto details, summaries, update, delete (Tasks 2, 4).
- Create `backend/app/services/analysis_runs.py`: claim, start, the background runner, the startup sweep (Task 3).
- Modify `backend/app/graphs/production.py`: type from the outline split, `PARTIAL_MARK`, `refresh_approved` (Tasks 3, 4).
- Modify `backend/app/prompts/split_scenes.md`: one rule for `production_type` (Task 3).
- Modify `backend/app/services/slots.py`: `refresh_approved`, characters, optional budget (Task 4).
- Modify `backend/app/api/productions.py`, `backend/app/main.py`: routes and the sweep (Task 5).
- Modify `backend/scripts/analyze_script.py` only if it stops compiling (it calls `create_production` and `run_analyze`, both keep their signatures).
- Tests: `backend/tests/test_productions_api.py`, `test_production_analyze.py`, `test_cast_conflicts.py`, new `test_analysis_runs.py`, new `test_script_details.py`, `registry.py`, `test_mocks.py`.
- Contract: `contracts/mocks/productions.json` (new), `production_analysis.json`, `contracts/openapi.json`, `frontend/lib/types.ts` (generated).

Frontend
- Create `frontend/lib/production-runs.tsx` (provider, polling, finished-run detection), `frontend/lib/script-runs.ts` (labels and row text, pure).
- Create `frontend/components/production/ScriptUpload.tsx`, `ScriptList.tsx`, `ScriptListLoader.tsx`, `RunNotice.tsx`, `RunningAnalysis.tsx`, `ProductionHeader.tsx`, `BudgetEditor.tsx`, `CastBox.tsx`, `CastPicker.tsx`, each with its `.test.tsx`.
- Modify `ScriptDropzone.tsx`, `ProductionResults.tsx`, `BudgetRecoveryBar.tsx`, `SlotCard.tsx`, `frontend/components/Sidebar.tsx`, `frontend/app/(console)/layout.tsx`, `frontend/app/(console)/script-to-sponsors/page.tsx`, `frontend/lib/script-intake.ts`, `frontend/lib/production.ts`.
- Delete `ScriptIntake.tsx`, `ScriptIntake.test.tsx`, `ScriptIntakeLoader.tsx`, `ScriptIntakeLoader.test.tsx`, `IntakeSkeleton.tsx`.

---

### Task 1: Contract first: schemas, mocks, generated types

**Files:** Modify `backend/app/models/schemas.py`, `backend/tests/registry.py`, `backend/tests/test_mocks.py`, `contracts/mocks/production_analysis.json`; Create `contracts/mocks/productions.json`.

**Interfaces: Produces** (in `schemas.py`, production section):

```python
AnalysisStatus = Literal["analyzing", "ready", "failed"]
TypeSource = Literal["pending", "detected", "user"]

class ProductionRun(BaseModel):
    status: AnalysisStatus
    step_names: list[str]              # app.graphs.production.STEPS, in order
    events: list[RunEvent] = []        # one per step that has started, its latest status
    error: str | None = None           # failed: why. ready: a warning (scenes not checked)
    started_at: datetime | None = None

class CastMember(BaseModel):           # existing, two fields added
    creator_id: int
    name: str
    character: str | None = None
    median_views_10: int | None = None
    reach_uplift_percent: float = 0.0  # (cast reach factor - 1) * 100, one decimal

class Production(BaseModel):           # existing; changed and added fields only
    budget_eur: float | None = None    # was float
    type_source: TypeSource = "user"
    run: ProductionRun

class CharacterSlots(BaseModel):
    name: str
    slots: int

class CastSuggestion(BaseModel):
    creator_id: int
    name: str
    character: str | None = None       # set when the name is also a character of the script

class BudgetRecovery(BaseModel):       # existing; two fields become optional
    budget_eur: float | None = None
    covered_eur: float
    approved_slots: int
    percent: float | None = None

class ProductionAnalysis(BaseModel):   # existing; two fields added
    characters: list[CharacterSlots] = []
    cast_suggestions: list[CastSuggestion] = []

class ProductionSummary(BaseModel):
    id: int
    title: str
    type: ProductionType
    type_source: TypeSource
    entity_name: str | None = None
    created_at: datetime
    status: AnalysisStatus
    step: str | None = None            # the running step, or the step that failed
    step_number: int | None = None     # 1-based position of `step`
    step_count: int
    error: str | None = None
    slot_count: int                    # sponsor slots that are not rejected
    draft_slots: int
    slots_value_eur: float             # pricing.offer_total over the same slots
    removable: bool                    # not analyzing, no published/reserved/sold slot

class ProductionUpdate(BaseModel):     # only the fields in model_fields_set are applied
    title: str | None = None
    type: ProductionType | None = None
    entity_id: int | None = None       # null clears it
    budget_eur: float | None = None    # null clears it; a number must be > 0
    cast: list[CastMemberInput] | None = None
    dismissed_cast: list[int] | None = None
```

`ProductionAnalyzeEvent` stays (the CLI and `run_analyze` use it); it leaves the HTTP API in Task 5.

- [ ] **Step 1:** Add the models above. `Production.run` has no default: every construction site (`services/productions.py::_production`, mocks) must set it; Task 2 does the service.
- [ ] **Step 2:** Write `contracts/mocks/productions.json`: three summaries, one per status (`analyzing` at `detect_opportunities`, `step_number` 2, `step_count` 8; `ready` with `slot_count` 6, `draft_slots` 6, `slots_value_eur` 120000; `failed` with `step` `detect_opportunities` and `error` "Gemini rate limit: try again in a minute"). Register it in `backend/tests/registry.py` as `"productions": (ProductionSummary, True)` and raise the fixture count in `test_mocks.py` from 29 to 30.
- [ ] **Step 3:** Update `contracts/mocks/production_analysis.json`: add `production.run` (`ready`, the 8 step names, no events), `production.type_source` `"user"`, `characters` `[{"name": "ANDA", "slots": 4}, {"name": "TUDOR", "slots": 1}]` only if the mock's slots carry those characters (count them from the mock's own `slots`; never invent), `cast_suggestions` `[]`. The existing assertions in `test_mocks.py` (covered 60000, 3 slots, 24.0 %) must still hold.
- [ ] **Step 4:** Commit: `Script runs: contract (#116)`. `pnpm types` runs in Task 6, after the routes exist.

### Task 2: Storage and the details read from the script

**Files:** Modify `backend/app/models/db.py`, `backend/app/services/productions.py`; Create `backend/tests/test_script_details.py`; Modify `backend/tests/test_productions_api.py` (service-level tests only here).

**Interfaces: Produces** (`services/productions.py`):

```python
def script_title(text: str, filename: str | None) -> str
def initial_type(text: str) -> tuple[ProductionType, TypeSource]
def default_entity_id(conn: sqlite3.Connection, org_id: int) -> int | None
def create_production(conn, org_id, *, title: str, type: ProductionType, budget_eur: float | None,
                      entity_id: int | None, cast: list[CastMemberInput], raw_text: str,
                      type_source: TypeSource = "user") -> int          # existing, two changes
def list_productions(conn: sqlite3.Connection, org_id: int) -> list[ProductionSummary]
def update_production(conn, org_id: int, production_id: int, update: ProductionUpdate) -> bool
    # True when the type or the cast changed (the caller re-runs). ValueError as create does.
def delete_production(conn, org_id: int, production_id: int) -> None
    # ProductionHeld when a slot is published, reserved or sold. Deletes its slots, then it.
class ProductionHeld(Exception): ...
def run_state(row: sqlite3.Row) -> ProductionRun
```

- [ ] **Step 1: DB columns.** Append to `ADDED_COLUMNS`: `("productions", "analysis_status", "TEXT NOT NULL DEFAULT 'ready'")`, `("productions", "analysis_events_json", "TEXT NOT NULL DEFAULT '[]'")`, `("productions", "analysis_error", "TEXT")`, `("productions", "analysis_started_at", "TEXT")`, `("productions", "type_source", "TEXT NOT NULL DEFAULT 'user'")`, `("productions", "cast_dismissed_json", "TEXT NOT NULL DEFAULT '[]'")`. Add the same six columns to the `CREATE TABLE productions` in `SCHEMA`.
- [ ] **Step 2: Tests for the details** in `test_script_details.py`, with `SCRIPT_A` and `SCRIPT_B` read from `tests/fixtures/scripts/`:

```python
def test_title_is_the_first_line_in_sentence_case_when_all_capitals():
    assert script_title(SCRIPT_A, "script_a.txt") == "Weekend la mare"

def test_a_mixed_case_first_line_is_kept_as_written():
    assert script_title(SCRIPT_B, "x.txt") == "100 DE LEI, 24 DE ORE — Episodul 4: „Drumul spre festival”"

def test_a_heading_or_a_page_number_first_gives_the_file_name():
    assert script_title("1. INT. ROOM - DAY\nHello.", "weekend_la_mare_v2.pdf") == "weekend la mare v2"
    assert script_title("12\n\n1. INT. ROOM - DAY\nHello.", "draft.pdf") == "draft"

def test_no_file_name_and_no_title_line():
    assert script_title("1. INT. ROOM - DAY\nHello.", None) == "Untitled script"

def test_a_screenplay_is_a_film_and_an_outline_waits_for_the_model():
    assert initial_type(SCRIPT_A) == ("film", "detected")
    assert initial_type(SCRIPT_B) == ("youtube_show", "pending")
```

- [ ] **Step 3: Implement `script_title`.** Take the first non-empty line of the text. It is the title when it has at least 3 letters, at most 120 characters and does not match `scenes.HEADING_RE`; a line that `str.isupper()` becomes `line[0] + line[1:].lower()`. Otherwise the file name's stem with `_` and `-` runs as one space and whitespace collapsed (the rule of `titleFromFileName` in `frontend/lib/script-intake.ts`); no file name gives `"Untitled script"`.
- [ ] **Step 4: Implement `initial_type`** with `scenes.split_by_headings(text)`: scenes found → `("film", "detected")`, none → `("youtube_show", "pending")` (Task 3's split step replaces a pending type). **`default_entity_id`**: the ID of the organization's only `production_company` entity, else None (the rule of `emptyIntake` today).
- [ ] **Step 5: `create_production`** stores `budget_eur or 0` and `type_source`, and gains `analyzing: bool = False`: only the upload route passes True (`analysis_status = 'analyzing'`, `analysis_started_at = now`). Every other caller (the command-line script, tests) keeps a `ready` row, so a production analyzed outside the app is never left `analyzing`.
- [ ] **Step 6: `run_state` and `_production`.** `run_state` builds `ProductionRun` from the row (`step_names=list(STEPS)`, imported inside the function to avoid the import cycle with `graphs.production`). A row stored as `ready` with `scenes_json IS NULL` was never analyzed: `run_state` reports it as `failed` with `error = NEVER_RAN` (`"Not analyzed yet: run the analysis"`, a constant in this module). This is derived on read, never stored, so a later analysis from the command line shows as `ready`. Test: `test_a_production_never_analyzed_reads_as_failed_until_it_has_scenes`. `_production` sets `run`, `type_source`, `budget_eur=None` when the stored budget is 0, and on each cast member `median_views_10` and `reach_uplift_percent = round((pricing.cast_reach_factor(views) - 1) * 100, 1)`.
- [ ] **Step 7: Tests then code for `list_productions`, `update_production`, `delete_production`** (in `test_productions_api.py`, service level): newest first and scoped to the org; `slot_count`/`draft_slots`/`slots_value_eur` ignore internal and rejected slots and use `pricing.offer_total`; `step` is the last event's step while `analyzing` or `failed`, `step_number` its 1-based index in `STEPS`; `removable` is False while analyzing or with a held slot. `update_production` applies only `model_fields_set`; setting `type` also sets `type_source = 'user'`; a blank title or a budget ≤ 0 raises `ValueError`; an unknown entity or cast creator raises `ValueError` and changes nothing; it returns True only when the stored type or cast actually differs. `delete_production` raises `ProductionHeld` when any slot is `published`, `reserved` or `sold`.
- [ ] **Step 8:** Commit: `Script details, summaries, update and delete (#116)`.

### Task 3: The background run

**Files:** Create `backend/app/services/analysis_runs.py`, `backend/tests/test_analysis_runs.py`; Modify `backend/app/graphs/production.py`, `backend/app/prompts/split_scenes.md`, `backend/tests/test_production_graph.py` (the split fakes gain the new field).

**Interfaces: Consumes** `run_analyze` (unchanged signature plus `refresh_approved`, Task 4), `STEPS`. **Produces:**

```python
# services/analysis_runs.py
RESTARTED = "The analysis stopped when the server restarted: run it again"

def claim(production_id: int) -> bool          # in-process, as indexing.claim
def release(production_id: int) -> None
def begin(conn: sqlite3.Connection, production_id: int) -> None
    # status analyzing, events [], error NULL, started_at now; commits
async def run_production(org_id: int, production_id: int, *, client: ModelClient | None,
                         strong: ModelClient | None, today: date, media_base: str,
                         refresh_approved: bool = False) -> None
    # The caller holds the claim; released here. Never raises.
def sweep_interrupted_runs(conn: sqlite3.Connection) -> int

# graphs/production.py
PARTIAL_MARK = "Saved, but"                    # _save_node builds its message from it
def is_partial(event: RunEvent) -> bool        # the last step's error after a save
```

- [ ] **Step 1: Outline type.** Add `production_type: ProductionType` to `SegmentHeadings` and one rule to `split_scenes.md`: "production_type: `film` for a film or series treatment, `youtube_show` for an episode outline of a show, challenge or vlog, `music_video` for a music video treatment." In `_split_node`, when the split used the model and the production's `type_source` is `pending`, write `type` and `type_source = 'detected'` to the row and use that type in the returned state. Changing this schema re-asks each cached outline split once; screenplays never call the model here.
- [ ] **Step 2: Tests** in `test_analysis_runs.py`, using `BatchFake` and `FakeClaude` as `test_production_analyze.py` does, driving `run_production` with `asyncio.run`:

```python
def test_a_run_saves_each_step_and_ends_ready(conn, org): ...
    # after the run: status "ready", 8 events all "done", error None, slots saved
def test_a_failed_step_ends_failed_with_the_reason(conn, org): ...
    # every batch raises LlmError → status "failed", error names it, last event status "error"
def test_a_partial_run_is_ready_with_a_warning(conn, org): ...
    # one batch fails → status "ready", error starts with PARTIAL_MARK, slots of other scenes saved
def test_two_runs_do_not_mix_their_events(conn, org): ...
    # asyncio.gather of two productions → each row has its own 8 events
def test_an_outline_gets_its_type_from_the_split(conn, org): ...
    # SCRIPT_B, split fake answers production_type "youtube_show" → type_source "detected"
def test_a_type_set_by_hand_is_not_replaced(conn, org): ...
def test_the_sweep_fails_what_a_restart_cut_off(conn, org): ...
    # analyzing → failed with RESTARTED; ready and failed rows are left as they are
def test_the_runner_releases_its_claim_even_when_it_fails(conn, org): ...
```

- [ ] **Step 3: Implement `run_production`.** Iterate `run_analyze(...)`; after each event upsert it by `step` into `analysis_events_json` on a connection of its own (`connect()`), one commit per event. At the end: `ready` (error None) after the final `done`; `ready` with `error = event.detail` when `is_partial(event)`; otherwise `failed` with the error event's detail. Wrap everything so an unexpected exception ends in `failed` with its message, and release the claim in `finally`.
- [ ] **Step 4: Implement `sweep_interrupted_runs`** (one UPDATE, see the test) and `PARTIAL_MARK`/`is_partial` in `graphs/production.py` (`_save_node` formats its `PartialAnalysis` message as `f"{PARTIAL_MARK} the safety check failed for scenes …"`, same words as today after the mark).
- [ ] **Step 5:** Commit: `Production analysis as a background run (#116)`.

### Task 4: Cast on results: characters, suggestions, approved slots

**Files:** Modify `backend/app/services/slots.py`, `backend/app/services/productions.py`, `backend/app/graphs/production.py`; Tests in `backend/tests/test_cast_conflicts.py`, `backend/tests/test_production_analyze.py`.

**Interfaces: Produces:**

```python
# services/slots.py
def save_analysis(conn, production_id, scenes, priced, failed_scenes=(), internal=None,
                  *, refresh_approved: bool = False) -> None
def slot_characters(slots: list[Slot]) -> list[CharacterSlots]      # most slots first, then name
# services/productions.py
def cast_suggestions(conn, org_id: int, row: sqlite3.Row,
                     characters: Sequence[str]) -> list[CastSuggestion]
# graphs/production.py: run_analyze(..., refresh_approved: bool = False), kept in ProductionState
```

- [ ] **Step 1: Tests.**

```python
def test_a_roster_creator_named_in_the_script_is_suggested_not_cast(conn, org): ...
    # raw_text mentions "Selly" → suggestions [Selly]; cast_json still []
def test_a_name_inside_another_word_is_not_a_match(conn, org): ...
    # creator "Ana", text "banana" → no suggestion
def test_a_name_that_is_a_character_carries_the_character(conn, org): ...
    # creator "Antonia", a slot with character "ANTONIA" → CastSuggestion(character="ANTONIA")
def test_cast_members_and_dismissed_creators_are_not_suggested(conn, org): ...
def test_a_non_roster_creator_is_never_suggested(conn, org): ...
def test_characters_are_counted_from_sponsor_slots(conn, org): ...
    # 4 ANDA, 1 TUDOR, 1 without character, internal slots ignored → [ANDA 4, TUDOR 1]
def test_a_cast_change_sends_a_changed_approved_slot_back_to_draft(conn, org): ...
    # approve the food slot, add a cast member with a paid rival deal, re-run with
    # refresh_approved=True → the slot is draft, has blocked_brands and the new price
def test_a_cast_change_leaves_a_published_slot_alone(conn, org): ...
def test_an_approved_slot_that_did_not_change_stays_approved(conn, org): ...
def test_a_price_set_by_hand_survives_a_cast_change(conn, org): ...
def test_a_type_change_reprices(conn, org): ...
    # film → youtube_show: value_eur == pricing.slot_price("youtube_show", level, views)
```

- [ ] **Step 2: `cast_suggestions`.** Roster creators of the org (`is_roster = 1`) whose name, folded with `orgs.fold`, appears in the folded script text between non-letter boundaries, minus the cast and `cast_dismissed_json`. `character` is the character whose `character_key` equals the folded name. Order by name.
- [ ] **Step 3: `refresh_approved`.** In `save_analysis`, with the flag, a slot with status `approved` is handled like an open slot (updated in place) and goes to `draft` when its `value_eur`, `suggested_brands_json` or `blocked_brands_json` changed; `published`, `reserved` and `sold` keep today's rule. `_save_node` passes `state["refresh_approved"]`.
- [ ] **Step 4: `get_analysis`** adds `characters=slot_characters(slots)`, `cast_suggestions=…` and a budget recovery whose `budget_eur` and `percent` are None when no budget is set (`covered_eur` and `approved_slots` as today).
- [ ] **Step 5:** Commit: `Cast on results: characters, suggestions, approved slots (#116)`.

### Task 5: Routes

**Files:** Modify `backend/app/api/productions.py`, `backend/app/main.py`; Tests `backend/tests/test_productions_api.py`, `backend/tests/test_production_analyze.py`.

| Route | Answer |
|---|---|
| `POST /api/productions` (multipart: `file`; optional `title`, `type`, `budget_eur`, `entity_id`, `cast`) | 201 `ProductionCreated`; the run starts after the response |
| `GET /api/productions` | `list[ProductionSummary]` |
| `GET /api/productions/{id}` | `ProductionAnalysis` (now with `production.run`) |
| `PATCH /api/productions/{id}` (`ProductionUpdate`) | `ProductionAnalysis`; 409 when `type` or `cast` is sent while analyzing; a type or cast change starts a run with `refresh_approved=True` |
| `POST /api/productions/{id}/analyze` | 202 `ProductionRun`; 409 while analyzing. No longer a stream |
| `DELETE /api/productions/{id}` | 204; 409 while analyzing or with a held slot ("A slot of this script is published, reserved or sold") |

- [ ] **Step 1: Tests** (TestClient runs background tasks before `client.post` returns, so a test sees the finished run; inject the fakes through `app.dependency_overrides[fast_llm]` and `[strong_llm]` as the analyze tests do today):

```python
def test_a_file_alone_creates_and_analyzes(client, conn, org, org_headers): ...
    # POST with only the file → 201; GET /api/productions → one row, status "ready",
    # title "Weekend la mare", type "film", type_source "detected", entity = the org's only
    # production company; GET /{id} → budget_eur None, budget_recovery.percent None
def test_the_list_is_scoped_to_the_organization(...): ...
def test_analyze_again_answers_202_and_runs(...): ...
def test_analyze_while_analyzing_is_409(...): ...      # begin() by hand, then POST
def test_patch_title_budget_and_entity_do_not_rerun(...): ...
def test_patch_cast_reruns_with_the_cast(...): ...     # paid rival deal → blocked_brands on the slot
def test_patch_type_or_cast_while_analyzing_is_409(...): ...
def test_patch_null_budget_clears_it_and_zero_is_422(...): ...
def test_delete_and_its_two_refusals(...): ...
def test_another_organizations_production_is_404_on_every_route(...): ...
```

Rewrite the stream assertions in `test_production_analyze.py` to read `GET /api/productions/{id}` after the POST; keep the tests that call `run_analyze` directly as they are.

- [ ] **Step 2: Implement.** `create_production` reads the file as today, then title = form title or `script_title(text, file.filename)`, type = form type (source `user`) or `initial_type(text)`, entity = form entity or `default_entity_id`, and starts the run: `claim`, `begin` is already done by the insert, `background.add_task(run_production, org.id, id, client=llm, strong=strong, today=creators_api.today(), media_base=str(request.base_url))`. A shared helper `_start(…)` does `claim` → 409 if refused → `begin` → `add_task`, used by analyze and PATCH. `form budget_eur` loses `gt=0` being required: optional, and > 0 when given.
- [ ] **Step 3:** `main.py` lifespan calls `sweep_interrupted_runs(conn)` next to `sweep_interrupted(conn)`.
- [ ] **Step 4:** Commit: `Productions API: background runs, list, update, delete (#116)`.

### Task 6: Generated types

- [ ] **Step 1:** From the repo root run `pnpm types`; commit `contracts/openapi.json` and `frontend/lib/types.ts` (never hand-edited): `Regenerate the contract (#116)`. The frontend does not typecheck again until Task 8 removes the intake; that is expected inside this branch.

### Task 7: Runs known everywhere: provider, sidebar, message

**Files:** Create `frontend/lib/script-runs.ts` (+ test), `frontend/lib/production-runs.tsx` (+ test), `frontend/components/production/RunNotice.tsx` (+ test); Modify `frontend/components/Sidebar.tsx` (+ test), `frontend/app/(console)/layout.tsx`.

**Interfaces: Produces:**

```ts
// lib/script-runs.ts
export type ProductionSummary = components["schemas"]["ProductionSummary"];
export const STEP_LABEL: Record<string, string>;   // the eight labels of the spec
export function stepText(step: string | null | undefined): string;   // label, else sse.stepLabel
export function rowText(p: ProductionSummary): string;               // the row's second line
export function finished(before: ProductionSummary[], after: ProductionSummary[]): ProductionSummary[];
// lib/production-runs.tsx
export function ProductionRunsProvider(props: { children: ReactNode }): JSX.Element;
export function useProductionRuns(): {
  productions: ProductionSummary[]; loaded: boolean; analyzing: boolean;
  notices: ProductionSummary[]; dismiss(id: number): void; refresh(): Promise<void>;
};
```

- [ ] **Step 1: Tests for `script-runs.ts`:** `rowText` gives `"Film, 6 slots to review, €120,000"` (ready, drafts), `"Film, 6 slots, €120,000"` (ready, no drafts), `"Splitting the script into scenes"` (analyzing; the step count is a separate element), `'Stopped at "Finding sponsor moments": Gemini rate limit: try again in a minute'` (failed), no type word while `type_source` is `pending`; `finished` returns only productions that were `analyzing` before and are `ready` or `failed` after. Euros through `formatEurWhole(toCents(…))` from `lib/production.ts`.
- [ ] **Step 2: Provider.** Client component. It must not call `usePathname()`: on a dynamic route the pathname is runtime data, and reading it at the layout's root would suspend the whole console (see the comment in `layout.tsx`). Fetches `GET /api/productions` on mount, on `refresh()` and when the tab becomes visible again; while any row is `analyzing` it polls every 2 s with the rules of `use-creator-polling.ts` (next poll only after the last settled, paused while the tab is hidden, wait doubling up to 30 s after a failure). Each fresh list is compared with the previous one through `finished`; results are appended to `notices`. A failed fetch keeps the last list. Tests with fake timers: polls only while analyzing; a run that turns ready produces one notice; a run already ready on first load produces none.
- [ ] **Step 3: `RunNotice`.** Fixed bottom-right, `role="status"`, one card per notice, newest on top, at most three. Ready: title `"{title} is ready"`, line `"{draft_slots} sponsor slots to review"`, link "Open" to `/script-to-sponsors/{id}`. Failed: `"{title} could not be analyzed"`, the error, link "See why" to the same page. A Dismiss button (`aria-label="Dismiss"`); opening or dismissing removes it; no auto-hide. Not shown for the production whose page is open.
- [ ] **Step 4: Sidebar.** `Sidebar` reads `useProductionRuns().analyzing` and passes `busyHref="/script-to-sponsors"` to `SidebarNav`, which renders a spinning `Loader2` (`motion-reduce:animate-none`, `role="img"`, `aria-label="A script is being analyzed"`) at the end of that item. The Suspense fallback (`<SidebarNav current={null} />`) stays without it.
- [ ] **Step 5: Layout.** Wrap the console layout's content in `ProductionRunsProvider` and render `<RunNotice />` once inside it, in its own `<Suspense fallback={null}>` (it reads the pathname to hide the message for the page that is open). The provider is a client component; the layout stays a server component.
- [ ] **Step 5b: Who calls `refresh()`.** Every action that starts or ends a run calls `useProductionRuns().refresh()` once its request has answered, so the sidebar and the list follow at once: the upload (Task 8), Retry and Remove (Task 8), "Run again" (Task 9), and a type or cast change (Tasks 9 and 10).
- [ ] **Step 6:** Commit: `Script runs in the sidebar and as a message (#116)`.

### Task 8: Upload page: drop and list

**Files:** Create `ScriptUpload.tsx`, `ScriptList.tsx`, `ScriptListLoader.tsx` (+ tests); Modify `ScriptDropzone.tsx` (+ test), `frontend/app/(console)/script-to-sponsors/page.tsx`, `frontend/lib/script-intake.ts` (+ test), `frontend/components/production/Page.test.tsx`; Delete the five intake files of the file map.

- [ ] **Step 1: `script-intake.ts`** keeps `MAX_SCRIPT_BYTES` and `checkScriptFile` only; delete the rest and their tests.
- [ ] **Step 2: `ScriptDropzone`** becomes stateless about the file: props `{ onFile(file: File): void; busy?: boolean }`. A valid drop or pick calls `onFile` at once; the zone never shows a "Replace / Remove" card and stays usable while other scripts analyze. A refused file shows the reason under it, as today. While `busy` the pill reads "Uploading…".
- [ ] **Step 3: `ScriptUpload`** (client): on `onFile`, `POST /api/productions` with a `FormData` holding only `file` (the `bodySerializer` pattern of the old intake), then `useProductionRuns().refresh()`. A failed upload shows `ErrorNote` with `briefErrorMessage(err)` under the zone; a ref guards against a double submit of the same drop. Under the zone, the hint of the spec.
- [ ] **Step 4: `ScriptList`** (client) renders `useProductionRuns().productions` under the heading "Your scripts"; before the provider has loaded it shows the server-fetched `initial` list from `ScriptListLoader` (`serverApi.GET("/api/productions")`, with `LoadError` on failure). Rows per the spec: analyzing (spinner, title, `rowText`, "step {n} of {count}", a 2 px progress line at `step_number / step_count`), ready (check, link to the results, time ago), failed (alert icon, `rowText` in the destructive colour, "Retry" → `POST …/analyze` then `refresh()`). Each ready or failed row has a "More" menu (existing `ui/dropdown-menu`) with "Remove", which opens the existing `ui/dialog` ("Remove {title}? Its slots are deleted too."); when `removable` is false the item is disabled with the reason "A slot of this script is published, reserved or sold". Empty list: "No scripts yet. Drop one above."
- [ ] **Step 5: Tests:** drop → one POST with only `file` → `refresh` called; refused file → no POST; rows for the three statuses from `contracts/mocks/productions.json`; Retry posts analyze; Remove asks first and is disabled when not removable; `Page.test.tsx` mocks `ScriptListLoader` instead of `ScriptIntakeLoader`.
- [ ] **Step 6:** `page.tsx`: the new sub-heading of the spec, `<ScriptUpload />`, then `<Suspense>` around `<ScriptListLoader />`. Run `pnpm --dir frontend typecheck` is **not** run by the agent (standing rule); make sure by reading that no import of a deleted file remains (`grep -r "ScriptIntake\|IntakeSkeleton\|script-intake" frontend --include=*.ts --include=*.tsx`).
- [ ] **Step 7:** Commit: `Script-to-Sponsors: drop a script, list of scripts (#116)`.

### Task 9: Results: running view, details, budget

**Files:** Create `RunningAnalysis.tsx`, `ProductionHeader.tsx`, `BudgetEditor.tsx` (+ tests); Modify `ProductionResults.tsx`, `BudgetRecoveryBar.tsx` (+ test), `frontend/lib/production.ts` (+ test).

- [ ] **Step 1: `budgetSentence`** in `lib/production.ts`: with `budget_eur === null` → `"€24,000 covered by 1 approved slot"`; otherwise today's sentence. Test both, plus `"€0 covered by 0 approved slots"`.
- [ ] **Step 2: `RunningAnalysis`** (client, props `{ production }`): the title, the line "Analyzing. You can leave this page: the results open here when it is done.", and the eight steps: `run.events` through the existing `RunProgress` look, steps not yet started greyed, in `run.step_names` order with `stepText`. It polls `GET /api/productions/{id}` every 2 s and calls `router.refresh()` when the status is no longer `analyzing`. When `failed`: the failed step in red with the reason and a "Run again" button (`POST …/analyze`).
- [ ] **Step 3: `ProductionResults`** branches on `production.run.status`: `analyzing` with no saved scenes, or `failed` with no saved scenes → `RunningAnalysis` only. `analyzing` with saved scenes (a re-run after a type or cast change) → the full results with a line "Updating prices and sponsors…" above the cast box and the slot review buttons, cast and type controls disabled, plus the same 2 s poll. `ready` with `run.error` → a warning line with the text and "Run again". `failed` with saved scenes → the results plus the error line and "Run again".
- [ ] **Step 4: `ProductionHeader`** (client): the title with a Rename button (inline input, Enter saves, Escape cancels); a type menu (Film, YouTube show, Music video; while `type_source` is `pending` the button reads "Type") and a "Made by {name}" menu listing the organization's own brands plus "No one" (button reads "Made by…" when empty); under them "Read from the script. Change either one if it is wrong; a different type reprices every slot." shown while `type_source` is not `user`. Every change is one `PATCH`, then `router.refresh()`; an error shows in an `ErrorNote`. Entities come from `GET /api/entities`, fetched by `ProductionResults` alongside the analysis.
- [ ] **Step 5: `BudgetRecoveryBar`** shows `budgetSentence`; with no budget: an "Add budget" button on the right, an empty bar and "Add the production budget to see what share the approved slots cover."; with one: "Edit budget". `BudgetEditor` is the inline number input (euros, > 0, Enter or Save; "Remove budget" when one is set) that PATCHes `budget_eur`.
- [ ] **Step 6: Tests:** header PATCHes the right field and refreshes; budget add, edit, remove; the three branches of `ProductionResults` (mock `serverApi`); `RunningAnalysis` polls and refreshes when ready.
- [ ] **Step 7:** Commit: `Results: running view, details and optional budget (#116)`.

### Task 10: Results: the cast box

**Files:** Create `CastBox.tsx`, `CastPicker.tsx` (+ tests); Modify `ProductionResults.tsx`, `SlotCard.tsx` (+ test where one exists).

- [ ] **Step 1: `CastPicker`** (client, props `{ label: string; roster: CreatorSummary[]; value: number | null; onPick(id: number | null): void; disabled?: boolean }`): a button showing the creator's avatar and name, or `label` when empty; opens a popup with a "Search the roster" input, the roster filtered by name (case and accents ignored), each option showing the name and "{median views} median views"; "Remove from cast" at the end when a value is set. Keyboard: arrows move, Enter picks, Escape closes and returns focus. Build it on the existing `ui/dropdown-menu` (base-ui Menu) if its popup accepts a text input without stealing typing; otherwise a plain listbox popover in this file. No new dependency.
- [ ] **Step 2: `CastBox`** (client, props `{ production, characters, suggestions, slots, roster, disabled }`): heading "Cast" with "Optional. The characters come from the script."; one row per character: the name, "{n} slots", a `CastPicker` with label `Choose who plays {name}`, and when cast: "{views} median views, slots +{reach_uplift_percent}%" (omit the uplift at 0). Cast members with no character follow as rows of their own. "Add a creator with no character" opens a picker. Each suggestion is a line "{name} is named in the script. Add to cast?" (with "as {character}" when it has one) and two buttons, "Add" and "Dismiss". Below: the explanation paragraph of the spec while the cast is empty; otherwise, when any sponsor slot has blocked brands, "{n} rival sponsors are now blocked by this cast's recent paid deals: {names}." (distinct `blocked_brands[].brand` over `slots`; a count, no money). Every change PATCHes the whole `cast` list (or `dismissed_cast`) and then `router.refresh()`; a creator can hold one row only.
- [ ] **Step 3: `SlotCard`:** the facts line adds "played by {name}" when a cast member's `character` equals the slot's character, compared trimmed and case-insensitively. `ProductionResults` passes the cast.
- [ ] **Step 4: Tests:** picking a creator PATCHes `cast` with `{creator_id, character}`; removing; adding one with no character; Add and Dismiss on a suggestion; the blocked summary counts distinct brands; controls disabled while analyzing; the picker filters and is keyboard-operable.
- [ ] **Step 5:** `ProductionResults` fetches the roster (`GET /api/creators?is_roster=true`) with the analysis and renders `CastBox` between the header and the budget bar. Commit: `Results: cast per character, on the results page (#116)`.

### Task 11: Real data, then the PR

- [ ] **Step 1:** Copy `D:\Hackstage\deal-os\data\deal_os.db` into a scratch folder and start the backend with `DATA_DIR` set to it (`data/cache` and `data/media` are not in the copy: also copy `data/cache/llm` so cached answers are reused and the Gemini quota of 20 requests a day is not spent). Start the frontend in its own window (an orphaned `next dev` breaks dynamic routes).
- [ ] **Step 2:** In the app, as Global Records Group, walk the acceptance criteria of the spec that say "in the app": drop `backend/tests/fixtures/scripts/script_a.txt`, go to the Deal Room while it runs, see the spinner and the message, open the results, set Theo Zeciu as ANDA and Selly as TUDOR, check the food delivery slot (Wolt with Affinity; Glovo, Bolt Food and Uber Eats blocked with Evidence), add a budget of 250000, approve a slot, change the type and back, remove one of the four old test uploads. Note what was seen, with a screenshot of each screen, in the PR description. Say plainly which criteria were only covered by tests that the agent did not run.
- [ ] **Step 3:** `gh pr create` with "Closes #116", the acceptance criteria ticked or marked "for the pipeline", the spec and plan files committed. Report the link and stop.


## Changes made during the build

- `Production` gained `dismissed_cast: list[int]` (Task 10): Dismiss sends the whole `dismissed_cast` list, so the page has to read the current one. Commit "Production lists its dismissed cast suggestions".
- `rowText` (Task 7) has a third form when only some slots are drafts: "Film, 6 slots, 2 to review, €120,000". The ready row's time is `timeAgo` in `lib/script-runs.ts`.
- `SlotRequestsProvider` takes `locked` (Task 9): while a re-run goes, every slot action and Publish to Vault are disabled from one place.
- `RunProgress` takes `waiting` and `label` (Task 9), so `RunningAnalysis` shows the steps not started yet, greyed, with the spec's labels.
- `CastPicker` is a plain listbox popover (Task 10): the base-ui menu's typeahead takes the typing from a search input.
