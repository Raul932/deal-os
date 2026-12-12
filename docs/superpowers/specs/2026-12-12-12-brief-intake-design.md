# #12 Brief intake and run progress: design

**Issue:** #12 (frontend lane, S2). **Approach picked:** 2026-12-12 by Emanuel (option 1,
competitors from the catalog on the client).

## Intent

First half of the thin Deal Room for Gate S2: a pasted brief becomes an editable form, Run
starts the inbound pipeline, every step is visible while it runs, and the console lands on
the new offer. #13 builds the offer view on top of it; the demo opens on this screen.

## Acceptance criteria (from the issue)

- AC1: Pasting a test brief and pressing Parse calls `POST /api/briefs/parse` and fills the
  form: brand, budget, target, exclusions and competitors.
- AC2: Every field can be edited; exclusion and competitor chips can be removed and added;
  Run sends the edited values, not the first parse.
- AC3: Run calls `POST /api/briefs/run`, and `RunProgress` shows each step as its event
  arrives: spinner while running, check when done, the error detail when a step fails.
- AC4: When the last event arrives the console opens `/offers/{offer_id}`.
- AC5: The screen works against the stub endpoints from #2 before the real pipeline lands;
  `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: textarea → Parse → editable form → Run → live progress → offer route; error states
  for parse, catalog and run; unit tests for the pure logic and the components.
- Non-goals: PDF drop (#20, Phase 2c); the offer view itself (#13); editing objectives,
  mandatory messages, timeline or category (sent through unchanged); the LLM competitor
  suggestion for unknown brands (`/sponsors/suggest`, #51/#53).
- Anti-goals: competitors that look like they came from the catalog when they did not;
  a run that silently sends the first parse instead of the edits; a progress list that
  shows steps as done before their event arrives.

## Constraints

- `POST /api/briefs/parse` is multipart (`text` form field), returns `ParsedBrief` with no
  competitors. 400 without text, 502/503 on LLM errors with a `detail`.
- `POST /api/briefs/run` takes `BriefRunRequest { brief, competitors }`. `competitors: null`
  means "use the catalog"; a list replaces the catalog's (`asking_brand`, `inbound.py`).
- The real graph sends a `running` then a `done` event for 8 steps; the stub fixture
  (`contracts/mocks/events_brief_run.json`) has 10 (adds `query_vault`,
  `generate_concepts`). So the step list comes from the events, never a hard-coded list.
- `GET /api/sponsors` is a stub (fixture) on main until #73 merges; then it is the org's
  catalog. The backend matches brands with `find_sponsor` (`services/orgs.py`): NFKD,
  strip combining marks, casefold; exact match on brand or a name variant, else the longest
  catalog name that opens the brand at a word boundary.
- `lib/sse.ts` already has `streamRun` (resolves with the `result_id`, throws `RunError`,
  `ApiError`, `BackendUnreachableError`) and `upsertStep`.
- No `/offers/[id]` route exists yet (#13).
- Apple HIG on the web (contrast ≥ 4.5:1, targets ≥ 44px), then `/impeccable audit` on the
  changed UI (memory rule). No agent code reviews (CLAUDE.md).

## Approaches (competitor chips)

1. **The client looks the brand up in `GET /api/sponsors` (picked by Emanuel).** After
   Parse, match the parsed brand against the catalog with a port of `find_sponsor` and
   fill the chips with its competitors. Stays in the frontend lane, no contract change;
   costs ~20 lines that mirror the backend matcher.
2. Add `competitors` to the parse response. Cleanest data flow, but changes the shared
   `schemas.py` and waits on Dev 1.
3. Empty chips, catalog applied at run time. Cheapest; fails AC1.

## Design

**Route.** `app/(console)/deal-room/page.tsx` stays a server component with the heading and
renders the client `BriefIntake`. Nothing reads the org cookie on the server here; all
calls go through the browser `api` client, which adds `X-Org-Id`.

**Flow (one client component, `components/BriefIntake.tsx`).** Three phases on one page:

1. *Paste:* textarea + Parse button (disabled while empty or parsing). Parse sends
   `FormData` with `text` and, in parallel, reads `GET /api/sponsors`.
2. *Edit:* the form appears under the textarea, filled from the parse. Parsing again
   replaces the form (the textarea stays).
3. *Run:* Run disables the form and Parse, shows `RunProgress` below, and on the result
   `router.push("/offers/{id}")`. On error the steps stay visible with the failing step's
   detail, a message shows above Run, and the form unlocks so the user can retry.

**Form fields.**

- Brand: text input. Required to run (the graph needs an asking brand).
- Budget (€): number input, empty = `null` (no budget stated). Never converted.
- Target: age bands as four toggle chips (`13-17`, `18-24`, `25-34`, `35+`); countries as
  removable chips with an add input that takes a two-letter code (upper-cased).
- Exclusions: removable chips + add input.
- Competitors: removable chips + add input, with a source note under them:
  "From your catalog (Pepsi)", "Pepsi is not in your catalog: add competitors", or
  "Catalog unavailable: the run will use the catalog" (lookup failed).
- Category, objectives, mandatory messages, timeline: not shown, sent through as parsed.

**Pure logic in `lib/brief-form.ts`** (unit-tested, no React):

- `foldName`, `findSponsor(sponsors, brand)`: the port of the backend matcher.
- `formFromParse(parsed, catalog)`: the form state, with the competitor chips and their
  source (`catalog` | `not-in-catalog` | `catalog-unavailable`).
- Chip helpers: add (trimmed, no blanks, no case-insensitive duplicates), remove.
- `runRequest(form)`: `BriefRunRequest`. `competitors` is the chip list, except `null`
  when the catalog lookup failed and the user never touched the chips (then the backend
  uses its catalog, which is what the note promised).
- Brand edit: when the brand changes and the user has not edited the competitor chips,
  the chips are re-filled from the catalog for the new brand.

**`components/RunProgress.tsx`.** Props: `steps: RunEvent[]` (built with `upsertStep`).
An ordered list in arrival order; each row: icon (spinner for `running`, check for
`done`, alert for `error`), the step name humanized (`parse_brief` → "Parse brief"), and
the event's `detail` as secondary text (the error detail in the error colour). Status is
carried by icon and text, not colour alone; the list is `aria-live="polite"`. Reused by
#13, #36 and #43, so it knows nothing about briefs.

**Errors.** Parse: `ApiError` shows its `detail`; `BackendUnreachableError` says the
backend is not reachable. A failed catalog read does not block the form (see source note).
Run: `RunError`, `ApiError` and unreachable shown above the Run button. Unmounting aborts
the stream (`AbortController`).

**Offer route placeholder.** `app/(console)/offers/[id]/page.tsx` with
`WorkspacePlaceholder` ("Offer #N: the offer view comes in #13") so AC4 lands on a page,
not a 404; #13 replaces it. `activeWorkspace` maps `/offers/...` to the Deal Room so the
sidebar stays lit.

**Testing.** Vitest + Testing Library: `brief-form` logic (matcher cases: exact, variant,
diacritics, longest prefix, no match; run request with edits; null competitors rule);
`RunProgress` rendering per status; `BriefIntake` with mocked `api`/`streamRun`: parse
fills the form, chip add/remove, Run sends the edited request, steps appear as events
arrive, error shown, router pushed to `/offers/1` using the `events_brief_run.json`
fixture (AC5's stub run). Manual check on real data: a test brief end to end in the
browser against the running backend.

## Left to the builder

Layout and visual treatment (after the HIG skill), copy wording, the exact chip input
interaction (Enter / comma to add), component split inside `BriefIntake` if it grows.

## Calls I made (for Emanuel to check)

- Competitors fall back to `null` only when the catalog read failed and chips are untouched.
- Brand edits re-fill untouched competitor chips.
- Placeholder `/offers/[id]` page and the sidebar mapping, both replaced or kept by #13.
- Objectives, messages, timeline and category are not editable in this issue.
