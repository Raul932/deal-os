# PR D · Creators list and profile in the v0 look: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> Repo rules override the skills: no reviewer subagents, no test runs while building (write the tests, commit; the review pipeline runs them), open the PR and stop. Raul says when this starts.

## Context

Raul is moving the whole app onto the design v0 (Vercel) made, the "Studio console" (export at
`D:\Hackstage\v0-design`). His words: "YOU MUST MAKE THE UI 1:1 WITH THE NEW DESIGN". It is split
into PRs: **A** (#205, PR #206: palette, fonts, sidebar, page headers, `components/bits.tsx`),
**B** (creator pictures; no issue yet), **C** (Deal Room, planned by another agent), and this one,
**D: the Creators list and the creator profile**. The rule from the A/B plan stands: **look and
layout from v0, real data and behaviour from the app, nothing faked.**

What I found on the latest `main` (`65f2381`, which includes #204, the rename "Watchlist" →
"Market creators"):
- PR A left the Creators page header out for D on purpose (`creators/page.tsx`, rewritten by #204).
- v0 opens the profile as a **drawer over the list**; the app has a full page at `/creators/<id>`,
  linked from Radar's cooldown list (`radar/CooldownList.tsx:67`).
- The app has more than v0 shows: four more filters (agency, list, audience, active cooldown),
  a base fee / CPM field and an "add a category" picker in pricing, an "Edit details" dialog.
- `CreatorPricingEditor` and `CreatorDetailsDialog` are also used by Setup
  (`setup/SetupCreators.tsx`); `AudienceChips` by the offer card; `EvidenceViewer` by the offer's
  severity badges and by `EvidenceButton` (Analyzer, slot card, campaign card, Vault panel). Their
  new look reaches those screens too, which is what v0 shows there as well.
- `ui/sheet.tsx` already matches v0's (differences are spacing only): no change.

## Design (decided with Raul, 2026-12-13)

| Topic | Decision |
|---|---|
| Profile | v0's drawer when a card is clicked; the address becomes `/creators/<id>`; opening that address directly (Radar link, reload) shows the same profile as a full page |
| Filters | All of the app's filters stay, each drawn as v0's grey "Label ▾" pill |
| Pricing | v0's look (fee/CPM switch, list rows, one dropdown per category); the app's fee/CPM field and "add a category" picker stay, styled to match; prices still from the backend |
| Evidence popup | PR D restyles the shared `EvidenceViewer` to v0's `EvidenceDialog` (agreed with PR C's agent; PR H reuses it) |
| Start | Branch from `be/205-studio-console` (PR #206) once PR B is open. D does not edit `CreatorAvatar.tsx`; it sizes avatars with the `className` prop B adds |
| Headline | "The roster and market creators." |
| Cooldown pill on the card | Amber, as v0 |
| Edit details | Stays, as a small v0-styled button in the profile header |

**Approaches considered for the drawer:** (1) intercepting route, a `@modal` slot with
`(.)[id]` under `creators/`: **picked**, because the URL, back button and deep links all work
and the existing server profile is reused; (2) client state with `?creator=` in the URL: the
profile would have to be fetched on the client, which duplicates the server loader, and Radar's
`/creators/<id>` links would need to change; (3) keep the full page only: not 1:1.

**My calls** (say if any is wrong):
1. The full page (direct load) shows the same profile in a `max-w-3xl` column inside a `Panel`, under the existing back link, so it reads like the drawer.
2. Visible section headings that v0 does not show (Metrics, Content profile) become `sr-only`: the tests and screen readers keep them, but on screen it matches v0.
3. The pricing list stays a `<table>` (column heads `sr-only`), styled as v0's bordered rows, so its `rowheader` semantics and tests stay.
4. "Left out of offers" is muted, as in v0 (today it is red). "No paid posts" is a muted pill, as in v0 (today it is green).
5. The audience line on cards and offer cards reads as in v0: `Estimated · Medium confidence · 18–24 41% · RO 63%` (the `·` between band and share goes).
6. The sentiment word is green / amber / red for Positive / Mixed / Negative (v0 shows only positive).
7. The search placeholder stays "Search a name": v0's "Search name or agency" would claim agency search, which the app does not do.
8. `components/ui/input.tsx` is copied from v0 for the search box (no new package: `@base-ui/react` is already in).

**Non-goals:** new filters, new data, changes to pricing maths, backend or `contracts/` changes,
the offer page (PR H), Setup's layout (PR F).

## Global Constraints

- Copy v0's markup and classes from `D:\Hackstage\v0-design\components\creators\creators-page.tsx`, `creator-profile.tsx`, `components\deal\safety.tsx` (`EvidenceDialog`). Behaviour, data calls, labels that state facts and accessibility attributes stay the app's.
- Use `components/bits.tsx` from PR A as is (`PageHeader`, `PageContainer`, `SectionTitle`, `Pill`, `PillTone`, `Segmented`, `Meter`, `Panel`). Numbers use the `num` class.
- Do not edit (other PRs own them): `CreatorAvatar.tsx` (B); `bits.tsx`, `RunProgress.tsx`, `ChipInput.tsx`, `deals/*`, `StatusPill.tsx`, `BriefIntake.tsx`, `FirstRun.tsx`, `CreateOrgForm.tsx`, `OrgGate.tsx`, `app/(console)/layout.tsx` (C); `OfferCreatorCard.tsx`, `SeverityBadge.tsx`, `offer/*` (H); `setup/*` (F).
- Never copy v0's mock data, names, toasts or the AI face sheet (`/images/creators-grid.png`).
- No new dependency, no lockfile change, no backend or `contracts/` change.
- Read `frontend/AGENTS.md`, `node_modules/next/dist/docs/app/api-reference/file-conventions/parallel-routes.md` and `intercepting-routes.md` before Task 1.
- Tests are written and committed, not run. Run only `pnpm --dir frontend typecheck` and `pnpm --dir frontend exec eslint <touched files>`. Until PR B is in the branch's history, typecheck reports the `className` prop on `CreatorAvatar`: expected, say so in the PR body ("Needs #B first").

## Review Focus

1. Drawer open, press Escape or click outside: the drawer closes and the URL is `/creators` with the filters it had. Test in Task 1.
2. Reload while the drawer is open, or follow Radar's cooldown link: the full profile page shows, no drawer. Checked by hand in Verification (route behaviour, not unit-testable).
3. Edit details or Save pricing inside the drawer: the drawer stays open, the list behind shows the new name. Test in Task 1 (refresh called, drawer still open).
4. A creator with no audience, no exposures, no cooldowns, no views: the drawer shows "No audience data yet", "No brand exposures in the ledger.", no cooldown block, "—" metrics, "No views yet" base price; nothing reads 0%. Existing tests in `CreatorProfileView.test.tsx`, `AudienceSection.test.tsx` kept.
5. Evidence opened from inside the drawer: the dialog sits above the drawer, closing it leaves the drawer open. Test in Task 4.

---

## Setup (after Raul's go, once PR B is open)

- [ ] `gh issue create` (template `.github/ISSUE_TEMPLATE/task.md`, assignee Raul932), title "Creators · list and profile in the Studio console look", body = Context + the acceptance criteria at the end.
- [ ] `git -C D:\Hackstage\deal-os fetch origin`; `git -C D:\Hackstage\deal-os worktree add ..\deal-os-211 -b be/211-creators-studio origin/be/205-studio-console`.
- [ ] `gh pr list --state open --json number,headRefName,files` (and again before `gh pr create`): if an open PR other than A or B touches a file this plan changes, leave that file out and say so in the PR body.
- [ ] Write the Design section to `docs/superpowers/specs/2026-12-13-211-creators-studio-design.md` and this plan to `docs/superpowers/plans/2026-12-13-211-creators-studio.md`; commit by path.

### Task 1: The drawer route

**Files:**
- Create: `frontend/app/(console)/creators/layout.tsx`, `creators/@modal/default.tsx`, `creators/@modal/page.tsx`, `creators/@modal/(.)[id]/page.tsx`, `frontend/components/creators/CreatorSheet.tsx`, `frontend/components/creators/CreatorSheet.test.tsx`
- Modify: `frontend/app/(console)/creators/[id]/page.tsx`, `frontend/components/CreatorProfileView.tsx` (header id only), `frontend/components/CreatorCard.tsx` (link `scroll={false}` only)

**Interfaces (produces):**
- `CreatorSheet({ children }: { children: ReactNode })`, client: `<Sheet open onOpenChange={(o) => !o && router.back()}>` with `<SheetContent aria-labelledby="creator-name" className="w-full overflow-y-auto sm:max-w-2xl">{children}</SheetContent>`.
- `CreatorProfileView`'s `h1` gets `id="creator-name"`.
- Layout: `export default function Layout({ children, modal }: LayoutProps<"/creators">)` returns `<>{children}{modal}</>`.
- `@modal/default.tsx` and `@modal/page.tsx` return `null` (the second covers a soft navigation back to `/creators`).
- `@modal/(.)[id]/page.tsx`: `<CreatorSheet><Suspense fallback={<CreatorProfileSkeleton />}><CreatorProfileView params={props.params} /></Suspense></CreatorSheet>`.
- `[id]/page.tsx` (full page): `<div className="mx-auto flex max-w-3xl flex-col gap-6"><BackToCreators /><Panel><Suspense …><CreatorProfileView …/></Suspense></Panel></div>`.

- [ ] **Step 1: tests** in `CreatorSheet.test.tsx` (mock `next/navigation`'s `useRouter`): renders a `dialog` named by the child `h1#creator-name` ("Anda Ionescu"); pressing Escape calls `router.back()` once; clicking the "Close" button calls `router.back()`; a child button that calls `router.refresh()` leaves the dialog open and does not call `back`.
- [ ] **Step 2: implement** the files above.
- [ ] **Step 3: commit** `Creators: profile opens in a drawer, /creators/<id> still a page`.

### Task 2: List page, filters and cards

**Files:**
- Modify: `frontend/app/(console)/creators/page.tsx`, `frontend/components/CreatorList.tsx`, `CreatorFilters.tsx`, `CreatorCard.tsx`, `CreatorSkeletons.tsx`, `AudienceChips.tsx`, `frontend/lib/audience.ts` (`audienceChips` only)
- Create: `frontend/components/ui/input.tsx` (copied from v0 unchanged)
- Test: `CreatorList.test.tsx`, `CreatorFilters.test.tsx`, `CreatorCard.test.tsx`, `AudienceChips.test.tsx`, `frontend/lib/audience.test.ts`

**Interfaces:**
- `CreatorCard({ creator, index }: { creator: CreatorSummary; index: number })`: `index` sets `animationDelay: ${index * 40}ms`.
- `audienceChips(a)` returns `["18–24 48%", "RO 82%"]` (no `·` between band and share).
- `AudienceChips({ audience, className? })`: v0's single line, `<ul aria-label="Audience">` with inline `<li>`s joined by ` · `, `BadgeCheck` in `text-clean` before a verified source; still renders nothing without an audience. `AudienceSourceBadge` keeps its name and props (used in Task 3).
- `GRID` becomes `"grid gap-3 sm:grid-cols-2 xl:grid-cols-3"`.

- [ ] **Step 1: tests.**
  - `audience.test.ts`: expectations become `["18–24 48%", "RO 82%"]` and `["18–24 48%", "RO 14%"]`.
  - `AudienceChips.test.tsx`, `CreatorCard.test.tsx`: chip text `18–24 48%` / `18–24 46%`.
  - `CreatorCard.test.tsx`: subtitle reads `"{entity} · Roster"` or `"{entity} · Market creator"`, no separate "Market creator" tag (replaces "tags watchlist creators only"); the cooldown pill has class `text-warn`; "No paid posts" pill has class `text-muted-foreground`; the link's `href` is `/creators/{id}`.
  - `CreatorList.test.tsx`: section headings match `/^Roster/` and `/^Market creators/` (the count is inside the `h2`, `· 3`); the page `h1` is "The roster and market creators." with eyebrow "Creators" (render `page.tsx` or assert in a new `creators/Page.test.tsx` like `vault/Page.test.tsx` from PR A).
  - `CreatorFilters.test.tsx`: each select's "" option reads "All" (Sort: "Roster first"); every existing query keeps working (`combobox` by label, `searchbox` "Search creators", `checkbox` "Active cooldown", `status` count, `button` "Clear filters").
- [ ] **Step 2: page.** `PageContainer` + `PageHeader eyebrow="Creators" title="The roster and market creators." lede="With metrics and what is in each creator's brand ledger."`; Suspense and `CreatorList` unchanged.
- [ ] **Step 3: filters** (v0 `creators-page.tsx:35-51`, `Filter` at 115-127): one wrapping row: search (`relative min-w-60 flex-1`, v0 `Input` with `pl-9`, `type="search"`, `aria-label="Search creators"`, placeholder "Search a name"); each `Select` becomes v0's `<label className="flex items-center gap-1.5 rounded-lg bg-muted px-2.5 py-1.5 text-sm">` with the visible label in `text-muted-foreground` and a `bg-transparent outline-none` select (options `bg-popover`); the cooldown checkbox in the same pill; then `<span role="status" className="num text-sm text-muted-foreground">`; then "Clear filters" as `Button size="sm" variant="ghost"`. Note lines under the row: `text-xs text-muted-foreground`. URL behaviour unchanged.
- [ ] **Step 4: list and card.** Sections: `SectionTitle count={n}`, the Market creators note as `text-sm text-muted-foreground`, `GRID`. Card (v0 lines 62-101) as a `Link` with v0's classes plus `animate-rise` and the focus ring; `CreatorAvatar size="md" className="size-14 rounded-xl"`; name `font-semibold`, subtitle `text-xs text-muted-foreground` "{entity_name} · {Roster|Market creator}"; two metrics `num text-xl font-semibold` over `text-[11px] text-muted-foreground` captions "median views · last 10", "comments per view"; `AudienceChips` as `text-xs text-muted-foreground`; pills from `cardBadges`: tone `hard` → `Pill tone="warn"`, `clean` and `neutral` → `Pill` (muted), no icons. Empty-match state keeps its copy, dashed box. Skeleton: v0 card shape (`size-14 rounded-xl`).
- [ ] **Step 5: commit** `Creators: list, filters and cards in the v0 look`.

### Task 3: Profile body and pricing

**Files:**
- Modify: `frontend/components/CreatorProfileView.tsx`, `AudienceSection.tsx`, `AudienceChips.tsx` (`AudienceSourceBadge`), `CreatorPricingEditor.tsx`, `CreatorDetailsDialog.tsx` (trigger button only), `CreatorSkeletons.tsx` (`CreatorProfileSkeleton`)
- Test: `CreatorProfileView.test.tsx`, `AudienceSection.test.tsx`, `CreatorPricingEditor.test.tsx`, `CreatorDetailsDialog.test.tsx`

**Interfaces:**
- `AudienceSourceBadge({ audience })` renders `Pill tone={verified ? "clean" : "warn"}` with `sourceLabel(audience)`.
- `CreatorPricingEditor` props unchanged. Mode switch: `Segmented label="Price starts from" size="sm"` (`premium` → "Fixed base fee", `cpm` → "Views × CPM"). Rule per category: `<select aria-label="Rule for {label}">` with values `default` ("Default (× {factor})"), `own` ("Own"), `never` ("Never").

- [ ] **Step 1: tests.**
  - `CreatorPricingEditor.test.tsx`: helper `rule(label)` becomes `screen.getByRole("combobox", { name: \`Rule for ${label}\` })`; `expect(rule("Beer", "Default")).toHaveAttribute("aria-pressed", "true")` becomes `expect(rule("Beer")).toHaveValue("default")`; clicks on a rule button become `user.selectOptions(rule(label), "own" | "never" | "default")`; the mode switch is a `radio` named "Views × CPM" with `aria-checked`. `rowheader`, "Base fee (€)", "Own multiplier for …", "Another category", "Save changes", "Discard", "Remove rule for Spirits" queries stay. A never row shows "Left out of offers" with class `text-muted-foreground`.
  - `CreatorProfileView.test.tsx`: `h1` has `id="creator-name"`; the "Edit details" button is still in the header; headings order unchanged (Metrics and Content profile are `sr-only` but still `h2`); each cooldown is one line `"{brand} · {category} · ends {date} · {n} days left"`.
  - `AudienceSection.test.tsx`: the source pill has class `text-warn` for an estimate and `text-clean` for verified; age rows keep "—" for a missing band and no bar for it; `Countries` and `Languages` lists keep their names and items.
  - `CreatorDetailsDialog.test.tsx`: unchanged queries pass (only the trigger's classes change).
- [ ] **Step 2: header** (v0 `creator-profile.tsx:31-40`): `flex items-center gap-4`; `CreatorAvatar size="lg" className="size-16 rounded-2xl"`; `h1#creator-name` `text-2xl font-semibold`; "{entity} · {Roster|Market creator}" `text-sm text-muted-foreground`; handle links in one `num text-xs text-muted-foreground hover:text-foreground` line joined by ` · `; Edit details trigger `Button size="sm" variant="ghost"` at the right (`ml-auto self-start`, leave room for the drawer's close button: `mr-8` in the drawer is fine).
- [ ] **Step 3: pricing** (v0 lines 42-93): title row "Pricing" + `Segmented`; "Base fee (€)" / "CPM (€)" input inline after it as `num w-28 rounded-md bg-muted px-2 py-1 text-sm`; "Base price" / "Base fee" line with the value `num text-xl font-semibold animate-rise` keyed by the value; rows in a `<table>` wrapped in `overflow-hidden rounded-xl border border-border`, body `divide-y divide-border`, cells `p-3 text-sm`, first column `w-28`, `thead` `sr-only`; rule `select` `rounded-md bg-muted px-2 py-1 text-xs`; own multiplier input `num w-16 rounded-md bg-muted px-2 py-1 text-xs`; price `num` right-aligned, never → `text-xs text-muted-foreground` "Left out of offers"; "Another category" select as a v0 grey pill with the factors note `text-xs text-muted-foreground`; unsaved bar `flex items-center gap-2`: `num text-xs text-warn` "{n} unsaved changes", ghost "Discard", "Save changes" (`size="sm"`); errors `text-xs text-block`; saved notice `text-xs text-muted-foreground`.
- [ ] **Step 4: metrics and content profile** (v0 lines 95-108): `grid grid-cols-2 gap-4 sm:grid-cols-4`, value `num text-xl font-semibold`, label `text-xs text-muted-foreground` ("Median views", "Comments / view", "Posts / week", "Items indexed"); content profile paragraph `col-span-full text-sm leading-relaxed text-pretty text-muted-foreground` in a nested `section` with an `sr-only` `h2`.
- [ ] **Step 5: audience** (v0 lines 110-127): heading "Audience" + `AudienceSourceBadge`; age rows `grid grid-cols-[3.5rem_1fr_2.5rem] items-center gap-2 text-xs`, `Meter value={share * 200}` (v0 doubles the bar), share `num text-right`; countries and languages as inline lists in one `num text-sm` line joined by ` · `, then "Sentiment" and `{word} · {value}` coloured `text-clean` / `text-warn` / `text-block`.
- [ ] **Step 6: cooldowns** (v0 lines 129-134): heading "Active cooldowns", one `num rounded-lg bg-warn/10 p-3 text-sm text-warn` line per cooldown. Section regions keep `aria-labelledby`; headings use v0's `font-semibold` (no `text-lg`). Body wrapper `flex flex-col gap-8 p-5` in the drawer, `gap-8` on the page.
- [ ] **Step 7: skeleton** matches the new header (avatar `size-16 rounded-2xl`).
- [ ] **Step 8: commit** `Creators: profile and pricing in the v0 look`.

### Task 4: Exposure timeline and the evidence popup

**Files:**
- Modify: `frontend/components/CreatorProfileView.tsx` (timeline), `LedgerBadge.tsx`, `EvidenceViewer.tsx`, `frontend/lib/ledger-tone.ts`
- Test: `LedgerBadge.test.tsx`, `EvidenceViewer.test.tsx`, `CreatorProfileView.test.tsx`

**Interfaces:**
- `ledger-tone.ts`: `LEDGER_PILL: Record<LedgerTone, PillTone>` = `{ hard: "block", soft: "warn", clean: "clean", neutral: "muted" }` and `LEDGER_DOT: Record<LedgerTone, string>` = `{ hard: "bg-block", soft: "bg-warn", clean: "bg-clean", neutral: "bg-muted-foreground" }`. `LEDGER_TONE` is removed once Task 2 and this task no longer use it.
- `LedgerBadge({ exposure, spec })` (same props) renders v0's whole timeline item (v0 lines 140-157) as one `<button data-tone={spec.tone}>`: date · platform (`num text-xs text-muted-foreground`), "{brand} · {category}", the matched text in `italic`, `Pill tone={LEDGER_PILL[spec.tone]}` with `spec.label`; the dot `LEDGER_DOT` sits before it. Click opens `EvidenceViewer` with `tone={LEDGER_PILL[spec.tone]}`.
- `EvidenceViewer({ exposure, label, tone = "muted", open, onOpenChange })`: new optional `tone: PillTone`. Other callers (`EvidenceButton`, `SeverityBadge`) keep working unchanged.

- [ ] **Step 1: tests.**
  - `LedgerBadge.test.tsx`: the button named `/Paid ad · cooldown, 23 days left/` has `data-tone="hard"` and contains the brand, the category and the matched text; drop the `min-h-11` assertion; click opens a `dialog` with heading `"Coca-Cola · Paid ad"` and the "Open original post" link.
  - `CreatorProfileView.test.tsx`: the `list` "Exposure timeline" items are buttons in newest-first order (existing assertions stay); the evidence opens from inside the profile and closing it with Escape leaves the profile (`h1`) in place (Review Focus 5, rendered inside `CreatorSheet`).
  - `EvidenceViewer.test.tsx`: the `label` is still the dialog description (now shown as the pill); the title is `"{brand} · {exposure type}"`; the `dt`s read "Brand", "Exposure type", "Posted"; a YouTube exposure adds "YouTube video" with `at m:ss`; the matched text sits in a `figure` captioned "Matched text"; `tone="block"` gives the pill `text-block`; every existing test (video at the second, poster and "Loading video", zoom, story notes, link) still passes with updated text.
- [ ] **Step 2: implement** the timeline as v0's `ol relative flex flex-col gap-4 border-l border-border pl-5`, each `li relative` holding the dot (`absolute top-1.5 -left-[1.6rem] size-2.5 rounded-full ring-4 ring-background`) and `LedgerBadge`. Empty ledger text unchanged.
- [ ] **Step 3: implement `EvidenceViewer`** from v0 `safety.tsx:66-123`: `DialogContent sm:max-w-lg` (keep `max-h-[90dvh] overflow-y-auto`); `DialogDescription` holds the `Pill tone={tone}`; title `{brand} · {EXPOSURE_TYPE_LABEL[type]}`; media box `relative aspect-video overflow-hidden rounded-lg bg-surface-2 ring-1 ring-border` (video poster, "Loading video" status and zoomable image as today, inside it); `dl grid grid-cols-2 gap-x-4 gap-y-3 text-sm` (`dt text-xs text-muted-foreground`, `dd font-medium`, Posted `num`); matched text `figure rounded-lg border-l-2 bg-surface-2 px-4 py-3` with the border in the tone's colour (`border-block`, `border-warn`, `border-clean`, `border-primary`, `border-border`); story note unchanged; "Open original post" with v0's link classes. No media → no box (no fake player).
- [ ] **Step 4: typecheck and eslint** on every touched file. Expected: clean apart from the `CreatorAvatar` `className` error while PR B is not in the branch.
- [ ] **Step 5: commit, push, `gh pr create`** with "Closes #N" and "Needs #208 (creator pictures) first: the avatar's className prop comes from it" in the body. Report the link and stop.

**Acceptance criteria (issue D)**
- [ ] `/creators` opens with the "Creators" label, "The roster and market creators." and its sentence; filters as grey pills, count in mono; Roster and Market creators sections with counts; cards as in v0 (picture, mono metrics, one audience line, amber cooldown pill, muted paid-posts pill). (`CreatorList.test.tsx`, `CreatorCard.test.tsx`, `CreatorFilters.test.tsx`)
- [ ] Clicking a card opens the profile in a right-hand drawer and the address becomes `/creators/<id>`; Escape, the close button or Back close it and keep the filters. (`CreatorSheet.test.tsx`)
- [ ] Opening `/creators/<id>` directly, or from Radar's cooldown list, shows the full profile page.
- [ ] The profile shows v0's header, pricing (fee/CPM switch, a dropdown per category, live prices), metrics, audience bars, cooldown lines and the dotted exposure timeline; Edit details, the fee/CPM field and "Another category" still work. (`CreatorProfileView.test.tsx`, `CreatorPricingEditor.test.tsx`, `AudienceSection.test.tsx`)
- [ ] Clicking an exposure opens v0's evidence dialog with the real video at the second (or the story image) and the matched text. (`LedgerBadge.test.tsx`, `EvidenceViewer.test.tsx`)
- [ ] Typecheck and eslint clean on the touched files once PR B is in; no backend, contract or dependency change.

## Verification (after the PR is open; Raul runs or asks for it)

- Start the branch against a copy of the data (`DATA_DIR` on a scratch copy), frontend on a free port; open `/creators` at 1440px and 800px next to `pnpm dev` in `D:\Hackstage\v0-design` (`/creators`) and compare card by card and the drawer.
- Click a card: drawer, URL changes; Escape: back to the filtered list. Reload with the drawer open: full page. From `/radar`, follow a cooldown link: full page.
- In the drawer: change a rule to Own, see the price update, Save, the drawer stays; Edit details → rename → the card behind shows the new name. Open an exposure: video starts at the second; close it: drawer still there.
- Open Setup → a creator's pricing and the offer page's audience line and evidence: they take the new look without breaking.
- The review pipeline runs the suites, reviews and merges. No merge, no CI watching.

## After approval

I report that the plan is ready and stop. Nothing is created (issue, worktree, code) until Raul
says go, and D starts only once PR B is open.

## Rulings during the build (2026-12-13)

1. `be/205-studio-console` did not yet contain #204 ("Watchlist" → "Market creators") when this branch was cut, and agents never merge `main` into a branch. #204's exact wording is carried by hand in the files D rewrites (`creators/page.tsx`, `CreatorList`, `CreatorCard`, `CreatorProfileView`, `CreatorDetailsDialog` and their tests, `lib/creator-filters.ts`), so those hunks match `main`.
2. `setup/SetupCreators.test.tsx`: two lines change (the rule for a category is now a select, not three buttons). The shared editor's new look would otherwise break Setup's test; Setup's layout is untouched.
3. `production/ProductionResults.test.tsx`: one line. The evidence dialog's title is now "{brand} · {exposure type}", so its name is matched with `/^Coca-Cola · /`.
4. `CreatorPricingEditor` takes an optional `title` (the profile's "Pricing" `h2`), drawn left of the fee / CPM switch as in v0. Setup passes none.
5. `CreatorCard`'s `index` is optional (default 0), so a card renders without a grid position.
6. Cooldown lines and timeline items name the category with `categoryLabel` ("Soft drinks"), not the raw key.
7. The pricing table has no multiplier column: the default factor is in the select ("Default (× 1.4)"), an own factor is the input beside it. "No ads" stays only on rows for an unknown category.
8. The handles are v0's one muted mono line, without the external-link icon or the 44px tap height.
9. A saved evidence image sits in v0's 16:9 media box with `object-contain`; a portrait story is letterboxed and still zooms.
