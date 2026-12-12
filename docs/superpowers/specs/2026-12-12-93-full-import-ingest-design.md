# Full ingest of the Chrome/Apify imports (issue #93) — design

## Design (approved approach)

- **Keep 50 posts** per platform. `median_views_10` is unchanged: `METRICS_SQL` (`backend/app/services/content.py`) already takes the newest 10 with views, across platforms. Instagram Reel views will count toward it (real views; prices shift slightly — accepted).
- **Instagram:** `data/imports/apify/instagram/<handle>.json` (not `chrome/instagram/` as #93 says; #93's criteria are updated to match). `external_id` = `shortCode` (the screenshot name and the URL key). Sponsored = `paidPartnershipLabel` or `isSponsored`. `displayUrl` is null, so no cover. Co-author accounts that the caption does not already mention are appended to the caption as a last line `Co-authors: @a @b`, so brand matching sees them. No file → no posts, not an error. The `_campaign_*.json` file (mostly outside creators) is out of scope: it belongs to #92 discovery.
- **YouTube:** fetch the newest 50 uploads; read `data/imports/chrome/youtube/<key>.json` where key = handle without `@`, trailing dots, lowercased (`@AndreiBanuta.` → `andreibanuta`); flagged IDs missing from the 50 are fetched by ID (`videos.list`, ≤50 per call); `is_sponsored = paidPromotion`. No file → all false.
- **Paid signal label** names the platform: `TikTok paid partnership`, `Instagram paid partnership`, `YouTube paid promotion`.
- **Screenshot evidence:** if `data/imports/chrome/<platform>/screens/<external_id>.png` exists, it is copied to `media/frames/<platform>-<id>.png` and becomes `evidence_frame_path` (it shows the paid label), for any platform; else TikTok falls back to the cover download as today. `media/frames` is already in `pnpm data:push`.
- **Brands:** add the brands of the unmatched sponsored posts to `backend/seed/brands.csv` (+ terms in `brand_terms.csv`, + `jewelry`/`snacks` in `categories.yaml` if needed) and load them into the demo org with `import_sponsors_csv`. Add brand-account terms (`pepsiromania`, `emagromania`, `kfcromania`, `tuborgsound`, `banca_transilvania`, `brd_groupesocietegenerale`…) because `_`-free joined handles do not match the brand word.
- **Non-goals:** discovery/outside creators (#91/#92), new frontend, Apify calls (every roster handle has an import file).

