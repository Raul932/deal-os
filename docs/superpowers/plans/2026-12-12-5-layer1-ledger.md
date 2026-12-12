# Layer 1 detection, the ledger and the creators API (issue #5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (no reviewer subagents: the repo's pipeline reviews PRs). Steps use checkbox (`- [ ]`) syntax for tracking. Raul says when to start and which tasks to run.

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

**Files the executor writes first (Task 1):** this whole file goes to
`docs/superpowers/plans/2026-12-12-5-layer1-ledger.md`, and Context + Design go to
`docs/superpowers/specs/2026-12-12-5-layer1-ledger-design.md`.

**Goal:** `scripts/detect.py` writes the demo creators' real paid collaborations to
`brand_exposures` from their stored posts, and `/api/creators` and `/api/creators/{id}`
return them from SQLite for the org in `X-Org-Id`.

**Architecture:** `services/detection.py` is pure. It loads the dictionary and matches text,
with no DB and no network. `services/ledger.py` runs one creator: it reads the posts,
calls the matcher, upserts and prunes `layer1_text` rows, and fetches TikTok covers through
`services/media.py`. `services/creators.py` builds the API shapes (summary, profile,
exposures, cooldowns) and replaces `orgs._creator_summary`. `api/media.py` serves files under
`data/media`, hidden from the OpenAPI schema.

**Tech Stack:** Python 3.11, `uv`, FastAPI, stdlib `sqlite3`, `re`, `unicodedata`, `csv`,
`httpx2` (cover download, `MockTransport` in tests), pytest, ruff, pyright strict.

**Spec:** `docs/superpowers/specs/2026-12-12-5-layer1-ledger-design.md` (the Design section
below).

---

## Design (→ spec file)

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
   `content_items.cover_image_url` once to `data/media/frames/cover-<content_item_id>.jpg`.
   It keeps the file if it already exists, checks the content type is `image/*`, and times
   out after 30 s. It stores the relative path `media/frames/cover-<id>.jpg`. The
   file is its own cache, keyed by the post: the signed URL changes on every scrape, so
   hashing it would cache nothing. With `DEMO_MODE=1` it never downloads. If the download
   fails (for example an expired URL), the path stays NULL and `detect.py` prints "cover
   missing: rerun ingest --refresh for <creator>". `data:push` already ships `media/frames`.
10. **Serving media**: `GET /media/{path}` on the app, with `include_in_schema=False`, so the
    contract and `pnpm types` do not change. It serves only files that resolve inside
    `data_dir()/media`, and returns 404 otherwise. The API builds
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

## Global Constraints

- Branch `be/5-layer1-ledger` from `be/4-ingest-demo-creators`. Once #4 merges:
  `git rebase --onto origin/main be/4-ingest-demo-creators`.
- Python only via `uv run …` from `backend/`. No new dependencies.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright` (strict) and
  `uv run pytest -q` pass at every commit. Line length 100.
- Lane: edit only `backend/` and `docs/superpowers/`. Do not touch `schemas.py`,
  `contracts/`, `.env.example`, `frontend/`, root `package.json`, `scripts/`, `CLAUDE.md`,
  `.claude/` or `.github/`. Response models do not change, so `pnpm types` is not needed.
  The `/media` route has `include_in_schema=False`.
- Every file read or written passes `encoding="utf-8"`. JSON is written with `ensure_ascii=False`.
- Never write `hard_block`, `soft_warning`, `clean` or `prior_partner` to `brand_exposures`.
- Tests never touch the network: `httpx2.MockTransport` or fake functions only.
- Never edit issues other than #5, and never run `fresh-repo/create-issues.mjs`.
- Never push to `main`, never force-push, never `--no-verify`. No agent code reviews.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A brand name that is also a common word ("what the hell", "Listen on Apple Music",
   "Bolt Food" in a post) never becomes a paid row for the wrong brand (Task 3).
2. `#ad` written inside a longer hashtag (`#adorpewolt`, `#adidas`) is not a disclosure,
   while `#adorpewolt` still names Wolt (Task 3).
3. Romanian diacritics in both forms (comma `ș ț` and legacy cedilla `ş ţ`), and text with
   no diacritics, match the same disclosure term. The snippet keeps the original characters
   (Task 3).
4. A rerun after a dictionary fix removes the wrong row and keeps the right row's `id`
   (Task 4).
5. An expired cover URL (403) or a non-image reply still writes the exposure, with
   `evidence_frame_path` NULL, and reports it without crashing. `/media/../deal_os.db` is a
   404 (Tasks 4 and 5).

## File Structure

```
backend/
  seed/brand_terms.csv            (new) brand,term,match,notes
  seed/disclosure_terms.csv       (modify) + match column
  app/models/db.py                (modify) detector column + unique index
  app/services/cache.py           (modify) _demo_mode → public demo_mode
  app/services/detection.py       dictionary types and loaders, fold, matching, detect_post
  app/services/media.py           frame_rel_path, download_cover
  app/services/ledger.py          detect_creator, DetectReport
  app/services/creators.py        creator_summary, list_creator_summaries, list_exposures,
                                  active_cooldowns, posts_per_week, get_creator_profile
  app/services/orgs.py            (modify) _creator_summary → creators.creator_summary
  app/api/creators.py             (modify) GET routes real
  app/api/media.py                (new) GET /media/{path}, hidden from the schema
  app/main.py                     (modify) include media router
  scripts/detect.py               CLI
  tests/test_brand_terms.py, test_detection.py, test_ledger.py, test_creators_api.py,
  tests/test_media.py, test_contract.py (modify), test_db.py (modify)
```

---

### Task 1: Branch and docs

- [ ] **Step 1:** Check that #4's Task 6 is committed on `be/4-ingest-demo-creators`
      (`app/services/ingest.py` defines `select_creators`). If it isn't, stop and tell Raul.
- [ ] **Step 2:** `git switch be/4-ingest-demo-creators && git switch -c be/5-layer1-ledger`
- [ ] **Step 3:** Write the spec file (Context + Design) and the plan file (all of this
      document) to the paths given under Context.
- [ ] **Step 4:** Commit: `Plan issue #5: Layer 1 detection, the ledger and the creators API`.

### Task 2: The brand dictionary and disclosure terms (AC 1)

**Files:** Create `seed/brand_terms.csv`, `app/services/detection.py` (types and loaders
only), and `tests/test_brand_terms.py`. Modify `seed/disclosure_terms.csv`.

**Interfaces — Produces** (in `app/services/detection.py`):
- `MatchMode = Literal["word", "case", "tag", "exclude"]`
- `@dataclass(frozen=True) class BrandTerm`: `brand: str`, `term: str`, `match: MatchMode`
- `@dataclass(frozen=True) class Brand`: `name: str`, `category: str`, `terms: tuple[BrandTerm, ...]`
- `@dataclass(frozen=True) class DisclosureTerm`: `term: str`, `strength: Literal["strong", "weak"]`, `match: Literal["anywhere", "label"]`
- `BRAND_TERMS_PATH = SEED_DIR / "brand_terms.csv"` and `DISCLOSURE_TERMS_PATH = SEED_DIR / "disclosure_terms.csv"`
- `load_brand_terms(path: Path = BRAND_TERMS_PATH) -> list[BrandTerm]`. An unknown `match` raises `ValueError`.
- `load_disclosure_terms(path: Path = DISCLOSURE_TERMS_PATH) -> list[DisclosureTerm]`. Only rows with `channel == "text"` are returned.
- `org_brands(conn: sqlite3.Connection, org_id: int, terms: Sequence[BrandTerm]) -> list[Brand]`.
  It returns one `Brand` per `sponsor_catalog` row of the org. The terms are the file rows
  whose brand equals the catalog brand (case-insensitive). If there are none, the term is
  `BrandTerm(brand, brand, "word")`. Each `name_variants_json` entry is then added as `word`.

- [ ] **Step 1: Failing tests** in `tests/test_brand_terms.py`:
  - `test_every_brand_has_a_row`: every `brand` in `seed/brands.csv` appears in
    `load_brand_terms()` with at least one non-`exclude` row.
  - `test_no_unknown_brand`: every brand in the file exists in `brands.csv` (exact spelling).
  - `test_ambiguous_names_are_not_plain_words`: for `Hell`, `Orange`, `Apple`, `Bolt`,
    `Profi` and `Penny`, no row has `match == "word"` with `term` equal to the brand name
    case-insensitively.
  - `test_disclosure_terms_load`: `#ad` is strong/anywhere, `publicitate` is strong/label,
    `cod de reducere` is weak/anywhere, and no spoken or platform term is returned.
  - `test_org_brands` (on the `conn`/`org` fixtures, plus `add_sponsor` for Pepsi with
    `name_variants=["Pepsi Twist"]` and for "Local Shop", which has no file row): Pepsi's
    terms include the file rows plus `("Pepsi Twist", "word")`. "Local Shop" has exactly
    `("Local Shop", "word")`. A second org gets `[]`.
- [ ] **Step 2:** `uv run pytest tests/test_brand_terms.py -q`. Expected: fails with ImportError.
- [ ] **Step 3:** Write `seed/brand_terms.csv` for all 68 brands, following Design 1.
      Include each brand's official TikTok/Instagram handle where you know it, such as
      `@emag.ro`, `@lidlromania` and `@hellenergy`. Add `exclude` rows for `Apple Music`,
      `Apple TV` and `Orange is the new black`. Add the `match` column to `seed/disclosure_terms.csv`: `label` for
      `publicitate` and `reclamă`, `anywhere` for every other row.
- [ ] **Step 4:** Implement the types and loaders. `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `Add the brand dictionary and disclosure match modes (#5)`.

### Task 3: Layer 1 matching (AC 2)

**Files:** Modify `app/services/detection.py`. Create `tests/test_detection.py`.

**Interfaces — Produces:**
- `fold(text: str, *, keep_case: bool = False) -> str`: the same length as `text`. Each
  character becomes the first character of its NFKD form, lower-cased unless `keep_case`
  (lowered only when that stays one character).
- `post_text(title: str | None, caption: str | None, hashtags: Sequence[str]) -> str`: the
  non-empty parts joined with `"\n"`, with the hashtags on one line as `#name`.
- `@dataclass(frozen=True) class BrandHit`: `brand: str`, `start: int`, `end: int`
- `find_brand_hits(text: str, brands: Sequence[Brand]) -> list[BrandHit]`, sorted by start
- `@dataclass(frozen=True) class DisclosureHit`: `term: DisclosureTerm`, `start: int`, `end: int`
- `find_disclosures(text: str, terms: Sequence[DisclosureTerm]) -> list[DisclosureHit]`
- `@dataclass(frozen=True) class Detection`: `brand: str`, `category: str`, `confidence: float`, `matched_text: str`
- `detect_post(text: str, is_sponsored: bool, brands: Sequence[Brand], disclosures: Sequence[DisclosureTerm]) -> list[Detection]`: at most one per brand (Design 5)
- `snippet(text: str, start: int, end: int, signal: str, width: int = 60) -> str`
- `CONFIDENCE = {"platform": 0.95, "strong": 0.9, "weak": 0.6}` and `PLATFORM_SIGNAL = "TikTok paid partnership"`

Matching: each term is folded the same way as the text (`keep_case` for `case`), escaped,
with runs of spaces replaced by `\s+`. It is wrapped in `(?<![0-9a-z])…(?![0-9a-z])`, using
`(?<![0-9A-Za-z])` for `case`. For `tag`, the term must be preceded by `#` or `@`. A hit
inside an `exclude` span of the same brand is dropped, and so is a hit lying inside a longer
hit of another brand (Design 4).

- [ ] **Step 1: Failing tests** (build `Brand` and `DisclosureTerm` lists by hand, plus one
      test on the real seed files):
  - `test_brand_and_strong_term_is_paid`: `"Comandă acum pe Glovo! #ad"` gives one
    `Detection("Glovo", "food_delivery", 0.9, …)`, and `matched_text` contains `Glovo` and
    ends with `[#ad]`.
  - `test_brand_and_is_sponsored_is_paid`: `"Noul meu favorit @lidlromania"` with
    `is_sponsored=True` gives Lidl at 0.95 with `[TikTok paid partnership]`.
  - `test_weak_term_needs_brand_on_same_line`: `"cod de reducere ANDA10 la eMAG"` gives
    eMAG at 0.6. `"cod de reducere ANDA10\nAm fost la eMAG ieri"` gives `[]`, and
    `"cod de reducere ANDA10"` (no brand) gives `[]`.
  - `test_brand_without_signal_is_never_paid`: `"Mulțumesc Coca-Cola pentru vară 🔥"` gives `[]`.
  - `test_sponsored_without_brand_gives_nothing`: an unknown brand with `is_sponsored=True` gives `[]`.
  - `test_common_words` (Review Focus 1): `"what the hell #ad"` gives no Hell detection.
    `"Listen on Apple Music #ad"` gives no Apple. `"Bolt Food te duce #ad"` gives Bolt Food only.
  - `test_ad_inside_longer_hashtag` (Review Focus 2): `"#adorpewolt cu Wolt"` gives `[]`
    with no `is_sponsored`. With a strong term added, it gives Wolt, and
    `find_disclosures("#adidas #adorpewolt", terms)` gives `[]`.
  - `test_diacritics_both_forms` (Review Focus 3): `"colaborare plătită cu Orange"`,
    `"colaborare platita cu Orange"` and `"colaborare plătită cu Orange"` written with the
    legacy cedilla `ţ` each give Orange. The snippet of the first contains `plătită` exactly.
  - `test_case_mode`: `"ING"` hits ING, while `"going"` and `"ing"` do not.
  - `test_label_term`: `"Publicitate\nGlovo e cel mai rapid"` is paid. `"Fără publicitate, doar Glovo"` is not.
  - `test_fold_keeps_length`: for `"Mulțumesc ş 🔥 ẞ"`, `len(fold(s)) == len(s)`.
  - `test_real_dictionary_smoke`: with `org_brands` on a seeded demo org,
    `detect_post("Mulțumim eMAG! #publicitate", …)` gives eMAG / ecommerce.
- [ ] **Step 2:** `uv run pytest tests/test_detection.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `Add Layer 1 text matching (#5)`.

### Task 4: Ledger write and TikTok covers (AC 3)

**Files:** Create `app/services/media.py`, `app/services/ledger.py` and
`tests/test_ledger.py`. Modify `app/models/db.py`, `tests/test_db.py` and
`app/services/cache.py` (rename `_demo_mode` → `demo_mode` and update its caller).

**Interfaces:**
- Consumes: `load_brand_terms`, `load_disclosure_terms`, `org_brands`, `post_text` and
  `detect_post` (Tasks 2–3), plus `data_dir` and `demo_mode`.
- Produces:
  - `db.py`: `ADDED_COLUMNS` gets `("brand_exposures", "detector", "TEXT")`. After
    `_ensure_columns`, `create_tables` runs `CREATE UNIQUE INDEX IF NOT EXISTS
    ux_exposure_detector ON brand_exposures (content_item_id, brand, detector)`.
  - `media.py`:
    - `frame_rel_path(content_item_id: int) -> str` returns `"media/frames/cover-{id}.jpg"`
    - `download_cover(content_item_id: int, url: str | None, http: httpx2.Client | None = None) -> str | None`
      returns the relative path when the file exists, or once a 2xx `image/*` reply is
      written atomically. It returns `None` when the URL is empty, on a non-2xx or non-image
      reply, on `httpx2.HTTPError`, or when `demo_mode()` is on and the file is missing. It
      never raises.
  - `ledger.py`:
    - `DETECTOR = "layer1_text"`
    - `@dataclass class PaidRow`: `creator: str`, `brand: str`, `platform: str`, `posted_at: str`, `url: str`, `matched_text: str`, `cover: str | None`
    - `@dataclass class DetectReport`: `creator: str`, `scanned: int = 0`, `written: int = 0`,
      `removed: int = 0`, plus the lists `paid: list[PaidRow]`, `brand_unknown: list[str]`
      (URLs), `undated: list[str]` (URLs) and `covers_missing: list[str]` (URLs), each
      defaulting to empty (`field(default_factory=list)`)
    - `detect_creator(conn, org_id: int, creator_id: int, *, brands: Sequence[Brand] | None = None, disclosures: Sequence[DisclosureTerm] | None = None, http: httpx2.Client | None = None) -> DetectReport`.
      It raises `ValueError` when the creator is not in the org. Upsert SQL:
      `INSERT … ON CONFLICT (content_item_id, brand, detector) DO UPDATE SET category,
      matched_text, confidence, posted_at, evidence_url, evidence_frame_path =
      COALESCE(excluded.evidence_frame_path, brand_exposures.evidence_frame_path)`. After
      the upserts, it deletes the post's `DETECTOR` rows whose brand was not detected, and
      commits once per creator.

- [ ] **Step 1: Failing tests** (on the `conn` and `org` fixtures plus a helper
      `make_creator_with_posts(conn, org_id, posts: list[IngestedPost]) -> int` that uses
      `add_creator` and `upsert_content_items`; the sponsors come from
      `import_sponsors_csv(conn, org.id, brands.csv text)`):
  - `test_db.py::test_detector_column_and_index`: the column exists, and the index exists
    on a DB created with the old `brand_exposures` DDL.
  - `test_row_stores_evidence` (AC 3): a TikTok post `"Comandă pe Glovo #ad"` with a cover
    URL served by a `MockTransport` (200, `image/jpeg`). The row has `creator_id`,
    `content_item_id`, brand `Glovo`, category `food_delivery`, `exposure_type == "paid_ad"`,
    `evidence_url == post.url`, `matched_text` containing `Glovo`, `posted_at == post.posted_at`,
    `evidence_frame_path == "media/frames/cover-<id>.jpg"`, and the file exists under `DATA_DIR`.
  - `test_never_stores_severity` (AC 3): after detecting 3 paid posts,
    `SELECT COUNT(*) FROM brand_exposures WHERE severity IS NOT NULL` is 0.
  - `test_youtube_row_has_no_frame`: a YouTube paid post has `evidence_frame_path IS NULL`
    and causes no download.
  - `test_rerun_is_idempotent_and_prunes` (Review Focus 4): two paid brands in one post give
    2 rows. Rerun with a dictionary where one brand has an `exclude` covering its text: the
    removed brand's row is gone, the other row keeps its `id`, and `report.removed == 1`.
  - `test_cover_failure_still_writes` (Review Focus 5): a 403, and separately a 200 with
    `text/html`, both write the row with `evidence_frame_path IS NULL`, and the URL is in
    `report.covers_missing`.
  - `test_existing_cover_not_refetched`: a second run makes 0 transport calls.
  - `test_demo_mode_never_downloads`: with `DEMO_MODE=1` and no file, there are 0 transport
    calls and the frame path is NULL.
  - `test_brand_unknown_and_undated_are_reported`: an `is_sponsored` post with no brand ends
    up in `brand_unknown`, and a paid post with `posted_at=None` ends up in `undated`.
    Neither writes a row.
  - `test_other_org_creator_raises`: `detect_creator(conn, other_org.id, creator_id)` raises `ValueError`.
- [ ] **Step 2:** `uv run pytest tests/test_ledger.py tests/test_db.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `Write Layer 1 paid exposures to the ledger with TikTok covers (#5)`.

### Task 5: Creators API on real data, and media serving (AC 5)

**Files:** Create `app/services/creators.py`, `app/api/media.py`,
`tests/test_creators_api.py` and `tests/test_media.py`. Modify `app/api/creators.py`,
`app/services/orgs.py`, `app/main.py` and `tests/test_contract.py`.

**Interfaces:**
- Consumes: the `brand_exposures` rows from Task 4 and `content_items` from #4.
- Produces (`app/services/creators.py`; it must not import `orgs.py`):
  - `DEFAULT_COOLDOWN_DAYS = 60`
  - `active_cooldowns(conn, org_id: int, creator_id: int | None, today: date) -> list[Cooldown]`:
    per (creator, brand) with its latest `paid_ad` (Design 11), sorted by `ends_at`
  - `creator_summary(conn, creator_id: int, today: date) -> CreatorSummary`
  - `list_creator_summaries(conn, org_id: int, is_roster: bool | None, today: date) -> list[CreatorSummary]`
  - `list_exposures(conn, org_id: int, creator_id: int, media_base: str) -> list[Exposure]`:
    joined with `content_items` for `platform`, `post_url` and `external_id`, newest first.
    `evidence_frame_url = media_base + evidence_frame_path`, or `None`
  - `posts_per_week(conn, creator_id: int) -> float | None`, rounded to 1 decimal
  - `get_creator_profile(conn, org_id: int, creator_id: int, media_base: str, today: date) -> CreatorProfile | None`
  - `orgs._creator_summary(conn, creator_id)` now returns `creator_summary(conn, creator_id, date.today())`.
  - `api/creators.py`: `list_creators(conn: Db, org: CurrentOrg, is_roster: bool | None = None)` and
    `get_creator(creator_id: int, request: Request, conn: Db, org: CurrentOrg)`, which returns 404
    `"Creator not found"`. Both use the module-level `today() -> date` (returns
    `date.today()`; tests monkeypatch it) and `str(request.base_url)`.
  - `api/media.py`: `router = APIRouter()` and `@router.get("/media/{path:path}",
    include_in_schema=False) def get_media(path: str) -> FileResponse`. It resolves
    `data_dir()/"media"/path` and returns 404 unless the result is a file inside
    `(data_dir()/"media").resolve()`. `main.py` includes it with `app.include_router(media.router)`.

- [ ] **Step 1: Failing tests** in `tests/test_creators_api.py` (a seeded org with 2 creators
      plus posts and exposures, and a second org with 1 creator, using the Task 4 helper;
      `today` is fixed by monkeypatching a `today()` helper in `api/creators.py`):
  - `test_list_is_org_scoped` (AC 5): org A's header returns only org A's 2 creators. Org B
    returns its 1. Neither response equals `fixture_as_json("creators")`.
  - `test_is_roster_filter`: `?is_roster=false` returns only the watchlist creator.
  - `test_summary_counts`: a creator with one `paid_ad` for Glovo posted 10 days before
    `today` has `paid_exposures_count == 1` and `active_cooldowns_count == 1`. The same
    exposure at 61 days gives a cooldown count of 0 (Glovo's catalog cooldown is 60).
  - `test_profile_returns_exposure_with_evidence` (AC 4, offline version): the profile's
    `exposures[0]` has brand, `platform == "tiktok"`, `post_url`, `evidence_url`,
    `matched_text` and `evidence_frame_url == "http://testserver/media/frames/cover-<id>.jpg"`.
    `cooldowns[0].days_left == 50`. `estimated_audience` and `verified_audience` are `None`.
  - `test_profile_metrics`: `content_items_count` is correct, and `posts_per_week` equals a
    hand value for 3 posts spread over 14 days (`2 / 2 == 1.0`).
  - `test_other_org_creator_is_404`: org B's header on org A's creator ID returns 404
    `"Creator not found"`.
  - `test_media.py::test_serves_cover`: a file written at `DATA_DIR/media/frames/cover-1.jpg`
    returns 200 with the bytes. `test_traversal_is_404` (Review Focus 5): `/media/../deal_os.db`
    and `/media/%2e%2e/deal_os.db` return 404. `test_media_not_in_schema`: no OpenAPI path
    starts with `/media`.
  - `test_contract.py`: remove the two GET creators cases from `JSON_CASES` and add
    `REAL_CASES: list[Case]` with them. The missing/unknown-org test is parametrized over
    `JSON_CASES + REAL_CASES`, and the 37-operations test unions `REAL_CASES`.
- [ ] **Step 2:** `uv run pytest tests/test_creators_api.py tests/test_media.py tests/test_contract.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Remove the `mock`/`mock_list` imports from `creators.py` only
      where they are no longer used (POST / import / reindex keep their stubs).
- [ ] **Step 4:** `uv run pytest -q && uv run pyright && uv run ruff check . && uv run ruff format --check .`.
      Then, from the repo root, run `pnpm types` and check `git status` shows no change to
      `contracts/` or `frontend/lib/types.ts`. Expected: all clean, no contract diff.
- [ ] **Step 5:** Commit: `Serve creators and their ledger from SQLite (#5)`.

### Task 6: `scripts/detect.py`

**Files:** Create `scripts/detect.py`, and add `test_detect_cli` to `tests/test_ledger.py`.

**Interfaces:**
- Consumes: `detect_creator`, `DetectReport` (Task 4), `select_creators` (#4,
  `app/services/ingest.py`), `DEMO_ORG_NAME`, `slugify`, `get_org_by_slug`, `create_tables`.
- Produces: `main(argv: Sequence[str] | None = None) -> int`.
  `uv run python -m scripts.detect [NAME ...] [--org SLUG]`. The default org is the demo
  org. No names means all of the org's creators (roster and watchlist). Output, in order:
  - one line per creator: `<name>: scanned N, written W, removed R`
  - a `PAID` block, one line per row: `creator | brand | platform | date | url | matched_text | cover ok|missing`
  - a `SPONSORED, BRAND UNKNOWN` block of URLs
  - a `NO POST DATE` block
  - `cover missing: rerun ingest --refresh for <creator>` for each creator with missing covers
  It returns 0, or 2 for an unknown org or creator name.

- [ ] **Step 1: Failing test** `test_detect_cli`: on a temp DB with the demo org seeded
      through `seed_demo_org` and one paid post, `main(["Selly"])` returns 0, and
      `capsys` output contains `Selly: scanned 1, written 1` and the post URL under `PAID`.
      `main(["Nobody"])` returns 2.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Call `create_tables` first, so an older DB gets the new column.
- [ ] **Step 4:** `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit: `Add scripts/detect.py (#5)`.

### Task 7: Real data: the demo story's paid post and the hand-check (AC 4, AC 6)

Needs #4 Task 8 done: the demo creators ingested, and the paid post URL recorded in the #4
spec under "Demo creators".

- [ ] **Step 1:** `uv run python -m scripts.seed_org`, then `uv run python -m scripts.detect`
      for the demo creators by name. Expected: the #4 paid post's URL is in the `PAID` block.
      If it is missing, find out which term or rule missed it, fix `brand_terms.csv` or the
      rules (adding a test in `test_detection.py` for that text), and rerun.
- [ ] **Step 2 (AC 4):** `pnpm dev`, then
      `curl -s -H "X-Org-Id: <demo id>" localhost:8000/api/creators/<id>`. Expected: the
      exposure, with that post's `post_url` and `matched_text`. For TikTok,
      `evidence_frame_url` opens an image in Chrome.
- [ ] **Step 3 (AC 5):** `curl` `/api/creators` with the demo org ID gives the demo creators
      with real metrics. With a new empty org's ID (`POST /api/orgs`) it gives `[]`.
- [ ] **Step 4 (AC 6):** Open every `paid_ad` post from the `PAID` block in Chrome. Record
      per row: correct brand, correct paid signal, OK / wrong. Fix each wrong row through
      `brand_terms.csv` (`exclude`/`case`/`tag`) or the rules, with a regression test, then
      rerun Step 1. Never `DELETE` a row by hand. Repeat until every row is right. Also check
      the `SPONSORED, BRAND UNKNOWN` posts: add the missing brand term when the brand is in
      the catalog.
- [ ] **Step 5:** Commit any dictionary or rule fixes: `Fix Layer 1 false positives from the hand-check (#5)`.

### Task 8: Acceptance, PR and the bulk run

- [ ] **Step 1:** `pnpm check` from the repo root. Expected: backend, frontend and contract green.
- [ ] **Step 2:** Tick #5's checklist and criteria (`gh issue edit 5`, this issue only).
      Update this plan file if anything changed.
- [ ] **Step 3:** Push and run `gh pr create`, with "Closes #5", the hand-check table from
      Task 7 Step 4, the `/api/creators/{id}` excerpt for the paid post, and the base
      branch: `main` if #4 has merged (rebase first), otherwise `be/4-ingest-demo-creators`.
- [ ] **Step 4:** `gh pr checks --watch`. Merge per CLAUDE.md step 6, only when all three
      checks are green and #4 is already in `main`.
- [ ] **Step 5 (after Gate S1 passes, ask Raul first):** fill the remaining roster
      creators' handles in `creators.csv` the same way as #4 Task 7. Then run in the
      background: `scripts.ingest --roster` followed by `scripts.detect`. The watchlist
      waits for `seed/watchlist.csv`.

## Verification (end to end)

1. `uv run pytest -q` (all offline) and `pnpm check` are green. `pnpm types` gives no diff.
2. `scripts.detect` on the demo creators lists the real paid post from #4 under `PAID`.
3. `curl -H "X-Org-Id: <demo>" localhost:8000/api/creators/<id>` returns that exposure. Its
   `post_url` opens the real post in Chrome, and for TikTok its `evidence_frame_url` shows
   the cover.
4. The same call with another org's ID returns 404. `/api/creators` with an empty org returns `[]`.
5. `sqlite3 data/deal_os.db "SELECT COUNT(*) FROM brand_exposures WHERE severity IS NOT NULL"` returns 0.
6. The hand-check table in the PR covers every demo `paid_ad` row, all OK.

## Build notes (2026-12-12)

Tasks 1–7 done. Decisions taken while building:

- Word boundaries are "not a Unicode letter or digit" rather than ASCII `[0-9a-z]`, and `_`
  counts as a boundary, so `@glovo_ro` names Glovo.
- `covers_missing` and the CLI's cover column read the stored frame path (after `COALESCE`),
  so a failed re-download is not reported when an older cover is on disk.
- `list_exposures` inner-joins `content_items`: `Exposure.platform` and `post_url` are
  required, and every Layer 1 row has a post.
- The CLI's `PAID` lines show `cover ok|missing` for TikTok rows only.
- `scripts.detect` forces UTF-8 stdout: captions carry emoji and a Windows console is cp1252.

Real run on the 7 demo creators: 4 `paid_ad` rows, all hand-checked by Raul against the live
posts and correct. One "sponsored, brand unknown" post (Theo Zeciu, 7714013563924253974):
the caption names no brand, so no row is written; it is sponsored, as expected.

| Creator | Brand | Platform | Date | Signal | Check |
|---|---|---|---|---|---|
| Selly | Coca-Cola | tiktok | 2026-12-08 | TikTok paid partnership (+ `#ad`) | OK |
| Theo Zeciu | Wolt | tiktok | 2026-12-09 | TikTok paid partnership | OK |
| Theo Zeciu | Notino | tiktok | 2026-12-02 | TikTok paid partnership | OK |
| Costi Max | eMAG | tiktok | 2026-12-02 | TikTok paid partnership | OK |
