# #199 Analyzer → Radar opportunities Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Turn into opportunity" button on an analyzed ad (non-roster post) that puts the post in the ledger and runs Radar's own steps, so its `same_brand` and `competitor` opportunities show in the drawer and in the Radar feed, ready for Radar's Build button.

**Architecture:** The analysis stores who posted the video (`url_analyses.poster_json`). A new service `analyzer_opportunities.turn_into_opportunities` writes a watchlist creator, the post, `paid_ad` ledger rows and a watch reason, then runs Radar's `load_paid_posts` → `cluster_campaigns` → `describe_campaign` → `summarize_campaign` → `score_opportunities` on the clusters that hold this post, and saves them with a new non-wiping `save_campaigns` that shares its SQL with `save_scan`. A POST endpoint returns `list[Opportunity]`; the drawer renders Radar's `OpportunityCard`s.

**Tech Stack:** FastAPI, Pydantic v2, SQLite, pytest; Next.js 16, TypeScript, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-199-analyzer-opportunities-design.md` (issue #199)

## Global Constraints

- Endpoint: `POST /api/analyze-url/{analysis_id}/opportunities` → `list[Opportunity]` (existing schema). 404 when the analysis is not the org's; 409 for a roster post, no verdict or `not_ad`, no `poster_json` ("Analyze the link again"), no `posted_at`, or a roster creator owning the channel/handle.
- Ledger rows: `exposure_type = 'paid_ad'`, `detector = "analyzer_ad"`, category = catalog category else `UNKNOWN_CATEGORY` (`"uncategorized"`).
- Creator: `is_roster = 0`; name clash on `UNIQUE (org_id, name)` → append ` · YouTube` / ` · TikTok`; TikTok handle stored as `orgs.normalize_handle(handle, "tiktok")`.
- Watch reason text: `Ad for <brands joined by ", "> found by the URL analyzer`, evidence = post URL, seen_on = post day.
- Clusters: the scan's own clusters that contain this content item; never a one-post cluster.
- `score_opportunities(..., max_views: int | None = None)`: the endpoint passes max(these drafts' views, stored current campaigns' `total_views`); the scan passes nothing.
- `summarize_campaign` failure (`LlmError`) → empty angle, `[]` key messages.
- Every euro figure from `pricing.py`. Scoped test runs only; `pnpm types` after the route lands.

## Review Focus

1. A brand Radar already tracks (ingested Wolt campaign) + a new analyzer post for Wolt → the click updates that campaign, keeps its id, and creates no second Wolt campaign. Test in Task 3.
2. A double click (same analysis twice) → identical opportunity ids, one creator, one ledger row per brand. Test in Task 3.
3. A full `run_scan` after the click → the same campaign id and opportunity ids. Test in Task 3.
4. A poster whose channel belongs to a roster creator (analysis saved before the creator was added to the roster) → 409, nothing written. Test in Task 3.
5. The summary model is down → opportunities are still saved with an empty angle. Test in Task 3.

---

### Task 1: Store the poster with each analysis

**Files:**
- Modify: `backend/app/models/db.py` (column-migration list: `("url_analyses", "poster_json", "TEXT")`)
- Modify: `backend/app/services/youtube.py` (`VideoMeta.channel_title: str | None = None`, filled from `snippet.channelTitle` in `video()`)
- Modify: `backend/app/services/url_analysis.py` (`Poster` model, `save_analysis(..., poster: Poster | None = None)`, `load_poster(conn, analysis_id) -> Poster | None`)
- Modify: `backend/app/graphs/url_analysis.py` (state key `poster_name: str | None`; YouTube meta sets it from `channel_title`, TikTok from the handle; `_save` passes `Poster`)
- Test: `backend/tests/test_url_analysis.py`, `backend/tests/test_url_analysis_graph.py`

**Interfaces:**
- Produces: `class Poster(BaseModel): name: str; channel_id: str | None = None; handle: str | None = None; post: IngestedPost` in `app/services/url_analysis.py`; `load_poster(conn: sqlite3.Connection, analysis_id: int) -> Poster | None`.

- [ ] **Step 1: Write the failing tests**

```python
def test_save_analysis_stores_the_poster(conn, org) -> None:  # test_url_analysis.py
    poster = Poster(name="Vlad", channel_id="UC1", post=POST)
    saved = save_analysis(conn, org.id, POST.url, Findings(post=POST), None, None, "", poster=poster)
    assert load_poster(conn, saved.id) == poster

def test_an_analysis_without_poster_loads_none(conn, org) -> None:
    saved = save_analysis(conn, org.id, POST.url, Findings(post=POST), None, None, "")
    assert load_poster(conn, saved.id) is None

def test_youtube_run_saves_the_channel_title_as_poster(...) -> None:  # test_url_analysis_graph.py
    # the fake YouTube client returns VideoMeta(post, "UC1", channel_title="Vlad")
    assert load_poster(conn, analysis_id) == Poster(name="Vlad", channel_id="UC1", post=post)

def test_tiktok_run_saves_the_handle_as_poster(...) -> None:
    assert load_poster(conn, analysis_id).handle == "vlad" and .name == "vlad"
```

Use the existing fixtures and fakes in each file (`analyze_fakes.py` for the graph).

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_url_analysis.py tests/test_url_analysis_graph.py -q -k poster` → ImportError / TypeError on `poster`.
- [ ] **Step 3: Implement** as listed under Files. A YouTube video without a channel title uses the channel id as the name.
- [ ] **Step 4: Run, expect PASS** — the same command, then the two whole files: `uv run pytest tests/test_url_analysis.py tests/test_url_analysis_graph.py tests/test_youtube.py -q`.
- [ ] **Step 5: Commit** — `#199: analyses store who posted the video`.

---

### Task 2: Radar saves campaigns without wiping the feed

**Files:**
- Modify: `backend/app/services/radar.py` (factor `_upsert_campaign` and `_upsert_opportunity` out of `save_scan`; add `save_campaigns`)
- Modify: `backend/app/graphs/radar.py` (`score_opportunities(..., max_views: int | None = None)`)
- Test: `backend/tests/test_radar_store.py`, `backend/tests/test_radar.py`

**Interfaces:**
- Produces: `save_campaigns(conn: sqlite3.Connection, org_id: int, drafts: Sequence[CampaignDraft], opportunities: Sequence[OpportunityDraft]) -> list[int]` (campaign id per draft; matches a stored campaign through `_match_existing`; deletes nothing; marks matched campaigns `is_current = 1`).
- Produces: `score_opportunities(conn, org_id, drafts, paid, today, cfg, max_views: int | None = None)`; `None` keeps today's rule (max over `drafts`).

- [ ] **Step 1: Write the failing tests**

```python
def test_save_campaigns_keeps_the_rest_of_the_feed(...)  # test_radar_store.py
    # save_scan with a Wolt and a Glovo campaign; save_campaigns with a new Bolt draft
    # → all three campaigns and their opportunities are listed

def test_save_campaigns_updates_a_campaign_that_shares_a_ledger_row(...)
    # save_scan a Wolt campaign; save_campaigns a Wolt draft whose exposure_ids include one
    # of its rows plus a new one → the same campaign id, exposure_ids updated, one campaign

def test_score_opportunities_uses_the_given_max_views(...)  # test_radar.py
    # one draft with 100_000 views, max_views=400_000 → same_brand score
    # == opportunity_score(100_000, 400_000, "mid", days, CFG)
```

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_radar_store.py tests/test_radar.py -q -k "save_campaigns or given_max_views"`.
- [ ] **Step 3: Implement.** `save_scan` keeps its behavior and now calls the shared upserts.
- [ ] **Step 4: Run, expect PASS** — `uv run pytest tests/test_radar_store.py tests/test_radar.py tests/test_radar_graph.py tests/test_radar_counter.py -q`.
- [ ] **Step 5: Commit** — `#199: Radar can save campaigns without replacing the feed`.

---

### Task 3: Turn an analysis into opportunities (service)

**Files:**
- Create: `backend/app/services/analyzer_opportunities.py`
- Test: `backend/tests/test_analyzer_opportunities.py`

**Interfaces:**
- Consumes: `Poster`, `load_poster`, `load_analysis` (Task 1); `save_campaigns`, `score_opportunities(max_views=)` (Task 2); Radar's `load_paid_posts`, `cluster_campaigns`, `describe_campaign`, `summary_source`, `summarize_campaign`, `list_opportunities`; `org_pricing`.
- Produces: `class Refused(Exception)` (message = the 409 detail); `turn_into_opportunities(conn: sqlite3.Connection, org_id: int, analysis_id: int, today: date, llm: ModelClient) -> list[Opportunity]`; raises `LookupError` for an analysis that is not the org's.

Order inside: check refusals (nothing written) → creator → `upsert_content_items` → ledger rows (the ledger's `UPSERT_SQL` shape with `detector="analyzer_ad"`, `timestamp_sec` and the `&t=` speech URL set by an UPDATE or a local INSERT, builder's call) → watch candidate (`status = 'watching'` when the table's other rows use it, else its default) + reason (`source = "url_analyzer"`, `subject` = the post URL) → commit → clusters containing this item → drafts → scores → `save_campaigns` → opportunities of these campaign ids, best score first.

- [ ] **Step 1: Write the failing tests** (seed with `tests/test_radar.py` helpers and `seed_wolt_campaign`; build analyses with `save_analysis(..., ad=AdVerdict(...), poster=Poster(...))`; `FakeClient(ANSWER)` for the summary):

```python
def test_a_catalog_brand_gives_same_brand_and_competitor_opportunities()
    # Wolt in catalog with competitors Glovo, Bolt Food → kinds {same_brand: Wolt,
    # competitor: Glovo, competitor: Bolt Food}
def test_a_brand_outside_the_catalog_gives_only_same_brand()
    # Elfi → exactly one opportunity, kind same_brand, category "uncategorized" on the ledger row
def test_the_poster_becomes_a_watchlist_creator_with_a_reason()
    # creators row is_roster = 0, youtube_channel_id "UC1"; watch_reasons_for(...) text
    # == "Ad for Elfi found by the URL analyzer"
def test_a_name_clash_appends_the_platform()
    # existing creator "Vlad" with another channel → new creator "Vlad · YouTube"
def test_a_second_click_writes_nothing_new()          # Review Focus 2
def test_the_rest_of_the_feed_is_kept()                # AC: other campaigns survive
def test_an_existing_campaign_of_the_brand_keeps_its_id()   # Review Focus 1
def test_a_full_scan_keeps_the_ids()                   # Review Focus 3: run_scan(org, TODAY, FakeClient(ANSWER))
def test_spend_comes_from_creator_spend()
    # campaign est_spend_eur == creator_spend(None, None, [views], cfg, ..., category, False)
def test_summary_failure_still_saves()                 # Review Focus 5: NoKey() → angle ""
@pytest.mark.parametrize("case", ["roster", "not_ad", "no_verdict", "no_poster", "no_date", "roster_channel"])
def test_refusals_write_nothing(case)                  # Review Focus 4: raises Refused, no creator/ledger rows added
def test_other_orgs_analysis_is_a_lookup_error()
```

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_analyzer_opportunities.py -q` → ModuleNotFoundError.
- [ ] **Step 3: Implement** `turn_into_opportunities` as ordered above.
- [ ] **Step 4: Run, expect PASS** — the same command; then `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` on the new and touched files.
- [ ] **Step 5: Commit** — `#199: an analyzed ad becomes Radar campaigns and opportunities`.

---

### Task 4: Endpoint and contract

**Files:**
- Modify: `backend/app/api/analyze_url.py` (route; `fast_llm` dependency; `Refused` → 409, `LookupError` → 404, model errors through `llm_http_errors()`)
- Create: `contracts/mocks/analyze_url_opportunities.json` (two opportunities for Elfi-style data: one `same_brand`, one `competitor`)
- Modify: `backend/tests/registry.py` (register the fixture as `list[Opportunity]`)
- Regenerate: `contracts/openapi.json`, `frontend/lib/types.ts` (`pnpm types`)
- Test: `backend/tests/test_analyze_url_api.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_opportunities_route_returns_the_list(client, headers, ...)
    # 200, [o["kind"] for o in body] contains "same_brand", ids are ints
def test_opportunities_route_refusal_is_409(...)      # a not_ad analysis → 409 with the message
def test_opportunities_route_other_org_is_404(...)
```

- [ ] **Step 2: Run, expect FAIL** — `uv run pytest tests/test_analyze_url_api.py -q -k opportunities` → 404/405.
- [ ] **Step 3: Implement the route and the mock; run `pnpm types` from the repo root.**
- [ ] **Step 4: Run, expect PASS** — `uv run pytest tests/test_analyze_url_api.py tests/test_mocks.py tests/test_contract.py -q`.
- [ ] **Step 5: Commit** — `#199: POST /api/analyze-url/{id}/opportunities`.

---

### Task 5: Drawer button and cards

**Files:**
- Modify: `frontend/lib/analyze-url.ts` (`canTurnIntoOpportunity(analysis: UrlAnalysis): boolean`)
- Create: `frontend/components/TurnIntoOpportunity.tsx`
- Modify: `frontend/components/UrlAnalysisResult.tsx` (render it at the end of `AdsSection`)
- Test: `frontend/lib/analyze-url.test.ts`, `frontend/components/TurnIntoOpportunity.test.tsx`

**Interfaces:**
- Consumes: the generated route type (Task 4); `OpportunityCard` and `BuildLockProvider` from `components/radar/`; `api`, `unwrap` from `@/lib/api`; `ErrorNote`.
- Produces: `<TurnIntoOpportunity analysisId={number} />`.

Behavior: button "Turn into opportunity" → busy "Finding opportunities…" (button disabled) → a list of `OpportunityCard`s inside one `BuildLockProvider`, then a link "Open in Market Radar" to `/radar`. Empty list → "No opportunity found for this post." Error → `ErrorNote` with the API message, button usable again.

- [ ] **Step 1: Write the failing tests**

```ts
// lib/analyze-url.test.ts
it("offers opportunities only for non-roster ads", () => {
  expect(canTurnIntoOpportunity({ ...base, on_roster: false, ad: { ...ad, verdict: "ad" } })).toBe(true);
  expect(canTurnIntoOpportunity({ ...base, on_roster: false, ad: { ...ad, verdict: "likely_ad" } })).toBe(true);
  expect(canTurnIntoOpportunity({ ...base, on_roster: true, ad: { ...ad, verdict: "ad" } })).toBe(false);
  expect(canTurnIntoOpportunity({ ...base, on_roster: false, ad: { ...ad, verdict: "not_ad" } })).toBe(false);
  expect(canTurnIntoOpportunity({ ...base, on_roster: false, ad: null })).toBe(false);
});
// components/TurnIntoOpportunity.test.tsx (mock @/lib/api like radar/ScanButton.test.tsx)
it("posts to the analysis route and shows the cards with a Build button")
  // post called with "/api/analyze-url/{analysis_id}/opportunities", path param 7;
  // the mock fixture's brands visible; a button named /Build/ per card; link "Open in Market Radar"
it("shows the API error and lets the rep retry")
```

- [ ] **Step 2: Run, expect FAIL** — `pnpm --dir frontend test lib/analyze-url.test.ts components/TurnIntoOpportunity.test.tsx`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS** — the same command plus `pnpm --dir frontend test components/UrlAnalysisResult.test.tsx`, `pnpm --dir frontend exec eslint` on the touched files, `pnpm --dir frontend typecheck`.
- [ ] **Step 5: Run the impeccable audit on the new component; fix P0/P1.**
- [ ] **Step 6: Commit** — `#199: drawer turns an analyzed ad into Radar opportunities`.

---

### Task 6: Real data, then the PR

- [ ] **Step 1:** Restart the test backend (:8011) on this branch; analyze `https://www.youtube.com/watch?v=OTh1ZvZnsLc` through the proxy (:3012); POST its opportunities. Expected: a Match Masters `same_brand` opportunity (ruling: `VzzTmE6OEL8` is a roster post, so it is refused by design); `GET /api/radar/opportunities` lists it.
- [ ] **Step 2:** Emanuel clicks **Turn into opportunity** and **Build** in the browser. Expected: the counter-campaign streams and the saved offer opens.
- [ ] **Step 3:** Tick the issue's ACs, fetch, push `fe/199-analyzer-opportunities`, open the PR ("Closes #199", based on `main`; note that it builds on #189).
