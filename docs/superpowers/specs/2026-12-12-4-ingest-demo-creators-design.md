# Issue #4 — Ingest the demo creators (YouTube and TikTok) — design

Date: 2026-12-12 · Issue: #4 · Branch: `be/4-ingest-demo-creators` · Plan: `docs/superpowers/plans/2026-12-12-4-ingest-demo-creators.md`

## Context

Issue #4 (S1, H1–H2) is the first real data in Deal OS. It pulls each demo creator's last 10
YouTube videos and last 10 TikTok posts into `content_items` and computes `median_views_10`
and the comments-to-views ratio. Issue #5 (Layer 1 detection, the ledger and
`/api/creators`) and every later engine read these rows. #2 (contract, DB, `seed_org`) is
built, but its PR #58 is still open (CI green). So this branch starts from it.

What's missing today (found while planning): `.env` has no `YOUTUBE_API_KEY` or
`APIFY_TOKEN`, the 5–6 demo creators are not picked, `backend/seed/creators.csv` has no
channel IDs or TikTok handles (only Selly's `@selly`), and `data/imports/apify/` does not
exist. **Raul adds the two keys. Claude does the rest**: picks the demo creators, finds their
handles and the demo story's paid post, and runs the ingest on real data (Tasks 7–8).

## Design

**Intent.** Real posts for the demo creators, fast and cheap, through a path that later
runs the full roster and the watchlist unchanged.

**Goals:** the 8 acceptance criteria of #4. **Non-goals:** comments (2c), transcripts and
contact sheets (P5), Instagram, detection (#5), `POST /api/creators` (#52). **Anti-goals:**
any `search.list` call, a key or token written to the cache or printed, mock data stored as
real, a second run that spends quota or Apify credits.

**Approaches**

| Option | Trade-off | Picked |
|---|---|---|
| A. Plain REST with `httpx2` and a hash-keyed JSON disk cache around each request | Small, fully typed under pyright strict, the cache key is exactly the request, tests use `MockTransport` | **Yes** |
| B. `google-api-python-client` and `apify-client` SDKs | Untyped under pyright strict, SDK objects hard to hash for the cache, two heavy dependencies | No |
| C. Async LangGraph pipeline | Not needed for 6–30 creators. LangGraph belongs to the brief run (#11) | No |

**Decisions (my calls unless marked)**

1. **Median (Raul's choice):** `median_views_10` is the median views of the creator's **10
   most recent posts across YouTube and TikTok together** (by `posted_at`, posts with views
   only). An even count averages the two middle values, rounded to an integer.
2. **Comments-to-views** = `SUM(comments_count) / SUM(views)` over the same 10 posts,
   counting only posts that have both numbers (ratio of sums, so a tiny post cannot swing
   it). It is `NULL` when no such post exists.
3. **Cache:** the file is `data/cache/<namespace>/<sha256>.json`. The key hashes the
   namespace plus a canonical JSON of the request (`sort_keys`, compact separators). Secrets
   are never part of the request dict: the client adds them at send time only. With
   `DEMO_MODE=1`, a miss raises `CacheMissError` and nothing goes over the network.
   `--refresh` refetches and overwrites. In-process counters (`hits`, `misses`) let
   `ingest.py` print how many external calls it made.
4. **YouTube** uses `channels.list` (`forHandle` → ID, 1 unit, only when the ID is empty;
   `contentDetails` → uploads playlist), then `playlistItems.list` (`maxResults=10`), then
   `videos.list` (`snippet,statistics`, the 10 IDs in one call). That is 3–4 units per
   creator. `is_sponsored` is always 0, because the Data API exposes no paid-promotion flag.
5. **TikTok** uses the Apify actor `clockworks~tiktok-profile-scraper` through
   `run-sync-get-dataset-items`. The input is
   `{"profiles": [handle], "resultsPerPage": 13, "profileSorting": "latest",
   "shouldDownloadVideos": false, "shouldDownloadCovers": false}`. 13 covers up to 3 pinned
   posts. The parser sorts by `createTimeISO` descending and keeps 10. If
   `data/imports/apify/tiktok/<handle>.json` exists (an Apify console export, or the
   Claude-in-Chrome fallback in the same fields), it is read instead and nothing is called.
   The handle is lower-cased with no `@`. The actor slug and field names are confirmed on
   the first real run (Task 8).
6. **Hashtags** go in a new column `content_items.hashtags_json TEXT NOT NULL DEFAULT '[]'`,
   so #5 can match them exactly. `create_tables` adds missing columns to an existing database
   (`ALTER TABLE … ADD COLUMN`), because `data/deal_os.db` already exists on the laptops.
   `db.py` is backend-owned, not a shared file.
7. **Upsert** on `UNIQUE (creator_id, platform, external_id)`, so a rerun updates views and
   comment counts without duplicating rows. Older rows stay, and the metrics only read the
   10 most recent.
8. **Status:** `index_status` goes `indexing` → `ready`, or `failed` with `index_error`. A
   creator with no handle on one platform simply skips that platform. A creator with a
   YouTube handle but no `YOUTUBE_API_KEY` fails with "YOUTUBE_API_KEY is not set". One
   creator's failure never stops the others. The script exits 1 if any creator failed.
9. **.env and data/:** the script loads `.env` from the main checkout (the parent of
   `git rev-parse --git-common-dir`, as `scripts/paths.mjs` does), so worktrees share keys.
   The `data_dir()` default moves to the same shared root. `DATA_DIR` still wins.
10. **`IngestedPost`** lives in `services/content.py`, not `schemas.py`: it is not a
    response shape, and `schemas.py` is a shared file. No API response changes, so
    `pnpm types` is not needed.
11. **Demo creators (Claude picks them, Raul confirms at the end):** first run a candidate
    set of about 8 creators: Erika Isac, Selly, Iorga, INNA, Carla's Dreams, Theo Zeciu,
    Albert NBN and Costi Max. From prep-pack: Script A's ANDA
    needs a creator with a real paid post, and Erika Isac, Selly and Iorga are Buzz House
    movie cast. The paid-collab creator is chosen from real `is_sponsored = 1` TikTok rows or
    disclosure words in captions. That is cheaper than hunting by hand. Then the set is cut
    to 5–6 and recorded in the spec.

---

## Demo creators

To be filled in Task 7: the demo set, the paid post URL and the reason for each pick.
