# Live URL Analyzer endpoint (issue #40) Design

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

