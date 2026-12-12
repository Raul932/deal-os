# Audience estimates and the match score (issue #17) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Repo rules override the skills: **no agent code reviews** (skip every reviewer subagent and the final review) and **never merge** (open the PR, get CI green, stop). Do not start any task until Raul says which ones to run.

**Goal:** The Deal Room ranks creators on who their audience is: YouTube comments → Gemini audience estimate → audience fit in the match score, plus a hard under-18 limit for 18+ briefs. It also accepts PDF briefs and finishes the full roster ingestion (AC-01).

**Architecture:** A separate audience step (`services/audience.py` + `scripts/audience.py`) runs after ingestion, using the YouTube videos already in `content_items`. It fetches the top 100 comments per video (8 worker threads), stores them in a ChromaDB `comments` collection, and asks Gemini Flash for one `AudienceEstimate` per creator. The estimate is stored as aggregates on `creators`. `match_creators` blends audience fit (0.40) with engagement momentum (0.25) and excludes creators over the brief's under-18 limit. The on-demand indexing of #52 calls the same step once #52 has merged.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, `chromadb` (new), `pymupdf` (new), Gemini Flash through `call_llm`.

**Spec:** `docs/superpowers/specs/2026-12-12-17-audience-match-design.md` (the text is in the "Design" section below; Task 1 saves it there).
**Plan file in repo:** `docs/superpowers/plans/2026-12-12-17-audience-match.md` (Task 1 copies this plan there).
**Branch:** `be/17-audience-match` from fresh `main`. PR #73 (#51) also edits `graphs/inbound.py` and `api/briefs.py` (other functions). If it is still open, branch from `main` anyway, then `git rebase origin/main` once it has merged. Expect small conflicts in `briefs.py` imports and `InboundState`.

---

## Design (saved as the spec in Task 1)

### Context: what #17 is and why

Today `match_creators` ranks creators only by engagement momentum: comments-to-views and posts per week. It knows nothing about who watches them. So an Ursus (beer, 18+) brief can pick a creator whose audience is mostly teenagers. #17 (Phase 2c, H8–H9, Gate G2) adds the audience signal that the plan's match score is built on:
`audience fit 0.40 + engagement momentum 0.25 + category affinity 0.20 + tone fit 0.15`. Category affinity and tone fit come in Phase 5 (#56).

### Decisions (Raul, 2026-12-12)

1. **Under-18 limit = a new brief field, with a catalog fallback.** `ParsedBrief.max_under18_share: float | None` (0–1). The parser reads it ("Audience under 18 must be below 10%" → 0.10). If the brief states none and the brand's catalog `age_restriction` starts with `18+ only` (beer, betting), the default `0.10` applies. "18+ for credit products" (banking) does not trigger it. This is a shared-file change (`schemas.py`, `contracts/`): **Raul tells Dev 2 before Task 1 lands.**
2. **No audience data → neutral 0.5 audience fit** in the match score. `score_parts.audience_fit` stays `None`, so the UI can say "no audience data". The under-18 filter only excludes on data: a creator with no audience is not excluded.
3. **Wiring = a separate audience step**, not inside `ingest_creator` (#52 is rewriting that code) and not at brief-run time (that would break the 60 s budget). An LLM failure never marks a creator's indexing as failed.

### My calls (correct me)

- **Score:** `match_score = round((0.40·fit + 0.25·momentum) / 0.65, 4)`, scaled by the weights in use today so it stays in 0–1. Phase 5 adds its two terms and the denominator becomes 1.0.
- **Audience fit** = (sum of age shares in the brief's target bands) × (sum of country shares in the brief's target countries). An empty target list or empty country shares makes that factor 1.0. Verified data (`verified_audience_json`, filled by #39) beats the estimate.
- **Over the limit:** the creator leaves the candidates and appears in `offer.excluded` as a Hard Block with a `Finding` that has no exposure, e.g. "Under-18 audience 34% (estimated, confidence 0.70) is above the brief's 10% limit". It is priced like the other exclusions. The plan's "weaker signal → Soft Warning" is left out: the AC demands nobody over the limit in Tier 1.
- **Storage:** a new column `creators.estimated_audience_json` holds the whole `Audience` (source `estimated`). `audience_age_json` and `diaspora_json` are also filled with the age and country shares. `audience_source = 'estimated'` unless a verified audience exists. `CreatorProfile.estimated_audience` / `verified_audience` are now read from these columns instead of `None`.
- **Chroma:** `PersistentClient` at `data_dir()/chroma`, collection `comments`, using Chroma's default local embedding model (downloaded once on first use; no API cost). Ids are YouTube comment ids, so a rerun upserts instead of duplicating. Metadata: `creator_id`, `video_id`, `rank`, `like_count`. Tests inject a fake embedding function.
- **Sample of 300:** the comments go round-robin across videos (every video's #1 comment, then every #2, …), with videos newest first, each comment cut to 300 characters. The sample is deterministic, so the LLM cache key repeats and a second run makes no call.
- **The estimate is validated in code:** a subclass of `AudienceEstimate` checks it (age keys ⊆ the four `AgeBand`s, shares in 0–1, sum within 0.95–1.05, country keys = ISO-2 or `OTHER`, confidence 0–1, sentiment −1..1). It is then normalised so the age shares sum to exactly 1. An invalid answer triggers `call_llm`'s one retry. `schemas.py` keeps `AudienceEstimate` as it is, and the prompt matches its float `confidence` and `sentiment` (the prep-pack draft used labels).
- **Comments disabled / video gone** (YouTube 403 `commentsDisabled`, 404): an empty comment list, cached, so a rerun makes no call. A creator with no comments gets no estimate.
- **PDF briefs:** PyMuPDF text. Both paths (text and PDF) collapse whitespace (`" ".join(text.split())`) before `parse_brief`, so the same brief gives the same LLM input and the same `ParsedBrief`. Text + file → text, then the PDF text. Non-PDF → 415, over 10 MB → 413, no text layer → 422. This normalisation and the new schema field change the parse cache keys: each recorded brief is parsed once more.
- **Comments only from YouTube** (`commentThreads.list`, 1 unit per video, never `search.list`). TikTok comments are out of scope.

### Non-goals

Category affinity, tone fit, transcripts (#56, #15); the Soft Warning for a weak under-18 signal; TikTok comments; verified audience OAuth (#39); a UI field for the limit (Dev 2's call).

### Acceptance criteria → tasks

| AC (issue #17) | Task |
|---|---|
| Chroma `comments` holds ≤ 100 top comments per video with `creator_id`; cached; a second run makes no API call | 3, 5 |
| An `AudienceEstimate` stored per creator with comments: ages sum to 1, confidence, countries, languages, sentiment, `audience_source = estimated`; aggregates only | 4, 5 |
| Unit test with hand-calculated audience fit; verified beats estimate; deterministic | 6 |
| Brief 4 (Ursus, 18+): nobody above the under-18 limit in Tier 1 | 1, 6, 7 |
| `POST /api/briefs/parse` with a PDF = same `ParsedBrief` as the pasted text | 2, 7 |
| AC-01: every roster and watchlist creator has 10 recent posts, Layer 1 over all | 7 |
| 10 random exposures hand-checked; written in the issue | 7 |
| Gate S2 brief still runs end to end, same Hard Block and matching totals | 7 |

---

## Global Constraints

- Python only through `uv run` from `backend/`; deps with `uv add` in `backend/` (Raul's lockfile).
- Every external call is cached under `data/cache/` (YouTube via `YouTubeClient._get`, LLM via `call_llm`). Never `search.list` (`tests/test_no_search_list.py` must stay green).
- Every LLM call returns Pydantic-validated JSON with one retry (use `call_llm`, never the client directly).
- Only aggregates are stored about an audience. No table and no Chroma metadata may hold a commenter's name, channel id or profile. Comment text and comment id only.
- No euro figure from an LLM: prices come from `services/pricing.py`.
- Shared files touched: `backend/app/models/schemas.py`, `contracts/` (Task 1). Run `pnpm types` and commit `contracts/openapi.json` + `frontend/lib/types.ts` in the same PR.
- `pnpm check:be` green after every task; `pnpm check` before the PR. Pyright is strict: `chromadb`/`pymupdf` gaps get narrow `# pyright: ignore[rule]` comments, never a looser config.

## Review Focus

1. **A creator with no audience data under an 18+ brief:** they stay a candidate with fit 0.5 and are not excluded. Test in Task 6 (`test_match_unknown_audience_not_excluded_by_limit`).
2. **A video with comments disabled:** no failure, empty list, cached. Test in Task 3 (`test_top_comments_disabled_is_empty_and_cached`).
3. **A malformed LLM estimate** (age shares sum to 0.7, unknown band key): it triggers the retry, then `LlmValidationError` for that creator only. The others still finish. Tests in Task 4 and Task 5.
4. **A brief with no target bands and no countries:** fit = 1.0 for every creator with data, so the ranking falls back to momentum. Test in Task 6 (`test_audience_fit_no_targets_is_one`).
5. **A scanned PDF with no text layer:** a clear 422, not a parse of an empty string. Test in Task 2 (`test_parse_pdf_without_text_is_422`).

---

### Task 1: Under-18 limit on the brief; spec and plan in the repo

**Before starting:** Raul has told Dev 2 that `ParsedBrief` gains `max_under18_share`.

**Files:**
- Create: `docs/superpowers/specs/2026-12-12-17-audience-match-design.md` (the Design section above), `docs/superpowers/plans/2026-12-12-17-audience-match.md` (this plan)
- Modify: `backend/app/models/schemas.py` (`ParsedBrief`), `backend/app/prompts/parse_brief.md`, `contracts/mocks/parsed_brief.json`
- Create: `backend/scripts/briefs/brief4_ursus.txt`, `backend/scripts/briefs/brief5_revolut.txt` (verbatim from `docs/plan/prep-pack.md` "Five test briefs")
- Regenerate: `contracts/openapi.json`, `frontend/lib/types.ts` (`pnpm types`)
- Test: `backend/tests/test_schemas.py`

**Interfaces:**
- Produces: `ParsedBrief.max_under18_share: float | None = None`, constrained `ge=0, le=1`.

- [ ] **Step 1: Failing test** `test_parsed_brief_under18_share_bounds`: `ParsedBrief(..., max_under18_share=0.1)` is valid. `1.5` and `-0.1` raise `ValidationError`. Omitting it gives `None`.
- [ ] **Step 2:** `uv run pytest tests/test_schemas.py -k under18 -v` → FAIL.
- [ ] **Step 3:** Add the field (`Annotated[float, Field(ge=0, le=1)] | None = None`). In `parse_brief.md` add: `- max_under18_share: the largest share of the audience that may be under 18, as a number between 0 and 1, only when the brief states it ("under 18 must be below 10%" → 0.1). Otherwise null.` Add `"max_under18_share": null` to the mock.
- [ ] **Step 4:** `uv run pytest tests/test_schemas.py tests/test_contract.py tests/test_mocks.py -v` → PASS; from the repo root `pnpm types`, then `pnpm check:be`.
- [ ] **Step 5: Commit** spec, plan, schema, prompt, mock, briefs, generated types: `Brief field for the under-18 limit; spec and plan for #17 (#17)`.

### Task 2: PDF briefs

**Files:**
- Create: `backend/app/services/pdf.py`
- Modify: `backend/app/api/briefs.py` (`parse_brief` endpoint), `backend/app/graphs/inbound.py` (`parse_brief`: normalise text first)
- Test: `backend/tests/test_briefs_api.py`, `backend/tests/test_pdf.py`
- Dep: `uv add pymupdf`

**Interfaces:**
- Produces: `pdf.pdf_text(data: bytes) -> str` (raises `pdf.PdfError` on a file that is not a valid PDF); `pdf.normalize_text(text: str) -> str` = `" ".join(text.split())`; `MAX_PDF_BYTES = 10 * 1024 * 1024`.
- `inbound.parse_brief` calls `normalize_text(text)` before `call_llm`.

- [ ] **Step 1: Failing tests.** The PDFs are built in the test with `pymupdf.open()` + `page.insert_textbox(...)` from `scripts/briefs/brief5_revolut.txt` (English: base-14 fonts lack ș/ț). A `FakeClient` (as in `tests/test_briefs_api.py`) records the user text.
  - `test_parse_pdf_equals_pasted_text`: posting the PDF and posting the file's text give equal `ParsedBrief` JSON, and the recorded LLM user texts are equal.
  - `test_parse_text_and_pdf_concatenates`: both sent → the LLM input is `normalize_text(text + " " + pdf_text)`.
  - `test_parse_non_pdf_is_415` (a `.txt` upload), `test_parse_pdf_too_large_is_413`, `test_parse_pdf_without_text_is_422` (a PDF with one blank page).
  - `test_normalize_text` (`"a\n\n b\t c "` → `"a b c"`).
- [ ] **Step 2:** `uv run pytest tests/test_pdf.py tests/test_briefs_api.py -v` → new tests FAIL.
- [ ] **Step 3:** Implement. The PDF check is the `%PDF` magic bytes, not just the filename. Error messages: 415 "Upload a PDF", 413 "The PDF is over 10 MB", 422 "The PDF has no text layer (is it scanned?)". Drop the "PDF upload comes in #18" message and update the endpoint docstring. Existing text-only tests must still pass.
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Parse PDF briefs with PyMuPDF (#17)`.

### Task 3: Top comments from the YouTube Data API

**Files:**
- Modify: `backend/app/services/youtube.py`
- Create: `backend/tests/fixtures/youtube/comment_threads.json` (a trimmed real response, 3 threads)
- Test: `backend/tests/test_youtube.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Comment:
      id: str          # comment thread id
      video_id: str
      text: str        # snippet.topLevelComment.snippet.textOriginal
      like_count: int
      rank: int        # 0-based position in relevance order
  def YouTubeClient.top_comments(self, video_id: str, limit: int = 100) -> list[Comment]
  ```
  Request: `commentThreads`, `part=snippet`, `videoId`, `order=relevance`, `maxResults=str(limit)`, `textFormat=plainText`. One page only (1 unit). `Endpoint` gains `"commentThreads"`. The author fields are never read.

- [ ] **Step 1: Failing tests** with an `httpx2.MockTransport`, as the existing `test_youtube.py` tests do:
  - `test_top_comments_parses_fixture`: 3 `Comment`s in fixture order, ranks 0–2, `like_count` ints. The request had `order=relevance`, `maxResults=100`.
  - `test_top_comments_cached_second_call_no_request`: the transport is hit once.
  - `test_top_comments_disabled_is_empty_and_cached`: a 403 with body `{"error":{"errors":[{"reason":"commentsDisabled"}]}}` → `[]`. The second call makes no request.
  - `test_top_comments_404_is_empty`.
  - `test_top_comments_other_403_raises` (quotaExceeded → `YouTubeError`, not cached).
- [ ] **Step 2:** `uv run pytest tests/test_youtube.py -v` → new tests FAIL.
- [ ] **Step 3:** Implement. `_get` gains a keyword `empty_on_missing: bool = False`. With it, a 404, or a 403 whose error reason is `commentsDisabled`, returns `{"items": []}` from `fetch`, so `cached` stores it. Any other failure still raises, uncached.
- [ ] **Step 4:** Rerun → PASS; `uv run pytest tests/test_no_search_list.py`; `pnpm check:be`.
- [ ] **Step 5: Commit** `Top 100 comments per video via commentThreads.list (#17)`.

### Task 4: The audience estimate and its storage

**Files:**
- Create: `backend/app/services/audience.py`, `backend/app/prompts/audience_estimate.md`
- Modify: `backend/app/models/db.py` (`estimated_audience_json TEXT` in `SCHEMA` and `ADDED_COLUMNS`), `backend/app/services/creators.py` (profile reads the audiences)
- Test: `backend/tests/test_audience.py`, `backend/tests/test_creators_api.py`

**Interfaces:**
- Consumes: `Comment` (Task 3); `call_llm`, `ModelClient` (`services/llm.py`); `Audience`, `AudienceEstimate`, `AgeBand` (`schemas.py`).
- Produces (in `services/audience.py`):
  ```python
  AGE_BANDS: tuple[str, ...] = ("13-17", "18-24", "25-34", "35+")
  SAMPLE_SIZE = 300; COMMENT_CHARS = 300
  class CheckedAudienceEstimate(AudienceEstimate)   # model_validator, see Design
  def sample_comments(comments_by_video: Sequence[Sequence[Comment]]) -> list[str]
  def estimate_audience(comments: Sequence[str], *, client: ModelClient | None = None) -> Audience
  def store_estimate(conn: sqlite3.Connection, creator_id: int, audience: Audience) -> None
  def creator_audience(row: sqlite3.Row) -> Audience | None   # verified first, else estimated; bad JSON → None
  ```
  `estimate_audience` returns `Audience(source="estimated", ...)` with age shares normalised to sum to exactly 1 (round to 4 places, remainder on the largest band) and country keys upper-cased. The user text is `"Comments:\n" + "\n".join(f"- {c}" ...)`.
  `store_estimate` writes `estimated_audience_json`, `audience_age_json`, `diaspora_json`. It sets `audience_source='estimated'` only when `verified_audience_json` is null.

- [ ] **Step 1: Failing tests** (`FakeClient` returning canned JSON):
  - `test_sample_round_robin_and_cap`: 4 videos × 100 comments → 300 strings; the first 4 are each video's rank-0 comment; texts are cut to 300 chars; two calls give equal output.
  - `test_estimate_normalises_age_shares`: the model answers ages summing to 0.98 → the stored shares sum to exactly 1.0, `source == "estimated"`.
  - `test_estimate_bad_band_retries_then_fails`: the model twice answers `{"12-15": 1.0}` → `LlmValidationError`; the client was called twice.
  - `test_estimate_cached_second_call_no_model_call`.
  - `test_store_estimate_keeps_verified_source`: a creator with `verified_audience_json` keeps `audience_source='verified'`.
  - `test_creator_audience_prefers_verified`.
  - In `test_creators_api.py`, `test_profile_shows_estimated_audience`: the profile JSON has `estimated_audience.age_band_shares`.
- [ ] **Step 2:** `uv run pytest tests/test_audience.py -v` → FAIL.
- [ ] **Step 3:** Implement. Write `audience_estimate.md` from the prep-pack draft, adapted to the schema: `confidence` a number 0–1, `sentiment` one number from −1 (negative) to 1 (positive), `country_shares` ISO-2 keys plus `OTHER` summing to 1, `language_mix` keys `ro`, `en`, `other`. Keep the line "Never profile an individual commenter; return aggregates only." Remove the "Audiences arrive with 2c" comment in `creators.py`.
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Audience estimate from comments, stored as aggregates (#17)`.

### Task 5: Comment store and the bulk audience run

**Files:**
- Create: `backend/app/services/vectors.py`, `backend/scripts/audience.py`
- Modify: `backend/app/services/audience.py`
- Test: `backend/tests/test_audience.py`, `backend/tests/test_vectors.py`
- Dep: `uv add chromadb`

**Interfaces:**
- Consumes: `YouTubeClient.top_comments`, `sample_comments`, `estimate_audience`, `store_estimate`; `select_creators` (`services/ingest.py`).
- Produces:
  ```python
  # services/vectors.py
  def comments_collection(path: Path | None = None, embedding_function: EmbeddingFunction | None = None) -> Collection  # data_dir()/"chroma", name "comments"
  def upsert_comments(collection: Collection, creator_id: int, comments: Sequence[Comment]) -> int
  # services/audience.py
  @dataclass
  class AudienceReport: creator: str; videos: int; comments: int; estimated: bool; error: str | None
  def index_audience(conn: sqlite3.Connection, creators: Sequence[sqlite3.Row], youtube: YouTubeClient,
                     *, collection: Collection, client: ModelClient | None = None, workers: int = 8) -> list[AudienceReport]
  ```
  `index_audience` reads each creator's YouTube `external_id`s from `content_items` (newest first, max 10). It runs fetch + estimate per creator on a `ThreadPoolExecutor(max_workers=workers)`, and writes to SQLite and Chroma on the calling thread only. One creator's error goes into its report; it never stops the others and never touches `index_status`. A creator with 0 comments → `estimated=False`, no error.
  CLI: `uv run python -m scripts.audience [names...] [--roster] [--watchlist] [--org SLUG] [--refresh]`, the same flags as `scripts/ingest.py`. It prints one line per creator and the cache hits and misses. Exit 1 if any creator has an error.

- [ ] **Step 1: Failing tests** (a fake `YouTubeClient` subclass as in `tests/test_ingest.py`, a fake embedding function, Chroma in `tmp_path`):
  - `test_upsert_comments_idempotent`: upserting the same 3 comments twice → `collection.count() == 3`; metadata has `creator_id`, `video_id`, `rank`, `like_count` and no author keys.
  - `test_index_audience_stores_estimate_and_comments`: 2 creators × 2 videos → estimates stored, Chroma count right, reports `estimated=True`.
  - `test_index_audience_one_failure_does_not_stop_others`: the fake YouTube raises for creator A → A's report has the error, B is estimated, A's `index_status` is unchanged.
  - `test_index_audience_no_comments_no_estimate`.
  - `test_index_audience_second_run_no_external_calls`: with real `cached` under `tmp_path`, the second run's `cache.stats.misses == 0`.
- [ ] **Step 2:** `uv run pytest tests/test_vectors.py tests/test_audience.py -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Comments in ChromaDB and the bulk audience run (#17)`.

### Task 6: Match score v2: audience fit and the under-18 limit

**Files:**
- Modify: `backend/app/services/audience.py`, `backend/app/graphs/inbound.py` (`match_creators`, `MatchResult`, pricing and assembly of exclusions, `_match_node`, `_match_detail`)
- Test: `backend/tests/test_audience.py`, `backend/tests/test_inbound.py`, `backend/tests/test_inbound_graph.py`

**Interfaces:**
- Consumes: `creator_audience` (Task 4); `ParsedBrief.max_under18_share` (Task 1); `find_sponsor` (`services/orgs.py`).
- Produces:
  ```python
  # services/audience.py
  AUDIENCE_FIT_WEIGHT = 0.40; MOMENTUM_WEIGHT = 0.25; UNKNOWN_FIT = 0.5; DEFAULT_UNDER18_MAX_SHARE = 0.10
  def audience_fit(audience: Audience | None, target_bands: Sequence[str], target_countries: Sequence[str]) -> float | None
  def under18_share(audience: Audience) -> float            # age_band_shares.get("13-17", 0.0)
  def brief_under18_limit(conn, org_id: int, brief: ParsedBrief) -> float | None
  # graphs/inbound.py
  @dataclass(frozen=True)
  class AudienceExclusion: creator_id: int; name: str; under18_share: float; limit: float; source: AudienceSource; confidence: float | None
  MatchResult.audience_excluded: list[AudienceExclusion]   # new field, default []
  def match_creators(conn, org_id, exclusions, today, indexed_ids=None, *,
                     target_age_bands: Sequence[str] = (), target_countries: Sequence[str] = (),
                     under18_limit: float | None = None) -> MatchResult
  ```
  `match_score = round((AUDIENCE_FIT_WEIGHT * (fit if fit is not None else UNKNOWN_FIT) + MOMENTUM_WEIGHT * momentum) / (AUDIENCE_FIT_WEIGHT + MOMENTUM_WEIGHT), 4)`; `ScoreParts(audience_fit=fit, engagement_momentum=momentum)`. A creator with `under18_share > limit` is removed before momentum is normalised. `assemble_offer` appends each priced audience exclusion to `offer.excluded`: severity `hard_block`, `match_score 0.0`, `included False`, one `Finding(severity="hard_block", reason=..., exposure=None)` with the reason text from the Design, plus its audit findings. `_match_node` passes the brief's bands and countries and `brief_under18_limit(...)`. `_match_detail` adds `· N over the under-18 limit`.

- [ ] **Step 1: Failing tests, hand-calculated:**
  - `test_audience_fit_hand_cases`: ages `{13-17: .2, 18-24: .5, 25-34: .2, 35+: .1}`, countries `{RO: .8, IT: .1, OTHER: .1}`; bands `[18-24, 25-34]`, countries `[RO]` → `0.7 × 0.8 = 0.56`; countries `[RO, IT]` → `0.63`; `None` audience → `None`.
  - `test_audience_fit_no_targets_is_one`, `test_audience_fit_empty_country_shares_ignores_countries`.
  - `test_brief_under18_limit`: an explicit `0.05` wins; Ursus (catalog `18+ only…`) with none → `0.10`; Revolut (`18+ for credit products`) → `None`; an unknown brand → `None`.
  - `test_match_uses_verified_over_estimate`: the same creator with an estimate fit of 0.2 and a verified fit of 0.9 → `score_parts.audience_fit == 0.9`.
  - `test_match_score_blend`: fit 0.56, momentum 1.0 → `round((0.4*.56 + .25*1)/.65, 4) == 0.7292`; unknown fit, momentum 1.0 → `0.6923`.
  - `test_match_under18_limit_excludes` (share 0.34 > 0.10 → in `audience_excluded`, not in candidates); `test_match_unknown_audience_not_excluded_by_limit`; `test_match_is_deterministic` (existing, still passes).
  - `test_offer_lists_audience_exclusion` (in `test_inbound_graph.py`): an 18+ brief run → the over-limit creator is in `offer.excluded` with that reason and a price; Tier 1 has no one above the limit.
  - Update the existing momentum-only assertions (`test_match_scores_engagement_and_activity`, `test_match_missing_metrics_count_as_zero`) to the blended values; recompute them by hand in the test comments.
- [ ] **Step 2:** `uv run pytest tests/test_audience.py tests/test_inbound.py tests/test_inbound_graph.py -v` → new tests FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Rerun → PASS; `pnpm check:be`.
- [ ] **Step 5: Commit** `Match score v2: audience fit and the under-18 limit (#17)`.

### Task 7: Real data: full run, checks, PR

Needs Raul's laptop (`.env` with `YOUTUBE_API_KEY`, `GEMINI_API_KEY`, `APIFY_TOKEN`), not a cloud machine.

- [ ] **Step 1: AC-01 ingestion.** `uv run python -m scripts.ingest --roster --watchlist`, then `uv run python -m scripts.detect` over everything (its usual flags). Expected: every creator with a handle has 10 recent posts in `content_items` (`SELECT name, COUNT(*) ... GROUP BY creator_id`), or is on the cut list decided at Gate S2. Note the counts in the issue.
- [ ] **Step 2: Audience run.** `uv run python -m scripts.audience --roster --watchlist` → one line per creator; then run it again → `misses 0`. Expected: every creator with YouTube comments has `estimated_audience_json`; spot-check 3 creators' age shares by eye (e.g. a teen-pop creator vs. a news channel).
- [ ] **Step 3: 10 exposures by hand.** Pick 10 at random: `SELECT b.id, c.name, b.brand, b.exposure_type, b.evidence_url, b.matched_text FROM brand_exposures b JOIN creators c ON c.id=b.creator_id ORDER BY random() LIMIT 10` (record the ids). Raul checks each against the real post (or the agent, with the browser, when Raul asks). Post the 10 rows and correct/wrong to issue #17 with `gh issue comment 17`.
- [ ] **Step 4: Brief 4.** `uv run python -m scripts.run_brief scripts/briefs/brief4_ursus.txt` → the parsed brief has `max_under18_share 0.1`; no Tier 1 creator has `age_band_shares["13-17"] > 0.10`; excluded creators show the under-18 reason. Record the result in the issue.
- [ ] **Step 5: PDF on real data.** Make a PDF of `brief5_revolut.txt` (any tool). `curl -F file=@brief5.pdf` and `curl -F text=<...>` to `POST /api/briefs/parse` with the demo org header → identical JSON.
- [ ] **Step 6: Gate S2 brief.** `uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt` → it runs end to end, has the same Hard Block as before, and the totals match (the script recomputes them).
- [ ] **Step 7:** `pnpm check` from the root → green. Tick the issue's checklist and acceptance criteria that passed.
- [ ] **Step 8: PR.** `gh pr create` with "Closes #17" and the ticked AC. `gh pr checks --watch`; fix red checks. **Stop: do not merge.** Report the PR link.

### Task 8 (only after #52 has merged): audience for creators added on demand

- [ ] **Step 1:** Read #52's merged indexing code (`backend/app/services/indexing.py`). After a creator reaches `ready`, call `index_audience(conn, [row], youtube, collection=comments_collection())`. Catch and log its errors: the creator stays `ready`.
- [ ] **Step 2: Failing test** in #52's indexing tests: `test_on_demand_creator_gets_audience` (fake YouTube with comments + `FakeClient`) → `estimated_audience_json` is set; an audience failure leaves `index_status == 'ready'`.
- [ ] **Step 3:** Implement, then run the test → PASS; `pnpm check:be`.
- [ ] **Step 4: Commit** `Estimate the audience of creators added on demand (#17)`. This goes in the #17 PR if it is still open, otherwise in a follow-up PR (no merge).

---

## Verification (end to end)

- `pnpm check` green (ruff, pyright strict, pytest, contract freshness).
- The real-data checks in Task 7 Steps 1–6 pass and are written in issue #17.
- A second `scripts.audience` run reports 0 cache misses (no API calls).

## Execution notes (2026-12-12)

- Task 8 ran before Task 7: #52 merged (PR #74) during the build, and the branch was rebased onto it.
  The audience step runs after the whole on-demand run, for `ready` creators with YouTube videos.
- `parse_audience` lives in `services/creators.py` (`orgs` imports `creators`, and `audience` needs `orgs`).
- Audience exclusions are priced by `price_audience_excluded` and passed to `assemble_offer(audience_exclusions=...)`.
- A file that starts with `%PDF` but cannot be opened → 415 "Upload a PDF".
- Real data: 6 creators have YouTube videos and got estimates; a second `scripts.audience` run made 0 calls.
  Brief 4: 4 creators over the 10% limit excluded, none in Tier 1. Gate S2 brief: Selly still hard-blocked, recompute OK.
  PDF and pasted Brief 5 give identical JSON on the running server.
- Open: AC-01 (20 roster creators have no handles in the DB or `creators.csv`) and the exposure hand check
  (the DB holds 5 exposures, not 10) need Raul.
