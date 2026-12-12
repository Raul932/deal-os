# Transcripts and Layer 2, audio (issue #15) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** Every YouTube video of a creator gets a transcript (captions `ro` then `en`, or Groq Whisper for demo creators), stored as 30-second chunks in ChromaDB, and every spoken brand mention confirmed by Gemini lands in the ledger with the quote and a link to the exact second; a spoken sponsorship counts as a paid signal.

**Architecture:** `services/transcripts.py` gets a transcript (captions, else Whisper) and chunks it; `services/vectors.py` (from #17) gains the ChromaDB `transcripts` collection next to `comments`. `services/detection.py` gains Layer 2: a dictionary match per chunk, then one `call_llm` per video with only the matching chunks, validated and timed against the caption lines. `services/ledger.py` writes the mentions (`detector = 'layer2_audio'`) and runs the whole thing per creator. `scripts/transcripts.py` is the CLI, run after `scripts.ingest` like `scripts.detect`.

**Tech Stack:** Python 3.11, youtube-transcript-api 1.x, yt-dlp + FFmpeg, Groq Whisper over REST (`httpx2`), Gemini Flash over REST, ChromaDB (persistent, local, already a dependency since #17), SQLite.

**Spec:** `docs/superpowers/specs/2026-12-12-15-transcripts-audio-design.md` (the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-15-transcripts-audio.md` (Task 1 copies this plan there).
**Branch / worktree:** `D:\Hackstage\deal-os-15`, branch `be/15-transcripts-audio`, made from `origin/main` at `cf73948` (after #17 and #13 merged). It already holds this plan and the spec, uncommitted. If `main` has moved on when the build starts, `git pull --rebase origin main` before the first commit. One agent per working tree: the other `deal-os-*` trees belong to other agents.

---

## Design (saved as the spec in Task 1)

### Context: what #15 is and why

Layer 1 only reads titles and captions. Romanian creators often say a sponsorship out loud ("videoclipul de azi e susținut de Superbet") with nothing in the description, so the Deal Room can miss a Hard Block or a cooldown. #15 makes the ledger hear the videos: transcripts, a cheap dictionary pass, Gemini only where a brand is named, and evidence that opens the video at the second it is said. The chunks in ChromaDB are also the base for Phase 5's category affinity and voice profiles.

### Decisions (Raul, 2026-12-12)

1. **Who gets Whisper:** the names in `backend/config/demo_creators.yaml` (`whisper_creators:`), matched case-insensitively within the org. Any other creator with no captions is skipped and the run goes on.
2. **How it runs:** a separate step, `uv run python -m scripts.transcripts`, after `scripts.ingest`, like `scripts.detect`. One Gemini call per video that has matching chunks. Creators added from the app get no audio rows until the command runs (on-demand indexing is not changed).

### My calls (correct me)

- **YouTube only.** TikTok posts get no transcript in #15.
- **Captions:** `YouTubeTranscriptApi().fetch(video_id, languages=["ro", "en"])` (manual or auto-generated, as the library picks). The result, including "this video has no captions", is cached under `data/cache/youtube_transcript/`. A blocked request (`RequestBlocked`, `IpBlocked`, other `CouldNotRetrieveTranscript`) is not cached: the video is reported as blocked and its ledger rows are left as they are.
- **Whisper:** yt-dlp downloads the audio, FFmpeg makes it 16 kHz mono MP3 at 32 kbps, Groq `whisper-large-v3` returns `verbose_json` segments. The result is cached under `data/cache/groq_whisper/`; the audio file is deleted afterwards. No `GROQ_API_KEY`, or a file over 25 MB, is a skip with its reason.
- **Chunks:** fixed 30-second windows by caption-line start (`[0, 30)`, `[30, 60)`, …). A chunk keeps its lines with their seconds, so a mention can be timed to its line (2–5 s), not to the chunk.
- **ChromaDB:** the same setup #17 uses for `comments` (`services/vectors.py`): a persistent client at `data/chroma`, Chroma's default local embedding model (downloaded once on first use, no API cost), and an embedding function injected in tests (`tests/chroma_fakes.FakeEmbedding`). Collection `transcripts`. The ID is `{content_item_id}:{start_sec}`, and the metadata is `org_id`, `creator_id`, `content_item_id`, `video_id`, `start_sec`, `end_sec`, `source` (`captions` or `whisper`) and `language`. A rerun replaces a video's chunks. A storage failure is a note; Layer 2 still runs. The default model is weak on Romanian. That matters for Phase 5's category affinity, not for #15, and it should be changed for `comments` and `transcripts` together.
- **Dictionary for speech:** the org's brands (`org_brands`), with `case` and `tag` terms treated as `word` (auto captions are lower case with no `#`). `exclude` phrases still apply. The model drops homonyms.
- **Validation after the model:** a mention is dropped when its brand is not one the dictionary matched in that video, or its quote is not found in the matching chunks (compared folded, punctuation dropped, whitespace collapsed). `timestamp_sec` is the start of the caption line where the quote begins; the model's own second is ignored.
- **Ledger:** one row per video and brand (the existing unique key `content_item_id, brand, detector`), keeping the strongest mention: sponsored first, then confidence, then the earliest. `is_sponsored` → `exposure_type = 'paid_ad'` (Hard Block and cooldown, like a caption `#ad`); otherwise `audio_mention` (Soft Warning). `matched_text` is `"<quote>" [spoken sponsorship]` or `[spoken mention]`. `evidence_url` is `https://www.youtube.com/watch?v=<id>&t=<sec>s`. A rerun prunes the video's `layer2_audio` rows it no longer finds; Layer 1 rows are never touched.
- **Creator card count:** `paid_exposures_count` counts a video and brand once, so a video with both a caption `#ad` and a spoken sponsorship is one paid exposure, not two.
- **Gate S2 interaction:** Brief 2's exclusions (`alcohol`, `betting`) match any ledger row in those categories (`graphs/inbound.py`), so a spoken Superbet read will exclude that creator. That is intended; the real-data check records any change in who is excluded.

### Non-goals

Transcripts in on-demand indexing or the Live URL Analyzer (Phase 5 later), TikTok audio, category affinity and voice profiles, `content_items.transcript_summary`, any change to `schemas.py` or the API.

### Acceptance criteria → tasks

| AC (issue #15) | Task |
|---|---|
| Demo creators' captioned videos: chunks of 30 s with start time, creator and video in `transcripts`; `ro` then `en`; every transcript cached on disk | 1, 3, 6 |
| No captions: Whisper only for a demo creator, otherwise skipped and the run goes on | 2, 5, 6 |
| A chunk with no dictionary match causes no LLM call; only matching chunks go to Gemini with `AudioMention` | 4 |
| Audio rows have brand, quote, `timestamp_sec`, link at that second; `is_sponsored` → paid signal | 5, 6 |
| Three audio mentions checked by hand: link within a few seconds | 6 |
| The Gate S2 brief still runs end to end, same Hard Block, matching totals | 6 |

---

## Global Constraints

- Python only through `uv run` from `backend/`. Backend lane only; `schemas.py`, `contracts/` and `.env.example` are not touched (`GROQ_API_KEY` is already in `.env.example`). Packages are added with `uv add` in `backend/` only.
- Every external call is cached under `data/cache/<namespace>/` through `cache.cached`; `DEMO_MODE=1` with a miss gives a `CacheMissError`, reported per video, never a crash.
- Every LLM call goes through `call_llm`; tests inject fakes (the autouse `NoLlm` fixture fails any test that reaches the real model). Tests never reach YouTube, Groq, yt-dlp or a Chroma model download: every one of them is injected (Chroma through `FakeEmbedding`).
- Every DB read and write is scoped to the org's creators.
- Romanian text stays as written (UTF-8; the CLI reconfigures stdout like `scripts/detect.py`).
- Keys are added at send time only, never in a cache key, a file or a message.
- `pnpm check:be` green after every task; `pnpm check` before the PR.

## Review Focus

1. **Auto captions are lower case with no punctuation:** a brand whose term is `case` or `tag` mode (e.g. `Orange`, `@glovo_ro`) still matches "orange" / "glovo" in speech. Test in Task 4 (`test_speech_brands_relax_case_and_tag`).
2. **YouTube blocks the request mid-run:** that video is reported `blocked`, nothing is cached for it, its existing `layer2_audio` rows stay, and the next video is processed. Test in Task 5 (`test_blocked_video_keeps_rows_and_run_goes_on`).
3. **The model's quote differs from the captions in case, diacritics or punctuation** ("Mulțumim, Superbet!" vs "multumim superbet"): still located and timed. Test in Task 4 (`test_locate_quote_ignores_case_diacritics_punctuation`).
4. **A quote that starts on one caption line and ends on the next:** timed to the line where it starts. Test in Task 4 (`test_locate_quote_across_lines_uses_first_line`).
5. **Same video, brand in the caption (`#ad`, Layer 1) and spoken (Layer 2):** two ledger rows, but the creator card counts one paid exposure. Test in Task 5 (`test_paid_count_counts_video_and_brand_once`).

---

### Task 1: Branch, docs, dependencies, captions and chunks

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-15-transcripts-audio-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-15-transcripts-audio.md` (this plan)
- Create: `backend/config/demo_creators.yaml`, `backend/app/services/transcripts.py`
- Modify: `backend/pyproject.toml`, `backend/uv.lock` (through `uv add youtube-transcript-api yt-dlp`; `chromadb` is already there)
- Test: `backend/tests/test_transcripts.py`

**Interfaces:**
- Produces, in `transcripts.py`:
  - `LANGUAGES = ("ro", "en")`, `CHUNK_SECONDS = 30`, `DEMO_CREATORS_PATH = BACKEND_ROOT / "config" / "demo_creators.yaml"`
  - `@dataclass(frozen=True) TranscriptLine`: `start_sec: float`, `text: str`
  - `@dataclass(frozen=True) Transcript`: `video_id: str`, `source: Literal["captions", "whisper"]`, `language: str | None`, `lines: tuple[TranscriptLine, ...]`
  - `@dataclass(frozen=True) Chunk`: `start_sec: int`, `end_sec: int`, `lines: tuple[TranscriptLine, ...]`; property `text` (the lines' text joined by spaces, whitespace collapsed)
  - `class TranscriptBlockedError(RuntimeError)`
  - `CaptionFetcher = Callable[[str, Sequence[str]], JsonValue]`: returns `{"language": str, "lines": [{"start": float, "text": str}]}` or `None` when the video has no captions; raises `TranscriptBlockedError` when blocked. `youtube_captions(video_id, languages) -> JsonValue` is the real one (maps `TranscriptsDisabled`, `NoTranscriptFound`, `VideoUnavailable` → `None`; `RequestBlocked`, `IpBlocked` and other `CouldNotRetrieveTranscript` → `TranscriptBlockedError`).
  - `fetch_captions(video_id: str, *, fetcher: CaptionFetcher = youtube_captions, refresh: bool = False) -> Transcript | None`: through `cached("youtube_transcript", {"video_id": id, "languages": ["ro", "en"]}, ...)`; "no captions" is cached as `{"status": "none"}`, a transcript as `{"status": "ok", "language": ..., "lines": [...]}`.
  - `chunk_transcript(lines: Sequence[TranscriptLine], seconds: int = CHUNK_SECONDS) -> list[Chunk]`: window `int(start // seconds)`; empty lines are skipped; chunks in time order.
  - `load_demo_creators(path: Path = DEMO_CREATORS_PATH) -> frozenset[str]` (case-folded names).

- [ ] **Step 1:** In the worktree (see header), the spec and the plan are already saved. `uv add youtube-transcript-api yt-dlp` in `backend/`. Write `config/demo_creators.yaml` with a comment saying what it is for and `whisper_creators: [INNA, "Carla's Dreams", Selly, Erika Isac, Costi Max, Theo Zeciu, Albert NBN]` (the Slice 1 demo creators). Commit: `Plan issue #15: transcripts and Layer 2, audio`.
- [ ] **Step 2: Write the failing tests**

```python
def lines(*pairs: tuple[float, str]) -> list[TranscriptLine]:
    return [TranscriptLine(s, t) for s, t in pairs]

def test_chunks_are_30_second_windows():
    chunks = chunk_transcript(lines((0.5, "salut"), (12.0, "azi"), (29.9, "vorbim"), (31.0, "despre"), (95.2, "final")))
    assert [(c.start_sec, c.end_sec) for c in chunks] == [(0, 30), (30, 60), (90, 120)]
    assert chunks[0].text == "salut azi vorbim"
    assert chunks[1].lines[0].start_sec == 31.0

def test_fetch_captions_asks_ro_then_en_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    calls = []
    def fetcher(video_id, languages):
        calls.append((video_id, tuple(languages)))
        return {"language": "ro", "lines": [{"start": 1.5, "text": "Salut"}]}
    first = fetch_captions("abc", fetcher=fetcher)
    second = fetch_captions("abc", fetcher=fetcher)
    assert first == second == Transcript("abc", "captions", "ro", (TranscriptLine(1.5, "Salut"),))
    assert calls == [("abc", ("ro", "en"))]
    assert list((tmp_path / "cache" / "youtube_transcript").glob("*.json"))

def test_no_captions_is_cached_as_none(tmp_path, monkeypatch):
    # fetcher returns None → fetch_captions returns None; a second call does not call the fetcher

def test_blocked_is_not_cached(tmp_path, monkeypatch):
    # fetcher raises TranscriptBlockedError → it propagates; nothing in cache/youtube_transcript

def test_load_demo_creators_folds_case(tmp_path):
    path = tmp_path / "demo.yaml"
    path.write_text("whisper_creators: [Selly, \"Carla's Dreams\"]\n", encoding="utf-8")
    assert load_demo_creators(path) == {"selly", "carla's dreams"}
```

- [ ] **Step 3:** Run `uv run pytest tests/test_transcripts.py -v` → FAIL (module missing).
- [ ] **Step 4:** Implement the interfaces above.
- [ ] **Step 5:** Tests pass; `pnpm check:be` green. Commit: `Fetch captions ro then en and cut them into 30 s chunks (#15)`.

### Task 2: Groq Whisper fallback, for demo creators only

**Files:**
- Modify: `backend/app/services/transcripts.py`
- Test: `backend/tests/test_transcripts.py`

**Interfaces:**
- Consumes: `fetch_captions`, `Transcript`, `TranscriptBlockedError`, `cached`.
- Produces:
  - `GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"`, `WHISPER_MODEL = "whisper-large-v3"`, `MAX_AUDIO_BYTES = 25 * 1024 * 1024`
  - `class WhisperError(RuntimeError)` (message is a reason shown in the report; never contains the key)
  - `AudioDownloader = Callable[[str, Path], Path]`; `download_audio(video_id: str, dest_dir: Path) -> Path` (yt-dlp `bestaudio`, `FFmpegExtractAudio` to MP3 32 kbps, postprocessor args `-ac 1 -ar 16000`)
  - `whisper_transcript(video_id: str, *, api_key: str | None, http: httpx2.Client, downloader: AudioDownloader = download_audio, refresh: bool = False) -> Transcript`: cached as `groq_whisper` `{"video_id", "model"}`; multipart POST with `model`, `response_format=verbose_json`; lines from `segments[].start` / `.text`; `language` from the response. The audio file is deleted in a `finally`. No key → `WhisperError("GROQ_API_KEY is not set")` before any download; file over `MAX_AUDIO_BYTES` → `WhisperError`; HTTP ≥ 300 → `WhisperError(f"Groq returned {status}")`.
  - `TranscriptStatus = Literal["captions", "whisper", "no_captions", "blocked", "error"]`
  - `@dataclass(frozen=True) TranscriptOutcome`: `transcript: Transcript | None`, `status: TranscriptStatus`, `note: str | None = None`
  - `@dataclass(frozen=True) TranscriptSources`: `fetcher: CaptionFetcher`, `downloader: AudioDownloader`, `http: httpx2.Client`, `groq_key: str | None`
  - `get_transcript(video_id: str, *, demo: bool, sources: TranscriptSources, refresh: bool = False) -> TranscriptOutcome`: captions → `captions`; none and not demo → `no_captions` (no download); none and demo → Whisper → `whisper`, or `error` with the `WhisperError` reason; `TranscriptBlockedError` → `blocked`; `CacheMissError` → `error` with its message.

- [ ] **Step 1: Write the failing tests** (Groq faked with `httpx2.MockTransport`, as `tests/test_ledger.py` fakes covers; the downloader writes a small file into `dest_dir` and records its calls):
  - `test_non_demo_without_captions_is_skipped`: fetcher returns `None`, `demo=False` → `status == "no_captions"`, downloader never called, no HTTP request.
  - `test_demo_without_captions_uses_whisper`: `demo=True`; Groq answers `{"language": "romanian", "segments": [{"start": 3.2, "end": 6.0, "text": " Salut tuturor"}]}` → `status == "whisper"`, `transcript.lines == (TranscriptLine(3.2, "Salut tuturor"),)`, the request's form has `model=whisper-large-v3`, the header carries the key, the audio file is gone afterwards.
  - `test_whisper_is_cached`: the second call makes no download and no request.
  - `test_whisper_without_key_is_an_error_without_download`: `groq_key=None` → `status == "error"`, note mentions `GROQ_API_KEY`, downloader not called.
  - `test_whisper_rejects_big_file`: downloader writes `MAX_AUDIO_BYTES + 1` bytes → `error`, no request.
  - `test_blocked_captions_report_blocked`: fetcher raises `TranscriptBlockedError` → `status == "blocked"` (also with `demo=True`: no Whisper).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Groq Whisper fallback for demo creators without captions (#15)`.

### Task 3: The ChromaDB `transcripts` collection

**Files:**
- Modify: `backend/app/services/vectors.py` (module docstring: it now holds `comments` and `transcripts`)
- Test: `backend/tests/test_vectors_transcripts.py`

**Interfaces:**
- Consumes: `Chunk`, `Transcript`; the existing `comments_collection` pattern and `tests/chroma_fakes.FakeEmbedding`.
- Produces, in `vectors.py`:
  - `TRANSCRIPTS = "transcripts"`
  - `transcripts_collection(path: Path | None = None, embedding_function: EmbeddingFunction[Documents] | None = None) -> Collection`: same as `comments_collection` but for `TRANSCRIPTS` (share one private helper rather than copying it).
  - `replace_chunks(collection: Collection, *, org_id: int, creator_id: int, content_item_id: int, transcript: Transcript, chunks: Sequence[Chunk]) -> int`: deletes `where={"content_item_id": content_item_id}`, then adds one record per chunk (ID, document = `chunk.text`, metadata as in the Design). Returns the count; 0 chunks → only the delete.

- [ ] **Step 1: Write the failing tests** (collection `transcripts_collection(tmp_path / "chroma", FakeEmbedding())`):
  - `test_replace_chunks_holds_start_creator_video`: 3 chunks → `collection.get(where={"creator_id": 7})` has IDs `{"11:0", "11:30", "11:90"}`, metadata with `start_sec`, `end_sec`, `video_id == "abc"`, `source == "captions"`, `language == "ro"`, `org_id`, `content_item_id == 11`, and documents equal to the chunk texts.
  - `test_replace_chunks_rerun_replaces_the_video`: store 3, then 1 for the same content item → 1 record for it; another video's records are untouched.
  - `test_transcripts_and_comments_are_separate_collections`: the same `path` gives two collections; writing transcripts leaves `comments` empty.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Tests pass; `pnpm check:be`. Commit: `Store transcript chunks in the ChromaDB transcripts collection (#15)`.

### Task 4: Layer 2 detection: dictionary match, then Gemini on matching chunks only

**Files:**
- Create: `backend/app/prompts/verify_audio_mention.md`
- Modify: `backend/app/services/detection.py` (module docstring: Layer 1 is pure; Layer 2 asks the model through `call_llm`)
- Test: `backend/tests/test_detection_audio.py`

**Interfaces:**
- Consumes: `Brand`, `BrandTerm`, `find_brand_hits`, `fold`, `Chunk`, `call_llm`, `ModelClient`, `AudioMention`.
- Produces, in `detection.py`:
  - `speech_brands(brands: Sequence[Brand]) -> list[Brand]`: `case` → `word`, `tag` → `word` with the term's leading `#`/`@` stripped; `word` and `exclude` unchanged.
  - `@dataclass(frozen=True) AudioCandidate`: `chunk: Chunk`, `brands: tuple[str, ...]` (catalog names, sorted)
  - `match_chunks(chunks: Sequence[Chunk], brands: Sequence[Brand]) -> list[AudioCandidate]` (only chunks with at least one hit)
  - `class AudioMentionList(BaseModel)`: `mentions: list[AudioMention]` (backend-only LLM wrapper)
  - `@dataclass(frozen=True) AudioHit`: `brand: str`, `category: str`, `is_sponsored: bool`, `quote: str`, `timestamp_sec: int`, `confidence: float`
  - `locate_quote(chunk: Chunk, quote: str) -> int | None`: the floor of the start second of the line where the quote begins. Both sides are folded, every character that is not a letter, digit or space is dropped, and whitespace is collapsed; the chunk's lines are joined with single spaces, keeping each line's offset.
  - `verify_audio(title: str | None, candidates: Sequence[AudioCandidate], brands: Sequence[Brand], *, client: ModelClient | None = None) -> tuple[list[AudioHit], int]`: no candidates → `([], 0)` with no call. Otherwise one `call_llm("verify_audio_mention", user, AudioMentionList, client=client)`. User text: `VIDEO: <title>` then per candidate `PIECE <start>s-<end>s (matched: <brands>)` and its lines as `[<int second>] <text>`. A mention is kept when its brand (case-folded) is among the candidates' brands and its quote is located in one of the candidate chunks; `timestamp_sec` = the located second; `confidence` clamped to 0–1; `category` from the brand. Returns `(kept, dropped)`.
  - `best_per_brand(hits: Sequence[AudioHit]) -> list[AudioHit]`: one per brand; sponsored first, then confidence, then earliest; ordered by `timestamp_sec`.

- [ ] **Step 1: Write the failing tests** (brands built with `Brand("Superbet", "betting", (BrandTerm("Superbet", "Superbet", "word"),))` etc.; a `FakeClient` that records calls and answers a fixed `AudioMentionList`):
  - `test_no_match_means_no_llm_call`: chunks with "azi mergem la mare" and a client whose `generate` raises → `match_chunks` is empty, `verify_audio(...) == ([], 0)`.
  - `test_only_matching_chunks_are_sent`: 3 chunks, only the middle one says "superbet" → one call; the user text contains that chunk's line and not the other two; the schema sent is `AudioMentionList`'s.
  - `test_speech_brands_relax_case_and_tag`: `Orange` as `case` and `@glovo_ro` as `tag` → "abonamentul orange" and "comand pe glovo_ro" both match.
  - `test_locate_quote_ignores_case_diacritics_punctuation`: lines `[(61.4, "multumim superbet pentru"), (64.0, "sustinere")]`, quote `"Mulțumim, Superbet!"` → `61`.
  - `test_locate_quote_across_lines_uses_first_line`: quote `"superbet pentru sustinere"` → `61`.
  - `test_verify_drops_unmatched_brand_and_unfound_quote`: the model returns a mention for `"Betano"` (not matched) and one for `"Superbet"` with an invented quote → both dropped, `dropped == 2`.
  - `test_verify_sets_timestamp_from_line_and_sponsored`: the model returns Superbet, `is_sponsored=True`, `timestamp_sec=999`, quote `"multumim superbet"` → `AudioHit("Superbet", "betting", True, "multumim superbet", 61, 0.9)`.
  - `test_best_per_brand_prefers_sponsored_then_confidence`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Write `prompts/verify_audio_mention.md` from the prep-pack draft (`docs/plan/prep-pack.md` → "verify_audio_mention.md"), adding: the input format above; `brand` must be one of the piece's matched names, spelled as given; `quote` copied verbatim from one piece (max 20 words); `is_sponsored` true only if the speaker says it is paid, sponsored, a partnership, gives a discount code, or thanks the brand for support, including a sponsorship line in another piece of the same video; ignore homonyms (e.g. "orange" as a colour, "bolt" as a word); `{"mentions": []}` if nothing qualifies; JSON only. Implement the functions.
- [ ] **Step 4:** Tests pass; `pnpm check:be`. Commit: `Layer 2: dictionary match on transcript chunks, Gemini on matches only (#15)`.

### Task 5: Audio rows in the ledger and the per-creator run

**Files:**
- Modify: `backend/app/services/ledger.py`, `backend/app/services/creators.py` (`paid_exposures_count`)
- Test: `backend/tests/test_ledger_audio.py`, `backend/tests/test_creators_api.py`

**Interfaces:**
- Consumes: everything from Tasks 1–4; `org_brands`, `load_brand_terms`.
- Produces, in `ledger.py`:
  - `AUDIO_DETECTOR = "layer2_audio"`; `evidence_link(video_id: str, second: int) -> str` → `https://www.youtube.com/watch?v=<id>&t=<second>s`
  - `write_audio_mentions(conn, creator_id: int, post: sqlite3.Row, hits: Sequence[AudioHit]) -> tuple[int, int]` (written, removed): upsert on `(content_item_id, brand, detector)` updating `exposure_type`, `timestamp_sec`, `matched_text`, `confidence`, `evidence_url`, `category`, `posted_at`; then prune this post's `layer2_audio` rows for other brands.
  - `@dataclass(frozen=True) AudioDeps`: `sources: TranscriptSources`, `collection: Collection | None`, `client: ModelClient | None = None`; `default_audio_deps() -> AudioDeps` (env keys through `load_env`, one `httpx2.Client(timeout=120)`, `youtube_captions`, `download_audio`, `transcripts_collection()`).
  - `@dataclass AudioRow`: `creator`, `brand`, `exposure_type`, `quote`, `timestamp_sec`, `url`
  - `@dataclass AudioReport`: `creator: str`, counters `videos`, `captions`, `whisper`, `no_captions`, `blocked`, `chunks`, `candidates`, `written`, `removed`, `dropped`; `notes: list[str]`; `mentions: list[AudioRow]`
  - `detect_audio_creator(conn, org_id: int, creator_id: int, deps: AudioDeps, *, brands: Sequence[Brand] | None = None, demo: frozenset[str] | None = None, refresh: bool = False) -> AudioReport`: raises `ValueError` for a creator outside the org. For each YouTube `content_items` row: `get_transcript` (demo = the folded creator name in `demo`, default `load_demo_creators()`); no transcript → count it, add a note for `blocked`/`error`, **no prune**; else chunk, `replace_chunks` (an exception → note, go on), `match_chunks` with `speech_brands(brands)`, `verify_audio` (an `LlmError`/`CacheMissError` → note, no prune), `best_per_brand`, `write_audio_mentions` (an undated post writes nothing and is noted, as in Layer 1). Commit after each video.
- In `creators.py`, `paid_exposures_count` counts distinct `(content_item_id, brand)` among `paid_ad` rows.

- [ ] **Step 1: Write the failing tests** (creator and YouTube posts made as in `tests/test_ledger.py`, sponsors seeded, fakes for fetcher, downloader and client; `collection = transcripts_collection(tmp_path / "chroma", FakeEmbedding())`):
  - `test_spoken_sponsorship_is_a_paid_row_with_link`: captions with "multumim superbet pentru sustinere" at 61.4 s, the model says sponsored → one row: `exposure_type == "paid_ad"`, `detector == "layer2_audio"`, `brand == "Superbet"`, `timestamp_sec == 61`, `evidence_url == "https://www.youtube.com/watch?v=y1&t=61s"`, `matched_text` starts with `'"multumim superbet'` and ends with `[spoken sponsorship]`.
  - `test_plain_mention_is_audio_mention`: `is_sponsored=False` → `exposure_type == "audio_mention"`, `[spoken mention]`.
  - `test_rerun_prunes_audio_rows_only`: a Layer 1 row and an audio row on the same post; rerun where the model finds nothing → the audio row is gone, the Layer 1 row stays.
  - `test_blocked_video_keeps_rows_and_run_goes_on`: video 1 blocked (with an existing audio row), video 2 captioned → video 1's row unchanged, video 2 processed, `report.blocked == 1`, a note names video 1.
  - `test_non_demo_creator_without_captions_is_skipped`: `demo=frozenset()` → `no_captions == 1`, downloader not called, no rows.
  - `test_chroma_failure_still_runs_layer2`: a collection whose `add` raises → a note, the mention is still written.
  - `test_paid_count_counts_video_and_brand_once` (in `test_creators_api.py`): a Layer 1 `paid_ad` and a Layer 2 `paid_ad` for the same post and brand → the creator summary's `paid_exposures_count == 1`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Tests pass; `pnpm check:be`. Commit: `Write spoken mentions to the ledger with a link at the second (#15)`.

### Task 6: CLI, real-data checks, PR

**Files:**
- Create: `backend/scripts/transcripts.py`
- Test: `backend/tests/test_transcripts_cli.py`

**Interfaces:**
- Consumes: `detect_audio_creator`, `default_audio_deps`, `select_creators`, `get_org_by_slug`, `org_brands`, `load_brand_terms`, `load_demo_creators`, `transcripts_collection`.
- Produces: `uv run python -m scripts.transcripts [names...] [--org SLUG] [--refresh] [--peek N]`. No names = every creator of the org with YouTube posts. `main(argv: Sequence[str] | None = None, *, deps: AudioDeps | None = None) -> int`. It prints:
  - per creator: videos, captions, whisper, no captions, blocked, chunks, pieces sent, written, removed, dropped, then the notes;
  - a `MENTIONS` list: creator | brand | type | `t=<sec>s` | quote | link;
  - with `--peek N`: N stored chunks per creator from the collection, with `start_sec`, `video_id`, `language` and the first 80 characters.

  Unknown org or creator → exit 2 with a message; any `blocked` → exit 1 after printing everything; else 0. Stdout reconfigured to UTF-8 as in `scripts/detect.py`.

- [ ] **Step 1: Write the failing test** `test_cli_prints_mentions_and_counts` (temp DB, one creator with a YouTube post, fake deps as in Task 5): exit 0; output contains `"captions 1"`, `"Superbet"`, `"paid_ad"`, `"t=61s"` and the link.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** PASS; commit `Add scripts.transcripts for transcripts and Layer 2 (#15)`.
- [ ] **Step 5: Baseline before touching real data.** From `backend/`, run Brief 2 and Brief 3 with `scripts.run_brief` (see its docstring) and save both outputs to a scratch file: excluded creators, the Hard Block with its evidence, client and backend totals.
- [ ] **Step 6: Real data (needs `GEMINI_API_KEY`, `GROQ_API_KEY` in `.env`, run from the laptop).** `uv run python -m scripts.transcripts --org global-records-group --peek 3`. Expected:
  - Every YouTube video of INNA, Carla's Dreams, Selly, Costi Max, Theo Zeciu and Albert NBN is `captions`, `whisper` or noted; `--peek` shows chunks with `start_sec`, creator and video; `data/cache/youtube_transcript/` holds one file per video.
  - At least one `whisper` video, or the note that every demo video had captions (then run `whisper_transcript` once by hand on one demo video to prove the path, and note it).
  - Rerun: no transcript, Whisper or Gemini call goes over the network (everything cached), same rows.

  Open three mentions' links (prefer a `paid_ad`) and write down, for each, the second in the link and the second you hear the brand. Each must be within a few seconds. If one is off, check the line timing in `locate_quote` before tuning the prompt.
- [ ] **Step 7: Gate S2 again.** Rerun Brief 2 and Brief 3 with `scripts.run_brief`. Expected: Theo Zeciu (Wolt) is still the Hard Block for Brief 2 and Selly (Coca-Cola) for Brief 3, client totals equal backend totals, and any newly excluded or blocked creator traces to a new `layer2_audio` row (name it). Post the transcript run summary, the three hand checks, and the before/after of both briefs to issue #15; tick the AC boxes there.
- [ ] **Step 8:** `pnpm check` green. Update this plan file with anything the build changed. Push, `gh pr create` with `Closes #15` and the AC ticked in the PR template. `gh pr checks --watch` until all three checks are green, fixing on the branch if one is red. **Stop: do not merge.**

---

## Build notes (what the build changed)

- **Network errors** from youtube-transcript-api (`requests.RequestException`, e.g. DNS) are reported as `blocked` for that video (not cached, ledger rows kept). The first real run crashed on one before this.
- **`AgeRestricted`, `VideoUnplayable`, `InvalidVideoId`** count as "no captions" (cached as none; a demo creator's video goes on to Whisper). They are states of the video, so retrying cannot help.
- **`locate_quote`** matches on word boundaries, so a fragment inside a longer word is not evidence.
- **`--refresh`** fetches transcripts again but reuses cached Gemini answers for an unchanged prompt (`verify_audio` takes no refresh flag, as planned).
- **Real run (2026-12-12, `global-records-group`):** 27 videos with captions, 9 audio rows (1 `paid_ad`: Selly, eMAG, spoken sponsor read at 1295 s). YouTube answered `IpBlocked` after about 31 requests, so Theo Zeciu, Albert NBN and most of Costi Max are still to do. Rerun the command later from the laptop: cached videos make no calls. Whisper is not yet proven on real data: `GROQ_API_KEY` is not in `.env` and FFmpeg is not installed on this laptop.
- **Gate S2:** Brief 2 is unchanged (Theo Zeciu / Wolt is the Hard Block, €21,049.73, recompute OK). Brief 3 keeps Selly / Coca-Cola as the Hard Block with the same total (€21,487.60, recompute OK). INNA goes from clean to `soft_warning` because of a new `layer2_audio` row: spoken "Coca-Cola" in a song lyric (`audio_mention`, video ClVwfK10nn4 at 2 s).
