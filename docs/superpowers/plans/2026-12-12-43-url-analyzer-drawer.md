# Live URL Analyzer Drawer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. In this repo there are no reviewer subagents and no whole-branch review by an agent (CLAUDE.md, "Rules"). The review pipeline reviews the PR.

**Goal:** The "Live URL Analyzer" button in the top bar opens a drawer on every workspace.
You paste a YouTube or TikTok link, watch the steps run, and get the transcript excerpt,
the contact sheet and the detected brands. Each brand's evidence opens the video at its second.

**Architecture:**
- **Streaming:** `lib/sse.ts` gains a core `streamEvents` that resolves with the whole final
  event. `streamRun` becomes a wrapper around it.
- **Pure logic:** `lib/analyze-url.ts` holds the analyzer's logic: the request, the URL
  check, the excerpt, the brand rows and the error copy.
- **Rendering:** `UrlAnalysisResult.tsx` renders a `UrlAnalysis`. `UrlAnalyzerDrawer.tsx`
  (a shadcn Sheet) owns the form, the run state and the errors.
- **Wiring:** `TopBar` owns `open`, so the drawer is mounted on every workspace and keeps
  its state while closed.

**Tech Stack:** Next.js 16 (App Router), React 19, TypeScript strict, Tailwind 4, shadcn/ui
(base-nova on `@base-ui/react`), Vitest with Testing Library, lucide-react.

**Spec:** `docs/superpowers/specs/2026-12-12-43-url-analyzer-drawer-design.md`
**Issue:** #43. Backend partner: #40.

## Global Constraints

- Frontend lane only: files under `frontend/` plus this plan. No change to `backend/`,
  `contracts/` or the generated `frontend/lib/types.ts`.
- Types come from the generated `components["schemas"]`: `UrlAnalysis`, `AnalyzeUrlEvent`,
  `TranscriptChunk`, `AudioMention`, `VisualDetection` and `Exposure`. Never redeclare them by hand.
- `MockDataBanner` shows in the drawer while `/api/analyze-url` is the stub. Deleting it is
  one line, done when #40 merges.
- Tap targets are at least 44 px (`min-h-11`), with visible focus rings and `motion-reduce:`
  on every animation. That's Apple HIG, and an `/impeccable audit` runs after the UI work (memory rule).
- `tile_index` is 0–8, row-major on a 3×3 sheet (#16 plan). The UI shows it as "Tile {index + 1}".
- Exact copy:
  - drawer title: "Live URL Analyzer";
  - description: "Paste a YouTube or TikTok link to see which brands appear in it.";
  - field label: "Video link";
  - buttons: "Analyze", "Analyzing…" and "Analyze another link";
  - URL check message: "Paste a full link, starting with https://";
  - empty result: "No brands detected in this video.";
  - section headings: "Detected brands", "Transcript excerpt" and "Contact sheet";
  - result line: "Analyzed in {n} s".
- Run every command from `frontend/` with `pnpm`. Full gate: `pnpm check:fe` from the repo root.

## Review Focus

1. **A final event carries `result_id` but no `result`** (a stub drift or a backend bug).
   Expected: an error saying "The analysis finished without a result.", not a blank drawer.
   Test in Task 2.
2. **The page navigates or reloads mid-run, or someone presses Enter twice.** Expected: an
   unmounted drawer aborts its stream and ignores late events, and a second submit while
   running does nothing. Test in Task 4.
3. **The same brand spelled differently by the two layers** ("Red Bull" in the audio,
   "RED BULL" on screen). Expected: one brand row with both sources. Test in Task 2.
4. **A TikTok with no speech** (empty transcript) **or a YouTube with no sheet**
   (`contact_sheet_url` null). Expected: that section is left out, not shown as an empty
   box. Test in Task 3.
5. **A detection with `tile_index` outside 0–8.** Expected: it's still listed, but it gets no
   overlay marker and doesn't crash the grid. Test in Task 3.

---

### Task 1: `streamEvents` core in `lib/sse.ts`

**Files:**
- Modify: `frontend/lib/sse.ts`
- Test: `frontend/lib/sse.test.ts`

**Interfaces:**
- Produces:
  `streamEvents<P extends SsePath, E extends RunEvent = RunEvent>(path: P, options: StreamRunOptions<P>): Promise<E>`.
  It resolves with the first event whose `result_id != null`, parsed as `E`. `onEvent`
  still receives each event typed as `RunEvent`. Errors are unchanged: `RunError`,
  `ApiError` and `BackendUnreachableError`.
- Produces: `streamRun` keeps its signature and resolves with
  `(await streamEvents(path, options)).result_id`.

- [x] **Step 1: Write the failing tests** in the `describe("streamRun")` area of
  `sse.test.ts`, reusing `serveEvents` and `RUN`/`BRIEF`:
  - `streamEvents resolves with the whole final event`: serve
    `data: {"step":"a","status":"running","detail":"","result_id":null}\n\n` and then
    `data: {"step":"a","status":"done","detail":"","result_id":7,"result":{"x":1}}\n\n`.
    Expect `await streamEvents(RUN, { body: BRIEF, fetch })` toEqual
    `{ step: "a", status: "done", detail: "", result_id: 7, result: { x: 1 } }`.
  - `streamEvents stops at the first event with a result_id`: two events with result IDs
    3 and 4. It resolves with `result_id` 3.
  - The existing `streamRun` tests are left untouched and must stay green.
- [x] **Step 2: Run and see them fail.** Run `pnpm vitest run lib/sse.test.ts`. Expected:
  FAIL, because `streamEvents` is not exported.
- [x] **Step 3: Implement.** Move the body of `streamRun` into `streamEvents`, returning
  `event as E` where it returned `event.result_id`. `streamRun` becomes the one-line
  wrapper. Update the file's doc comment: the run succeeds at the first event with a
  `result_id`, and `streamEvents` returns that event.
- [x] **Step 4: Run and see them pass.** Run `pnpm vitest run lib/sse.test.ts`. Expected:
  all pass, including the old `streamRun` tests.
- [x] **Step 5: Commit.**
  `git commit -m "streamEvents: return the final SSE event (#43)" -- frontend/lib/sse.ts frontend/lib/sse.test.ts`

### Task 2: `lib/analyze-url.ts`

**Files:**
- Create: `frontend/lib/analyze-url.ts`
- Test: `frontend/lib/analyze-url.test.ts`

**Interfaces:**
- Consumes: `streamEvents` (Task 1); `ApiError` and `BackendUnreachableError` from `./api`;
  `loadErrorMessage` from `./creators`; `RunError` from `./sse`.
- Produces:
  - **Types:**
    - `UrlAnalysis`, `AnalyzeUrlEvent`, `TranscriptChunk`, `AudioMention` and
      `VisualDetection`, aliased from `components["schemas"]`;
    - `ExcerptLine = TranscriptChunk & { mention: boolean }`;
    - `BrandRow = { brand: string; sponsored: boolean; mentions: AudioMention[]; detections: VisualDetection[]; exposure: Exposure | null; confidence: number }`.
  - **Functions:**
    - `analyzeUrl(url: string, options: { onEvent?: (e: RunEvent) => void; signal?: AbortSignal; fetch?: (r: Request) => Promise<Response> }): Promise<UrlAnalysis>`
    - `checkUrl(text: string): { ok: true; url: string } | { ok: false; message: string }`
    - `transcriptExcerpt(transcript: TranscriptChunk[], mentions: AudioMention[]): ExcerptLine[]`
    - `brandRows(analysis: UrlAnalysis): BrandRow[]`
    - `formatSecond(sec: number): string`
    - `videoAt(url: string, sec: number): string`
    - `analyzeErrorMessage(error: unknown): string`

- [x] **Step 1: Write the failing tests.** Build a `ANALYSIS` constant from the last event
  of `contracts/mocks/events_analyze_url.json`. Tests:
  - `checkUrl`:
    - `"  https://youtu.be/abc  "` gives `{ ok: true, url: "https://youtu.be/abc" }`;
    - `"youtube.com/watch?v=1"`, `"ftp://x"` and `""` each give
      `{ ok: false, message: "Paste a full link, starting with https://" }`.
  - `formatSecond`: 0 gives `"0:00"`, 42 gives `"0:42"` and 754 gives `"12:34"`.
  - `videoAt`:
    - `("https://www.youtube.com/watch?v=abc", 42)` gives `"https://www.youtube.com/watch?v=abc&t=42s"`;
    - `("https://youtu.be/abc", 42)` gives `"https://youtu.be/abc?t=42s"`;
    - a TikTok URL comes back unchanged.
  - `transcriptExcerpt`:
    - 20 chunks at `start_sec` 0, 10, … 190 with one mention at 95 return the chunks at 80,
      90 and 100. Only the 90 chunk has `mention: true`.
    - With no mentions, it returns the first 6 chunks, all with `mention: false`.
    - With four mentions spread far apart, it returns at most 8 lines, in time order, with
      no duplicates.
    - An empty transcript returns `[]`.
  - `brandRows`:
    - On `ANALYSIS`, it returns one row for "Red Bull" with `sponsored: true`, 1 mention,
      1 detection, `exposure.id === 2` and `confidence === 0.93`.
    - "Red Bull" in the audio and "RED BULL" visual-only make one row (Review Focus 3).
    - An unsponsored brand with confidence 0.99 sorts after a sponsored one with 0.6.
    - With two exposures for one brand, the row uses the one with the higher confidence.
  - `analyzeUrl` (inject `fetch` with the `serveEvents` pattern from `sse.test.ts`):
    - Replaying the fixture events, it resolves with the fixture's `result` and calls
      `onEvent` 12 times.
    - A final event with `result_id: 1, result: null` rejects with a `RunError` whose
      message is `"The analysis finished without a result."` (Review Focus 1).
  - `analyzeErrorMessage`:
    - `new ApiError(422, { detail: "Only YouTube and TikTok links are supported." })`
      gives that detail string;
    - `new ApiError(422, { detail: [{ msg: "x" }] })` gives
      `loadErrorMessage(thatError)`;
    - a `BackendUnreachableError` gives `"Can't reach the backend. Start it with pnpm dev, then retry."`;
    - `new RunError("boom")` gives `"boom"`.
- [x] **Step 2: Run and see them fail.** Run `pnpm vitest run lib/analyze-url.test.ts`.
  Expected: FAIL, because the module is not found.
- [x] **Step 3: Implement** `frontend/lib/analyze-url.ts` with the signatures above.
  - `analyzeUrl` calls
    `streamEvents<"/api/analyze-url", AnalyzeUrlEvent>("/api/analyze-url", { body: { url }, ...options })`.
  - `checkUrl` trims the text, then requires `new URL()` to succeed with protocol `http:` or `https:`.
  - The `transcriptExcerpt` algorithm:
    1. Find each mention's anchor: the index of the last chunk with
       `start_sec <= timestamp_sec`, or 0 if there is none.
    2. Take the indices anchor-1, anchor and anchor+1, clamped to the transcript.
    3. Remove duplicates, sort, and keep the first 8.
    4. A line's `mention` is true if that index is an anchor.
    5. With no mentions, return the first 6 chunks.
  - `brandRows`:
    - group the mentions, detections and exposures by `brand.trim().toLowerCase()`;
    - the display `brand` is the first spelling seen, in the order mentions, detections, exposures;
    - `sponsored` is true if any mention has `is_sponsored`;
    - `confidence` is the highest across the brand's mentions and detections;
    - sort sponsored rows first, then by confidence, descending.
  - `analyzeErrorMessage` handles the three error kinds in order:
    1. `RunError`: return its message.
    2. `ApiError`: return the string `detail` if the body has one, otherwise `loadErrorMessage(error)`.
    3. Anything else: return `loadErrorMessage(error)`.
- [x] **Step 4: Run and see them pass.** Run `pnpm vitest run lib/analyze-url.test.ts`.
  Expected: all pass.
- [x] **Step 5: Commit.**
  `git commit -m "Analyze-url client: request, excerpt, brand rows (#43)" -- frontend/lib/analyze-url.ts frontend/lib/analyze-url.test.ts`

### Task 3: `UrlAnalysisResult` (the result view)

**Files:**
- Create: `frontend/components/UrlAnalysisResult.tsx`
- Test: `frontend/components/UrlAnalysisResult.test.tsx`

**Interfaces:**
- Consumes:
  - `brandRows`, `transcriptExcerpt`, `formatSecond`, `videoAt` and `UrlAnalysis` (Task 2);
  - `EvidenceButton({ exposure, label })` from `./EvidenceButton`;
  - `EXPOSURE_TYPE_LABEL` from `@/lib/exposure`.
- Produces: `UrlAnalysisResult({ analysis, elapsedSec }: { analysis: UrlAnalysis; elapsedSec: number | null })`.

- [x] **Step 1: Write the failing tests** with `ANALYSIS` from the fixture:
  - `shows the title, the platform and a link to the original`: the text "Vlog la mare
    (mock)", "YouTube", and a link to "Open original" with `href` equal to `ANALYSIS.url`.
  - `shows "Analyzed in 4 s" when elapsedSec is 4`, and leaves it out when it's `null`.
  - `lists each detected brand with its sources`:
    - within the list labelled "Detected brands": "Red Bull", "Sponsored", "0:42", "93%";
    - the quote "Videoclipul e susținut de Red Bull.";
    - "Tile 5 · Product".
  - `opens the evidence at the mention's second`:
    - click the "Evidence" button;
    - a dialog named "Red Bull" contains an iframe titled "Evidence video";
    - its `src` contains `start=42`.
  - `links to the video at the mention's second when there is no saved exposure`: with
    `exposures: []`, a link "Watch at 0:42" with `href` equal to `videoAt(ANALYSIS.url, 42)`.
  - `highlights the mention line in the transcript excerpt`: within the region "Transcript
    excerpt", the line holding "susținut" has `data-mention="true"`.
  - `marks the tiles with detections on the contact sheet`:
    - within the region "Contact sheet", an `img` with `src` equal to `contact_sheet_url`;
    - exactly one marker, labelled "Tile 5: Red Bull".
  - `hides the transcript and contact sheet when absent` (Review Focus 4): with
    `transcript: []` and `contact_sheet_url: null`, there is no "Transcript excerpt" or
    "Contact sheet" heading.
  - `lists but does not place a detection outside the 3×3 grid` (Review Focus 5): with
    `tile_index: 12`, the text "Tile 13" shows and there is no marker labelled "Tile 13".
  - `says when nothing was detected`: with empty mentions, detections and exposures, the
    text "No brands detected in this video." shows.
- [x] **Step 2: Run and see them fail.** Run `pnpm vitest run components/UrlAnalysisResult.test.tsx`.
  Expected: FAIL, because the module is not found.
- [x] **Step 3: Implement** `UrlAnalysisResult`:
  - Each section is a `<section aria-labelledby>`, so it gets a named region.
  - Brand rows go in a `<ul aria-label="Detected brands">`. Each card has:
    - the brand name;
    - "Sponsored" in severity-soft, or "Mentioned";
    - mention chips with the second ("0:42"), and detection chips ("Tile 5 · Product");
    - the confidence as `Math.round(c * 100)%`;
    - the first quote in italics;
    - then `EvidenceButton` with label "Detected in this video" when `exposure` is set,
      otherwise an external "Watch at m:ss" link to `videoAt` (only if there is a mention).
  - Contact sheet: the image sits in a `relative` wrapper with a 3×3 CSS grid overlay.
    There's a marker `<span aria-label="Tile {n}: {brands}">` in tile cell `tile_index`
    only when the index is 0–8; it gets an outline ring and the tile number badge.
  - Transcript lines are `<li data-mention>`, each with a "m:ss" link to `videoAt(url, start_sec)`.
  - Use `<img>` with the same eslint-disable comment as `EvidenceViewer` (arbitrary hosts).
- [x] **Step 4: Run and see them pass.** Run `pnpm vitest run components/UrlAnalysisResult.test.tsx`.
  Expected: all pass.
- [x] **Step 5: Commit.**
  `git commit -m "URL analysis result view (#43)" -- frontend/components/UrlAnalysisResult.tsx frontend/components/UrlAnalysisResult.test.tsx`

### Task 4: `UrlAnalyzerDrawer` (Sheet, form, run state, errors)

**Files:**
- Create: `frontend/components/ui/sheet.tsx`, generated with `pnpm exec shadcn add sheet`.
  It needs no new package because `@base-ui/react` is already installed. Check that
  `pnpm-lock.yaml` is unchanged, or that only `frontend/` changed.
- Create: `frontend/components/UrlAnalyzerDrawer.tsx`
- Test: `frontend/components/UrlAnalyzerDrawer.test.tsx`

**Interfaces:**
- Consumes:
  - `analyzeUrl`, `checkUrl`, `analyzeErrorMessage` and `UrlAnalysis` (Task 2);
  - `upsertStep` and `RunEvent` from `@/lib/sse`;
  - `RunProgress`, `MockDataBanner` and `UrlAnalysisResult` (Task 3);
  - `Sheet`, `SheetContent`, `SheetHeader`, `SheetTitle` and `SheetDescription` from `@/components/ui/sheet`.
- Produces: `UrlAnalyzerDrawer({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void })`.
  The state lives in this component, outside `SheetContent`, so it survives close and reopen.
  Its phases are `idle | running | done | error`.

- [x] **Step 1: Write the failing tests.** Mock `@/lib/analyze-url` with `importOriginal`,
  replacing only `analyzeUrl` with a `vi.fn()`. The default implementation replays the
  fixture events through `onEvent`, then resolves with the last event's `result`.
  Render `<UrlAnalyzerDrawer open onOpenChange={vi.fn()} />`. Tests:
  - `shows the mock-data note, the field and the Analyze button`: the dialog is named
    "Live URL Analyzer"; there's the text "Mock data", a textbox "Video link" and a button "Analyze".
  - `rejects text that is not a link without calling the backend`: type "hello" and
    click Analyze. An alert shows "Paste a full link, starting with https://" and
    `analyzeUrl` is not called.
  - `runs, shows progress, then the result`:
    - type `https://www.youtube.com/watch?v=abc` and click Analyze;
    - `analyzeUrl` is called with that URL;
    - the list "Run progress" shows "Save exposures";
    - then "Detected brands" and the button "Analyze another link" appear.
  - `disables the form while running`: `analyzeUrl` returns a promise that never resolves.
    The button "Analyzing…" is disabled and the textbox is disabled.
  - `shows the backend message on a bad link and can run again` (issue AC 4):
    - the first call rejects with `new ApiError(422, { detail: "Only YouTube and TikTok links are supported." })`;
    - an alert shows that text, the textbox keeps its value and is enabled;
    - fix the text and click Analyze again: the second call resolves, and "Detected brands" shows.
  - `keeps progress visible when a step fails`: `analyzeUrl` emits a running event and then
    rejects with `new RunError("Transcript unavailable")`. The alert reads "Transcript
    unavailable", and "Run progress" still lists the step.
  - `aborts the run on unmount and ignores its late events` (Review Focus 2):
    - `analyzeUrl` captures `onEvent` and `signal` and returns a pending promise;
    - start a run, then `unmount()`;
    - expect `signal.aborted === true`;
    - calling the captured `onEvent` after the unmount throws no React warning (spy on `console.error`).
  - `cannot start a second run while one is going`: with a pending first run, the
    "Analyzing…" button is disabled. Pressing Enter in the field leaves `analyzeUrl`
    called once.
  - `keeps the result when closed and reopened`: rerender with `open={false}`, then
    `open={true}`. "Detected brands" is still shown, and `analyzeUrl` was called once.
- [x] **Step 2: Run and see them fail.** Run `pnpm vitest run components/UrlAnalyzerDrawer.test.tsx`.
  Expected: FAIL, because the module is not found.
- [x] **Step 3: Add the Sheet.** Run `pnpm exec shadcn add sheet`. Expected: the file
  `components/ui/sheet.tsx` is created. If the CLI asks to overwrite `button.tsx` or
  `dialog.tsx`, answer no.
- [x] **Step 4: Implement `UrlAnalyzerDrawer`.**
  - **Layout:** `SheetContent side="right"` with `className="w-full overflow-y-auto sm:max-w-xl"`.
    Inside are `SheetHeader`, `SheetTitle` and `SheetDescription` with the exact copy from
    the Global Constraints, then `<MockDataBanner />`.
  - **Form:**
    - `<form>` with a `<label>` "Video link" and `<input type="url" inputMode="url" autoFocus>`;
    - the submit button reads "Analyze", or "Analyzing…" with a spinner while running;
    - the input and button are disabled while running.
  - **Submit:**
    1. Run `checkUrl`. On failure, set the error and stop.
    2. Otherwise abort any previous `AbortController` and make a new one.
    3. Reset `steps` and `result`, and record `performance.now()`.
    4. `await analyzeUrl(url, { onEvent: e => setSteps(s => upsertStep(s, e)), signal })`.
    5. On success, store the result and set `elapsedSec = Math.round((performance.now() - t0) / 1000)`.
    6. On error, return if `signal.aborted`. Otherwise set
       `error = analyzeErrorMessage(err)` and the phase to `error`.
    7. Guard against stale events by checking a run-ID ref inside `onEvent`.
  - **Display by phase:**
    - running or error: `RunProgress`; the error goes in `<p role="alert">` above it;
    - done: `UrlAnalysisResult` and the "Analyze another link" button, which clears the
      field, steps and result and focuses the input.
  - **Cleanup:** abort in a `useEffect` cleanup on unmount.
- [x] **Step 5: Run and see them pass.** Run `pnpm vitest run components/UrlAnalyzerDrawer.test.tsx`.
  Expected: all pass.
- [x] **Step 6: Commit.**
  `git add frontend/components/ui/sheet.tsx frontend/components/UrlAnalyzerDrawer.tsx frontend/components/UrlAnalyzerDrawer.test.tsx`,
  then `git commit -m "Live URL Analyzer drawer (#43)"`.

### Task 5: Open the drawer from the top bar on every workspace

**Files:**
- Modify: `frontend/components/TopBar.tsx`
- Test: `frontend/components/TopBar.test.tsx`

**Interfaces:**
- Consumes: `UrlAnalyzerDrawer` (Task 4).
- Produces: `TopBarProps` loses `onAnalyzeUrl`. `TopBar` owns `const [analyzerOpen, setAnalyzerOpen] = useState(false)`.
  `ConsoleTopBar` is unchanged and renders `TopBar` in the console layout on every workspace.

- [x] **Step 1: Write the failing test.** Replace the `calls onAnalyzeUrl…` test with
  `opens the Live URL Analyzer drawer`:
  - render `<TopBar orgs={[]} currentOrgId={null} />`;
  - before the click, there is no dialog;
  - click the button "Live URL Analyzer";
  - a dialog named "Live URL Analyzer" contains the textbox "Video link".
  - Add `closes on Escape and the button opens it again`.
- [x] **Step 2: Run and see it fail.** Run `pnpm vitest run components/TopBar.test.tsx`.
  Expected: FAIL, because no dialog opens.
- [x] **Step 3: Implement.** Wire the button's `onClick` to `setAnalyzerOpen(true)` and render
  `<UrlAnalyzerDrawer open={analyzerOpen} onOpenChange={setAnalyzerOpen} />` after the header
  contents. Remove the `onAnalyzeUrl` prop and its "(wired in #43)" comment. Then check
  `ConsoleTopBar.test.tsx` and fix any test that passed `onAnalyzeUrl`.
- [x] **Step 4: Run and see it pass.** Run `pnpm vitest run components/TopBar.test.tsx components/ConsoleTopBar.test.tsx`.
  Expected: all pass.
- [x] **Step 5: Commit.**
  `git commit -m "Top bar opens the Live URL Analyzer (#43)" -- frontend/components/TopBar.tsx frontend/components/TopBar.test.tsx`
  (add `ConsoleTopBar.test.tsx` if it changed).

### Task 6: Verify in the app, audit, open the PR

**Files:**
- Modify: whatever the audit flags, in the Task 3 and 4 components.
- Modify: this plan (tick the steps) and issue #43 (tick the checklist).

- [x] **Step 1: Run the full frontend gate.** Run `pnpm check:fe` from the repo root.
  Expected: lint, typecheck, tests and build all pass (issue AC 5).
- [x] **Step 2: Check it in the running app.** Run `pnpm dev` and open each workspace (Deal
  Room, Market Radar, Script-to-Sponsors, Inventory Vault, Creators).
  - Click "Live URL Analyzer": the drawer opens on each one (issue AC 1).
  - Paste any https link: the fixture run shows progress, then the result with the "Mock
    data" note.
  - "Evidence" opens the viewer.
  - "hello" shows the URL check error, and then a valid link works.
- [x] **Step 3: Apple HIG and impeccable.** Run `/impeccable audit` on `UrlAnalyzerDrawer`
  and `UrlAnalysisResult`. Fix the material findings: targets, focus, contrast, motion,
  and the drawer width at 375 px. Rerun `pnpm check:fe`, then commit by path.
- [x] **Step 4: Push and open the PR.**
  - Run `git fetch` first; Raul's pipeline may have pushed to the branch.
  - Then `git push -u origin fe/43-url-analyzer-drawer`.
  - Then `gh pr create`. The body has "Closes #43", the spec and this plan, ACs 1 and 5
    ticked, and ACs 2–4 left open, marked "blocked on #40 (endpoint is still the stub)".
  - Run `gh pr checks --watch`, fix anything red, then stop. Don't merge.

### Task 7: Real-data acceptance (blocked on #40)

Run this once #40 has merged the real `POST /api/analyze-url`. Branch from fresh `main`
(or rebase onto it) as a follow-up PR on #43.

**Files:**
- Modify: `frontend/components/UrlAnalyzerDrawer.tsx` (delete the `<MockDataBanner />` line).
- Modify: `frontend/components/UrlAnalyzerDrawer.test.tsx` (drop the "Mock data" assertion).

- [x] **Step 1: Remove the mock note.** Delete the banner line and its test assertion.
  Run `pnpm vitest run components/UrlAnalyzerDrawer.test.tsx`. Expected: pass.
- [x] **Step 2: Test with a real YouTube link** (issue AC 2). In `pnpm dev`, paste the demo
  YouTube link (implementation-plan "Live URL").
  - Progress shows, then the transcript excerpt and the brands, within 10 s by the
    "Analyzed in N s" line.
  - Each brand's Evidence opens the video at the mention's second.
- [x] **Step 3: Test with a real TikTok link** (issue AC 3). Progress shows, then the
  contact sheet with marked tiles and its detections.
- [x] **Step 4: Test a bad link** (issue AC 4).
  - `https://example.com/x` shows the backend's 4xx message;
  - then a valid link works without a reload.
- [x] **Step 5: Run the gate and open the PR.** Run `pnpm check:fe`. Commit by path,
  `git fetch`, push, and open the PR with "Closes #43" and all ACs ticked. Watch the checks,
  and don't merge.

## Spec coverage

| Spec item | Task |
|---|---|
| The top bar opens the drawer on every workspace; the state survives close and reopen | 4, 5 |
| `streamEvents` core with `streamRun` unchanged (approach A) | 1 |
| URL check; the platform is the backend's call | 2, 4 |
| `RunProgress` while running; "Analyzed in N s" | 3, 4 |
| Brands merged across layers, sponsored first, evidence at the second, "Watch at" fallback | 2, 3 |
| Transcript excerpt (around mentions, at most 8, otherwise the first 6) | 2, 3 |
| Contact sheet with a 3×3 tile overlay and the detection list | 3 |
| Error state: backend detail, unreachable, `RunError`; progress kept; retry without reload | 2, 4 |
| A new submit aborts the old run; unmount aborts | 4 |
| Mock-data note while stubbed; removed after #40 | 4, 7 |
| HIG and impeccable audit | 6 |
| Real-data ACs 2–4 | 7 |

## Execution notes (2026-12-12)

Tasks 1–6 done; Task 7 waits on #40. Deviations from the steps above:

- Task 4: "runs, shows progress, then the result" checks `Run progress` mid-run (the spec
  collapses it into "Analyzed in N s" once the result shows). Added a test for "Analyze
  another link". The generated `ui/sheet.tsx` got a 44 px close button and
  `motion-reduce:transition-none`.
- Task 6: the drawer width uses `data-[side=right]:` variants (the Sheet's own
  `data-[side=right]:sm:max-w-sm` otherwise wins), and the tile marker has a dark inset halo
  for 3:1 contrast on light frames. The rendered check ran on port 3021 with the fixture
  stream fed to the page, because the backend's CORS allows only `localhost:3000`.
- Deferred: "Analyzed in 0 s" on sub-second runs; the contact sheet `<img>` has no
  intrinsic size; Escape does not close `EvidenceViewer` while focus is in the YouTube
  iframe (pre-existing); 375 px was not rendered (the browser window would not resize).

Task 7 (after #40 merged), on `fe/43-url-analyzer-real`:

- The mock-data note is gone (test first).
- The two tests that counted the fixture's events and named its last step now read both
  from the fixture. They pass on the old fixture and on `main`'s (14 events, last step
  `save_analysis`).
- Real-data checks: drawer on port 3000, `main`'s backend on port 8001
  (`NEXT_PUBLIC_API_URL`):
  - YouTube `UwawnVWmh7I`: "Analyzed in 7 s", transcript excerpt, Dacia heard at 2:46, and
    Evidence opens the video at `start=166`. The first attempt hit the 30 s limit, because
    "Save analysis" was downloading ChromaDB's 79 MB embedding model for the first time.
  - TikTok `@selly/video/7718320080647441686`: "Analyzed in 12 s", the contact sheet with
    tiles 4 and 9 marked, and Gemini, Halo and Adidas listed.
  - Bad link (an Instagram post): the backend's 422 message "Paste a YouTube or TikTok
    video link" shows, and the next run works with no reload.
- Step 5 ran the targeted tests, eslint and the typecheck, not `pnpm check:fe`. The rules
  from #104 forbid full local runs.
- Not done: the result does not show `text_detections` yet (added to `UrlAnalysis` by #40).
  After a failed run, a step that never finished keeps its spinner.
