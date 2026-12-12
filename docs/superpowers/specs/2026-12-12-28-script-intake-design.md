# #28 Script intake: design

**Issue:** #28 (frontend lane, Phase 3, H10–H11). **Approved:** 2026-12-12 by Emanuel.
**Branch:** `fe/28-script-intake` from `main` (worktree `../deal-os-28`).

## Intent

The front door of Script-to-Sponsors. A producer drops a script, says what it is, who makes
it, what it costs and who is cast, and starts the analysis. On stage this is Gate G3's first
step: Script A goes in live and the slots, cast conflicts and Budget Recovery Bar follow
(#29–#31). The intake must work on real data now, while the analysis behind it is still the
backend's stub.

## Acceptance criteria (from the issue)

- AC1: The dropzone accepts a PDF or text script and refuses other file types with a message.
- AC2: The form has the production type (film, YouTube show, music video), the entity from
  the organization's own brands (`GET /api/entities`) and the budget in euros.
- AC3: The cast multi-select lists the organization's roster creators with their avatars.
- AC4: Analyze is disabled until the script, type, entity and budget are set; a click calls
  `POST /api/productions`, then starts the analysis and shows `RunProgress`.
- AC5: Script A can be submitted as a film by Vidra Productions with a €250,000 budget and
  two roster creators as cast.
- AC6: `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: the intake form on `/script-to-sponsors`, upload + analysis stream with
  `RunProgress`, a results route per production, tests.
- Non-goals: the real results screen (#29), character names for cast members (the backend
  accepts them; nothing in the demo needs them), editing a production after upload, a list
  of past productions.
- Anti-goals: the stub's canned analysis presented as a real one (the Mock data banner
  stays until #29); a second upload from a double click; a form that loses its values when
  the upload fails.

## Constraints (what the code says today)

- `POST /api/productions` is real (multipart): `file`, `title` (required), `type`
  (`film | youtube_show | music_video`), `budget_eur` (> 0), `entity_id` (optional in the
  backend), `cast` (JSON list of `{creator_id, character?}`) → 201 `{production_id}`.
  Errors: 413 over 10 MB, 415 neither a readable PDF nor UTF-8 text, 422 no text / bad cast
  / entity or creator outside the organization (nothing saved).
- `POST /api/productions/{id}/analyze` (SSE) and `GET /api/productions/{id}` are stubs
  until backend #25: canned steps ending with `result_id: 1`, and production 1's mock
  analysis for any ID.
- `/script-to-sponsors` today renders #21's results for a hard-wired production 1 under
  `MockDataBanner`.
- Reusable pieces: `streamRun` / `upsertStep` (`lib/sse.ts`), `RunProgress`, the multipart
  `bodySerializer` pattern and the run lock from `BriefIntake`, `CreatorAvatar`,
  `actionErrorMessage`-style mapping of `detail`.
- Script A ("Weekend la mare") exists only in `docs/plan/prep-pack.md`; the Vidra
  Productions entity comes from `scripts/seed_org.py`.
- Next.js 16 with `cacheComponents` (read `frontend/AGENTS.md`); Apple HIG sizes (44 px);
  `/impeccable audit` after the UI change.

## Approaches

1. **Intake on `/script-to-sponsors`, results on `/script-to-sponsors/[id]` (chosen).** The
   same shape as Deal Room → `/offers/[id]`: the run ends in a navigation to the
   production's own page. #21's results view moves to the new route unchanged; #29 makes it
   real.
2. Intake and results on one page, switched by state. No URL per production, results lost
   on reload; #29 would have to undo it.
3. Intake in a dialog over the results. Hides the form the demo opens with.

There was one sensible way; Emanuel approved the design as proposed.

## Design

### Page

`/script-to-sponsors`: heading and the Mock data banner (the analysis is a stub; #29
removes the banner when it is real), then `ScriptIntake`. The page loads own brands
(`GET /api/entities`) and roster creators (`GET /api/creators?is_roster=true`) on the server
behind `io()` + `<Suspense>` (skeleton, `LoadError` on failure) and passes them in.

### Form fields

- **Script (dropzone, AC1):** a large drop target that is also a button (click opens the
  file picker, Enter/Space too). Accepts `.pdf` (`application/pdf`) and `.txt`
  (`text/plain`), checked by extension or MIME type; anything else → "Use a PDF or a .txt
  file" under the zone and the file is not kept. Over 10 MB → "The script is over 10 MB".
  A kept file shows its name and size with a Replace and a Remove action. Drag-over gets a
  highlight.
- **Title:** text field, filled from the file name without its extension when a file is
  picked and the title is still empty or still the previous file's name; editable.
- **Type (AC2):** segmented buttons Film / YouTube show / Music video (`aria-pressed`),
  none selected at start.
- **Made by (AC2):** select of the organization's own brands, labelled with name and kind.
  Preset when exactly one is a production company. With no own brands: the select is
  replaced by "Add an own brand in Setup" with a link to `/setup`.
- **Budget (€) (AC2):** number field, > 0, decimals allowed.
- **Cast (AC3):** the roster creators as toggle chips, each with its `CreatorAvatar` and
  name (`aria-pressed`, 44 px). Any number, none required. With no roster creators: "No
  roster creators yet" with a link to Setup.

### Analyze (AC4)

- Disabled until script, title, type, entity and budget are valid; a hint next to it names
  what is missing.
- Click (locked by a ref against double clicks):
  1. "Uploading script…" while `POST /api/productions` runs with a `FormData` body
     (`cast` as JSON of `{creator_id}`).
  2. Then `streamRun("/api/productions/{production_id}/analyze")` feeding `RunProgress`.
  3. When the stream ends: navigate to `/script-to-sponsors/{production_id}` (the ID from
     the upload, not the stub's `result_id`).
- Upload error (413/415/422/other): the backend's `detail` (or the generic copy for
  unreachable / 5xx) in an alert under the button; the form keeps every value and unlocks.
- Analysis error: the running step turns failed, the message shows, the form unlocks (the
  production is saved; Analyze again uploads a new one, acceptable for now).
- The form is disabled while uploading or analysing. Leaving the page aborts the stream
  and releases the lock, as in `BriefIntake`.

### Results route

`/script-to-sponsors/[id]`: the #21 view (`ProductionResults`) for that ID, with the Mock
data banner and a back link to the intake. Today the stub returns production 1's analysis
for any ID; the banner says so. A non-numeric ID → `notFound()`.

## Testing

- Unit (vitest, `lib/script-intake.ts`): file acceptance (pdf/txt by extension or type,
  others refused, size limit), title from file name, form validity and the missing-field
  hint, `FormData` built from the form (fields, `cast` JSON), default entity.
- Components: dropzone (accepts, refuses with message, replace/remove, drop event);
  `ScriptIntake` (Analyze disabled until valid; click uploads then streams and navigates to
  the upload's ID; 415 message keeps values; double click uploads once); results route
  page test (renders for an ID, banner shown).
- Real data, by hand, recorded in the PR: Script A saved as `.txt` and as PDF, submitted as
  a film by Vidra Productions, €250,000, two roster creators; the production appears in
  the backend DB with its cast; a `.docx` is refused; the run ends on
  `/script-to-sponsors/{id}`.
- `pnpm check:fe`, then `/impeccable audit` on the intake.

## Left to the builder

- Component and file names, icons, skeleton shape, exact copy beyond what is quoted here.
- Whether the server loads for entities and creators share one Suspense boundary.
