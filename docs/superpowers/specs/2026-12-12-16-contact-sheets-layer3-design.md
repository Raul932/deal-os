# Contact sheets and Layer 3, visual (issue #16) — Design

Plan: `docs/superpowers/plans/2026-12-12-16-contact-sheets-layer3.md`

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

## Design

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

