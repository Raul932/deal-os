# Issue #5 — Layer 1 detection, the ledger and the creators API — design

Date: 2026-12-12 · Issue: #5 · Branch: `be/5-layer1-ledger` · Plan: `docs/superpowers/plans/2026-12-12-5-layer1-ledger.md`

## Context

Issue #5 (S1, H2–H3) turns the posts that #4 stores in `content_items` into the evidence
ledger. Layer 1 marks a post `paid_ad` when it names a brand and carries a paid signal. The
rows go to `brand_exposures`, and `GET /api/creators` and `/api/creators/{id}` serve real
SQLite data instead of fixtures. Gate S1 (#8) needs this: the demo story's real paid post
has to show in the Creators workspace with evidence that opens.

What's true today (found while planning):
- #4 is mid-build. Tasks 6–8 (ingest CLI, demo creators, the real paid post) have not run
  yet, so the database has no posts and the paid collab is unknown. Tasks 1–6 here need
  #4's Task 6 (`select_creators`). Tasks 7–8 need #4's Task 8 (real data in the DB).
- `brand_exposures` exists with a `severity` column. It stays NULL (AC 3).
- `app/api/creators.py` serves mocks and is already under the `scoped` router, so
  `X-Org-Id` is enforced. `tests/test_contract.py` compares both GET routes with their
  fixtures, and its "37 operations" test needs every operation covered.
  `services/orgs.py::_creator_summary` already builds a `CreatorSummary`, with
  `active_cooldowns_count=0` and a comment pointing here.
- Several brand names are ordinary words (Hell, Orange, Apple, Profi, Penny, Ciuc, and Bolt
  vs "Bolt Food"). YouTube music descriptions contain "Apple Music".
- TikTok cover URLs from Apify are signed and expire, often within a day.
- `pnpm data:push` already ships `data/media/frames` (`scripts/data.mjs`).


---

## Design

**Intent.** Every red badge at Gate S1 and on demo day opens real proof that still loads.
Layer 1 is cheap, rule-based and rerunnable, so a wrong row gets fixed in the dictionary or
the rules and disappears on the next run.

**Goals:** the 6 acceptance criteria of #5. **Non-goals:** severity (#10), spoken terms
(Layer 2, #15), frames (Layer 3, #16), `POST /api/creators` / import / reindex (#52), audience
(2c), sponsors API (#51), a `seed/watchlist.csv` (Radar). **Anti-goals:** a stored
`hard_block` or `soft_warning`, a `paid_ad` row with no paid signal, a fixture served from the
two creators routes, rows deleted by hand, evidence images that 403 on demo day.

**Approaches**

| Option | Trade-off | Picked |
|---|---|---|
| A. Brands and categories from the org's `sponsor_catalog`, spellings from `brand_terms.csv` plus the catalog's `name_variants`, `scripts/detect.py` reruns over stored posts | Org-scoped, no API calls on rerun, stable exposure IDs, #51's "save sponsor → rerun Layer 1" plugs straight in. An org with an empty catalog detects nothing until it adds sponsors | **Yes (Raul)** |
| B. One global dictionary from `brands.csv` + `brand_terms.csv` | A little simpler today; org-added sponsors are not detected and #51 reworks it | No |
| C. Detect only inside `ingest_creator` | Every dictionary fix needs a full re-ingest; a rerun script is needed anyway | No |

**Decisions (my calls unless marked)**

1. **Dictionary file** `backend/seed/brand_terms.csv`: `brand,term,match,notes`. `match` is
   - `word`: case- and diacritic-insensitive, whole word. It also matches `#term` and
     `@term`, because `#` and `@` are not letters.
   - `case`: diacritic-insensitive, case-sensitive, whole word (`ING`, `BRD`, `BT`, `Orange`,
     `Apple`, `Digi`, `Penny`, `Profi`, `Bolt`, `Uber`).
   - `tag`: counts only written as `#term` or `@term` (`#hell`, `@hellenergy`).
   - `exclude`: a phrase that cancels any hit of that brand inside it (`Apple Music`,
     `Orange is the new black`).
   Claude writes it: every brand in `brands.csv` gets its own name row, plus no-space /
   no-diacritic forms, the official handles and common misspellings (`Mc Donalds`,
   `Mekdonalds`, `Timisoreana`). A brand that has no row in the file (one an org adds itself)
   falls back to its name in `word` mode. Each catalog `name_variants` entry is added in
   `word` mode.
2. **Disclosure terms**: `backend/seed/disclosure_terms.csv` gets a `match` column,
   `anywhere` or `label`. `label` (for `publicitate`, `reclamă`) counts only when the term
   is alone on its line (punctuation and emoji ignored) or starts the post. Only
   `channel = text` rows are used. Spoken terms belong to Layer 2, and the TikTok flag is read
   from `is_sponsored`.
3. **Text scanned**: title + caption/description + each hashtag as `#name`, joined by
   newlines. Folding is **length-preserving** (each character maps to one character with its
   diacritic removed, `ș`/`ş` → `s`), so a match span points straight back into the original
   text for the snippet. Boundaries are "not a letter or digit" on the folded text, so `#ad`
   never matches `#adorpewolt`.
4. **Overlap**: a brand hit lying inside a longer hit of another brand is dropped (`Bolt`
   inside `Bolt Food`, `Uber` inside `Uber Eats`).
5. **Rules** (AC 2). For each brand hit in a post:
   - with a strong term anywhere in the post → `paid_ad`, confidence 0.9
   - with `is_sponsored = 1` → `paid_ad`, 0.95
   - with a weak term **on the same line** as the brand hit → `paid_ad`, 0.6
   - none of these → nothing is stored
   With several signals, the highest confidence wins. Several brands in one paid post give
   one row per brand.
6. **Sponsored with no brand found (Raul):** no row. `detect.py` lists the post as
   "sponsored, brand unknown" for hand-check. The fix is a new term in `brand_terms.csv`.
   A post with no `posted_at` is skipped and listed too, because `posted_at` is NOT NULL.
7. **Ledger write.** Two columns are added through `ADDED_COLUMNS`: `detector TEXT`
   (`'layer1_text'`) and a unique index on `(content_item_id, brand, detector)`, created
   after the columns exist. Per scanned post: upsert the detected rows (IDs stay stable for
   cooldowns and offers), then delete that post's `layer1_text` rows that were not detected
   this time. Stored on each row: creator, content item, brand, category (from the org's
   catalog), `paid_ad`, `evidence_url` (the post URL), `matched_text`, `posted_at`,
   `confidence`, and for TikTok `evidence_frame_path`. `severity` and `timestamp_sec` stay
   NULL.
8. **`matched_text`** is the original text about 60 characters either side of the brand hit,
   with whitespace collapsed, plus the signal in brackets: `…folosiți codul EMAG10… [#ad]` or
   `[TikTok paid partnership]`.
9. **Cover image (Raul: download locally).** For a TikTok exposure, `detect` downloads
   `content_items.cover_image_url` once to `data/media/frames/<platform>-<external_id>.jpg` (the post's stable key; row IDs change
   when the DB is rebuilt).
   It keeps the file if it already exists, checks the content type is `image/*`, and times
   out after 30 s. It stores the relative path `media/frames/<platform>-<external_id>.jpg`. The
   file is its own cache, keyed by the post: the signed URL changes on every scrape, so
   hashing it would cache nothing. This is a deliberate exception to the "external calls are
   cached under `data/cache/`" rule in CLAUDE.md: covers are binary evidence files that
   `data:push` ships, so they live under `data/media/`. With `DEMO_MODE=1` it never downloads. If the download
   fails (for example an expired URL), the path stays NULL and `detect.py` prints "cover
   missing: rerun ingest --refresh for <creator>". `data:push` already ships `media/frames`.
10. **Serving media**: `GET /media/{path}` on the app, with `include_in_schema=False`, so the
    contract and `pnpm types` do not change. It serves only files that resolve inside
    `data_dir()/media`, and returns 404 otherwise. Covers are public: the route has no org
    check, because evidence images are loaded by `<img>` tags that cannot send `X-Org-Id`.
    File names are guessable, so this is acceptable for the hackathon demo only; real
    multi-tenant use needs signed or org-scoped URLs. The API builds
    `evidence_frame_url = str(request.base_url) + evidence_frame_path`.
11. **Creators API** (`services/creators.py`, called from `api/creators.py`), always filtered by
    the `X-Org-Id` org:
    - `GET /api/creators?is_roster=` gives `CreatorSummary` rows ordered roster first, then by name.
      `entity_name` comes from a LEFT JOIN on `entities`. `paid_exposures_count` counts the
      `paid_ad` rows, and `active_cooldowns_count` counts the active cooldowns (below).
    - `GET /api/creators/{id}` gives a `CreatorProfile`, or 404 "Creator not found" for a
      creator in another org.
      - `metrics`: the stored median and ratio, `content_items_count`, and `posts_per_week`
        = (n − 1) / (days between the newest and oldest of the 10 most recent dated posts / 7).
        It is NULL when n < 2 or the span is 0.
      - `exposures` are newest first. `estimated_audience` and `verified_audience` are
        `None` until 2c / #39, never mock data. `tone_summary` comes from its column.
    - **Cooldown** (per creator and brand, from the latest `paid_ad`): `started_at` is the
      post date, `ends_at` is `started_at` + the brand's `cooldown_days` from the org's
      catalog (60 if the brand is missing), `days_left` = `ends_at` − today. A cooldown is
      active when `days_left` ≥ 0. Today is injectable for tests.
    - POST / import / reindex stay stubs (#52). Response models are unchanged, so no
      `pnpm types`. The fixtures stay in `contracts/mocks/`, because the frontend uses them.
12. **`scripts/detect.py`**: `uv run python -m scripts.detect [NAME ...] [--org SLUG]`. The
    default is the demo org and all its creators, and creators are picked with `select_creators`
    from #4. It prints, per creator, the posts scanned and the rows written and removed. Then
    it prints every `paid_ad` row (creator, brand, platform, date, URL, matched text, cover
    ok/missing), the "sponsored, brand unknown" posts and the posts skipped for having no
    date. The service entry point is `detect_creator(conn, org_id, creator_id)`, so #51 and
    #52 can call it. It runs right after ingest, while the cover URLs are fresh.
13. **Contract test**: `GET /api/creators` and `GET /api/creators/{creator_id}` leave
    `JSON_CASES`. They join a `REAL_CASES` set that still runs the missing/unknown-org check
    and counts toward the 37 operations, and their real behaviour is tested in
    `tests/test_creators_api.py`.
14. **Hand-check** (AC 6): open every demo creator's `paid_ad` post in Chrome and compare it
    with the row. Fix a wrong row through `brand_terms.csv` (`exclude`/`case`/`tag`) or the
    rules, never by deleting it, then rerun `detect.py`. The table of results goes in the PR
    body.
15. **Bulk run** (in "What to build", not an AC): once Gate S1 passes, run ingest + detect for
    the rest of the roster in the background. This needs the other roster creators' handles in
    `creators.csv`. The watchlist waits for a `seed/watchlist.csv`, which does not exist yet.

---

