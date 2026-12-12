# Contact sheets and Layer 3, visual (issue #16) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (no reviewer subagents: the repo's pipeline reviews PRs). Steps use checkbox (`- [ ]`) syntax for tracking. Raul says when to start and which tasks to run.

## Context

Issue #16 (G5, backend lane, Phase 5 priority 2): for every TikTok post of the demo creators,
download the MP4, build a 3×3 contact sheet with a timestamp burned into each tile, and keep the
9 single frames as evidence. One Gemini Flash vision call per sheet writes Layer 3 sightings to
`brand_exposures` as `organic_visual` or `safety_risk`, never `paid_ad`. Done when AC-04's second
half holds: an organic competitor sighting within 90 days gives a Soft Warning in an offer, the
creator stays in the offer, and the warning opens the real frame.

What's true today (found while planning, on `origin/main` at 043433c):
- The cached Apify items have no video URL: `fetch_profile` runs with
  `shouldDownloadVideos: False` and `mediaUrls` is empty. Items carry `webVideoUrl`,
  `videoMeta.duration` and `isSlideshow` (slideshows have no MP4).
- ffmpeg, ffprobe, yt-dlp and Pillow are not installed on Raul's laptop.
- Offers need no new code. `severity.severity` already gives `organic_visual` from a competitor
  within `ORGANIC_WINDOW_DAYS = 90` a `soft_warning`. `graphs/inbound.audit_exposures` reads every
  exposure type, and `select_tier1` sets aside only `hard_block`.
- `creators.exposure_from_row` builds `evidence_frame_url = media_base + evidence_frame_path`.
  `api/media.py` serves any file under `data/media`.
- `pnpm data:push` ships `media/sheets` and `media/frames` but not `media/tiktok`
  (`scripts/data.mjs`), so the frames must live under `media/sheets`, and a rerun on the other
  laptop must not need the MP4.
- `brand_exposures` has a unique index on `(content_item_id, brand, detector)`: one row per brand
  per post per detector.
- `services/llm.call_llm` sends text only. Seven test fakes implement `ModelClient.generate`
  (conftest, test_audience, test_briefs_api ×3, test_inbound ×2, test_llm).
- `VisualDetection` in the shared `schemas.py` has no risk category, and its `tile_index` and
  `confidence` have no bounds. Brief exclusions are tags (`alcohol`, `gambling`, `crypto`, ...),
  and `severity.excluded_categories("alcohol")` gives `{beer, spirits, wine}`, not `alcohol`.
- Seven creators have TikTok posts in the DB (90 posts): Carla's Dreams, Costi Max, Erika Isac,
  INNA, MrBeast, Selly, Theo Zeciu.

**Files the executor writes first (Task 1):** this whole file goes to
`docs/superpowers/plans/2026-12-12-16-contact-sheets-layer3.md`, and Context + Design go to
`docs/superpowers/specs/2026-12-12-16-contact-sheets-layer3-design.md`.

**Goal:** `scripts/contact_sheets.py` turns every stored TikTok post into an MP4, a timestamped
3×3 sheet and 9 evidence frames, and writes validated Gemini vision sightings to the ledger as
`organic_visual` / `safety_risk` rows that point at their frame.

**Architecture:** `services/media.py` downloads the MP4 with yt-dlp, run as a subprocess.
`services/contact_sheet.py` probes, extracts and composes with ffmpeg, ffprobe and Pillow, and
writes a sidecar JSON, so a finished sheet never needs the MP4 again. `services/llm.call_vision_llm`
sends the sheet to Gemini. `services/detection.visual_exposures` (pure) maps the validated
findings to ledger rows. `services/ledger.detect_visual_creator` runs one creator end to end and
upserts and prunes `layer3_visual` rows.

**Tech Stack:** Python 3.11, `uv`, stdlib `subprocess`/`shutil`/`hashlib`/`base64`, Pillow,
yt-dlp (CLI via `python -m yt_dlp`), system ffmpeg/ffprobe, Gemini `generateContent` with
`inline_data`, pytest, ruff, pyright strict.

**Spec:** `docs/superpowers/specs/2026-12-12-16-contact-sheets-layer3-design.md` (the Design
section below).

---

## Design (→ spec file)

**Intent.** Logos and products seen on screen are the evidence that captions miss. A Soft
Warning has to open the real frame, so the brand team sees exactly what the model saw.

**Goals:** the 6 acceptance criteria of #16. **Non-goals:** Layer 2 / transcripts (#15), the Live
URL Analyzer, frontend Soft Warning badges (Dev 2), Instagram, YouTube Shorts frames.
**Anti-goals:** a `paid_ad` row from a frame; a Soft Warning whose frame doesn't open; a wrong
brand left in the ledger at the gate; any change to the shared `schemas.py` or the API contract.

**Approaches (Raul picked):**
- MP4 source: **yt-dlp** from `webVideoUrl` on the laptop. Rejected: an Apify re-run with
  `shouldDownloadVideos` (costs credits and makes new cached runs), and yt-dlp with an Apify
  fallback (more code for a 3-hour slot).
- ffmpeg: **system install** (`winget install Gyan.FFmpeg`), found on PATH with a clear error.
  Rejected: the `imageio-ffmpeg` wheel, which has no ffprobe.

**Design decisions (approved with the design; the ones marked "my call" were proposed by Claude):**
1. Files are keyed by the post's stable key, `tiktok-<external_id>` (`media.post_key`), never the
   row ID. MP4: `media/tiktok/<key>.mp4`. Sheet: `media/sheets/<key>.png`. Frames:
   `media/sheets/<key>/frame_<i>.jpg` (i = 0–8). Sidecar: `media/sheets/<key>/sheet.json` with
   `duration` and `times`. All paths are relative to `data/`, as `evidence_frame_path` stores them.
2. Frame `i` is at `(i + 0.5) / 9 × duration`. A tile label is `m:ss` of the whole seconds,
   white on a black box in the tile's top-left corner. Tiles are 360 px wide; the grid is 3×3,
   tile 0 top-left, row by row.
3. yt-dlp and ffmpeg run through one injectable `Runner`, so tests never spawn tools. A failed
   download or a slideshow is reported for that post and skipped.
4. Vision (my call): a new `VisionClient` protocol and `call_vision_llm`. It validates and
   retries once like `call_llm`, and caches under `llm` with the sheet's sha256 in the key, never
   its bytes. Existing fakes don't change.
5. The LLM schema (my call) is `VisualFindings{items: list[VisualFinding]}`, where `VisualFinding`
   subclasses `VisualDetection` with `tile_index` 0–8, `confidence` 0–1 and an optional
   `risk_category`. It lives in `services/detection.py`. The shared `schemas.py` isn't touched.
6. Mapping (my call):
   - Findings below 0.5 confidence are dropped.
   - `logo`, `product` or `text` → `organic_visual`, but only when the brand resolves to the
     org's catalog (by name or term, folded, or as one Layer 1 brand hit). Otherwise it goes in
     the report's unknown list.
   - `risk` → `safety_risk`. Category: the catalog category if the brand resolves, else
     `risk_category` (default `other`). The stored brand for an unnamed risk is the category in
     words (`Alcohol`).
   - One row per brand per post: `safety_risk` beats `organic_visual`, then the highest
     confidence, then the lowest tile.
   - An organic brand the same post already has as a Layer 1 `paid_ad` is skipped.
7. Severity (my call): `excluded_categories` also contains each tag itself, so a `safety_risk`
   with category `alcohol` matches the brief exclusion `alcohol`. The existing safety rule stays
   (≥ 0.8 → Hard Block). Competitor Hard Blocks still come only from paid signals.
8. Hand check (my call): `seed/visual_overrides.csv` (`external_id,brand,action,new_brand,notes`,
   action `drop` or `rename`) is applied on every run, so fixes survive reruns.

**Left to the builder:** the prompt's wording within the rules above, the font size, and the
report layout.

## Global Constraints

- Python runs through `uv run` from `backend/`. Add packages with `uv add` in `backend/`.
- pyright strict, ruff (line length 100), pytest: `pnpm check:be` must pass.
- Every external call is cached to disk under `data/cache/` (`cached(...)`). `DEMO_MODE=1`
  never downloads.
- Every LLM call returns Pydantic-validated JSON with one retry.
- Layer 3 never writes `exposure_type = 'paid_ad'`. Detector name: `layer3_visual`.
- No edits to `schemas.py`, `contracts/`, `frontend/`. No `pnpm types` change expected.
- Never present mock data as live: AC-04 is checked on real data, or reported as not reachable.
- No reviewer subagents, no `/code-review`; agents never merge.

## Review Focus

1. Re-running the script after `pnpm data:pull` on the other laptop, where there are sheets but
   no MP4s or ffmpeg, rewrites the same rows without downloading → Task 5,
   `test_rerun_uses_existing_sheet_without_video_or_tools`.
2. A slideshow or deleted TikTok (yt-dlp fails) is listed as failed, and the other posts still
   run → Task 5, `test_download_failure_is_reported_and_others_continue`.
3. The model returns `tile_index` 9 or confidence 1.4 → the validation retry fixes it, or the
   post fails, with no row written → Task 3, `test_vision_retries_on_out_of_range_tile`.
4. A post whose rerun finds no sightings anymore (prompt fix or override) leaves no stale
   `layer3_visual` row, and Layer 1 rows aren't touched → Task 5,
   `test_rerun_prunes_only_layer3_rows`.
5. A very short video (1 s) gives 9 distinct timestamps, all below the duration → Task 1,
   `test_frame_times_short_video`.

---

### Task 1: Contact sheet builder

**Files:**
- Create: `docs/superpowers/plans/2026-12-12-16-contact-sheets-layer3.md`, `docs/superpowers/specs/2026-12-12-16-contact-sheets-layer3-design.md`
- Create: `backend/app/services/contact_sheet.py`
- Modify: `backend/app/services/media.py` (add `post_key`, `Runner`, `run_tool`, `MediaToolError`; `frame_rel_path` uses `post_key`)
- Modify: `backend/pyproject.toml`, `backend/uv.lock` (`uv add pillow`)
- Test: `backend/tests/test_contact_sheet.py`

**Interfaces:**
- Produces (media.py): `post_key(platform: str, external_id: str) -> str` (current
  `frame_rel_path` sanitizing, e.g. `tiktok-123`); `Runner = Callable[[Sequence[str]],
  subprocess.CompletedProcess[bytes]]`; `run_tool(args: Sequence[str]) ->
  CompletedProcess[bytes]` (capture_output, check=False, timeout 300);
  `class MediaToolError(RuntimeError)`.
- Produces (contact_sheet.py): `TILES = 9`, `TILE_WIDTH = 360`;
  `frame_times(duration: float, n: int = TILES) -> list[float]`;
  `tile_label(seconds: float) -> str`;
  `tool_path(name: Literal["ffmpeg", "ffprobe"]) -> str` (raises
  `MediaToolError("ffmpeg not found on PATH: winget install Gyan.FFmpeg")`);
  `probe_duration(video: Path, run: Runner = run_tool) -> float`;
  `extract_frame(video: Path, at: float, out: Path, run: Runner = run_tool) -> None`;
  `compose_sheet(frames: Sequence[Path], times: Sequence[float], out: Path) -> None`;
  `sheet_rel_path(external_id: str) -> str`; `frame_rel_paths(external_id: str) -> list[str]`;
  `@dataclass(frozen=True) ContactSheet(sheet: str, frames: list[str], times: list[float])`;
  `load_contact_sheet(external_id: str) -> ContactSheet | None` (sidecar plus all 10 files
  present, else None);
  `make_contact_sheet(video: Path, external_id: str, run: Runner = run_tool) -> ContactSheet`.

- [ ] **Step 1: Branch and docs.** `git switch main && git pull && git switch -c be/16-contact-sheets-layer3`. Write this file and the spec (Context + Design), then commit both.
- [ ] **Step 2: `uv add pillow`** in `backend/`.
- [ ] **Step 3: Write failing tests**

```python
def test_frame_times_90s() -> None:
    assert frame_times(90) == [5, 15, 25, 35, 45, 55, 65, 75, 85]

def test_frame_times_short_video() -> None:
    t = frame_times(1.0)
    assert len(set(t)) == 9 and all(0 < x < 1.0 for x in t)

def test_tile_label() -> None:
    assert [tile_label(5.0), tile_label(85.9), tile_label(600)] == ["0:05", "1:25", "10:00"]

def test_probe_duration_parses_ffprobe(tmp_path) -> None:  # fake runner returns b"90.120000\n"
    assert probe_duration(tmp_path / "v.mp4", run=fake) == pytest.approx(90.12)
    # and the args start with tool_path("ffprobe") (monkeypatch shutil.which)

def test_probe_duration_bad_output_raises()  # returncode 1, or b"N/A" → MediaToolError

def test_tool_missing_raises_with_install_hint(monkeypatch)  # which → None; "winget" in str(err)

def test_extract_frame_args_and_missing_output_raises()  # args contain "-ss", "5.000", "-frames:v", "1"; no file written → MediaToolError

def test_compose_sheet_grid(tmp_path) -> None:
    # 9 solid-colour 720x1280 JPEGs → out PNG is 1080 x 1920 (3 × 360 wide, aspect kept);
    # pixel at the centre of tile 4 has tile 4's colour; pixel at (12, 12) of tile 0 is black (label box)

def test_make_contact_sheet_writes_files_and_sidecar(tmp_path, monkeypatch)  # DATA_DIR=tmp; fake runner writes a JPEG for each -frames:v call and answers ffprobe "90"; result.sheet == "media/sheets/tiktok-123.png", frames[4] == "media/sheets/tiktok-123/frame_4.jpg", times[0] == 5; load_contact_sheet("123") == result

def test_load_contact_sheet_missing_frame_is_none()  # delete frame_8.jpg → None
```

- [ ] **Step 4: Run** `uv run pytest tests/test_contact_sheet.py -v` → FAIL (module missing).
- [ ] **Step 5: Implement** media.py additions and contact_sheet.py. ffprobe args: `-v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 <video>`. ffmpeg args: `-y -v error -ss <t:.3f> -i <video> -frames:v 1 -q:v 2 <out>`. Label font: `ImageFont.load_default(size=28)`. Write frames into a temp dir, then move them into place, so a half-made sheet is never "existing". Write the sidecar last.
- [ ] **Step 6: Run** the tests plus `uv run pytest tests/test_media.py tests/test_ledger.py` → PASS (the `frame_rel_path` refactor kept its behaviour).
- [ ] **Step 7: Commit** "Contact sheet builder: frame times, ffmpeg frames, 3x3 Pillow grid (#16)".

### Task 2: MP4 download with yt-dlp

**Files:**
- Modify: `backend/app/services/media.py`, `backend/pyproject.toml`, `backend/uv.lock` (`uv add yt-dlp`)
- Test: `backend/tests/test_media.py`

**Interfaces:**
- Consumes: `post_key`, `Runner`, `run_tool` (Task 1).
- Produces: `video_rel_path(external_id: str) -> str` (`media/tiktok/tiktok-<id>.mp4`);
  `download_video(external_id: str, url: str, run: Runner = run_tool) -> Path | None`. It never
  raises, an existing file is returned without a call, and `demo_mode()` returns None.

- [ ] **Step 1: `uv add yt-dlp`.**
- [ ] **Step 2: Failing tests:** `test_download_video_runs_yt_dlp` (args start with `[sys.executable, "-m", "yt_dlp"]` and contain `"--no-playlist"`, `"-f"`, `"b[ext=mp4]/b"`, `"-o"` and the url; the fake writes the `-o` target; the returned path exists and is under `media/tiktok`); `test_download_video_existing_file_makes_no_call`; `test_download_video_failure_returns_none_and_leaves_no_file` (returncode 1); `test_download_video_demo_mode_returns_none`.
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement.** Download to `<final>.part.mp4` in the same folder, then `os.replace`. Catch `subprocess.TimeoutExpired` and `OSError` → None. **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** "Download TikTok MP4s with yt-dlp (#16)".

### Task 3: Vision call through the LLM wrapper

**Files:**
- Modify: `backend/app/services/llm.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_llm.py`

**Interfaces:**
- Produces: `class VisionClient(Protocol)` with `model_id` and
  `generate_vision(self, system: str, user: str, schema: dict[str, JsonValue], images: Sequence[bytes]) -> str`.
  `GeminiClient.generate_vision` sends one `{"inline_data": {"mime_type": "image/png", "data": <base64>}}`
  part per image, then the text part, and shares the request and parse code with `generate`.
  `vision_client_for(tier: Tier) -> VisionClient` (fast only).
  `call_vision_llm(prompt: str, user: str, images: Sequence[bytes], schema: type[M], tier: Tier = "fast", *, client: VisionClient | None = None, refresh: bool = False) -> M`.
  Its cache request = the `call_llm` fields plus `"images": [sha256 hex, ...]`.
- conftest: `NoLlm` also gets `generate_vision` (raises AssertionError), and `no_real_llm`
  patches `llm.vision_client_for`.

- [ ] **Step 1: Failing tests:**
  - `test_gemini_vision_body_has_inline_png` (httpx2 MockTransport captures the body: `parts[0].inline_data.mime_type == "image/png"`, base64 decodes to the bytes, `parts[1].text == user`)
  - `test_vision_cache_key_has_hash_not_bytes` (the cache file text has `hashlib.sha256(img).hexdigest()` and not the base64 of `img`; a second call with the same image makes no client call; a different image makes one)
  - `test_vision_retries_on_out_of_range_tile`: the fake first answers `{"items":[{"brand":"Pepsi","tile_index":9,"kind":"logo","description":"x","confidence":0.9}]}`, then a valid one, so there are 2 calls and the valid result is returned. Schema: `VisualFindings` from Task 4, or a local test model with `Field(ge=0, le=8)` if Task 4 isn't in yet.
  - `test_vision_twice_invalid_raises_validation_error`
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement:** factor `call_llm`'s validate and retry into a private helper that takes a `generate(user_text) -> str` callable, and use it from both. **Step 4: Run** `uv run pytest tests/test_llm.py tests/test_audience.py tests/test_inbound.py -q` → PASS.
- [ ] **Step 5: Commit** "Vision calls in the LLM wrapper, cached by image hash (#16)".

### Task 4: Layer 3 mapping, prompt, overrides and the exclusion tag

**Files:**
- Modify: `backend/app/services/detection.py`, `backend/app/services/severity.py`
- Create: `backend/app/prompts/contact_sheet_vision.md`, `backend/seed/visual_overrides.csv` (header only)
- Test: `backend/tests/test_detection.py`, `backend/tests/test_severity.py`

**Interfaces:**
- Consumes: `tile_label` (Task 1); `Brand`, `fold`, `find_brand_hits` (existing).
- Produces (detection.py):
  - `RiskCategory = Literal["alcohol", "gambling", "tobacco", "crypto", "explicit", "dangerous_driving", "other"]`
  - `class VisualFinding(VisualDetection)` with `tile_index: int = Field(ge=0, le=8)`, `confidence: float = Field(ge=0, le=1)`, `risk_category: RiskCategory | None = None`; `class VisualFindings(BaseModel): items: list[VisualFinding]`
  - `MIN_VISUAL_CONFIDENCE = 0.5`
  - `@dataclass(frozen=True) VisualOverride(external_id: str, brand: str, action: Literal["drop", "rename"], new_brand: str)`
  - `VISUAL_OVERRIDES_PATH = SEED_DIR / "visual_overrides.csv"`; `load_visual_overrides(path: Path = VISUAL_OVERRIDES_PATH) -> list[VisualOverride]` (a bad action raises `ValueError`)
  - `resolve_brand(name: str, brands: Sequence[Brand]) -> Brand | None`: a folded match against a brand name or any non-exclude term; else exactly one distinct brand in `find_brand_hits(name, brands)`; else None
  - `@dataclass(frozen=True) VisualExposure(brand: str, category: str, exposure_type: Literal["organic_visual", "safety_risk"], tile_index: int, timestamp_sec: int, frame_path: str, confidence: float, matched_text: str)`
  - `@dataclass VisualResult(exposures: list[VisualExposure], unknown: list[str])`
  - `visual_exposures(findings: Sequence[VisualFinding], brands: Sequence[Brand], times: Sequence[float], frames: Sequence[str], *, external_id: str, paid_brands: Collection[str] = (), overrides: Sequence[VisualOverride] = ()) -> VisualResult`, with the rules in Design 6. Overrides match on `external_id` and the folded model brand, before resolution. `matched_text = f"{description} [{kind}, tile {i}, {tile_label(t)}]"`. `timestamp_sec = int(times[i])`.
- severity.py: `excluded_categories` adds each tag's own key next to its group.
- Prompt (`load_prompt` uses `format_map`, so put no `{` in the file): from prep-pack
  "contact_sheet_vision.md", adjusted. Tiles 0–8, left to right and top to bottom, with the
  timestamp printed top-left. Return `{"items": [...]}`. `brand` is "" for a risk unless a brand
  is visible. `risk_category` comes from the RiskCategory list, only for `kind = risk`. Don't
  guess brands from colour alone. Never say whether a post is paid. The user text is
  `"TikTok post <external_id>. Tile timestamps: 0:05, 0:15, ..."`.

- [ ] **Step 1: Failing tests (test_detection.py)**, with brands from the `org_brands` seed helpers in test_ledger:
  - `test_visual_logo_is_organic_with_frame_and_timestamp`: Coca-Cola logo, tile 4, times from `frame_times(90)` → one `organic_visual`, `timestamp_sec == 45`, `frame_path == frames[4]`, category from the catalog
  - `test_visual_never_paid_ad`: every kind → `exposure_type in {"organic_visual", "safety_risk"}`
  - `test_visual_unknown_brand_reported_not_stored`
  - `test_visual_low_confidence_dropped` (0.49 dropped, 0.5 kept)
  - `test_visual_risk_without_brand_uses_category` (`brand == "Alcohol"`, `category == "alcohol"`)
  - `test_visual_risk_with_catalog_brand_uses_its_category` (Ursus → its catalog category, `safety_risk`)
  - `test_visual_one_row_per_brand_best_tile` (Pepsi at 0.7 on tile 2 and 0.9 on tile 6 → tile 6; a risk and a logo for one brand → `safety_risk`)
  - `test_visual_skips_brand_already_paid` (`paid_brands={"Coca-Cola"}`)
  - `test_visual_overrides_drop_and_rename`
  - `test_resolve_brand_variant_and_hit` ("coca cola zero" → Coca-Cola)
  - `test_visual_finding_rejects_tile_9_and_confidence_above_1`
  - `test_prompt_loads` (`load_prompt("contact_sheet_vision")` doesn't raise)
- [ ] **Step 2: Failing test (test_severity.py):** `test_exclusion_tag_matches_its_own_category`: `matching_exclusion("alcohol", ["alcohol"]) == "alcohol"`, and `"beer"` still matches. Also a `safety_risk` exposure with category `alcohol` and confidence 0.9, 10 days old, for an asking brand excluding `alcohol` → `hard_block`.
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement.** **Step 5: Run** `uv run pytest tests/test_detection.py tests/test_severity.py tests/test_inbound.py -q` → PASS.
- [ ] **Step 6: Commit** "Layer 3 mapping: visual findings to organic_visual and safety_risk rows (#16)".

### Task 5: Layer 3 in the ledger, and the offer's Soft Warning

**Files:**
- Modify: `backend/app/services/ledger.py`
- Test: `backend/tests/test_ledger.py`, `backend/tests/test_inbound.py`

**Interfaces:**
- Consumes: `download_video` (Task 2); `load_contact_sheet`, `make_contact_sheet`,
  `ContactSheet`, `frame_times`, `tile_label` (Task 1); `call_vision_llm`, `VisionClient`
  (Task 3); `VisualFindings`, `visual_exposures`, `load_visual_overrides`, `VisualOverride`
  (Task 4).
- Produces:
  - `VISUAL_DETECTOR = "layer3_visual"`
  - `@dataclass VisualRow(creator: str, brand: str, exposure_type: str, confidence: float, posted_at: str, url: str, timestamp_sec: int, frame: str, matched_text: str)`
  - `@dataclass VisualReport(creator: str, scanned: int = 0, sheets: int = 0, written: int = 0, removed: int = 0, rows: list[VisualRow], unknown: list[tuple[str, str]], failed: list[tuple[str, str]])`, where `unknown` is (url, brand) and `failed` is (url, reason)
  - `detect_visual_creator(conn: sqlite3.Connection, org_id: int, creator_id: int, *, brands: Sequence[Brand] | None = None, overrides: Sequence[VisualOverride] | None = None, client: VisionClient | None = None, run: Runner = run_tool, refresh: bool = False) -> VisualReport`

Flow for each dated TikTok post of the creator: `load_contact_sheet`, else `download_video`
(None → failed "video download failed") and then `make_contact_sheet` (`MediaToolError` → failed
with its message). Set `content_items.contact_sheet_path`. Call
`call_vision_llm("contact_sheet_vision", user, [sheet bytes], VisualFindings, client=client, refresh=refresh)`
(`LlmError` → failed, and the post's rows are left as they were). `paid_brands` are the post's
`layer1_text` brands. Upsert with `ON CONFLICT (content_item_id, brand, detector)`, setting
type, category, confidence, matched_text, timestamp_sec, evidence_frame_path (no COALESCE),
evidence_url = post url and posted_at. Prune this post's `layer3_visual` rows that weren't
kept. Commit per post. A creator outside the org raises `ValueError`.

- [ ] **Step 1: Failing tests (test_ledger.py)** with a fake `VisionClient` and a fake runner that writes JPEGs and answers ffprobe (or pre-made sheet files):
  - `test_visual_rows_written_with_frame_and_timestamp`: the row has `detector='layer3_visual'`, `exposure_type='organic_visual'`, `timestamp_sec=45`, `evidence_frame_path='media/sheets/tiktok-t1/frame_4.jpg'`, and `content_items.contact_sheet_path='media/sheets/tiktok-t1.png'`
  - `test_rerun_uses_existing_sheet_without_video_or_tools`: sheet files plus sidecar only, no MP4; the runner raises if called; rows written
  - `test_download_failure_is_reported_and_others_continue`
  - `test_rerun_prunes_only_layer3_rows`: a Layer 1 paid row on the same post survives; a sighting that disappears is removed
  - `test_llm_error_keeps_existing_rows_and_reports`
  - `test_youtube_and_undated_posts_skipped`
- [ ] **Step 2: Failing test (test_inbound.py)** `test_organic_competitor_frame_gives_soft_warning_and_creator_stays`: write a `layer3_visual` `organic_visual` Coca-Cola row (10 days old, `evidence_frame_path` = frame 4) through `detect_visual_creator` with fakes. `audit_exposures(..., PEPSI, TODAY, "http://x/")` gives `soft_warning`, and the finding's `exposure.evidence_frame_url == "http://x/media/sheets/tiktok-<id>/frame_4.jpg"`. `select_tier1` puts the creator in `picked`, not `blocked`. A 91-day-old sighting gives no finding.
- [ ] **Step 3: Run** → FAIL. **Step 4: Implement.** **Step 5: Run** `uv run pytest -q` → PASS.
- [ ] **Step 6: Commit** "Layer 3 in the ledger: contact sheets to organic_visual rows with frames (#16)".

### Task 6: `scripts/contact_sheets.py`

**Files:**
- Create: `backend/scripts/contact_sheets.py`
- Test: `backend/tests/test_contact_sheets_cli.py`

**Interfaces:**
- Consumes: `detect_visual_creator`, `VisualReport` (Task 5); `select_creators`,
  `get_org_by_slug`, `DEMO_ORG_NAME`, `org_brands`, `load_brand_terms`,
  `load_visual_overrides`; the structure of `scripts/detect.py` (UTF-8 stdout, `--org`,
  `names` = all roster and watchlist creators when empty).
- Produces: `main(argv: Sequence[str] | None = None) -> int`, with `--refresh` to ask the model
  again. Output:
  - per creator `"<name>: scanned N, sheets M, written W, removed R"`
  - `VISUAL` lines `creator | brand | type | conf | posted | m:ss | frame path | url`
  - `UNKNOWN BRANDS` lines `creator | brand | url`
  - `FAILED` lines `creator | url | reason`
  - a last line pointing at `seed/visual_overrides.csv` for fixes

- [ ] **Step 1: Failing tests:** `test_cli_prints_sections` (monkeypatch `detect_visual_creator` to return a report; capsys has "VISUAL", the frame path and "FAILED"); `test_cli_unknown_org_returns_2`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS, then `pnpm check:be` → green.
- [ ] **Step 5: Commit** "contact_sheets script: Layer 3 run and hand-check report (#16)".

### Task 7: Real run, hand check, AC-04 and the PR

- [ ] **Step 1:** `winget install Gyan.FFmpeg`, open a new shell, check that `ffmpeg -version` and `ffprobe -version` work.
- [ ] **Step 2:** From `backend/`, run `uv run python -m scripts.contact_sheets "Carla's Dreams" "Costi Max" "Erika Isac" INNA MrBeast Selly "Theo Zeciu"` (every creator with TikTok posts). Expected: one MP4 in `data/media/tiktok/`, one sheet and 9 frames for every non-slideshow post. Each FAILED line is either a slideshow or gets one retry.
- [ ] **Step 3: Hand check.** Open every sheet and check that each tile's timestamp is readable. For every VISUAL row, open its frame and confirm the brand. Add a `drop`/`rename` line to `seed/visual_overrides.csv` for each wrong one, rerun, and confirm the report is clean. Note the counts (checked / fixed) for the PR.
- [ ] **Step 4: AC-04 on real data.** Pick a VISUAL `organic_visual` row ≤ 90 days old whose brand is a competitor in a brief under `scripts/briefs/`. Run `uv run python -m scripts.run_brief scripts/briefs/<that brief>`. The offer must show that creator included with a `soft_warning` finding, and its `evidence_frame_url` must open the frame through `/media/...` with `pnpm dev` running. If no real sighting fits any brief, stop and tell Raul which brands were seen. Don't fake a row.
- [ ] **Step 5:** `pnpm check` green. `pnpm data:push` so Dev 2 gets the sheets and frames (MP4s stay local). Commit the overrides file.
- [ ] **Step 6:** Tick the issue's checklist. Run `gh pr create` with "Closes #16", the acceptance criteria ticked, and the hand-check counts. Run `gh pr checks --watch`, fix anything red, then stop. Don't merge.

## Acceptance criteria → tasks

| AC | Where |
|---|---|
| MP4, 3×3 sheet with readable timestamps, 9 frames kept for each demo TikTok | Tasks 1, 2, 5; real run Task 7 steps 2–3 |
| Unit test: frame i at (i + 0.5)/9 × duration (90 s → 5…85) | Task 1 `test_frame_times_90s` |
| One Gemini Flash vision call per sheet → validated `VisualDetection` items; tile_index → timestamp_sec + frame path | Tasks 3, 4, 5 |
| Visual-only → `organic_visual` / `safety_risk`, never `paid_ad` | Task 4 `test_visual_never_paid_ad`, Task 5 |
| AC-04 second half: Soft Warning in an offer, creator stays, real frame | Task 5 inbound test; Task 7 step 4 |
| Layer 3 exposures hand-checked, wrong brands fixed | Task 4 overrides, Task 6 report, Task 7 step 3 |

## Verification

- `uv run pytest -q` and `pnpm check` green.
- `uv run python -m scripts.contact_sheets ...` on real data: files under `data/media/tiktok`
  and `data/media/sheets`, and `layer3_visual` rows in `brand_exposures` with no `paid_ad`
  (`SELECT exposure_type, COUNT(*) FROM brand_exposures WHERE detector='layer3_visual' GROUP BY 1`).
- `scripts.run_brief` on a brief with a seen competitor shows a `soft_warning` whose frame URL
  opens in the browser.

## Changes made while building

- `probe_duration` also reads the stream types: yt-dlp returns a photo slideshow as its mp3
  soundtrack, which is now reported as "no video stream: a photo slideshow" instead of an
  ffmpeg error.
- A DEMO_MODE cache miss and an unreadable sheet are reported per post like an `LlmError`.
- A `risk` that names a brand outside the catalog is stored under its category in words, like
  an unnamed risk.
- MrBeast's TikTok posts belong to the `creator-check` org, not the demo org: the real run
  covers the demo org's 6 creators (60 posts).
- The Gemini key is on the free tier (20 requests per day for `gemini-3.6-flash`), so the full
  vision run needs a paid key or several days.
- Real run (demo org): 60 MP4s, 54 sheets with 9 frames each, 6 photo slideshows. 54 vision
  answers, 5 Layer 3 rows (2 alcohol and 1 dangerous-driving `safety_risk`, BMW and Kaufland
  `organic_visual`). Hand check: 5 rows checked against their frames, 0 fixed.
- No sighting fit the four test briefs, so `scripts/briefs/brief6_lidl.txt` was added (Raul's
  call): Kaufland, seen on Theo Zeciu's post 10 days ago, is a Lidl competitor. Offer 35 keeps
  Theo in Tier 1 with a `soft_warning` whose `evidence_frame_url` serves
  `media/sheets/tiktok-7714783613799124246/frame_8.jpg`.
