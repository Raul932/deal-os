# Live URL Analyzer endpoint (issue #40) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules win over the skill: no reviewer subagents, no merge (CLAUDE.md, Rules).

**Goal:** Replace the mock `POST /api/analyze-url` with a real run. A YouTube video gets metadata, transcript, Layer 1 and Layer 2 in under 10 s. A TikTok video gets a single-post Apify run, a contact sheet and Layer 3, all streamed as SSE. The ledger is written only when the post belongs to a roster creator of the org.

**Architecture:** Two small LangGraph graphs, one per platform, built from `step()` and run by `stream_events` (`graphs/events.py`), like `/briefs/run`. Detection is not reimplemented. The per-post pieces of the ingestion layers (`services/detection.py`, `services/ledger.py`) are made public, and both ingestion and the analyzer call them. Each result is stored in a new `url_analyses` table, so `UrlAnalysis.id` is real.

**Tech Stack:** Python 3.11, `uv`, FastAPI SSE (`fastapi.sse`), LangGraph, Pydantic v2, SQLite, `httpx2` (`MockTransport` in tests), pytest, pyright strict, ruff.

**Spec:** `docs/superpowers/specs/2026-12-12-40-live-url-analyzer-design.md` (Part 1 below, committed in Task 0)

---

# Part 1: Design (becomes the spec file)

## Context

Issue #40 (P5, priority 4, H17–H20, Dev 1) turns the Live URL Analyzer stub into the real thing. You paste one post URL and watch the evidence come back. Acceptance criteria:
- **AC-12:** an uncached YouTube URL returns metadata, transcript and the Layer 1 and Layer 2 detections in under 10 s. The duration is logged in the issue.
- A TikTok URL streams progress over SSE and ends with the contact sheet and the Layer 3 detections.
- A URL that is neither YouTube nor TikTok gets a 4xx with a message.
- The endpoint uses the same detection functions as ingestion. There is no second implementation.

What's true today (found while planning):
- **The route is a stub:** `api/analyze_url.py` replays `contracts/mocks/events_analyze_url.json` through `mock_events`. It takes no `X-Org-Id`. No frontend code calls it yet (only `frontend/lib/types.ts` mentions it).
- **The contract:**
  - `AnalyzeUrlRequest{url}` → SSE of `AnalyzeUrlEvent` (a `RunEvent` plus `result: UrlAnalysis | None`).
  - `UrlAnalysis` = `id, url, platform, title, transcript[TranscriptChunk], contact_sheet_url, audio_mentions[AudioMention], visual_detections[VisualDetection], exposures[Exposure]`.
  - `Exposure` needs a `creator_id` and a `posted_at`.
- **Layer 1:** `detection.detect_post(text, is_sponsored, brands, disclosures)` and `post_text(...)` are pure. The writer is the loop body of `ledger.detect_creator`.
- **Layer 2:**
  - `detection.match_chunks`, `verify_audio` and `best_per_brand` are pure.
  - `transcripts.get_transcript` and `chunk_transcript` fetch and split.
  - `ledger.write_audio_mentions` writes. `ledger._detect_audio_video` chains them for ingestion.
- **Layer 3 exists only on `be/16-contact-sheets-layer3` (#16, unmerged, no PR yet):**
  - `services/contact_sheet.py`: `load_contact_sheet`, `make_contact_sheet`.
  - `media.download_video(external_id, url, run)`.
  - `llm.call_vision_llm`, `detection.visual_exposures`, `VisualFindings`, `load_visual_overrides`.
  - `ledger.detect_visual_creator`, whose loop body holds `_sheet_for` plus the vision call plus the upsert.
- **YouTube:** `YouTubeClient` has no single-video method. `videos.list?part=snippet,statistics&id=` costs 1 unit, is cached, and its `snippet.channelId` identifies the creator.
- **TikTok:** `tiktok_apify` only runs the profile actor.
- **Roster lookup:** `creators.youtube_channel_id` and `creators.tiktok_handle`, scoped by `org_id`.
- **SSE pattern:**
  - `graphs/events.step()` and `stream_events()` give running, done and error events, a fixed 60 s timeout and cancellation.
  - `api/briefs.py` is the model route. `creators.EXPOSURE_SELECT` and `exposure_from_row` map ledger rows to `Exposure`.
- **Gemini free tier:** 20 requests a day per model. Each uncached YouTube URL with a brand in its speech costs one fast-tier call; each uncached TikTok costs one vision call.

## Design

**Intent.** A live, on-stage proof that the evidence engine works on any post. A roster creator's new post also reaches the Deal Room.

**Goals:** the four acceptance criteria above.

**Non-goals:**
- the drawer UI (Dev 2)
- Instagram
- Whisper for URLs without captions (it can't fit in 10 s)
- a GET for past analyses
- comment analysis (Proof, a later issue)

**Anti-goals:**
- a second copy of any detection rule
- ledger rows for a creator outside the roster, or outside the org
- a stream that hangs or ends without a final `done` or `error`
- an API key or Apify token in an event, a log or the cache key

**Approaches** (Raul's picks)
- **Ledger: write only for roster posts (Raul).** Rejected: never writing (a roster creator's new post would not reach the Deal Room) and writing for any URL (placeholder creators would pollute the roster).
- **Run: LangGraph steps on `stream_events` (Raul).** Rejected: a hand-written async generator, which would duplicate the timeout and error handling.

**URL parsing (4xx).**
- `parse_post_url` accepts these YouTube forms:
  - `youtube.com/watch?v=ID`, `youtu.be/ID`, `/shorts/ID`, `/live/ID`, `/embed/ID`
  - hosts `www.`, `m.` and `music.`
  - any extra query, such as `&t=42s`
- It accepts these TikTok forms:
  - `tiktok.com/@handle/video/ID`, `www.` and `m.`
  - short links `vm.tiktok.com/X` and `vt.tiktok.com/X`; the handle and ID come from Apify
- Anything else, including a channel or profile page without a video, gets **422** `"Paste a YouTube or TikTok video link"`. The check runs in a dependency, so the error comes back before any SSE starts.

**Route.**
- `POST /api/analyze-url` now takes `X-Org-Id` (`CurrentOrg`).
- Events are the graph's `RunEvent`s re-typed as `AnalyzeUrlEvent`.
- When the `save_analysis` step is `done`, its event carries `result_id` and `result` (the stored `UrlAnalysis`).
- On finish, the route logs `analyze-url <platform> <id> <seconds>`.

**YouTube graph** (run timeout 30 s):
1. `fetch_metadata` ‖ `fetch_transcript` run in parallel.
   - `fetch_metadata` calls `YouTubeClient.video(id)` to get the post and `channel_id`. A missing video is an error event: "Video not found or private".
   - `fetch_transcript` calls `get_transcript(id, demo=False)`. No captions or blocked is *not* an error: the transcript is `[]` and the detail says why.
2. `detect_text`: `detect_post(post_text(title, description, []), False, brands, disclosures)`.
3. `detect_audio_mentions`: `audio_hits(title, chunks, brands, client=...)`. Zero model calls when no chunk names a brand.
4. `save_analysis`.

**TikTok graph** (run timeout 360 s):
1. `fetch_metadata`: `tiktok_apify.fetch_post(url)`, which returns the post and the author handle. Missing `APIFY_TOKEN` or no item is an error event.
2. `detect_text`: Layer 1 with Apify's `isSponsored`.
3. `build_contact_sheet`: `sheet_for(external_id, url, run)`, which reuses a finished sheet.
4. `detect_visual_brands`: `find_visual(...)`, with Layer 1's brands as `paid_brands`.
5. `save_analysis`.

**Roster and ledger** (`save_analysis`):
- **Roster lookup.** A YouTube `channel_id` is matched against `creators.youtube_channel_id`. A TikTok handle is compared casefolded, with any `@` removed, against `creators.tiktok_handle`. Both are scoped to the org's `is_roster = 1` creators.
- **Roster hit:**
  - `upsert_content_items` stores the post.
  - The same per-post writers as ingestion write the ledger: `detect_text_post`, `write_audio_mentions` and `replace_chunks` (YouTube), `write_visual` (TikTok).
  - `exposures` are that post's ledger rows (`EXPOSURE_SELECT … WHERE b.content_item_id = ?`).
  - A post with no `posted_at` writes no ledger rows, because that would prune the post's existing rows. The analysis is still returned (same rule as `_detect_audio_video`).
- **Otherwise:** nothing is written to `content_items` or `brand_exposures`, and `exposures = []`.
- **Either way:** a `url_analyses` row stores the `UrlAnalysis` JSON, and its id is `UrlAnalysis.id`.

**Contract (shared files; tell Marcu).**
- `TextDetection{brand, category, matched_text, confidence}`.
- `UrlAnalysis.text_detections: list[TextDetection] = []`, because Layer 1 hits on a non-roster post have no other place to go.
- `contracts/mocks/events_analyze_url.json` gets a `detect_text` step and an example `text_detections`.
- `pnpm types` regenerates `contracts/openapi.json` and `frontend/lib/types.ts`.

**Response fields:**
- `transcript`: the 30 s chunks as `TranscriptChunk(start_sec, text)`.
- `audio_mentions`: from the `AudioHit`s.
- `visual_detections`: the model's findings at or above `MIN_VISUAL_CONFIDENCE`, after overrides, as `VisualDetection`.
- `contact_sheet_url`: `str(request.base_url) + sheet path`.

**Left to the builder:** private helper names, the exact detail strings (apart from the ones fixed above), and the exact item fields of the Apify post actor (taken from a real run in Task 4).

---

# Part 2: Implementation plan (becomes the plan file)

## Global Constraints

- Python only through `uv run` from `backend/`; pyright strict, ruff (line 100), pytest. `pnpm check` before the PR.
- Branch `be/40-live-url-analyzer` **from `be/16-contact-sheets-layer3`**. Once #16 is merged: `git rebase --onto origin/main be/16-contact-sheets-layer3`.
- Every external call is cached (`cache.cached`), and secrets are added only at send time. Never `search.list` (`tests/test_no_search_list.py`).
- 4xx message, exactly: `Paste a YouTube or TikTok video link`.
- Run timeouts: `YOUTUBE_RUN_TIMEOUT_S = 30`, `TIKTOK_RUN_TIMEOUT_S = 360`.
- Step names, exactly: `fetch_metadata`, `fetch_transcript`, `detect_text`, `detect_audio_mentions`, `build_contact_sheet`, `detect_visual_brands`, `save_analysis`.
- Apify post actor: `clockworks~tiktok-scraper`, with input `{"postURLs": [url], "resultsPerPage": 1, "shouldDownloadVideos": false, "shouldDownloadCovers": false}` and cache namespace `apify_tiktok`.
- Shared files touched: `backend/app/models/schemas.py`, `contracts/mocks/events_analyze_url.json`. Raul tells Marcu. The generated files come from `pnpm types`.
- Commit by path; end messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never merge, never force-push, never `--no-verify`.

## Review Focus

1. `https://youtu.be/ID?t=42`, `youtube.com/shorts/ID` and `m.youtube.com/watch?v=ID&list=…` all give the same video ID. Tested in Task 1.
2. A channel or profile link (`youtube.com/@x`, `tiktok.com/@x`) gets 422 before any stream starts, not an error event. Tested in Tasks 1 and 7.
3. A YouTube video with captions off still finishes: transcript `[]`, no model call, final event with result. Tested in Task 6.
4. Analyzing the same roster post twice gives no duplicate ledger rows. There are two `url_analyses` rows. Tested in Task 5.
5. A roster post with no `posted_at` leaves the existing ledger rows untouched and still returns the analysis. Tested in Task 5.

## File structure

| File | Responsibility |
|---|---|
| `backend/app/services/post_url.py` (create) | `PostUrl`, `parse_post_url` |
| `backend/app/models/schemas.py` (modify) | `TextDetection`, `UrlAnalysis.text_detections` |
| `backend/app/models/db.py` (modify) | `url_analyses` table |
| `contracts/mocks/events_analyze_url.json` (modify) | `detect_text` step, `text_detections` |
| `backend/app/services/detection.py` (modify) | `audio_hits` |
| `backend/app/services/ledger.py` (modify) | `detect_text_post`, `sheet_for`, `find_visual`, `write_visual`, all extracted from the creator loops |
| `backend/app/services/youtube.py` (modify) | `VideoMeta`, `YouTubeClient.video` |
| `backend/app/services/tiktok_apify.py` (modify) | `POST_ACTOR`, `TikTokPost`, `fetch_post` |
| `backend/app/graphs/events.py` (modify) | `stream_events(..., timeout_s=RUN_TIMEOUT_S)` |
| `backend/app/services/url_analysis.py` (create) | roster lookup, roster ledger writes, `save_analysis` and `load_analysis` |
| `backend/app/graphs/url_analysis.py` (create) | `AnalyzeDeps`, two graphs, `run_url_analysis` |
| `backend/app/api/deps.py` (modify) | `analyze_deps()` |
| `backend/app/api/analyze_url.py` (rewrite) | `post_url` dependency, route, final event, duration log |
| `backend/tests/conftest.py` (modify) | override `analyze_deps` so no test reaches a real service |
| tests: `test_post_url.py`, `test_url_analysis.py`, `test_url_analysis_graph.py`, `test_analyze_url_api.py`; extend `test_youtube.py`, `test_tiktok_apify.py`, `test_detection_audio.py`, `test_ledger.py`, `test_sse.py`; fixtures `tests/fixtures/apify/tiktok_post.json`, `tests/fixtures/youtube/video.json` | |

---

### Task 0: Branch and commit the spec and the plan

- [ ] `git fetch && git switch -c be/40-live-url-analyzer origin/be/16-contact-sheets-layer3`. If #16 is not on the remote, use the local `be/16-contact-sheets-layer3`: `git -C D:\Hackstage\deal-os-16 log -1`.
- [ ] Write `docs/superpowers/specs/2026-12-12-40-live-url-analyzer-design.md` (Part 1) and `docs/superpowers/plans/2026-12-12-40-live-url-analyzer.md` (this whole file).
- [ ] Commit both by path: `Spec and plan: Live URL Analyzer (#40)`.

### Task 1: URL parsing (AC: 4xx)

**Files:** Create `backend/app/services/post_url.py`, `backend/tests/test_post_url.py`

**Interfaces — Produces:**
- `@dataclass(frozen=True) class PostUrl: platform: Platform; url: str; video_id: str | None; handle: str | None`. `url` is the canonical form: `https://www.youtube.com/watch?v=ID` for YouTube, the input stripped for TikTok.
- `class UnsupportedUrlError(ValueError)`.
- `parse_post_url(raw: str) -> PostUrl`, which raises `UnsupportedUrlError("Paste a YouTube or TikTok video link")`.

- [ ] **Test** `test_youtube_forms_give_one_id`. Each of these gives `platform == "youtube"` and `video_id == "dQw4w9WgXcQ"`:
  - `https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s`
  - `https://youtu.be/dQw4w9WgXcQ?t=42`
  - `https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=PL1`
  - `https://youtube.com/shorts/dQw4w9WgXcQ`
  - `https://www.youtube.com/live/dQw4w9WgXcQ`
  - `youtube.com/watch?v=dQw4w9WgXcQ` (no scheme)
- [ ] **Test** `test_tiktok_forms`:
  - `https://www.tiktok.com/@Mara.Stan/video/7312345678901234567?lang=ro` gives `handle == "mara.stan"` and `video_id == "7312345678901234567"`.
  - `https://vm.tiktok.com/ZMabc123/` gives `platform == "tiktok"`, `video_id is None` and `handle is None`.
- [ ] **Test** `test_rejects_non_video_links`, parametrized over:
  - `https://www.youtube.com/@mkbhd`
  - `https://www.tiktok.com/@mara.stan`
  - `https://www.instagram.com/p/abc/`
  - `https://evil.com/watch?v=dQw4w9WgXcQ`
  - `https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ`
  - `not a url`
  - `""`
  
  Each raises `UnsupportedUrlError` with the exact message. The host is compared exactly (allow-list), never with `endswith` on a bare domain without the dot.
- [ ] Run `uv run pytest tests/test_post_url.py -v` and see it fail. Implement with `urllib.parse`. The YouTube ID matches `[A-Za-z0-9_-]{11}`, and the TikTok ID matches `\d+`. Run again: PASS.
- [ ] Commit: `Analyze URL: parse YouTube and TikTok video links (#40)`.

### Task 2: Contract and storage

**Files:** Modify `schemas.py`, `db.py`, `contracts/mocks/events_analyze_url.json`; test `tests/test_db.py`, `tests/test_mocks.py` (existing ones must still pass)

**Interfaces — Produces:**
- `class TextDetection(BaseModel): brand: str; category: str; matched_text: str; confidence: float`
- `UrlAnalysis.text_detections: list[TextDetection] = []`
- The `url_analyses` table:

  ```sql
  CREATE TABLE IF NOT EXISTS url_analyses (
      id INTEGER PRIMARY KEY,
      org_id INTEGER NOT NULL REFERENCES organizations(id),
      url TEXT NOT NULL, platform TEXT NOT NULL, external_id TEXT NOT NULL,
      creator_id INTEGER REFERENCES creators(id),
      result_json TEXT NOT NULL, created_at TEXT NOT NULL);
  ```

- [ ] **Test** in `test_db.py`: `test_create_tables_adds_url_analyses`. After `create_tables`, `PRAGMA table_info(url_analyses)` lists the 8 columns.
- [ ] Add the model, the field and the table. Add the `detect_text` running and done pair to the mock after `fetch_transcript`. Add `"text_detections": [{"brand": "Red Bull", "category": "energy_drinks", "matched_text": "… #ad [#ad]", "confidence": 0.9}]` to the final result.
- [ ] Run `uv run pytest tests/test_db.py tests/test_mocks.py tests/test_schemas.py -q`: PASS. Then from the root: `pnpm types`.
- [ ] Commit `schemas.py`, `db.py`, the mock, `contracts/openapi.json` and `frontend/lib/types.ts`: `Analyze URL: text_detections and the url_analyses table (#40)`. Tell Raul to notify Marcu.

### Task 3: One detection path, used by ingestion and the analyzer (AC: no second implementation)

**Files:** Modify `services/detection.py`, `services/ledger.py`; tests `test_detection_audio.py`, `test_ledger.py`, `test_ledger_audio.py`

**Interfaces — Produces** (pure ones first):
- `detection.audio_hits(title: str | None, chunks: Sequence[Chunk], brands: Sequence[Brand], *, client: ModelClient | None = None) -> tuple[list[AudioHit], int]`
  - This is `match_chunks(chunks, speech_brands(brands))`, then `verify_audio`, then `best_per_brand`. It returns `(best, dropped)`.
- `ledger.detect_text_post(conn, creator_id: int, post: sqlite3.Row, brands, disclosures, http: httpx2.Client | None) -> tuple[list[Detection], int]`
  - This is the body of `detect_creator`'s loop: detect, cover, upsert, prune. It returns `(written detections, removed)` and does not commit.
- `ledger.sheet_for(external_id: str, url: str, run: Runner = run_tool) -> ContactSheet | str`
  - It replaces `_sheet_for(post, run)`.
- `ledger.find_visual(sheet: ContactSheet, external_id: str, brands, *, paid_brands: Collection[str], overrides, client: VisionClient | None = None, refresh: bool = False) -> tuple[VisualFindings, VisualResult]`
  - This is the vision call plus `visual_exposures`. It raises `LlmError`, `CacheMissError` and `OSError` as today.
- `ledger.write_visual(conn, creator_id: int, post: sqlite3.Row, result: VisualResult) -> tuple[int, int]`
  - This upserts plus `_prune_visual` and returns `(written, removed)`.

- [ ] **Test** `test_audio_hits_skips_the_model_without_candidates`. Given chunks with no brand name and a client that fails if called, the result is `([], 0)`.
- [ ] **Test** `test_audio_hits_returns_best_per_brand`. A fake client returns two Red Bull mentions, sponsored at 0.7 and plain at 0.9. One hit comes back, and it is the sponsored one.
- [ ] Implement `audio_hits`. `_detect_audio_video` now calls it, while its counting and notes stay the same.
- [ ] Extract `detect_text_post`, `sheet_for`, `find_visual` and `write_visual`. `detect_creator` and `detect_visual_creator` become loops over them, and their reports are unchanged.
- [ ] Run `uv run pytest tests/test_detection.py tests/test_detection_audio.py tests/test_ledger.py tests/test_ledger_audio.py tests/test_contact_sheet.py -q`. Every existing test passes unchanged; that is the proof the refactor kept the behaviour.
- [ ] Commit: `Ledger: per-post Layer 1/2/3 functions shared with the URL analyzer (#40)`.

### Task 4: Single-post fetches

**Files:** Modify `services/youtube.py`, `services/tiktok_apify.py`; tests `test_youtube.py`, `test_tiktok_apify.py`; fixtures `tests/fixtures/youtube/video.json`, `tests/fixtures/apify/tiktok_post.json`

**Interfaces — Produces:**
- `@dataclass(frozen=True) class VideoMeta: post: IngestedPost; channel_id: str | None`
- `YouTubeClient.video(video_id: str) -> VideoMeta | None`
  - It calls `videos?part=snippet,statistics&id=<id>` through `_get`, reusing `_post`. It returns `None` when `items` is empty.
- `@dataclass(frozen=True) class TikTokPost: post: IngestedPost; handle: str | None`
  - `handle` is `authorMeta.name`, cleaned with `_clean`.
- `tiktok_apify.fetch_post(url: str, token: str | None, http: httpx2.Client | None = None, *, refresh: bool = False) -> TikTokPost | None`
  - It uses `POST_ACTOR` and the input from Global Constraints, cached under `apify_tiktok` with the request `{"actor": POST_ACTOR, "input": ...}`.
  - No token raises `ApifyError("APIFY_TOKEN is not set")`, and an empty dataset returns `None`.
- [ ] Capture one real item first. Use `uv run python -c` with `fetch_post` on a known roster TikTok, then save a trimmed copy as the fixture: `id`, `webVideoUrl`, `text`, `hashtags`, `createTimeISO`, `playCount`, `commentCount`, `videoMeta.coverUrl`, `isSponsored` and `authorMeta.name`. If the actor's field names differ, follow the real item.
- [ ] **Tests:**
  - `test_video_returns_post_and_channel`: a `MockTransport` serves the fixture. The test asserts the `external_id`, title, `channel_id == "UC..."`, and the request params `part=snippet,statistics`, `id=<id>`.
  - `test_video_missing_returns_none`.
  - `test_fetch_post_parses_handle_and_flag`.
  - `test_fetch_post_without_token_raises`.
  - `test_fetch_post_token_not_in_cache_key`: the cache files under `tmp_path` don't contain the token.
- [ ] Run them and see them fail. Implement. Run `uv run pytest tests/test_youtube.py tests/test_tiktok_apify.py tests/test_no_search_list.py -q`: PASS.
- [ ] Commit: `YouTube and TikTok: fetch one post (#40)`.

### Task 5: Roster lookup, ledger writes and stored analyses

**Files:** Create `services/url_analysis.py`, `tests/test_url_analysis.py`

**Interfaces — Consumes:** Task 3's writers, `content.upsert_content_items`, `vectors.replace_chunks`, `creators.EXPOSURE_SELECT` and `exposure_from_row`.

**Interfaces — Produces:**
- `find_roster_creator(conn, org_id: int, *, channel_id: str | None = None, tiktok_handle: str | None = None) -> int | None`
- `@dataclass class Findings`, with fields:
  - `post: IngestedPost`
  - `transcript: Transcript | None`
  - `chunks: list[Chunk]`
  - `text: list[Detection]`
  - `audio: list[AudioHit]`
  - `sheet: ContactSheet | None`
  - `visual: VisualResult | None`
  - `visual_findings: list[VisualFinding]`
- `write_roster_post(conn, org_id: int, creator_id: int, findings: Findings, brands, disclosures, collection: Collection | None, http: httpx2.Client | None) -> int`
  - It upserts the post, fetches its row and calls the Task 3 writers. It does not write the ledger when `posted_at` is `None`. It commits and returns the `content_item_id`.
- `save_analysis(conn, org_id: int, url: str, findings: Findings, creator_id: int | None, content_item_id: int | None, media_base: str) -> UrlAnalysis`
- `load_analysis(conn, analysis_id: int) -> UrlAnalysis | None`
- [ ] **Tests** (seeded org with a roster creator, `youtube_channel_id="UC1"`, `tiktok_handle="mara.stan"`):
  - `test_find_roster_creator`:
    - `UC1` gives the id, and `@Mara.Stan` gives the id.
    - Another org's creator gives `None`.
    - A creator with `is_roster = 0` gives `None`.
  - `test_write_roster_post_writes_ledger`: Findings with a Layer 1 Red Bull detection and a spoken mention give `brand_exposures` rows with `detector` in `{layer1_text, layer2_audio}`.
  - `test_write_twice_no_duplicates` (Review Focus 4): the same `Findings` written twice leaves the same row count and the same row IDs.
  - `test_undated_post_keeps_rows` (Review Focus 5):
    - Existing `layer2_audio` rows plus Findings with `posted_at=None` leave the rows unchanged.
    - `save_analysis` still returns a result with `audio_mentions`.
  - `test_save_analysis_non_roster`: `exposures == []`, `brand_exposures` and `content_items` keep the same counts, `load_analysis(id) == result`, and `contact_sheet_url` starts with `media_base`.
- [ ] Run and see them fail. Implement. Run `uv run pytest tests/test_url_analysis.py -q`: PASS.
- [ ] Commit: `Analyze URL: roster ledger writes and stored analyses (#40)`.

### Task 6: The two graphs

**Files:** Modify `graphs/events.py`; create `graphs/url_analysis.py`, `tests/test_url_analysis_graph.py`; extend `tests/test_sse.py` for the timeout parameter

**Interfaces — Produces:**
- `stream_events(graph, state, cancelled=None, timeout_s: float = RUN_TIMEOUT_S)`
- `@dataclass(frozen=True) class AnalyzeDeps`, with fields:
  - `youtube: YouTubeClient | None`
  - `tiktok_token: str | None`
  - `audio: AudioDeps` (`ledger.AudioDeps`: transcript sources, collection, fast client)
  - `vision: VisionClient | None`
  - `run: Runner`
  - `http: httpx2.Client | None`
- `run_url_analysis(org_id: int, target: PostUrl, deps: AnalyzeDeps, media_base: str) -> AsyncIterator[RunEvent]`
  - Its last `done` event is `save_analysis`, with `result_id`.
- [ ] **Tests** (fakes for every dependency; `httpx2.MockTransport`, a fake `CaptionFetcher`, fake model clients):
  - `test_stream_events_honours_timeout`: a node sleeps 0.2 s with `timeout_s=0.05`. The last event is `run` error, "The run took longer than 0.05 s".
  - `test_youtube_run_steps`: the order of the steps' `done` events contains `fetch_metadata` and `fetch_transcript` (either order), then `detect_text`, `detect_audio_mentions`, `save_analysis`. The stored analysis has transcript chunks, one audio mention and one text detection.
  - `test_youtube_without_captions_finishes` (Review Focus 3): the fetcher returns no captions. The run ends with `save_analysis` done, the transcript is `[]`, and the fast client was never called.
  - `test_youtube_missing_video_errors`: `video()` returns `None`. The last event is `fetch_metadata` error, "Video not found or private".
  - `test_tiktok_run_steps`:
    - The `done` steps are `fetch_metadata`, `detect_text`, `build_contact_sheet`, `detect_visual_brands`, `save_analysis`.
    - The result has a `contact_sheet_url` and `visual_detections`.
    - The sheet comes from a pre-made contact sheet in the tmp `data_dir`, so no ffmpeg runs.
  - `test_tiktok_without_token_errors`: the last event is `fetch_metadata` error, and its detail contains `APIFY_TOKEN`.
  - `test_roster_url_writes_ledger`: the fake channel `UC1` matches the roster, so the result's `exposures` is non-empty.
- [ ] Implement:
  - The graph state is a `TypedDict` (`org_id`, `target`, `findings` fields, `analysis_id`).
  - Nodes are built with `step()` and run blocking work directly, like `graphs/inbound.py`.
  - The two graphs are built with `StateGraph`. The YouTube graph fans out from `START` to both fetch nodes and joins them on `detect_text`.
  - `save_analysis` opens its own `connect()`.
- [ ] Run `uv run pytest tests/test_url_analysis_graph.py tests/test_sse.py tests/test_inbound_graph.py -q`: PASS.
- [ ] Commit: `Analyze URL: YouTube and TikTok run graphs (#40)`.

### Task 7: The route

**Files:** Rewrite `api/analyze_url.py`; modify `api/deps.py`, `tests/conftest.py`; create `tests/test_analyze_url_api.py`; update the stub tests in `tests/test_sse.py` and `tests/test_contract.py` if they read the mock stream from this route

**Interfaces — Consumes:** `parse_post_url`, `run_url_analysis`, `load_analysis`, `CurrentOrg`.

**Interfaces — Produces:**
- `deps.analyze_deps() -> AnalyzeDeps`, built from `.env`: `YOUTUBE_API_KEY`, `APIFY_TOKEN`, `default_audio_deps()` with `client_for("fast")`, and `llm.vision_client_for("fast")` (from #16).
- `post_url(body: AnalyzeUrlRequest) -> PostUrl`, a dependency that turns `UnsupportedUrlError` into `HTTPException(422, message)`.
- [ ] **Tests:**
  - `test_rejects_other_urls` (Review Focus 2): a POST of `{"url": "https://www.tiktok.com/@mara.stan"}` with `X-Org-Id` returns 422, `detail == "Paste a YouTube or TikTok video link"`, and the content type is not `text/event-stream`.
  - `test_requires_org`: without the header, the status is 400.
  - `test_youtube_stream_ends_with_result`:
    - `analyze_deps` is overridden with Task 6's fakes.
    - The SSE events parse as `AnalyzeUrlEvent`.
    - Only the last event has `result`; that event has `step == "save_analysis"`, `status == "done"` and `result.id == result_id`.
  - `test_logs_duration`: `caplog` has `analyze-url youtube <id>` with seconds.
- [ ] Implement. The route consumes `run_url_analysis`. When an event is `save_analysis` with status `done`, it attaches `load_analysis(result_id)`. It logs the duration with `logging.getLogger("app.analyze_url")`. Add an autouse override of `analyze_deps` to conftest with no-network fakes.
- [ ] Run `uv run pytest -q` (whole suite): PASS.
- [ ] Commit: `POST /api/analyze-url: real run for YouTube and TikTok (#40)`.

### Task 8: Checks, live runs, PR

- [ ] From the root, `pnpm check`: green. Contract fresh.
- [ ] **AC-12 live.**
  - Start `pnpm dev` with `DEMO_MODE` off.
  - Pick a recent, uncached YouTube video with captions and a spoken sponsor; check `data/cache` has no entry for it.
  - Time it: `curl -N -X POST localhost:8000/api/analyze-url -H "X-Org-Id: 1" -H "Content-Type: application/json" -d '{"url":"<url>"}'`. The run must take under 10 s and end with a result that has the transcript and the detections.
  - Post the logged duration: `gh issue comment 40 --body "AC-12: <url> analyzed uncached in <s> s (…)"`.
- [ ] **TikTok live:** one roster TikTok URL. Progress events stream, and the run ends with `contact_sheet_url` (which opens in the browser) and the Layer 3 detections.
- [ ] **4xx live:** an Instagram URL gets 422 with the message.
- [ ] Tick the issue's checklist and acceptance criteria. Update this plan file with anything that changed. `gh pr create`, with the body containing `Closes #40`, the ACs ticked, a note that the PR is stacked on #16 (base `main`, opened after #16 merges or rebased with `--onto`), and the contract change for Marcu. `gh pr checks --watch` until green, then stop. Don't merge.

## Verification (end to end)

1. `cd backend && uv run pytest -q`, then from the root `pnpm check`: all green.
2. The live YouTube run is under 10 s, uncached, with transcript, `text_detections` and `audio_mentions`. Its duration is posted on #40.
3. The live TikTok run streams `fetch_metadata` → `detect_text` → `build_contact_sheet` → `detect_visual_brands` → `save_analysis` and ends with the sheet URL and the visual detections.
4. A roster URL: `GET /api/creators/{id}/exposures` shows the new post's rows. A non-roster URL: `brand_exposures` count unchanged.
5. A non-video URL gets 422 with `Paste a YouTube or TikTok video link`.
6. Gemini quota: each uncached YouTube URL with a brand in speech costs one fast-tier call, and each TikTok costs one vision call. Keep the live runs to 2 or 3 URLs.

---

## Changes made while building

- **Base.** `be/16-contact-sheets-layer3` predates #15 (Layer 2, merged to `main`). The branch is `origin/main` (00c8710) plus #16's nine commits cherry-picked (conflicts in `pyproject.toml`/`uv.lock`, `conftest.py`, `detection.py`, `ledger.py`, `test_inbound.py`, resolved by keeping both sides), then #40. The last #16 copy is `e04e5cc`: once #16 merges, `git rebase --onto origin/main e04e5cc`.
- **Mock.** The final step is `save_analysis` (was `save_exposures`), as in the real stream.
- **`detect_text_post`** returns `TextPostResult(found, written, covers, removed, undated)`, because `detect_creator`'s report needs all of them.
- **`detection.shown_visual`** (overrides plus the confidence floor) is new. `visual_exposures` uses it, so `visual_detections` follow the same rules as the stored rows.
- **`stream_events(timeout_s=None)`** reads `RUN_TIMEOUT_S` at call time, so tests that patch it keep working.
- **Model failure** in `detect_audio_mentions` or `detect_visual_brands` ends the run with an error event, not a partial result.
- **Logging.** `app/main.py` gives the `app.*` loggers a console handler at INFO. Without it, the duration line printed nowhere under uvicorn.
- **Live runs (2026-12-12):**
  - TikTok `@selly/video/7718320080647441686`: 11.15 s. All five steps ran, the sheet URL served 200, three visual detections came back, and the roster creator matched from the real post actor's `authorMeta.name`.
  - Instagram URL: 422 with the message.
  - YouTube `UwawnVWmh7I` and `mzCo2ZBNeIg`: 1.76 s, but the transcript was `blocked (IpBlocked)` on this laptop's IP. **AC-12 is still open:** run it again from a network YouTube doesn't block.
