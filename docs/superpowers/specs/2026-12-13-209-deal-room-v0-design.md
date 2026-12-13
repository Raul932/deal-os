# PR C · Deal Room, the run and first run, 1:1 with v0

## Context

Raul is moving deal-os to the v0 (Vercel) "Studio console" design, PR by PR. PR A (foundation:
palette, fonts, sidebar, page headers, shared parts) is open as **#206** on
`be/205-studio-console`. PR B (creator pictures) is being built as #207. This is **PR C**: the
Deal Room screen and the run, now also the first-run ("Create your organization") screen. Raul's
rule for C: **the UI must be 1:1 with v0**. The look and layout come from v0. Real data and
behaviour stay the app's, and nothing is faked.

Source to copy, class for class (in `D:\Hackstage\v0-design\components`):
`deal-room/deal-room.tsx`, `deal-room/parsed-brief.tsx`, `deal-room/deals-list.tsx`,
`deal/step-runner.tsx`, `deal/tag-list.tsx`, and `app/welcome/page.tsx`.

Per Raul's standing rule, approving this plan approves its content only. I report "plan ready"
and wait for his go. Nothing gets created (issue, worktree, code) before that.

## Design

### Decisions Raul made (2026-12-13, this session)

| Topic | Decision |
|---|---|
| Category field | **Keep a dropdown** (25 shared categories), styled like v0's inputs, in v0's Category row |
| "Use the Pepsi sample" button | **Left out** |
| Deals list | **v0 look, keep features**: v0 rows, chips without counts, count in the title; earlier runs and Archived/Restore stay |
| Run step list | **Restyle once for all four runs** (Deal Room, Live URL Analyzer, Radar build, script analysis) |
| Funnel stage | **v0's 3-option switch; none lit = not set** (no way back to "not set" once picked) |
| First-run screen | **In PR C, full screen, no sidebar**: v0's centred card on the grid floor |
| Approach | **Restyle in place**: keep today's files and props, rewrite their markup to v0's |

### What the user sees

**Deal Room page.** Grid floor behind the whole page, `PageHeader` from PR A, then one `Panel`
with a header row: a status dot (green when idle, pulsing cobalt while running, red after a
failure), the stage label, and "Step N of 3" in mono. Below it, the deals list.

```
┌─ ● New brief ───────────────────────────────── Step 1 of 3 ┐
│ Paste a brand brief, an email thread or meeting notes.     │
│ Or drop a PDF here.                         (large text)   │
│ [⇪ Drop or choose a PDF]                        [ Parse ]  │
└────────────────────────────────────────────────────────────┘
```

1. **Step 1, brief:** v0's borderless 6-row textarea (text-lg/xl), dashed "Drop or choose a
   PDF" picker, Parse button (`Parsing` + spinner while busy). Header label: "New brief", then
   "Reading the brief…" or "Reading <file>…". Drag a PDF: ring around the area. A parse error
   shows `ErrorNote` under the buttons and stays on step 1.
2. **Step 2, parsed brief** (replaces the box): "✦ Parsed from brief · check and edit before
   running" and "Back to brief" (the typed text is kept). Row of four: Brand, Budget € (+ "Not
   stated" toggle), Timeline, Creators wanted (+ "Best fits" toggle). Category row: label
   "Category *" plus a dropdown. Funnel stage switch next to the age-band chips (mono). Tag
   fields in two columns: Countries, Objectives, Mandatory messages (cobalt), Exclusions;
   Competitors full width (red), with the note "From your catalog (Pepsi) · 60-day cooldown".
   The cooldown is the sponsor's real `cooldown_days`, and the other source notes stay as today.
   Footer: a status line ("Pick a category to run." in amber, or "Ready: Pepsi · Soft drinks ·
   18-24 · RO, MD") and "Run →".
   - Opened from an offer (`?from=`) or from a Vault slot: it starts on step 2 and the note
     reads "Brief of offer #N · check and edit before running" or "New brief for <brand> ·
     check and edit before running". "Back to brief" shows an empty box.
3. **Step 3, the run** (replaces the form): left side "LIVE", "Building a brand-safe offer for
   <brand>" and v0's sentence. Right side, the step list (below). On success it opens the offer,
   as today. On failure the header reads "Run failed" with a red dot, the failed step is red with
   its reason, and the left side shows the `ErrorNote` and "Back to the brief" (step 2, form
   intact).

**Step list (all four runs).** v0's StepRunner look: a thin cobalt progress bar (done ÷ total);
each step is a row with a numbered grey dot (waiting), a spinner plus the cobalt sweep (running),
a green check (done) or a red ✕ (failed). On the right, in mono: "Waiting", "Running · 2.3 s"
(live), "Done · 1.4 s" or "Failed". The detail line shows once a step has started. Several steps
can run at once (the backend runs matching, brand safety and the Vault check side by side, then
concepts and pricing). Runs with a known step list show every step from the start, in pipeline
order:
- Deal Room: the 10 offer steps;
- Radar build: the 9 counter-campaign steps;
- script analysis: its `step_names`, as today;
- Analyzer: steps as they arrive (its list depends on the platform).

A run resumed after a reload (script analysis) shows no seconds.

**Deals list.** `SectionTitle` "Deals · N" (N = rows shown). Status chips: All, Draft, Sent,
Won, Lost, Archived, with no numbers (white pill when active). Search "Search brand" on the
right. One rounded card holds the rows; each row rises in with a 50 ms stagger. Each row has:
- a 2-letter brand tile, the brand link, `#id` in mono and the status pill. In the Archived
  view the pill reads "Archived";
- the line "Soft drinks · [icon] Brief|Radar · Today 14:02";
- "N earlier runs ▾" under it when there are any (opens the list of links inside the row);
- the total in mono with "of €budget" or "budget unknown", and a meter (red when over budget);
- "140K views · €27.86 CPM" over "5 in · 2 blocked" (the blocked count is red when above 0;
  "no CPM" when there is none);
- Open, ↺ "Edit brief and run again", and the archive icon (restore icon in the Archived view).

The empty messages stay the app's, in v0's centred style.

**First run.** While no organization is selected, the console shows no sidebar and no narrow
header: only v0's card centred on the grid floor. It has the "DEAL OS" eyebrow, "Create your
organization", the app's sentence, a "Name" field, a full-width "Create organization" button
and "Or open an existing one" with the existing organizations. The behaviour is unchanged.

### Rules
- Behaviour, data calls, abort/cleanup logic and accessibility names stay the app's. Where v0's
  role pattern differs (`tablist` vs the app's `aria-pressed` chips), the app's stays.
- Shared components keep their props, so other screens only change look: `ChipInput` (Setup
  AddSponsor, Vault AssetForm), `StatusPill` (Vault panels), `RunProgress`, `ErrorNote`.
- Leave out: the sample button, v0 toasts, v0's mock data and timers.
- Not touched (other PRs own them): `EvidenceViewer` (PR D owns it; agreed with the PR D
  session, which also stays out of every file this PR changes), `SeverityBadge` (PR H), `CreatorAvatar`, `AudienceChips`, `LedgerBadge`, `ui/*`, `SetupEmptyState`,
  `LoadError`, and every file of the open PRs #196, #200 and #203.

### Approaches considered
- **Restyle in place (picked).** Today's files and tests carry over, and shared parts change
  every screen at once.
- Port v0's files as new components: the same screen, about 15 imports moved and every test
  rewritten.
- Wrap today's parts in v0's panel: can't give v0's three-step flow, so not 1:1.

### My calls (say so if any is wrong)
1. The budget and creators-wanted toggles: on = value null and the field locked. A parse that
   finds no budget starts with "Not stated" on. Emptying the field by hand also sends null but
   keeps it editable.
2. The first-run screen hides the sidebar by having `ConsoleSidebar` render nothing when the
   organizations loaded and none matches the cookie. On a fresh install the loading sidebar may
   show for a moment first.
3. Steps show in pipeline order when the list is known, not in arrival order.
4. The deal pill reads "Archived" in the Archived view, as in v0 (its status shows again after
   Restore).
5. The step list loses its outer card (v0 draws it bare). The Analyzer drawer and Radar build sit
   on cards already.

