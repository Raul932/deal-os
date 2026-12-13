# Live URL Analyzer: spot ads for any brand (#183) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. `CLAUDE.md` overrides both skills: no reviewer subagents, no whole-branch review, no full test runs.

**Goal:** For any pasted YouTube or TikTok link, the analyzer says whether the post is an ad and for which brand (catalog or not), with evidence that is checked word for word against the post.

**Architecture:** A new `detect_ad` graph step makes one fast-tier model call over the whole post. `services/ad_detection.py` checks the model's evidence against the post. In `_save`, the checked brands are merged with the Layer 1 and Layer 2 paid hits, and the code sets the verdict. The drawer shows an Ads section and, for a roster post, "Add as roster sponsor" through the existing `AddSponsor` form.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, LangGraph, SQLite · Next.js 16, TypeScript, Vitest, Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-13-183-analyzer-ad-detection-design.md`

## Global Constraints

- Ledger (`brand_exposures`) rows only for catalog brands. No write to `sponsor_catalog` without the user's click.
- The model reports brands and evidence. The code sets the verdict: `ad`, `likely_ad`, `not_ad`.
- Evidence quotes: verbatim, at most 20 words. Every quote must be found in its source, or it is dropped.
- Transcript sent to the model: at most 40,000 characters, cut at a caption line.
- Ad call time limits: YouTube 15 s (raised from 7 s in Task 7: a real long transcript took 8.7 s), TikTok 30 s. Over the limit = failed ad check.
- A failed ad check: `ad = None`, a note starting `Ad check failed:`, and the run still ends with `save_analysis` done.
- AC-12: an uncached YouTube link finishes in under 10 s.
- `ingestion` code paths (`detect_post`, `audio_hits`, `find_visual`, `contact_sheet_vision.md`) do not change.
- Contract files (`backend/app/models/schemas.py`, `contracts/mocks/`) are shared: Emanuel tells Raul before Task 1 is pushed. Run `pnpm types` after the schema change and commit the generated files.
- Checks: backend `uv run pytest tests/<file>.py -q`, `uv run ruff check <files>`, `uv run ruff format --check <files>`, `uv run pyright <files>` from `backend/`. Frontend `pnpm --dir frontend test <path>`, `pnpm --dir frontend exec eslint <files>`, `pnpm --dir frontend typecheck`. Never `pnpm check*`, a bare `uv run pytest` or `next build`.

## Review Focus

1. **A caption quote with a brand misspelled** (auto captions: "glovo" as "globo"). The quote is matched against the captions, not against the brand name, so it is kept. Test in Task 2.
2. **The model drops or adds diacritics or line breaks in a description quote** ("comanda" for "comandă", a quote across two lines). It is still found, by `fold` and collapsed whitespace. Test in Task 2.
3. **A repeated quote, or a model timestamp outside the quote's piece.** The second comes from `locate_quote` on the caption line, never from the model. Test in Task 2.
4. **A video with no transcript and an empty description.** The call still runs with `TRANSCRIPT: (none)`, and a title-only ad is still checked. Test in Task 3.
5. **The speech check and the ad check both fail in the same YouTube run.** Two parallel notes must not crash LangGraph (`InvalidUpdateError`). Test in Task 4.

---

### Task 1: Contract

**Files:**
- Modify: `backend/app/models/schemas.py`, `contracts/mocks/events_analyze_url.json`
- Generated: `contracts/openapi.json`, `frontend/lib/types.ts` (by `pnpm types`)
- Test: `backend/tests/test_mocks.py`, `backend/tests/test_contract.py` (existing, run as they are)

**Interfaces:**
- Produces (in `schemas.py`, next to `UrlAnalysis`):
  - `AdSource = Literal["paid_flag", "title", "description", "speech", "screen"]`
  - `AdEvidence(source: AdSource, quote: str, timestamp_sec: int | None = None, tile_index: int | None = None)`
  - `AdBrand(brand: str, in_catalog: bool, kind: Literal["disclosed", "promotional"], evidence: list[AdEvidence])`
  - `AdVerdict(verdict: Literal["ad", "likely_ad", "not_ad"], reason: str, brands: list[AdBrand])`
  - `UrlAnalysis.ad: AdVerdict | None = None`, `UrlAnalysis.on_roster: bool = False`

- [ ] **Step 1:** Add the models and fields above.
- [ ] **Step 2:** In the mock, add a `detect_ad` step event (`done`, detail `Ad for Brand X (not in catalog)`) before `save_analysis`. Give the final result `on_roster: true` and an `ad` with verdict `ad`, one catalog brand with `description` evidence, and one brand with `in_catalog: false`, `kind: "promotional"` and `speech` evidence at a second.
- [ ] **Step 3:** Run `uv run pytest tests/test_mocks.py tests/test_contract.py -q`. Expected: PASS.
- [ ] **Step 4:** Run `pnpm types` from the repo root. Expected: `contracts/openapi.json` and `frontend/lib/types.ts` change, with `AdVerdict` in both.
- [ ] **Step 5:** Commit the four files: `#183: contract for the ad check (AdVerdict on UrlAnalysis)`.

### Task 2: Evidence checks (`services/ad_detection.py`)

**Files:**
- Create: `backend/app/services/ad_detection.py`
- Test: `backend/tests/test_ad_detection.py`

**Interfaces:**
- Consumes: `fold`, `locate_quote`, `resolve_brand`, `Brand`, `VisualFinding` (`detection.py`); `Chunk` (`transcripts.py`); `IngestedPost` (`content.py`); `AdEvidence`, `AdBrand` (Task 1).
- Produces:
  - LLM schema `ModelEvidence(source: Literal["title", "description", "speech", "screen"], quote: str, timestamp_sec: int | None = None, tile_index: int | None = Field(None, ge=0, le=8))`
  - `ModelBrand(brand: str, kind: Literal["disclosed", "promotional"], evidence: list[ModelEvidence])`
  - `AdFindings(brands: list[ModelBrand])`
  - `check_evidence(findings: AdFindings, post: IngestedPost, chunks: Sequence[Chunk], visual: Sequence[VisualFinding], brands: Sequence[Brand]) -> tuple[list[AdBrand], int]`: the kept brands (catalog brands under their catalog name, `in_catalog` set) and the number of evidence items dropped.

- [ ] **Step 1: Write the failing tests**

```python
def test_speech_quote_takes_the_caption_second() -> None:
    # model says 99; the quote starts on the line at 61.4 s
    kept, dropped = check_evidence(findings("Red Bull", "speech", "multumim red bull pentru sustinere", ts=99), post(), RED_BULL_CHUNKS, [], [RED_BULL])
    assert kept[0].evidence[0].timestamp_sec == 61 and kept[0].in_catalog and dropped == 0

def test_quote_not_in_the_post_is_dropped() -> None:
    kept, dropped = check_evidence(findings("Brand X", "speech", "foloseste codul X10"), post(), RED_BULL_CHUNKS, [], [])
    assert kept == [] and dropped == 1

def test_misspelled_brand_in_captions_is_kept() -> None:  # Review Focus 1
    # captions say "globo", the model names "Glovo"; the quote is matched, not the name
    kept, _ = check_evidence(findings("Glovo", "speech", "comandati de pe globo"), post(), chunks_saying("comandati de pe globo"), [], [GLOVO])
    assert [b.brand for b in kept] == ["Glovo"]

def test_description_quote_folds_diacritics_and_whitespace() -> None:  # Review Focus 2
    p = post(caption="Cod de reducere:\nGLOVO20 la prima comandă")
    kept, _ = check_evidence(findings("Glovo", "description", "cod de reducere: glovo20 la prima comanda"), p, [], [], [GLOVO])
    assert kept[0].evidence[0].source == "description"

def test_repeated_quote_uses_the_line_in_the_models_piece() -> None:  # Review Focus 3
    kept, _ = check_evidence(findings("Red Bull", "speech", "multumim red bull", ts=97), post(), chunks_with_quote_at(10, 95), [], [RED_BULL])
    assert kept[0].evidence[0].timestamp_sec == 95

def test_screen_evidence_must_match_a_vision_item() -> None:
    kept, dropped = check_evidence(two_screen_quotes("Lidl", tiles=(4, 2)), post(), [], [lidl_bag(tile=4)], [LIDL])
    assert [e.tile_index for e in kept[0].evidence] == [4] and dropped == 1

def test_brand_with_no_evidence_left_is_dropped_and_unknown_brand_is_not_in_catalog() -> None: ...
```

Fixtures reuse `RED_BULL_LINES` from `tests/analyze_fakes.py`. `findings(...)`, `post(...)` and `chunks_saying(...)` are local helpers.

- [ ] **Step 2:** Run `uv run pytest tests/test_ad_detection.py -q`. Expected: FAIL (module not found).
- [ ] **Step 3:** Implement the schemas and `check_evidence`.
  - `speech`: `locate_quote` over every chunk. Prefer the chunk that holds the model's `timestamp_sec`, else the first match.
  - `title` / `description`: `" ".join(fold(quote).split())` in `" ".join(fold(text).split())`.
  - `screen`: the quote or the brand matches (folded, contains) the `brand` or `description` of a vision item. Use the model's `tile_index` if that item is on it, else the item's own tile.
  - A brand is resolved with `resolve_brand`; when that gives `None`, it keeps the model's name with `in_catalog = False`.
  - Brands with the same resolved name are merged into one.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then run `ruff check`, `ruff format --check` and `pyright` on both files.
- [ ] **Step 5:** Commit: `#183: check the ad check's evidence against the post`.

### Task 3: Model input, the call, merge and verdict

**Files:**
- Modify: `backend/app/services/ad_detection.py`
- Create: `backend/app/prompts/detect_ad.md`
- Test: `backend/tests/test_ad_detection.py`

**Interfaces:**
- Consumes: Task 2; `call_llm`, `ModelClient`, `LlmError` (`llm.py`); `Detection`, `AudioHit` (`detection.py`); `AdVerdict` (Task 1).
- Produces:
  - `MAX_TRANSCRIPT_CHARS = 40_000`, `YOUTUBE_AD_LIMIT_S = 7`, `TIKTOK_AD_LIMIT_S = 30`
  - `ad_input(post: IngestedPost, chunks: Sequence[Chunk], visual: Sequence[VisualFinding], text_brands: Sequence[str]) -> tuple[str, int | None]`: the user message (format in the spec, section "The ad check") and the second where the transcript was cut, or `None`.
  - `@dataclass(frozen=True) class AdCheck: brands: list[AdBrand]; dropped: int; cut_at_sec: int | None`
  - `run_ad_check(post, chunks, visual, text_brands, brands, *, client: ModelClient | None, limit_s: float) -> AdCheck`. Raises `LlmError`, `CacheMissError` and `TimeoutError`.
  - `merge_brands(checked: Sequence[AdBrand], text: Sequence[Detection], audio: Sequence[AudioHit], brands: Sequence[Brand]) -> list[AdBrand]`
  - `ad_verdict(is_sponsored: bool, merged: Sequence[AdBrand]) -> AdVerdict`

- [ ] **Step 1: Write the failing tests**

```python
def test_input_lists_every_part_and_marks_no_transcript() -> None:  # Review Focus 4
    text, cut = ad_input(post(title="Haul", caption=""), [], [], [])
    assert "PAID FLAG: no" in text and "TRANSCRIPT: (none)" in text and cut is None

def test_long_transcript_is_cut_at_a_caption_line() -> None:
    text, cut = ad_input(post(), long_chunks(60_000), [], [])
    assert len(text) <= MAX_TRANSCRIPT_CHARS + 2_000 and cut is not None and f"[{cut}]" not in text

def test_run_ad_check_drops_made_up_quotes() -> None:
    model = FakeAdModel([{"brand": "Brand X", "kind": "promotional", "evidence": [{"source": "speech", "quote": "not said"}]}])
    assert run_ad_check(post(), RED_BULL_CHUNKS, [], [], [], client=model, limit_s=5).dropped == 1

def test_run_ad_check_times_out() -> None:
    with pytest.raises(TimeoutError):
        run_ad_check(post(), [], [], [], [], client=SlowModel(seconds=2), limit_s=0.1)

def test_disclosed_beats_promotional_in_the_merge() -> None:
    merged = merge_brands([promotional("Glovo")], [layer1("Glovo")], [], [GLOVO])
    assert merged[0].kind == "disclosed" and {e.source for e in merged[0].evidence} == {"speech", "description"}

def test_unsponsored_audio_mention_is_not_an_ad() -> None:
    assert merge_brands([], [], [audio("Red Bull", sponsored=False)], [RED_BULL]) == []

@pytest.mark.parametrize(("flag", "merged", "verdict"), [
    (True, [], "ad"),                          # paid flag alone
    (False, [disclosed("Glovo")], "ad"),
    (False, [promotional("Brand X")], "likely_ad"),
    (False, [], "not_ad"),
])
def test_verdict_rules(flag: bool, merged: list[AdBrand], verdict: str) -> None:
    assert ad_verdict(flag, merged).verdict == verdict
```

`FakeAdModel` and `SlowModel` go in `tests/analyze_fakes.py` (same shape as `FakeModel`, answer `{"brands": [...]}`). `SlowModel.generate` sleeps.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Write `prompts/detect_ad.md`, using `verify_audio_mention.md` as the model for style. Cover:
  - the input format;
  - `disclosed` and `promotional` as the spec defines them;
  - a brand only mentioned, praised or criticised is not listed;
  - the creator's own channel, merch or other videos are not ads;
  - quotes verbatim, at most 20 words, not fixed or translated;
  - the "already found in the text" brands may get more evidence;
  - JSON only.
- [ ] **Step 4:** Implement the functions.
  - `run_ad_check` calls `call_llm("detect_ad", text, AdFindings, client=client)` in a `ThreadPoolExecutor(max_workers=1)`, uses `future.result(timeout=limit_s)`, and shuts down with `wait=False`. It then runs `check_evidence`.
  - `merge_brands`:
    - Layer 1 `Detection` → `disclosed`, with `AdEvidence("description", d.matched_text)`.
    - Sponsored `AudioHit` → `disclosed`, with `AdEvidence("speech", h.quote, h.timestamp_sec)`.
    - Merge rules as in the spec.
    - Sort: `disclosed` first, then by brand.
  - `ad_verdict`:
    - When the flag is on, add a `paid_flag` evidence row (`quote="Platform paid label"`) to each brand.
    - `reason`: the strongest signal, followed by the first brand's first evidence, for example `Paid flag on; Glovo in the description` or `Brand X at 4:12, no disclosure`. For `not_ad`: `No brand is advertised`.
- [ ] **Step 5:** Run the tests. Expected: PASS. Then run ruff and pyright on the touched files.
- [ ] **Step 6:** Commit: `#183: ad check call, merge with Layers 1 and 2, verdict`.

### Task 4: Graph and storage

**Files:**
- Modify: `backend/app/graphs/url_analysis.py`, `backend/app/services/url_analysis.py`, `backend/app/api/analyze_url.py`, `backend/tests/analyze_fakes.py`
- Test: `backend/tests/test_url_analysis_graph.py`, `backend/tests/test_url_analysis.py`

**Interfaces:**
- Consumes: Task 3 (`run_ad_check`, `merge_brands`, `ad_verdict`, limits).
- Produces:
  - `AnalyzeDeps.ad_client: ModelClient | None = None` (last field, defaulted; the API passes `None`, which makes `call_llm` use `client_for("fast")`).
  - State keys `ad_brands: list[AdBrand]`, `ad_note: str | None`, `ad_cut_at: int | None`.
  - `save_analysis(conn, org_id, url, findings, creator_id, content_item_id, media_base, *, ad: AdVerdict | None, on_roster: bool) -> UrlAnalysis`.

- [ ] **Step 1: Write the failing tests** (in `test_url_analysis_graph.py`, with the existing fixtures)

```python
def test_youtube_run_has_detect_ad_beside_audio(...) -> None:
    steps = done_steps(run_youtube(ad=FakeAdModel([brand_x_speech()])))
    assert steps[-1] == "save_analysis" and {"detect_ad", "detect_audio_mentions"} <= set(steps)
    assert result.ad.verdict == "likely_ad" and result.ad.brands[0].in_catalog is False

def test_tiktok_detect_ad_runs_after_the_visual_check(...) -> None:
    assert done_steps(run_tiktok(...))[-2:] == ["detect_ad", "save_analysis"]

def test_failed_ad_check_is_a_note(...) -> None:
    result, events = run_youtube(ad=FailingModel())
    assert result.ad is None and any(e.detail.startswith("Ad check failed:") for e in events)
    assert events[-1].step == "save_analysis" and events[-1].status == "done"

def test_audio_and_ad_both_fail_in_one_run(...) -> None:  # Review Focus 5
    result, events = run_youtube(audio=FailingModel(), ad=FailingModel())
    assert events[-1].status == "done"

def test_non_roster_post_writes_nothing(conn, org) -> None:
    before = counts(conn, "content_items", "brand_exposures", "sponsor_catalog")
    run_youtube(ad=FakeAdModel([brand_x_speech()]))
    assert counts(conn, ...) == before

def test_roster_post_stores_on_roster(conn, org) -> None:
    assert run_youtube_on_roster(...).on_roster is True
```

- [ ] **Step 2:** Run `uv run pytest tests/test_url_analysis_graph.py tests/test_url_analysis.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3:** Wire the step.
  - `_ad(state)` calls `run_ad_check` with the deps' `ad_client`. The limit is `YOUTUBE_AD_LIMIT_S` or `TIKTOK_AD_LIMIT_S`, chosen by `state["target"].platform`. `text_brands` is `[d.brand for d in state["text"]]`.
  - On `LlmError`, `CacheMissError` or `TimeoutError`, it returns `{"ad_brands": [], "ad_note": f"Ad check failed: {why}"}`. It never writes `notes`.
  - `_ad_detail`, in this order of precedence: the note; `No ad found`; `Ad for <brands>` with `(not in catalog)` after each such brand. It appends `· N quotes dropped` and `· transcript cut at m:ss` when they apply.
  - YouTube edges: `detect_text → detect_audio_mentions`, `detect_text → detect_ad`, `[detect_audio_mentions, detect_ad] → save_analysis`.
  - TikTok: insert `detect_ad` between `detect_visual_brands` and `save_analysis`.
- [ ] **Step 4:** In `_save`:
  - When `ad_note` is set, `ad` is `None`.
  - Otherwise, `ad = ad_verdict(post.is_sponsored, merge_brands(state["ad_brands"], state["text"], state.get("audio", []), state["brands"]))`.
  - Pass `ad` and `on_roster` to `save_analysis`, which sets them on the `UrlAnalysis` it stores.
  - Update the existing `save_analysis` calls in the tests.
- [ ] **Step 5:** Run the two test files. Expected: PASS. Then run ruff and pyright on the touched files.
- [ ] **Step 6:** Commit: `#183: detect_ad step in both analyzer graphs; store the verdict`.

### Task 5: Frontend helpers

**Files:**
- Modify: `frontend/lib/analyze-url.ts`
- Test: `frontend/lib/analyze-url.test.ts`

**Interfaces:**
- Consumes: the generated `AdVerdict`, `AdBrand`, `AdEvidence` types (Task 1).
- Produces: `export type AdVerdict`, `AdBrand`, `AdEvidence`, plus:
  - `VERDICT_LABEL: Record<AdVerdict["verdict"], string>` = `{ ad: "Ad", likely_ad: "Likely ad", not_ad: "Not an ad" }`
  - `evidenceLabel(e: AdEvidence): string`: `Paid label`, `Title`, `Description`, `Speech m:ss`, `Screen, tile N`.
  - `canAddSponsor(analysis: UrlAnalysis, brand: AdBrand): boolean`: `analysis.on_roster && !brand.in_catalog`.
  - `INCOMPLETE` also matches `Ad check failed`.

- [ ] **Step 1: Write failing tests** for each export above, including `incompleteNotes` picking up an `Ad check failed: timeout` step and `canAddSponsor` false for a non-roster analysis.
- [ ] **Step 2:** Run `pnpm --dir frontend test lib/analyze-url.test.ts`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the test. Expected: PASS. Then run eslint on both files.
- [ ] **Step 5:** Commit: `#183: helpers for the analyzer's Ads section`.

### Task 6: Ads section, "Add as roster sponsor", rerun

**Files:**
- Modify: `frontend/components/UrlAnalysisResult.tsx`, `frontend/components/setup/AddSponsor.tsx`, `frontend/components/UrlAnalyzerDrawer.tsx`
- Test: `frontend/components/UrlAnalysisResult.test.tsx`, `frontend/components/setup/AddSponsor.test.tsx`, `frontend/components/UrlAnalyzerDrawer.test.tsx`

**Interfaces:**
- Consumes: Task 5.
- Produces:
  - `AddSponsor({ knownCategories, initialBrand?: string, onSaved?: (s: Sponsor) => void })`. With `initialBrand`, the name is set and `suggest()` runs on mount. After a save, `onSaved` is called. `router.refresh()` is called only when `onSaved` is not given.
  - `UrlAnalysisResult` gets a new prop, `onSponsorAdded?: () => void`.
  - The drawer's run logic moves into `run(url: string)`. `onSubmit` calls it, and so does `onSponsorAdded`, with the result's `url`.

- [ ] **Step 1: Write failing tests**
  - `UrlAnalysisResult`:
    - It shows an `Ads` section above "Detected brands", with the verdict chip text from `VERDICT_LABEL` and the reason.
    - A `not in catalog` brand on a roster analysis has an "Add as roster sponsor" button. A non-roster analysis has none.
    - A `speech` evidence row links to `videoAt(url, sec)`.
    - `ad: null` shows `Ad check failed` only through the existing notes box (no Ads section).
  - `AddSponsor`:
    - With `initialBrand="Brand X"`, it calls `POST /api/sponsors/suggest` once on mount with `{ brand: "Brand X" }` and shows the draft.
    - After a save it calls `onSaved` and not `router.refresh`.
  - `UrlAnalyzerDrawer`: after the add form's save, `analyzeUrl` is called a second time with the same URL.
- [ ] **Step 2:** Run `pnpm --dir frontend test components/UrlAnalysisResult.test.tsx components/setup/AddSponsor.test.tsx components/UrlAnalyzerDrawer.test.tsx`. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - The Ads section uses `Section`.
  - Verdict chip colours:
    - `ad`: `HARD_CHIP`;
    - `likely_ad`: soft severity;
    - `not_ad`: muted.
  - One row per brand, with the `in catalog` / `not in catalog` text.
  - The evidence list uses `evidenceLabel`. A speech row is a link, like the transcript rows; a screen row names the tile and highlights it on the contact sheet.
  - The add form opens inline under the brand row and gets `knownCategories` from `GET /api/sponsors` categories.
- [ ] **Step 4:** Run the three tests, `eslint` on the touched files and `pnpm --dir frontend typecheck`. Expected: PASS.
- [ ] **Step 5:** Per Emanuel's UI rules, run the `/impeccable audit` on the drawer and fix what it flags in these files.
- [ ] **Step 6:** Commit: `#183: Ads section in the analyzer drawer; add a roster sponsor from it`.

### Task 7: Real-data check and PR

- [ ] **Step 1:** `pnpm dev`. In the console, paste a real YouTube link with a spoken sponsor read for a brand that is not in the catalog.
  - Check that the drawer shows it under Ads, with the quote, its second and "not in catalog".
  - Note the logged `analyze-url youtube <id> <seconds>` for an uncached run. It must be under 10 s.
- [ ] **Step 2:** Paste a real TikTok link and check that `detect_ad` runs after the visual step and that the run ends with `save_analysis` done.
- [ ] **Step 3:** Paste a roster creator's post with a brand that is not in the catalog. Click "Add as roster sponsor", save, and check:
  - the drawer runs again;
  - the brand shows on Setup.
- [ ] **Step 4:** On issue #183:
  - Tick the acceptance criteria that passed.
  - Put the seconds from Step 1 in a comment.
- [ ] **Step 5:** `git push -u origin fe/183-analyzer-ad-detection`. Then `gh pr create` with `Closes #183` and the acceptance criteria ticked. Report the link and stop.
