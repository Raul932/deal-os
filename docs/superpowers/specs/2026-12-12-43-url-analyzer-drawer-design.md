# #43 Live URL Analyzer drawer: design

Issue: #43 (frontend, Phase 5, priority 4). Backend partner: #40 (`POST /api/analyze-url`, Raul).

## Intent

This is the live demo moment. Someone pastes any YouTube or TikTok link and watches the
pipeline run. A few seconds later they see which brands appear in the video, with proof
that opens the video at the second the brand is mentioned. It must work from every
workspace without leaving the page.

## Goals

- The "Live URL Analyzer" button in the top bar opens a right-side drawer, on every workspace.
- A URL input; on submit, `RunProgress` streams the steps.
- Result:
  - YouTube: title, a transcript excerpt and the detected brands with evidence.
  - TikTok: title, the contact sheet and its visual detections.
- Each brand's evidence opens the video at its second, through the existing `EvidenceViewer`.
- A bad URL or a failed run shows the error in the drawer. The drawer can be used again
  straight away, with no reload.

## Non-goals

- No history of past analyses. The endpoint has no GET, and the drawer shows only the latest run.
- No editing or saving from the drawer. The backend saves the exposures itself.
- No backend change. The contract (`AnalyzeUrlEvent`, `UrlAnalysis`) is used as it is.

## Anti-goals

- Fixture data that looks live. While `/api/analyze-url` is the stub, the drawer shows
  `MockDataBanner`. Whoever lands #40 (or the first FE PR after it) deletes that one line.
- A run that hangs with no feedback. Every failure ends in a visible message, and the form
  can be used again.

## Constraints

- The endpoint has no GET. The final SSE event carries the full `UrlAnalysis` in `result`.
- The real-data criteria (YouTube in under 10 s, TikTok, the 4xx for a bad URL) can only be
  checked after #40 merges. Until then they stay unticked, as #20 did with Task 6.
- Frontend lane only: `frontend/` files. `lib/types.ts` is generated and already has the types.
- Apple HIG and an impeccable audit after the UI is built (team rule): 44 px targets,
  visible focus, `motion-reduce`.

## Approaches

**Getting the result out of the stream**

- **A, picked:** split `streamRun` (`lib/sse.ts`) into a core `streamEvents` that resolves
  with the whole final event (the first one with a `result_id`). `streamRun` stays a thin
  wrapper that returns the ID, so the brief run and the script analysis don't change.
  `lib/analyze-url.ts` calls the core and reads `.result`.
  - Why: it's typed, there's one stream parser, and the existing `sse.test.ts` keeps guarding it.
- B, rejected: capture `result` inside `onEvent` with no change to `sse.ts`. It needs a type
  cast and fails quietly if the final event has no result.
- C, rejected: a second stream parser just for this endpoint. It duplicates tested code.

**The drawer**

- **A, picked:** the shadcn `Sheet` (base-nova, Base UI), opening from the right. It brings
  the focus trap, Esc, ARIA and motion for free.
- B, rejected: restyle `Dialog` as a side panel. We would be fighting its centered layout
  and animations.

## Design

**Where it lives.** `TopBar` is already a client component and is rendered by the console
layout on every workspace. It owns `open` and renders `<UrlAnalyzerDrawer open onOpenChange>`
next to the button, so the drawer is reachable from anywhere. The analysis state lives
inside the drawer component, which stays mounted while closed. Closing the drawer
mid-run does not cancel the run: reopening shows the progress or the result. A new
submit aborts any run still going, through an `AbortController`. Unmounting (a full
reload) aborts too.

**`lib/analyze-url.ts`** (pure and tested):

- `analyzeUrl(url, { onEvent, signal, fetch })` returns a `Promise<UrlAnalysis>` through the
  `streamEvents` core. It throws `RunError` if the final event has no `result`.
- `checkUrl(text)` checks input before posting. Text that isn't an `http(s)` URL gets the
  message "Paste a full link, starting with https://". The platform (YouTube, TikTok or
  neither) is the backend's call, which answers with a 4xx and a message (#40).
- `transcriptExcerpt(transcript, mentions)` takes the chunk at or just before each audio
  mention's second, plus its neighbours. It removes duplicates, keeps time order and caps the
  result at 8 chunks. With no mentions, it returns the first 6 chunks.
- `brandRows(analysis)` makes one row per brand (case-insensitive) and merges three things:
  - the audio mentions ("Sponsored" if `is_sponsored`, otherwise "Mentioned", with the quote and second);
  - the visual detections (kind and tile number);
  - the matching saved exposure, if there is one, for the evidence button.

  Rows are sorted sponsored first, then by highest confidence.
- `formatSecond(s)` formats seconds as `m:ss`.

**`UrlAnalyzerDrawer.tsx`** has four states:

1. **Idle:** a short explanation, the URL field (label "Video link", `type="url"`, autofocus)
   and an "Analyze" button. `MockDataBanner` sits at the top while the endpoint is a stub.
2. **Running:** the field is disabled and the button reads "Analyzing…". `RunProgress` is
   fed by `upsertStep`.
3. **Result:** `RunProgress` (all done) collapses to a one-line "Analyzed in N s". Then:
   - a header with the title, a platform badge and a link to the original;
   - **Detected brands:** one card per brand row, with chips for each source, the
     confidence as a percentage and the quote. The `EvidenceButton` opens the saved exposure
     in `EvidenceViewer`, where a YouTube video starts at its second. A brand with no saved
     exposure gets an external "Watch at m:ss" link to the video URL with `t=`.
   - **Transcript excerpt** (when there is a transcript): timestamped lines, with the
     mention lines highlighted. Each timestamp links to that second.
   - **Contact sheet** (when `contact_sheet_url` is set): the image with a 3×3 overlay that
     outlines and numbers the tiles that have detections. Below it, the detection list
     ("Tile 5 · Product · Red Bull can on the table").
   - Empty case: "No brands detected in this video."

   An "Analyze another link" button clears the field and goes back to idle.
4. **Error:** a `role="alert"` message, with the field keeping the URL so it can be fixed
   and resubmitted:
   - `ApiError`: the backend's `detail`;
   - `BackendUnreachableError`: "The backend is not reachable";
   - `RunError`: its message.

   Progress stays visible, so you can see which step failed.

**Tests (Vitest + Testing Library).**

- `lib/analyze-url.test.ts`: excerpt, brand rows, URL check, and a result missing from the final event.
- `lib/sse.test.ts`: `streamEvents` returns the final event, and `streamRun` behaves as before.
- `UrlAnalyzerDrawer.test.tsx`: runs on the `events_analyze_url.json` fixture as a fake
  SSE stream and covers each state:
  - progress, then brands, transcript and contact sheet;
  - evidence opens `EvidenceViewer`;
  - a 4xx shows its message, and resubmitting works;
  - closing and reopening keeps the result.
- `TopBar.test.tsx`: the button opens the drawer.

## Left to the builder

- Exact copy, spacing and the drawer width (about `sm:max-w-xl`), following the existing
  card and badge styles and the impeccable audit.
- Whether "Analyzed in N s" uses a client-side timer. It's display only, not the AC-12
  measurement, which #40 logs on the backend.
