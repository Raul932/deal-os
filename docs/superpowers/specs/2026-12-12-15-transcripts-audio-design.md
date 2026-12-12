# Transcripts and Layer 2, audio (issue #15): design

Plan: `docs/superpowers/plans/2026-12-12-15-transcripts-audio.md`.


## Context: what #15 is and why

Layer 1 only reads titles and captions. Romanian creators often say a sponsorship out loud ("videoclipul de azi e susținut de Superbet") with nothing in the description, so the Deal Room can miss a Hard Block or a cooldown. #15 makes the ledger hear the videos: transcripts, a cheap dictionary pass, Gemini only where a brand is named, and evidence that opens the video at the second it is said. The chunks in ChromaDB are also the base for Phase 5's category affinity and voice profiles.

## Decisions (Raul, 2026-12-12)

1. **Who gets Whisper:** the names in `backend/config/demo_creators.yaml` (`whisper_creators:`), matched case-insensitively within the org. Any other creator with no captions is skipped and the run goes on.
2. **How it runs:** a separate step, `uv run python -m scripts.transcripts`, after `scripts.ingest`, like `scripts.detect`. One Gemini call per video that has matching chunks. Creators added from the app get no audio rows until the command runs (on-demand indexing is not changed).

## My calls (correct me)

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

## Non-goals

Transcripts in on-demand indexing or the Live URL Analyzer (Phase 5 later), TikTok audio, category affinity and voice profiles, `content_items.transcript_summary`, any change to `schemas.py` or the API.

## Acceptance criteria → tasks

| AC (issue #15) | Task |
|---|---|
| Demo creators' captioned videos: chunks of 30 s with start time, creator and video in `transcripts`; `ro` then `en`; every transcript cached on disk | 1, 3, 6 |
| No captions: Whisper only for a demo creator, otherwise skipped and the run goes on | 2, 5, 6 |
| A chunk with no dictionary match causes no LLM call; only matching chunks go to Gemini with `AudioMention` | 4 |
| Audio rows have brand, quote, `timestamp_sec`, link at that second; `is_sponsored` → paid signal | 5, 6 |
| Three audio mentions checked by hand: link within a few seconds | 6 |
| The Gate S2 brief still runs end to end, same Hard Block, matching totals | 6 |
