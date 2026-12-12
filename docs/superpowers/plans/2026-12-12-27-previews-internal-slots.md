# Previews and internal slots (issue #27) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** Any slot can get a watermarked "Concept preview" image of a brand's product placed in its scene (Subtle or Hero), generated with the brand's packshot as the reference and cached. A production's analysis also includes internal slots: the organization's own festivals, catalog tracks and cameo creators, each placed in a fitting scene by one Gemini Flash call.

**Architecture:** `services/images.py` builds the prompt, calls the Gemini image model with the packshot as the reference (the raw answer is cached under `data/cache/images`) and stamps the watermark with Pillow. `services/previews.py` owns the slot side: org scoping, the slot's own preview list (the second cache layer), the file under `data/media/previews/` and `preview_paths_json`. `services/internal_assets.py` (from #18) gains `place_internal_assets`, which #25's production graph calls after the scene safety step. Its slots are saved with `is_internal` and returned in `ProductionAnalysis.internal_slots`.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, Pillow (new), Gemini REST (`gemini-3.1-flash-image` for images, Gemini Flash through `call_llm` for placement), SQLite.

**Spec:** `docs/superpowers/specs/2026-12-12-27-previews-internal-slots-design.md` (the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-27-previews-internal-slots.md` (Task 1 copies this plan there).
**Branch / worktree:** stacked on #25, per Raul's decision. Once #25's branch exists (and contains #24 and #18): `git worktree add ../deal-os-27 -b be/27-previews-internal-slots <#25-branch>`. After the pipeline merges #25, run `git rebase --onto origin/main <#25-branch>`.

---

## Design (saved as the spec in Task 1)

### Context: what #27 is and why

#27 is the last backend piece of Phase 3 and Gate G3 ("1 preview"). A producer sees a sponsor's product placed in their scene before pitching it. That picture goes into the sponsor pitch, so it must always say it is a concept (feature-structure: previews are never published). Internal slots show the group's own inventory in the same script, such as its festival or a catalog track, next to the sponsor slots.

### Decisions (Raul, 2026-12-12)

1. **Stacked on #25.** #27 needs saved slots and the analyze run, so it branches from #25's branch and wires into #25's graph and analysis directly.
2. **Packshots live in `data/packshots/<brand-slug>.png`** and are shared through `pnpm data:push`. A brand with no packshot gets a **422** with a readable message. The model always gets the reference.
3. **Internal assets are matched to scenes by one Gemini Flash call per script**, through `call_llm` (validated, cached, one retry). The call returns `{asset_id, scene_number, reason}`.

### My calls (correct me)

- **Brand slug:** `re.sub(r"[\W_]+", "-", fold(brand)).strip("-")` (`fold` from `services/orgs.py`). "Coca-Cola" → `coca-cola` and "Banca Transilvania" → `banca-transilvania`.
- **Image call:** Gemini `generateContent` over REST on `GEMINI_IMAGE_MODEL` (default `gemini-3.1-flash-image`). The body has the prompt text plus the packshot as an `inlineData` PNG part, and `generationConfig.responseModalities: ["IMAGE"]`. The image comes back as the first `inlineData` part. It reuses `GEMINI_API_KEY`. The new env var is read with a default, so `.env.example` does not need it; I'll mention it to Dev 2 rather than edit a shared file.
- **Two cache layers.** (a) `cached("images", {model, prompt, packshot_sha256}, …)` stores the raw base64 answer, as the repo rule requires for every external call. (b) The slot's own `preview_paths_json`: the same slot, brand (folded) and variant whose file still exists is returned with no work at all. That is the AC's "served from the cache".
- **Preview storage format** (#18's `vault._previews` left this to #27): `preview_paths_json` holds `[{"brand", "variant", "path"}]`, where `path` is relative to the app's base, like `media/previews/slot-7-pepsi-hero.png`. `slot_from_row` gets a `media_base` parameter and builds `SlotPreview.image_url = media_base + path`. The ledger's `evidence_frame_url` works the same way. A file is overwritten only by a regeneration for the same key.
- **Prompt:** `prompts/placement_preview.md` is the prep-pack draft. `{scene_description}` is the scene text cut to 800 characters at a word boundary. `{characters}` is the slot's character plus the cast characters named in the scene, or "two young adults" when there are none. Faces are never identifiable.
- **Watermark:** "Concept preview", white text on a 60%-black band along the bottom-right, about 4% of the image height. It is stamped after generation and before the file is written. The cached raw image is never stamped twice.
- **Who can get a preview:** any sponsor slot of the org in any status except `rejected`. An internal slot gets **409** (it has no sponsor). A slot with `safety_flag` gets **409** (it is never offered). Another org's slot gets 404. The brand need not be in the sponsor catalog: the packshot is the gate.
- **Errors:** a demo-mode cache miss or a missing key → 503. An image-model failure, or no image in the answer → 502. Both carry the same readable `detail` as `llm_http_errors`.
- **Timing (AC-07):** `generate_preview` logs `preview slot=<id> brand=<b> variant=<v> took <s>s cached=<bool>` through the `app` logger. `scripts/preview_slot.py` prints the same line for the issue comment.
- **Internal assets:** `internal_assets.yaml` (from #18) gains the org's `music_sync` tracks and `cameo` creators next to its owned events. Raul gives the real names before Task 4 (plan, prep list: "a few music-catalog tracks, owned events and cameo-ready creators"). The placement call sees only safe scenes. After the model answers, a placement is dropped if its asset is unknown, its scene is not a safe scene, or its asset was already placed. At most one internal slot per (scene, kind) is kept.
- **Internal slots are saved** in `placement_slots` with `is_internal=1`, `internal_kind` set to the kind, `category` set to the kind, `value_eur = internal_asset_price(base_price_eur)`, `fit_reason` set to the model's reason, `integration_level`, `character` and `fit_score` null, and `status='draft'`. They are the group's own promotion, not revenue. They never enter `slots`, the Budget Recovery Bar, publishing, `query_vault` or sponsor matching. Owned events still reach Tier 2 through #18's `owned_events`, as today.
- **No shared files change.** `Slot`, `SlotPreview`, `PreviewRequest`, `ProductionAnalysis.internal_slots` and the DB columns exist already. `pnpm types` is run once at the end and is expected to produce no diff.

### Non-goals

Location photos as base images, and DOCX (feature-structure "not in this build"). The Pillow composite fallback (packshot pasted on an empty scene) stays a demo-risk fallback, not built here. Per-brand pitches that attach previews (#41/#44). The preview panel UI (#31).

### Acceptance criteria → tasks

| AC (issue #27) | Task |
|---|---|
| `POST /api/slots/{id}/preview` (brand, subtle/hero) returns an image URL that loads; the file is under `data/media/previews/`; its path is stored on the slot | 3, 6 |
| Every preview carries a visible "Concept preview" watermark stamped by Pillow after generation; a test checks the stamping function | 1, 3 |
| AC-07: a watermarked preview for an approved slot in under 20 s; duration logged in the issue | 6 |
| The brand's packshot is passed to the image model as the reference image | 2 |
| The same slot, brand and variant asked a second time is served from the cache | 2, 3 |
| Script A analysis includes internal slots from the org's `internal_assets.yaml`: a catalog track for scene 6 and the owned festival for scene 3, each `is_internal` | 4, 5, 6 |
| `pnpm check:be` passes | every task |

---

## Global Constraints

- Python only through `uv run` from `backend/`. Backend lane only. `schemas.py`, `contracts/` and `.env.example` are not touched. `contracts/openapi.json` and `frontend/lib/types.ts` change only through `pnpm types`.
- Every external call is cached under `data/cache/` (`images` for the image model, `llm` through `call_llm`). Tests inject fakes. The autouse `no_real_llm` fixture must also block the real image client (Task 2 adds that).
- No euro arithmetic outside `services/pricing.py`: internal slot prices come from `internal_asset_price`.
- Every DB read and write is scoped to the request's `org_id` (slot → production → `org_id`).
- Packshot and preview paths never escape their folders: the slug is `[a-z0-9-]` only.
- `pnpm check:be` green after every task; `pnpm check` before the PR.

## Review Focus

1. **A brand name with diacritics or punctuation** ("Ursus Cooler!", "Țuică") gives a safe slug and finds `data/packshots/ursus-cooler.png`. No path traversal. Test in Task 1 (`test_brand_slug_folds_and_strips`).
2. **The same slot asked as "pepsi" and then as "Pepsi"** is the same cached preview: one model call, one file. Test in Task 3 (`test_preview_cache_ignores_brand_case`).
3. **The preview file was deleted from disk but the slot still lists it.** It is regenerated rather than returning a dead URL. Test in Task 3 (`test_preview_regenerates_missing_file`).
4. **The model places an asset in scene 5 (unsafe), or the same festival in two scenes.** Neither survives. Test in Task 4 (`test_place_drops_unsafe_scene_and_repeats`).
5. **An org with no entry in `internal_assets.yaml`** gets no internal slots and no LLM call, and the analysis still completes. Test in Task 4 (`test_place_no_assets_no_call`).

---

### Task 1: Branch, docs, Pillow, watermark and packshot lookup

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-27-previews-internal-slots-design.md` (Design section), `docs/superpowers/plans/2026-12-12-27-previews-internal-slots.md` (this plan), `backend/app/services/images.py`, `backend/tests/test_images.py`
- Modify: `backend/pyproject.toml`, `backend/uv.lock` (`uv add pillow`)

**Interfaces:**
- Produces: `WATERMARK_TEXT = "Concept preview"`; `stamp_concept_preview(png: bytes) -> bytes` (PNG in, PNG out, same size); `brand_slug(brand: str) -> str`; `packshot_path(brand: str) -> Path | None` (`data_dir() / "packshots" / f"{brand_slug(brand)}.png"` if it is a file).

- [ ] **Step 1:** Create the worktree (see header), save the spec and plan files, run `uv add pillow` in `backend/`, and commit `Plan issue #27: previews and internal slots`.
- [ ] **Step 2: Write the failing tests** in `test_images.py`:
  - `test_stamp_keeps_size_and_marks_bottom_right`: a 1024×576 plain white PNG → the output has the same size; its bottom-right 30% × 8% region has dark pixels (band) and white text pixels; the top-left quarter is unchanged.
  - `test_stamp_is_png`: the output starts with `b"\x89PNG"`.
  - `test_brand_slug_folds_and_strips`: `brand_slug("Coca-Cola") == "coca-cola"`, `brand_slug("Ursus Cooler!") == "ursus-cooler"`, `brand_slug("Țuică") == "tuica"`, `brand_slug("../x") == "x"`.
  - `test_packshot_path_found_and_missing` (with `DATA_DIR` at `tmp_path`): an existing `packshots/pepsi.png` → the path; a missing brand → `None`.
- [ ] **Step 3:** Run `uv run pytest tests/test_images.py -v`. Expected: FAIL (module missing).
- [ ] **Step 4:** Implement the four names in `services/images.py`. The watermark uses `ImageDraw` and `ImageFont.load_default(size=...)` (Pillow ≥ 10.1), sized from the image height.
- [ ] **Step 5:** Run the tests, then `pnpm check:be`. Expected: PASS.
- [ ] **Step 6:** Commit `Concept-preview watermark and packshot lookup (#27)`.

### Task 2: Image client, prompt and cached generation

**Files:**
- Create: `backend/app/prompts/placement_preview.md`
- Modify: `backend/app/services/images.py`, `backend/tests/conftest.py`, `backend/tests/test_images.py`

**Interfaces:**
- Consumes: `cached`, `as_dict`, `as_list`, `as_str` (`services/cache.py`); `load_prompt` (`services/llm.py`); `LlmError`, `LlmConfigError`; `Scene` (`schemas.py`).
- Produces:
  - `class ImageClient(Protocol)`: `model_id: str` property; `generate_image(prompt: str, reference_png: bytes) -> bytes`.
  - `class GeminiImageClient(ImageClient)`, built as `(model_id: str, api_key: str | None, http: httpx2.Client | None = None)`. It raises `LlmConfigError` with no key and `LlmError("Gemini image: …")` on a non-200 answer or one with no image part.
  - `image_client() -> ImageClient` (`load_env()`, `GEMINI_IMAGE_MODEL` or `"gemini-3.1-flash-image"`).
  - `preview_prompt(scene: Scene, characters: list[str], variant: PreviewVariant) -> str`.
  - `generate_image_cached(prompt: str, packshot: bytes, client: ImageClient) -> bytes`. The cache namespace is `"images"` and the request is `{"model", "prompt", "packshot_sha256"}`. The stored value is the base64 string.

- [ ] **Step 1: Write `placement_preview.md`** from the prep-pack draft (`docs/plan/prep-pack.md`, "placement_preview.md"). The placeholders are `{scene_heading}`, `{scene_description}`, `{characters}` and `{placement}`. `{placement}` is the subtle or hero phrase given there, verbatim.
- [ ] **Step 2: Write the failing tests:**
  - `test_prompt_subtle_and_hero`: the scene 6 heading is in both prompts; the subtle prompt contains "in the background, on a table, partly out of focus"; the hero prompt contains "held by the main character, label readable, in focus"; a 2,000-character scene text is cut to ≤ 800 characters.
  - `test_gemini_image_sends_packshot_as_reference`: with an `httpx2.MockTransport`, the request body's user parts are `[{"text": prompt}, {"inlineData": {"mimeType": "image/png", "data": b64(packshot)}}]`, `generationConfig.responseModalities == ["IMAGE"]`, and the key is in the `x-goog-api-key` header only. The decoded `inlineData` from the answer is returned.
  - `test_gemini_image_no_image_part_raises` → `LlmError`; `test_gemini_image_missing_key_raises` → `LlmConfigError`.
  - `test_generate_image_cached_calls_once`: a counting fake client is called twice with the same prompt and packshot → one call and the same bytes. A different packshot → a second call.
- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4:** Implement the interfaces above. Extend conftest's autouse `no_real_llm` so that `images.image_client` raises if a test reaches it unpatched, and add a `use_image(fake)` helper fixture that mirrors `use_llm`.
- [ ] **Step 5:** Run the tests and `pnpm check:be`. Expected: PASS.
- [ ] **Step 6:** Commit `Gemini image client with the packshot as reference, cached (#27)`.

### Task 3: Preview service and `POST /api/slots/{id}/preview`

**Files:**
- Create: `backend/app/services/previews.py`, `backend/tests/test_previews.py`
- Modify: `backend/app/api/slots.py` (preview route only; #25 owns PATCH), `backend/app/services/vault.py` (`slot_from_row(row, media_base)`, `_previews`; update every caller from #18/#25), `backend/app/api/deps.py` (`image_http_errors`, or reuse `llm_http_errors` if its mapping fits)

**Interfaces:**
- Consumes: Task 1–2 functions. The scene text comes from the same source #25 uses for `ProductionAnalysis.scenes`. **Check #25's name for it first**, and reuse it.
- Produces:
  - `class PreviewError(Exception)`, with `status: int` (404, 409, 422).
  - `generate_preview(conn, org_id: int, slot_id: int, brand: str, variant: PreviewVariant, media_base: str, client: ImageClient) -> SlotPreview`.
  - Route: `POST /api/slots/{slot_id}/preview` (`CurrentOrg`, `Db`, `Request`, `image_client` dependency) → `SlotPreview`.

Flow: load the slot joined to its production with `org_id` (or 404). Then 409 if `is_internal`, `safety_flag` or `status == 'rejected'`. If an entry with the same folded brand and variant exists in `preview_paths_json` and its file exists, return it. Otherwise look up the packshot (or 422 "No packshot for <brand>: add data/packshots/<slug>.png"), build the prompt, call `generate_image_cached`, stamp the result, write `data/media/previews/slot-{id}-{slug}-{variant}.png`, replace or append the entry, `UPDATE` the row, and log the duration.

- [ ] **Step 1: Write the failing tests** (fake image client; a slot inserted for a Script A production):
  - `test_preview_writes_file_and_stores_path`: the response is `image_url == "http://testserver/media/previews/slot-<id>-pepsi-hero.png"`; `GET` on that URL returns 200 with PNG bytes; the slot's `preview_paths_json` has `{"brand": "Pepsi", "variant": "hero", "path": "media/previews/slot-<id>-pepsi-hero.png"}`; `GET /api/productions/{id}` lists it in the slot's `previews`.
  - `test_preview_is_stamped`: the saved file differs from the fake's raw PNG in the bottom-right band and has the same size.
  - `test_preview_second_call_served_from_cache`: the same body twice → one client call and the same URL.
  - `test_preview_cache_ignores_brand_case`: "pepsi" then "Pepsi" → one call.
  - `test_preview_regenerates_missing_file`: delete the file, ask again → a second call and the file exists.
  - `test_preview_subtle_and_hero_are_separate`: two calls, two files, two entries.
  - `test_preview_missing_packshot_422`, `test_preview_other_org_404`, `test_preview_internal_slot_409`, `test_preview_flagged_slot_409`, `test_preview_rejected_slot_409`.
  - `test_preview_model_failure_502`: the fake raises `LlmError` → 502, and nothing is stored.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement `services/previews.py`, the `vault.py` changes and the route.
- [ ] **Step 4:** Run the tests, `test_contract.py` and `pnpm check:be`. Expected: PASS.
- [ ] **Step 5:** Commit `POST /api/slots/{id}/preview: watermarked, cached, stored on the slot (#27)`.

### Task 4: Internal assets config and `place_internal_assets`

**Files:**
- Create: `backend/app/prompts/internal_placements.md`, `backend/tests/test_internal_placements.py`
- Modify: `backend/config/internal_assets.yaml`, `backend/app/services/internal_assets.py`, `backend/tests/test_internal_assets.py`

**Interfaces:**
- Consumes: `load_internal_assets`, `AssetEntry` (from #18); `call_llm`, `ModelClient`; `internal_asset_price`; `SceneAnalysis` or `Scene` (whichever #25's graph state holds).
- Produces:
  - `class InternalPlacement(BaseModel)`: `asset_id: str`, `scene_number: int`, `reason: str` (min length 1).
  - `class InternalPlacementList(BaseModel)`: `placements: list[InternalPlacement]`.
  - `@dataclass(frozen=True) class InternalSlotDraft`: `scene_number: int`, `scene_heading: str`, `asset: AssetEntry`, `reason: str`, `value_eur: float`.
  - `place_internal_assets(org_slug: str, scenes: list[Scene], *, client: ModelClient | None = None, path: Path | None = None) -> list[InternalSlotDraft]`. `scenes` holds safe scenes only (the caller filters). With no assets for the org, or no scenes, it returns `[]` without calling the model.

- [ ] **Step 1: Ask Raul** for 1–2 real catalog tracks (title and artist) and 1–2 cameo-ready roster creators for `global-records-group`, with base prices. Add them as `music_sync` and `cameo` entries next to the two owned events.
- [ ] **Step 2: Write `internal_placements.md`.** It is given the assets (id, kind, name, description) and the scenes (number, heading, text). The task is to place each asset in at most one scene where it fits naturally: music tracks in party, club or concert moments; owned events where characters plan or travel to a festival, a trip or a weekend; cameos where a famous face could appear in a crowd or public place. Leave an asset out rather than force it. The reason is one sentence in English. Return JSON only.
- [ ] **Step 3: Write the failing tests:**
  - `test_place_maps_model_answer`: a fake answers festival → 3 and track → 6 → two drafts with the shipped YAML's ids, scenes 3 and 6, and `value_eur == internal_asset_price(base)`.
  - `test_place_drops_unsafe_scene_and_repeats`: scene 5 is not in `scenes`; the fake places the track in 5 and the festival in 3 and again in 6 → only the festival in 3 survives.
  - `test_place_drops_unknown_asset` and `test_place_one_per_scene_and_kind`: two owned events both in scene 3 → the first one in file order is kept.
  - `test_place_no_assets_no_call`: an unknown org slug → `[]`, and the fake is never called.
  - `test_shipped_internal_assets_file_loads` (existing): it still passes with the new entries.
- [ ] **Step 4:** Run them. Expected: FAIL.
- [ ] **Step 5:** Implement. The user message is a JSON dump of assets and scenes (stable order, so the cache key is stable).
- [ ] **Step 6:** Run the tests and `pnpm check:be`. Expected: PASS.
- [ ] **Step 7:** Commit `Place the org's own assets in scenes with one Flash call (#27)`.

### Task 5: Internal slots in the production analysis

**Files:**
- Modify: `backend/app/graphs/production.py` (#25's graph), #25's slot save and analysis builder (expected in `backend/app/services/productions.py`), `backend/tests/test_production_graph.py`, `backend/tests/test_productions_api.py`

**Interfaces:**
- Consumes: `place_internal_assets`, `InternalSlotDraft` (Task 4); #25's graph state, save and read functions. **Read #25's code first and use its names.**
- Produces: a graph step `place_internal` after the scene safety step. It saves internal slots (see the Design for the column values). `ProductionAnalysis.internal_slots` holds the `is_internal` rows, and `slots` holds the rest.

- [ ] **Step 1: Write the failing tests** (fake LLM for both opportunity and placement calls, Script A fixture):
  - `test_analysis_includes_internal_slots`: `GET /api/productions/{id}` after analyze → `internal_slots` holds a `music_sync` slot in scene 6 and an `owned_event` slot in scene 3, both `is_internal` true with `value_eur > 0`. No slot in `slots` is internal.
  - `test_internal_slots_not_in_budget_recovery_or_publish`: approve an internal slot through PATCH, then publish → it is not in `published_slot_ids`, and `budget_recovery.covered_eur` is unchanged.
  - `test_internal_slots_skip_unsafe_scene`: the placement call's user text has no scene 5.
  - `test_reanalyze_does_not_duplicate_internal_slots`: analyzing twice leaves the same count (follow #25's re-analyze rule).
  - The SSE run emits a `place_internal` step event.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Check that #25's publish, budget recovery and #18's `query_vault` filter `is_internal = 0`, and add the filter where it is missing.
- [ ] **Step 4:** Run the tests and `pnpm check:be`. Expected: PASS.
- [ ] **Step 5:** Commit `Internal slots in the production analysis (#27)`.

### Task 6: CLI, real-data checks and the PR

**Files:**
- Create: `backend/scripts/preview_slot.py`
- Modify: the issue checklist (`gh issue edit 27`)

**Interfaces:**
- Consumes: `generate_preview`, `image_client`, `db.connect`.
- Produces: `uv run python -m scripts.preview_slot --org <slug> --slot <id> --brand <brand> --variant hero`. It prints the preview line with seconds and `cached=`, and exits 1 on `PreviewError` with its message. Follow `scripts/run_brief.py` for module style, UTF-8 stdout and the org lookup.

- [ ] **Step 1:** Write the CLI with one smoke test in `tests/test_preview_slot_cli.py` (fake client: exit 0 and the printed line contains `took` and `cached=False`).
- [ ] **Step 2: Real data.** Put at least 2 packshots in `data/packshots/` (Raul provides them; the Script A sponsors, e.g. a food delivery brand and a soft drink). Run `pnpm dev`, upload Script A for `global-records-group`, and analyze. Check: `internal_slots` has the catalog track in scene 6 and the festival in scene 3. If the model misses one, tune `internal_placements.md` and re-run with `refresh`.
- [ ] **Step 3: AC-07.** Approve a slot (PATCH), run `preview_slot` for Hero: it must report `took` < 20 s with `cached=False`. Run it again: `cached=True`, near 0 s. Open the URL in the browser: the image loads with the watermark visible. Post both lines in an issue comment (`gh issue comment 27`).
- [ ] **Step 4:** Run `pnpm types` (expect no diff) and `pnpm check`. Push, open `gh pr create` with "Closes #27", tick the ACs, then `gh pr checks --watch` until green. Do not merge.

---

## Verification (end to end)

- `pnpm check` green (ruff, pyright strict, pytest, contract).
- Script A analyzed live: the festival is in scene 3 and the catalog track in scene 6, each `is_internal`.
- One approved slot: a Hero preview in under 20 s, the watermark visible at its URL, the file in `data/media/previews/`, its path in `preview_paths_json`. The second request is instant (`cached=True`). The duration is posted on #27.

---

## Changes made during the build

- **`image_gen` dependency added in Task 2**, not Task 3, so the `use_image` test fixture has a dependency to override. The autouse `no_real_llm` fixture replaces `images.image_client` with a client that fails the test.
- **A deleted preview file is regenerated from `data/cache/images`.** The model is not asked again (`test_preview_regenerates_missing_file` asserts one model call, not two). The raw image is stamped again; a stamped image is never stamped twice.
- **`media_base` is a required argument** of `slot_from_row`, `production_slots`, `get_analysis`, `get_slot`, `update_slot`, `query_vault`, `list_vault` and `run_analyze`. Every route passes `str(request.base_url)`.
- **The `place_internal` step runs after `generate_rewrites` (#26)**, before `save_slots`, so sponsor and internal slots are saved in one transaction. `save_analysis` keeps, updates or inserts internal slots by the same rules as sponsor slots, keyed by scene and kind. If the placement call fails (LLM error or a demo-mode cache miss), the step's detail says `internal slots skipped: …`, the sponsor slots are still saved, and the internal slots of an earlier analysis are kept.
- **Rebased onto main after #25 and #26 merged.** The branch was pushed before the rebase, so the rebased branch is pushed under a new name (`be/27-previews`) rather than force-pushed.
- **Internal slots are kept out of `list_vault`** as well as `query_vault` and publishing.
- **The contract test case for the preview route** is now a real-route case (404 for an unknown slot). The fake-backed tests are in `test_previews.py`.
- **`internal_assets.yaml` has placeholder entries** for one catalog track and one cameo (Raul's call). Replace them with real ones before the demo.
- **Live check, Script A for `global-records-group`** (production 4, 2026-12-12): `place_internal` placed 3 internal slots in 30.6 s for the whole analysis. They were Beach, Please! in scene 3, the placeholder track in scene 6 and the placeholder cameo in scene 6.
