# Full ingest of the Chrome/Apify imports (issue #93) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Everything in Emanuel's import (`data/imports/`) is in the database: 50 posts per creator on TikTok, Instagram and YouTube with correct sponsored flags, screenshots as ledger evidence, and the missing brands in the catalog, so `detect` turns the sponsored posts into `paid_ad` rows and `pnpm data:push` shares it with Emanuel.

**Architecture:** File loaders only, no new network sources. TikTok and YouTube keep 50 posts instead of 10; a new `instagram_import.py` reads the Apify-shaped Instagram files the way `tiktok_apify.py` reads its import file; YouTube merges `paidPromotion` flags from the Chrome files by video ID. Ledger evidence prefers the imported screenshot over the TikTok cover. Brand coverage is seed data.

**Tech Stack:** Python 3.11, FastAPI services, SQLite, pytest, `uv`.

**Spec:** the Design section below; Task 0 copies it to `docs/superpowers/specs/2026-12-12-93-full-import-ingest-design.md`.

---

## Context

Emanuel's Claude in Chrome run produced `Imports.zip`: for the 27 roster creators, 50 TikTok posts (Apify shape), 50 Instagram posts (Apify shape, `apify/instagram/`), the paid-promotion flag of 50 YouTube videos per channel (`chrome/youtube/`), and ~125 screenshots of sponsored posts (`chrome/*/screens/<post id>.png`). The no-code part is done (2026-12-12): files copied to `data/imports/`, handles written onto the 27 roster creators, roster ingested and detected (10 posts per platform, 8 `paid_ad` rows). What is still missing needs code: only 10 posts are kept, Instagram has no loader, YouTube's paid flag is always false, screenshots are unused, and 17 sponsored posts name brands not in the catalog (carVertical, Spartan, Oriflame…).

## Design (approved approach)

- **Keep 50 posts** per platform. `median_views_10` is unchanged: `METRICS_SQL` (`backend/app/services/content.py`) already takes the newest 10 with views, across platforms. Instagram Reel views will count toward it (real views; prices shift slightly — accepted).
- **Instagram:** `data/imports/apify/instagram/<handle>.json` (not `chrome/instagram/` as #93 says; #93's criteria are updated to match). `external_id` = `shortCode` (the screenshot name and the URL key). Sponsored = `paidPartnershipLabel` or `isSponsored`. `displayUrl` is null, so no cover. Co-author accounts that the caption does not already mention are appended to the caption as a last line `Co-authors: @a @b`, so brand matching sees them. No file → no posts, not an error. The `_campaign_*.json` file (mostly outside creators) is out of scope: it belongs to #92 discovery.
- **YouTube:** fetch the newest 50 uploads; read `data/imports/chrome/youtube/<key>.json` where key = handle without `@`, trailing dots, lowercased (`@AndreiBanuta.` → `andreibanuta`); flagged IDs missing from the 50 are fetched by ID (`videos.list`, ≤50 per call); `is_sponsored = paidPromotion`. No file → all false.
- **Paid signal label** names the platform: `TikTok paid partnership`, `Instagram paid partnership`, `YouTube paid promotion`.
- **Screenshot evidence:** if `data/imports/chrome/<platform>/screens/<external_id>.png` exists, it is copied to `media/frames/<platform>-<id>.png` and becomes `evidence_frame_path` (it shows the paid label), for any platform; else TikTok falls back to the cover download as today. `media/frames` is already in `pnpm data:push`.
- **Brands:** add the brands of the unmatched sponsored posts to `backend/seed/brands.csv` (+ terms in `brand_terms.csv`, + `jewelry`/`snacks` in `categories.yaml` if needed) and load them into the demo org with `import_sponsors_csv`. Add brand-account terms (`pepsiromania`, `emagromania`, `kfcromania`, `tuborgsound`, `banca_transilvania`, `brd_groupesocietegenerale`…) because `_`-free joined handles do not match the brand word.
- **Non-goals:** discovery/outside creators (#91/#92), new frontend, Apify calls (every roster handle has an import file).

## Global Constraints

- Backend lane only (`backend/`); `contracts/`, `schemas.py`, `.env.example` untouched. Branch `be/93-instagram-import`.
- No Apify run, no LLM call. YouTube API only for metadata (cached under `data/cache/` via the existing `YouTubeClient._get`).
- Python through `uv run` from `backend/`; `pnpm check:be` green before the PR.
- No agent code review; open the PR, get CI green, never merge (CLAUDE.md Rules).
- Edit issue #93 with `gh issue edit 93` only — never `fresh-repo/create-issues.mjs`.

## Review Focus

1. A handle with `@`, capitals or a trailing dot finds its import file (`@AndreiBanuta.`, `@SICKOTOYofficial`) → Task 2 test `test_paid_key_normalizes_handle`, Task 3 test `test_import_path_normalizes_handle`.
2. A caption that already contains `@pepsiromania` does not get a duplicate co-author line → Task 3 `test_coauthor_line_not_duplicated`.
3. A flagged YouTube ID the API no longer returns (deleted/private) is skipped, not an error → Task 2 `test_flagged_video_missing_from_api_is_skipped`.
4. A screenshot exists but the TikTok cover URL has expired → the screenshot is used, no download attempted → Task 4 `test_screenshot_wins_over_cover`.
5. Re-running ingest is idempotent (same row counts) → Task 3 `test_ingest_instagram_twice_same_rows`.

---

### Task 0: Branch, spec, plan, issue criteria

- [ ] `git switch main && git pull && git switch -c be/93-instagram-import`
- [ ] Copy the Design section to `docs/superpowers/specs/2026-12-12-93-full-import-ingest-design.md` and this plan to `docs/superpowers/plans/2026-12-12-93-full-import-ingest.md`.
- [ ] `gh issue edit 93`: path `data/imports/apify/instagram/<handle>.json`; fixture `backend/tests/fixtures/instagram/profile.json` (cut from a real export) instead of `contracts/mocks/chrome_instagram_profile.json`; add criteria "TikTok and YouTube keep 50 posts", "YouTube paid flags from `chrome/youtube`", "screenshots are ledger evidence". Keep every existing criterion otherwise.
- [ ] Commit spec + plan by path.

### Task 1: Keep 50 TikTok and YouTube posts

**Files:** Modify `backend/app/services/tiktok_apify.py`, `backend/app/services/youtube.py`, `backend/app/services/ingest.py`; Test `backend/tests/test_tiktok_apify.py`, `backend/tests/test_content.py`.

**Interfaces — Produces:** `POSTS_KEPT = 50` in `app/services/content.py`; `parse_items(items, limit: int = POSTS_KEPT)`; `YouTubeClient.latest_videos(channel_id, limit: int = POSTS_KEPT)`; `YouTubeClient.videos(ids: Sequence[str]) -> list[IngestedPost]` (the `videos.list` + `_post` part of `latest_videos`, chunked by 50, order of `ids`, unknown IDs dropped).

- [ ] Rename `test_parse_keeps_newest_ten` → `test_parse_keeps_newest_limit`: `parse_items(items, limit=10)` gives 10 newest without old pinned; `parse_items(items)` keeps all valid items of the fixture.
- [ ] Add `test_metrics_use_newest_ten` in `test_content.py`: 12 posts with views 1..12 by date → `median_views_10` = median of the newest 10 (and a null-views post is ignored).
- [ ] Run, see the rename test fail on the default; implement; `fetch_profile` keeps `RESULTS_PER_PAGE` (actor path unused here). `test_youtube.py` passes with the extracted `videos()`.
- [ ] `uv run pytest tests/test_tiktok_apify.py tests/test_content.py tests/test_youtube.py -q` → PASS. Commit.

### Task 2: YouTube paid-promotion flags

**Files:** Create `backend/app/services/youtube_paid.py`; Modify `backend/app/services/youtube.py` (`_post` comment), `backend/app/services/ingest.py` (`fetch_youtube_posts`); Test `backend/tests/test_youtube_paid.py`, fixture `backend/tests/fixtures/youtube/paid_flags.json` (5 rows cut from `data/imports/chrome/youtube/theozeciu.json`, ≥2 `paidPromotion: true`).

**Interfaces — Consumes:** `YouTubeClient.videos` (Task 1). **Produces:** `paid_key(handle: str) -> str`; `paid_import_path(handle: str) -> Path` (`data_dir()/imports/chrome/youtube/<key>.json`); `load_paid_flags(handle: str | None) -> dict[str, bool]` (videoId → paidPromotion; `{}` when no handle/file; rows without `videoId` skipped); `apply_paid_flags(posts, flags) -> list[IngestedPost]` (copies with `is_sponsored=flags.get(id, False)`).

- [ ] Tests: `test_paid_key_normalizes_handle` (`@AndreiBanuta.`→`andreibanuta`, `@Nicole-Cherry`→`nicole-cherry`, `@Majii_ro`→`majii_ro`); `test_load_flags_from_file`; `test_no_file_no_flags`; in `test_ingest.py`: `test_youtube_flags_mark_sponsored` (FakeYouTube returns 3 videos, file flags one → that row `is_sponsored=1`), `test_flagged_video_missing_from_api_is_skipped`, `test_flagged_video_outside_latest_is_fetched` (FakeYouTube.videos called with the missing ID).
- [ ] Implement; `fetch_youtube_posts`: latest 50 → flags → `youtube.videos(missing flagged ids)` → `apply_paid_flags`.
- [ ] `uv run pytest tests/test_youtube_paid.py tests/test_ingest.py -q` → PASS. Commit.

### Task 3: Instagram loader and ingest

**Files:** Create `backend/app/services/instagram_import.py`; Modify `backend/app/services/ingest.py`, `backend/scripts/ingest.py` (`_line` prints `instagram N`); Test `backend/tests/test_instagram_import.py`, `backend/tests/test_ingest.py`; fixture `backend/tests/fixtures/instagram/profile.json` cut from real exports: a sponsored Reel with co-author not in caption (`alinaeremia` Pepsi), one whose caption already mentions its co-author, an `Image`, a `Sidecar`, a pinned old post, one item without `shortCode`.

**Interfaces — Produces:** `import_path(handle: str) -> Path` (`data_dir()/imports/apify/instagram/<handle without @, lowercased>.json`); `parse_items(items: list[JsonValue], limit: int = POSTS_KEPT) -> list[IngestedPost]` (newest first by `timestamp`); `latest_posts(handle: str) -> list[IngestedPost]` (`[]` when no file); in `ingest.py`: `fetch_instagram_posts(creator: sqlite3.Row) -> list[IngestedPost]`, `IngestReport.instagram: int` (field after `tiktok`).

Field map: `external_id=shortCode`, `url`, `caption` (+ `Co-authors:` line), `hashtags`, `posted_at=timestamp`, `views=videoViewCount` (null for Image/Sidecar), `comments_count=commentsCount`, `cover_image_url=None`, `is_sponsored=paidPartnershipLabel or isSponsored`.

- [ ] Tests (AC #93): `test_parse_newest_first`, `test_item_without_shortcode_skipped`, `test_photo_views_null`, `test_paid_label_sets_sponsored`, `test_coauthor_line_added`, `test_coauthor_line_not_duplicated`, `test_import_path_normalizes_handle`; in `test_ingest.py`: `test_instagram_handle_without_file_indexes_ok` (status `ready`, 0 instagram), `test_ingest_instagram_twice_same_rows`.
- [ ] Add a `test_ledger.py` test: an Instagram post with the paid label and "Pepsi" in its co-author line → a `paid_ad` row for Pepsi whose `evidence_url` is the post URL.
- [ ] Implement; `ingest_creator` gets a third try-block like TikTok's. Update `IngestReport` construction sites and existing tests that build it.
- [ ] `uv run pytest tests/test_instagram_import.py tests/test_ingest.py tests/test_ledger.py tests/test_indexing.py -q` → PASS. Commit.

### Task 4: Platform-aware paid label and screenshot evidence

**Files:** Modify `backend/app/services/detection.py`, `backend/app/services/media.py`, `backend/app/services/ledger.py`, `backend/app/api/media.py` (docstring); Test `backend/tests/test_detection.py`, `backend/tests/test_media.py`, `backend/tests/test_ledger.py`.

**Interfaces — Produces:** `PLATFORM_SIGNALS: dict[str, str]` (values in Design); `PLATFORM_SIGNAL` stays = the TikTok value; `detect_post(text, is_sponsored, brands, disclosures, platform: str = "tiktok")`. `screenshot_path(platform: str, external_id: str) -> Path`; `evidence_image(platform: str, external_id: str, cover_url: str | None, http: httpx2.Client | None = None) -> str | None` — copies the screenshot to `media/frames/<key>.png` (same key rule as `frame_rel_path`) and returns that rel path; else `download_cover` for TikTok; else `None`. Never raises.

- [ ] Tests: `test_signal_names_platform` (instagram → `[Instagram paid partnership]`); `test_screenshot_copied_as_evidence`; `test_screenshot_wins_over_cover` (http client that fails if called); `test_no_screenshot_youtube_none`; ledger: an Instagram paid row gets `media/frames/instagram-<shortCode>.png`.
- [ ] Implement; `detect_creator` calls `evidence_image` for every platform with a detection and passes `post["platform"]` to `detect_post`; `covers_missing` reports any platform.
- [ ] `uv run pytest tests/test_detection.py tests/test_media.py tests/test_ledger.py -q` → PASS. Commit.

### Task 5: Missing brands in the catalog

**Files:** Modify `backend/seed/brands.csv`, `backend/seed/brand_terms.csv`, `backend/config/categories.yaml` (only if a new category is needed: `jewelry`, `snacks`); Test `backend/tests/test_brand_terms.py`.

- [ ] Get the exact list on real data: after Tasks 1–4, `uv run python -m scripts.ingest --roster` then `uv run python -m scripts.detect`; every post under SPONSORED, BRAND UNKNOWN whose brand is identifiable from caption or co-author is the list. Known so far: carVertical (cars), Spartan (quick_service_restaurants), Happy restaurants (quick_service_restaurants; terms `happyrestaurants`, `Happy Restaurant` — not bare "Happy"), Oriflame (beauty), VIWA (soft_drinks), Daar (jewelry), Braun (beauty), Garnier (beauty), Victoria's Secret (beauty), Milka (snacks), Doritos (snacks). Account terms for existing brands: Pepsi `pepsiromania`, eMAG `emagromania`, KFC `kfcromania`, Tuborg `tuborgsound`, Banca Transilvania `banca_transilvania`, BRD `brd_groupesocietegenerale`.
- [ ] Tests in `test_brand_terms.py`: `codul HELI pe carVertical` → carVertical; `@pepsiromania` → Pepsi; `Happy birthday` → no hit; `@Spartan.Restaurant` → Spartan.
- [ ] Load into the demo org: `import_sponsors_csv(conn, org_id, <new rows as CSV text>)` via a one-off `uv run python -c` (existing brands report `updated`, none removed). `test_seed_org.py` still passes.
- [ ] `uv run pytest tests/test_brand_terms.py tests/test_seed_org.py tests/test_categories.py -q` → PASS. Commit.

### Task 6: Real run, checks, PR, share

- [ ] `uv run python -m scripts.ingest --roster` → every creator `instagram N` > 0 where a file exists, YouTube up to 50, TikTok up to 50, no FAILED.
- [ ] `uv run python -m scripts.detect` → BRAND UNKNOWN list shorter than before; hand-check 3 Instagram `paid_ad` rows (open URL, see the label, screenshot shows in `data/media/frames`) and note them in the PR.
- [ ] SQL check: `SELECT platform, count(*), sum(is_sponsored) FROM content_items JOIN creators … WHERE org_id=1 GROUP BY platform` — instagram ≈ 1,255 rows; youtube sponsored > 0.
- [ ] `pnpm check:be` green; `gh pr create` ("Closes #93", criteria ticked); `gh pr checks --watch`; stop (pipeline merges).
- [ ] `pnpm data:push` (DB + `media/frames`); tell Raul so Emanuel runs `pnpm data:pull`.

## Verification

- Unit: the per-task pytest commands, then `pnpm check:be`.
- End to end on real data: Task 6 counts, the detect report, three hand-checked Instagram `paid_ad` rows with screenshot evidence served at `http://localhost:8000/media/frames/instagram-<shortCode>.png`.

## Execution notes (what changed against this plan)

- Issue #93's real-data criterion and "Done when" now say roster creators: outside creators are #92 (a non-goal here).
- The Instagram co-author line leaves out the post's owner (real exports list the owner as a co-author of their own post).
- `covers_missing` stays TikTok-only: its hint ("rerun ingest --refresh") only fixes TikTok covers. `scripts.detect` prints `| image <path>` for every platform.
- Task 5's brand list came from the real BRAND UNKNOWN output (139 sponsored posts without a brand before, 39 after). 31 brands added (no Doritos: no post names it); new categories `jewelry`, `snacks`, `packaged_food`, `fashion`, `home_appliances`, `investing`, `spirits`. No bare "Happy" or "Spartan" term. Left unknown on purpose: music releases, festivals (Untold, Always Forever, Nibiru), posts that name no brand.
