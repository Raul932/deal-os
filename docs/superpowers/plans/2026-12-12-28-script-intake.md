# #28 Script intake Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A script intake on `/script-to-sponsors` that uploads a production (file, title, type, own brand, budget, roster cast), streams its analysis into `RunProgress` and opens `/script-to-sponsors/{id}`.

**Architecture:** Pure rules in `lib/script-intake.ts` (file check, title, validity, `FormData`). Two client components, `ScriptDropzone` and `ScriptIntake`, built like `BriefIntake` (ref lock, `streamRun`, `upsertStep`, abort on unmount). The page loads own brands and roster creators on the server and passes them in. #21's results view moves to a new `[id]` route under the Mock data banner.

**Tech Stack:** Next.js 16 App Router (`cacheComponents`), TypeScript strict, Tailwind 4, shadcn/ui `Button`, lucide icons, `openapi-fetch` (`api`, `serverApi`), vitest + Testing Library + user-event.

**Spec:** `docs/superpowers/specs/2026-12-12-28-script-intake-design.md`

**Worktree:** `C:\Users\Emanuel Marcu\Documents\Github\deal-os-28`, branch `fe/28-script-intake`. Run every command from the worktree root. First run `pnpm install` in `frontend/` (fresh worktree: no `node_modules`). Read `frontend/AGENTS.md` before route code.

## Global Constraints

- Accepted scripts: `.pdf` (`application/pdf`) or `.txt` (`text/plain`), by extension (case-insensitive) or MIME type; at most 10 MB (`10 * 1024 * 1024` bytes, the backend's `MAX_PDF_BYTES`).
- Refusal copy, verbatim: `Use a PDF or a .txt file` and `The script is over 10 MB`.
- Production types and labels: `film` "Film", `youtube_show` "YouTube show", `music_video` "Music video".
- Budget: a finite number > 0, euros.
- `cast` goes to the backend as a JSON string of `[{"creator_id": n}]` (no `character`).
- Navigate to `/script-to-sponsors/{production_id}` using the ID from `POST /api/productions`, never the stream's `result_id` (the stub always says 1).
- Error copy comes from `briefErrorMessage` (`lib/brief-form.ts`), which already reads the backend's `detail` for 413/415/422.
- `MockDataBanner` stays on both Script-to-Sponsors routes (the analysis is a stub until backend #25; #29 removes it).
- Every interactive target is at least 44 px (`min-h-11`); spinners use `motion-reduce:animate-none`; icons are `aria-hidden` next to text.
- No mock data shown as live; no edits outside `frontend/` (plus this plan and the spec).

## Review Focus

- A Windows `.txt` with an empty MIME type, or `SCRIPT.PDF` in capitals: accepted by extension. → Task 1 test `accepts by extension when the type is empty or upper case`.
- Several files dropped at once: the first one is checked and kept, the rest ignored. → Task 2 test `keeps only the first of several dropped files`.
- A double click on Analyze: one upload only. → Task 3 test `uploads once on a double click`.
- Budget typed as `0`, `-5` or cleared: Analyze stays disabled and the hint names the budget. → Task 1 test `treats zero, negative and empty budgets as missing`.
- Leaving the page during the analysis: the stream is aborted and no navigation happens afterwards. → Task 3 test `aborts the stream and does not navigate after unmount`.

---

### Task 1: Intake rules (`lib/script-intake.ts`)

**Covers:** AC1 (file rules), AC2 (types, entity preset), AC4 (validity, request body).

**Files:**
- Create: `frontend/lib/script-intake.ts`
- Test: `frontend/lib/script-intake.test.ts`

**Interfaces:**
- Consumes: `components["schemas"]` from `lib/types.ts` (`Entity`, `CreatorSummary`, `Body_create_production`); `Entity` type from `lib/setup.ts`.
- Produces:
  - `type ProductionType = Body_create_production["type"]`
  - `const PRODUCTION_TYPES: readonly { value: ProductionType; label: string }[]` (order: Film, YouTube show, Music video)
  - `const MAX_SCRIPT_BYTES = 10 * 1024 * 1024`
  - `checkScriptFile(file: { name: string; type: string; size: number }): string | null` (refusal message, or null when accepted)
  - `titleFromFileName(name: string): string` (drops the last extension; `_` and `-` become spaces; trimmed)
  - `nextTitle(current: string, previousFileName: string | null, newFileName: string): string` (replaces the title only if it is blank or still equals `titleFromFileName(previousFileName)`)
  - `interface IntakeForm { file: File | null; title: string; type: ProductionType | null; entityId: number | null; budget: number | null; castIds: number[] }`
  - `emptyIntake(entities: Entity[]): IntakeForm` (`entityId` preset only when exactly one entity has kind `production_company`)
  - `missingFields(form: IntakeForm): string[]` (in this order, only those missing: `"a script"`, `"a title"`, `"the type"`, `"who makes it"`, `"the budget"`)
  - `canAnalyze(form: IntakeForm): boolean` (`missingFields(form).length === 0`)
  - `missingHint(missing: string[]): string` (`"Add a script to analyze."`, `"Add a script and the budget to analyze."`, `"Add a script, the type and the budget to analyze."`)
  - `productionFormData(form: IntakeForm): FormData` (fields `file`, `title` trimmed, `type`, `budget_eur` as string, `entity_id` as string, `cast` JSON; throws if `!canAnalyze(form)`)

- [x] **Step 1: Write the failing tests** in `frontend/lib/script-intake.test.ts`:

```ts
const file = (name: string, type = "", size = 100) => ({ name, type, size });

describe("checkScriptFile", () => {
  it("accepts a PDF and a text file", () => {
    expect(checkScriptFile(file("a.pdf", "application/pdf"))).toBeNull();
    expect(checkScriptFile(file("a.txt", "text/plain"))).toBeNull();
  });
  it("accepts by extension when the type is empty or upper case", () => {
    expect(checkScriptFile(file("Script.TXT", ""))).toBeNull();
    expect(checkScriptFile(file("SCRIPT.PDF", ""))).toBeNull();
  });
  it("refuses other files", () => {
    expect(checkScriptFile(file("a.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))).toBe("Use a PDF or a .txt file");
    expect(checkScriptFile(file("a.png", "image/png"))).toBe("Use a PDF or a .txt file");
  });
  it("refuses a script over 10 MB", () => {
    expect(checkScriptFile(file("a.pdf", "application/pdf", MAX_SCRIPT_BYTES + 1))).toBe("The script is over 10 MB");
    expect(checkScriptFile(file("a.pdf", "application/pdf", MAX_SCRIPT_BYTES))).toBeNull();
  });
});

describe("titles", () => {
  it("derives the title from the file name", () => {
    expect(titleFromFileName("weekend_la-mare.v2.pdf")).toBe("weekend la mare.v2");
  });
  it("replaces a blank or derived title, keeps a typed one", () => {
    expect(nextTitle("", null, "b.pdf")).toBe("b");
    expect(nextTitle("a", "a.pdf", "b.pdf")).toBe("b");
    expect(nextTitle("My film", "a.pdf", "b.pdf")).toBe("My film");
  });
});

describe("emptyIntake", () => {
  it("presets the only production company", () => {
    expect(emptyIntake(ENTITIES).entityId).toBe(3); // fixture: contracts/mocks/entities.json
  });
  it("presets nothing with zero or two production companies", () => {
    expect(emptyIntake([]).entityId).toBeNull();
    expect(emptyIntake([...ENTITIES, { id: 9, name: "Other", kind: "production_company" }]).entityId).toBeNull();
  });
});

describe("validity", () => {
  it("names what is missing, in order", () => {
    const form = emptyIntake([]);
    expect(missingFields(form)).toEqual(["a script", "a title", "the type", "who makes it", "the budget"]);
    expect(missingHint(["a script", "the type", "the budget"])).toBe("Add a script, the type and the budget to analyze.");
    expect(missingHint(["a script", "the budget"])).toBe("Add a script and the budget to analyze.");
  });
  it("treats zero, negative and empty budgets as missing", () => {
    for (const budget of [0, -5, null, Number.NaN]) {
      expect(missingFields({ ...VALID, budget })).toEqual(["the budget"]);
    }
  });
  it("treats a blank title as missing", () => {
    expect(missingFields({ ...VALID, title: "   " })).toEqual(["a title"]);
  });
  it("is ready when everything is set", () => {
    expect(canAnalyze(VALID)).toBe(true);
  });
});

describe("productionFormData", () => {
  it("builds the multipart body", () => {
    const data = productionFormData({ ...VALID, title: "  Weekend la mare ", castIds: [4, 7] });
    expect(data.get("file")).toBe(VALID.file);
    expect(data.get("title")).toBe("Weekend la mare");
    expect(data.get("type")).toBe("film");
    expect(data.get("budget_eur")).toBe("250000");
    expect(data.get("entity_id")).toBe("3");
    expect(JSON.parse(data.get("cast") as string)).toEqual([{ creator_id: 4 }, { creator_id: 7 }]);
  });
  it("sends an empty cast as []", () => {
    expect(productionFormData(VALID).get("cast")).toBe("[]");
  });
});
```

with `VALID: IntakeForm = { file: new File(["INT. PLAJA"], "weekend.txt", { type: "text/plain" }), title: "weekend", type: "film", entityId: 3, budget: 250000, castIds: [] }` and `ENTITIES` imported from `../../contracts/mocks/entities.json`.

- [x] **Step 2: Run to verify they fail**

Run: `pnpm --dir frontend exec vitest run lib/script-intake.test.ts`
Expected: FAIL, cannot resolve `./script-intake`.

- [x] **Step 3: Implement `frontend/lib/script-intake.ts`** with the signatures in Interfaces. File check: lower-cased extension in `{pdf, txt}` or type in `{application/pdf, text/plain}`; size check after the type check.

- [x] **Step 4: Run to verify they pass**

Run: `pnpm --dir frontend exec vitest run lib/script-intake.test.ts`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add frontend/lib/script-intake.ts frontend/lib/script-intake.test.ts
git commit -m "Script intake rules: file check, title, validity and the upload body (#28)"
```

---

### Task 2: `ScriptDropzone`

**Covers:** AC1.

**Files:**
- Create: `frontend/components/production/ScriptDropzone.tsx`
- Test: `frontend/components/production/ScriptDropzone.test.tsx`

**Interfaces:**
- Consumes: `checkScriptFile` (Task 1).
- Produces: `ScriptDropzone({ file, onFile, disabled }: { file: File | null; onFile: (file: File | null) => void; disabled?: boolean })`, a client component. Empty state: a `button` named "Choose a script" (with the text "Drop a PDF or .txt script here, or choose a file"), over a hidden `<input type="file" accept=".pdf,.txt,application/pdf,text/plain" aria-label="Script file">`. With a file: its name and size (`formatBytes`, local helper: "12 KB", "1.4 MB") plus buttons "Replace" and "Remove". A refused file shows its message in a `role="alert"` line and `onFile` is not called. Drag-over sets `data-dragging` and a highlight class.

- [x] **Step 1: Write the failing tests** (Testing Library + `userEvent.upload` and `fireEvent.drop`):
  - `accepts a PDF picked with the file input`: upload `weekend.pdf` (`application/pdf`) → `onFile` called with that `File`; no alert.
  - `refuses another file type with a message`: upload `a.docx` with `userEvent.setup({ applyAccept: false })` → alert "Use a PDF or a .txt file"; `onFile` not called.
  - `accepts a dropped text file`: `fireEvent.drop(zone, { dataTransfer: { files: [txt] } })` → `onFile(txt)`.
  - `keeps only the first of several dropped files`: drop `[a.txt, b.pdf]` → `onFile` called once, with `a.txt`.
  - `shows the kept file with Replace and Remove`: render with `file` set → name and "Replace" and "Remove" buttons; clicking Remove calls `onFile(null)`.
  - `clears the refusal after a good file`: refuse, then upload a PDF → no alert.

- [x] **Step 2: Run to verify they fail**

Run: `pnpm --dir frontend exec vitest run components/production/ScriptDropzone.test.tsx`
Expected: FAIL, module not found.

- [x] **Step 3: Implement `ScriptDropzone`** as specified in Interfaces. Reset the input's `value` after each pick so the same file can be picked again. Drop handlers call `preventDefault` on `dragover` and `drop`; ignore drops while `disabled`.

- [x] **Step 4: Run to verify they pass**

Run: `pnpm --dir frontend exec vitest run components/production/ScriptDropzone.test.tsx`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add frontend/components/production/ScriptDropzone.tsx frontend/components/production/ScriptDropzone.test.tsx
git commit -m "Script dropzone: PDF or text, refused files say why (#28)"
```

---

### Task 3: `ScriptIntake` form and the Analyze run

**Covers:** AC2, AC3, AC4.

**Files:**
- Create: `frontend/components/production/ScriptIntake.tsx`
- Modify: `frontend/components/CreatorAvatar.tsx` (add `sm: "size-8 text-xs"` to `SIZES`; nothing else)
- Test: `frontend/components/production/ScriptIntake.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`PRODUCTION_TYPES`, `emptyIntake`, `nextTitle`, `missingFields`, `missingHint`, `canAnalyze`, `productionFormData`, `IntakeForm`); Task 2 (`ScriptDropzone`); `api`, `unwrap` (`lib/api.ts`); `streamRun`, `upsertStep`, `RunEvent` (`lib/sse.ts`); `briefErrorMessage` (`lib/brief-form.ts`); `RunProgress`; `ErrorNote` (exported from `components/BriefIntake.tsx`); `CreatorAvatar`; `Entity` (`lib/setup.ts`); `CreatorSummary` (`lib/creators.ts`); `ENTITY_KINDS` (`lib/setup.ts`) for the kind label.
- Produces: `ScriptIntake({ entities, roster }: { entities: Entity[]; roster: CreatorSummary[] })`, a client component.

Field details (from the spec): Title text field labelled "Title"; Type as three `aria-pressed` buttons in a `fieldset` with legend "Type"; "Made by" `select` with an empty first option "Choose…" and one option per entity, `"{name} · {kind label}"`. With no entities, a link "Add an own brand in Setup" to `/setup` replaces it. "Budget (€)" number field (`min` 0, `step="any"`, `inputMode="decimal"`), stored as `valueAsNumber` or null. "Cast" `fieldset` with one `aria-pressed` chip per roster creator (`CreatorAvatar size="sm"` + name). With no roster, "No roster creators yet" and a link to `/setup`. Analyze button (lucide `ScanText` icon) with the `missingHint` next to it while invalid. Run flow, lock and unmount cleanup copied from `BriefIntake.run`. While uploading the button reads "Uploading…"; while streaming, "Analyzing".

- [x] **Step 1: Write the failing tests**, mocking `@/lib/api` (`api.POST`), `@/lib/sse` (`streamRun`) and `next/navigation` (`useRouter → { push }`) exactly as `components/BriefIntake.test.tsx` does. Fixtures: `ENTITIES` from `contracts/mocks/entities.json`, `ROSTER` = two `CreatorSummary` from `contracts/mocks/creators.json` with `is_roster: true`.
  - `lists the types, own brands and roster`: buttons "Film", "YouTube show", "Music video"; the select has "Vidra Productions · Production company" selected (preset); cast buttons for both roster names, each with `aria-pressed="false"`.
  - `keeps Analyze disabled until the form is complete`: Analyze disabled with hint "Add a script, a title, the type and the budget to analyze."; after upload + Film + budget 250000 → enabled, hint gone. (A title is filled from the file, so the hint after the upload no longer names it.)
  - `fills the title from the file name`: upload `weekend_la_mare.txt` → Title field value "weekend la mare".
  - `uploads, streams and opens the production`: complete the form, toggle both cast chips, click Analyze → `post` called once with `"/api/productions"` and an init whose `bodySerializer()` FormData has `type` "film", `budget_eur` "250000", `entity_id` "3", `cast` `[{creator_id: a},{creator_id: b}]`; `post` resolves `{ production_id: 42 }`; `streamRun` called with `"/api/productions/{production_id}/analyze"` and `params: { path: { production_id: 42 } }`; the `onEvent` events render in `RunProgress`; `streamRun` resolves `1` (the stub's ID) → `push("/script-to-sponsors/42")`.
  - `shows the backend's reason and keeps the values on a failed upload`: `post` resolves a 415 with `{ detail: "The file is neither a readable PDF nor UTF-8 text" }` → alert with that text; Title, Film, budget still set; Analyze enabled again; `streamRun` not called.
  - `unlocks after a failed analysis`: `streamRun` rejects `new RunError("Scene split failed")` → alert "Scene split failed"; Analyze enabled; `push` not called.
  - `uploads once on a double click`: `userEvent.dblClick(analyze)` → `post` called once.
  - `aborts the stream and does not navigate after unmount`: `streamRun` returns a pending promise capturing `signal`; unmount → `signal.aborted` is true; resolving afterwards does not call `push`.
  - `points to Setup when there are no own brands or roster creators`: render with `[]`, `[]` → links "Add an own brand in Setup" and "No roster creators yet" target `/setup` (assert `href`).

- [x] **Step 2: Run to verify they fail**

Run: `pnpm --dir frontend exec vitest run components/production/ScriptIntake.test.tsx`
Expected: FAIL, module not found.

- [x] **Step 3: Implement `ScriptIntake`.** The upload is `unwrap(api.POST("/api/productions", { body: <typed placeholder>, bodySerializer: () => productionFormData(form) }))`, the same FormData pass-through as `BriefIntake.parse`. The body object only satisfies the generated type (`file: ""`, values from the form); the `bodySerializer` result is what is sent. Navigation uses the upload's `production_id`.

- [x] **Step 4: Run to verify they pass**

Run: `pnpm --dir frontend exec vitest run components/production/ScriptIntake.test.tsx`
Expected: PASS.

- [x] **Step 5: Commit**

```bash
git add frontend/components/production/ScriptIntake.tsx frontend/components/production/ScriptIntake.test.tsx frontend/components/CreatorAvatar.tsx
git commit -m "Script intake form: type, own brand, budget, roster cast and Analyze (#28)"
```

---

### Task 4: Routes: intake page and the production's results page

**Covers:** AC2/AC3 (data from the API), AC4 (end of the run lands somewhere real), the banner rule.

**Files:**
- Create: `frontend/components/production/ScriptIntakeLoader.tsx` (server: loads entities and roster, renders `ScriptIntake` or `LoadError`)
- Create: `frontend/components/production/IntakeSkeleton.tsx`
- Modify: `frontend/app/(console)/script-to-sponsors/page.tsx` (banner + intake instead of production 1's results)
- Create: `frontend/app/(console)/script-to-sponsors/[id]/page.tsx` (banner + back link "Script-to-Sponsors" + `ProductionResults`)
- Create: `frontend/components/production/ProductionPage.tsx` (server: awaits `params`, `parseCreatorId`, `notFound()` on a bad ID, renders `ProductionResults`)
- Modify: `frontend/components/production/Page.test.tsx` (both routes)

**Interfaces:**
- Consumes: `ScriptIntake` (Task 3); `ProductionResults`, `ProductionSkeleton` (#21); `MockDataBanner`; `serverApi`, `unwrap`; `loadErrorMessage`, `parseCreatorId` (`lib/creators.ts`); `LoadError`.
- Produces: `ScriptIntakeLoader()` (async server component, `await io()` first, `Promise.all` of `GET /api/entities` and `GET /api/creators` with `params: { query: { is_roster: true } }`); `ProductionPage({ params }: { params: Promise<{ id: string }> })`.

- [x] **Step 1: Write the failing tests** in `Page.test.tsx` (mock `ScriptIntakeLoader` and `ProductionResults` to `() => null`):
  - `shows the intake under the Mock data banner`: `/script-to-sponsors` page → heading "Script-to-Sponsors", text "Mock data".
  - `shows a production's results under the banner with a way back`: `[id]` page with `params: Promise.resolve({ id: "42" })` → "Mock data", link "Script-to-Sponsors" with `href="/script-to-sponsors"`.
  - In a new `ProductionPage` test: `calls notFound for a bad ID` (mock `next/navigation` `notFound` to throw; `await expect(ProductionPage({ params: Promise.resolve({ id: "abc" }) })).rejects.toThrow()`); `renders the results for a numeric ID` (resolved element's props carry `productionId: 42`).
  - In a `ScriptIntakeLoader` test (mock `serverApi.GET` and `next/cache` `io`): `loads own brands and roster creators` (asserts the two calls, the second with `is_roster: true`); `shows the load error when the backend fails`.

- [x] **Step 2: Run to verify they fail**

Run: `pnpm --dir frontend exec vitest run components/production`
Expected: FAIL on the new tests.

- [x] **Step 3: Implement the routes and loaders.** Each request-time part goes inside its own `<Suspense>` (`IntakeSkeleton`, `ProductionSkeleton`), as the current page and `offers/[id]/page.tsx` do. The `[id]` page takes `PageProps<"/script-to-sponsors/[id]">`.

- [x] **Step 4: Run the frontend checks**

Run: `pnpm check:fe`
Expected: lint, typecheck (`next typegen` picks up the new route) and all vitest suites pass.

- [x] **Step 5: Commit**

```bash
git add "frontend/app/(console)/script-to-sponsors" frontend/components/production
git commit -m "Script-to-Sponsors: intake on the workspace, results per production (#28)"
```

---

### Task 5: Real data, audit, PR

**Covers:** AC5, AC6, and "done on real data".

**Files:**
- Modify: this plan (tick boxes, note changes made during the build)

- [x] **Step 1: Prepare Script A.** Copy the "Demo Script A: Weekend la mare" section of `docs/plan/prep-pack.md` into the main checkout's `C:\Users\Emanuel Marcu\Documents\Github\deal-os\data\imports\script-a.txt` (`data/` is gitignored and the worktree reads the main checkout's), and print it to `script-a.pdf` next to it from the browser.
- [x] **Step 2: Run the app** with `pnpm dev` (the main checkout's `.env` and `data/` are read automatically). Select the demo organization.
- [x] **Step 3: Check AC1–AC5 by hand** on `http://localhost:3000/script-to-sponsors`: a `.docx` is refused with "Use a PDF or a .txt file"; `script-a.txt` and then `script-a.pdf` are each submitted as Film, Vidra Productions, 250000, two roster creators. Each run shows `RunProgress` and lands on `/script-to-sponsors/{id}`. Confirm the saved rows:

Run (from `backend/`): `uv run python -c "import sqlite3;c=sqlite3.connect('C:/Users/Emanuel Marcu/Documents/Github/deal-os/data/deal_os.db');print(c.execute('select id,title,type,budget_eur,entity_id,cast_json,length(raw_text) from productions order by id desc limit 2').fetchall())"`
Expected: two rows with type `film`, `250000.0`, Vidra's entity ID, both cast creator IDs and non-zero text length.

- [x] **Step 4: Run `/impeccable audit`** on the intake (HIG: 44 px targets, focus rings, contrast, reduced motion). Fix what it finds, rerun `pnpm check:fe`, commit `Audit fixes for the script intake (#28)`.
- [x] **Step 5: Tick the issue's checklist and acceptance criteria** (`gh issue edit 28 --body-file …`) and the boxes in this plan; commit the plan as `Plan for #28: ticks and the changes made during execution`.
- [x] **Step 6: Open the PR.** `pnpm check` green, then `git fetch` (Raul's pipeline commits to our branches), `git push -u origin fe/28-script-intake`, `gh pr create` with "Closes #28", the acceptance criteria ticked, the real-data results from Step 3, and a note that the analysis steps are the backend stub's until #25. Then `gh pr checks --watch`; fix red checks on the branch. Do not merge.

## Execution notes (2026-12-12)

- Task 3: the empty-roster line is one link, "No roster creators yet: add them in Setup", instead of text plus a separate link (one 44 px target).
- Task 4: `ScriptIntakeLoader.test.tsx` mocks `next/navigation`, because `LoadError`'s Retry uses the router.
- Task 5, audit: one P2 fixed. Analyze now carries the missing-field hint as its accessible description (`aria-describedby`).
- Task 5, real data: checked against `main`'s backend on port 8001, because the :8000 backend was another checkout still on the stub. Script A (`.txt`) was uploaded with the exact multipart body the form builds: production 1 in the demo org, `film`, `250000.0`, Vidra (entity 3), cast `[7, 2]`, 5,334 characters. The analysis stream ran to the stub's `result_id: 1`.
- **Not done:** a click-through in the browser. Ports 3000/8000 were held by another session's dev servers, and the backend's CORS allows only `http://localhost:3000`. Script A was not tested as a PDF (no PDF export in this environment). Both stay on the PR's manual checklist.
- Found along the way: the backend accepts any file whose bytes decode as UTF-8 (a fake `.docx` was saved). The intake refuses such files by extension before upload.
