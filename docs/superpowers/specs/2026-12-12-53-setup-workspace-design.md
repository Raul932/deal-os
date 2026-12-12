# #53 Setup workspace: organization, own brands and sponsors: design

**Issue:** #53 (frontend lane, S3, H6–H7). **Approved:** 2026-12-12 by Emanuel.

## Intent

Gate S3, frontend half: a brand-new organization is created in the console, given its own
brands and sponsors by hand, and the demo organization still shows only its own data after
a switch back. Until now the demo organization came from `seed_org.py`; this slice puts the
same backend functions (#51, merged) behind a UI, so nothing in the product depends on the
hackathon's data. The demo opens on a clean first run.

## Acceptance criteria (from the issue)

- AC1: With no organization selected the console shows "Create your organization";
  creating one opens the Setup workspace.
- AC2: Setup shows three lists for the selected organization, read from the API: Your
  brands, Sponsors, Creators.
- AC3: The switcher in the top bar lists the organizations; after a switch every request
  carries the new `X-Org-Id` and every workspace shows that organization's data only; the
  selection survives a reload.
- AC4: An own brand can be added with a name and a kind, shows in the list at once and can
  be deleted.
- AC5: Add sponsor: typing a name brings the suggestion, with a loading state; category,
  competitors and cooldown can be edited as chips; Save adds it to the list. It works for a
  brand that is not in the seed catalog.
- AC6: `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: the organization gate, the create form, the switcher, the Setup page with three
  lists, add/delete own brand, add sponsor with suggestion, delete sponsor, a "Setup" item
  in the sidebar, tests.
- Non-goals (H7–H8, #54 and later): adding creators, index status, CSV upload, the setup
  checklist, empty states in Deal Room and Creators pointing to Setup. Editing a saved
  sponsor (PATCH), the partner flag, budget tier and age restriction in the form.
- Anti-goals: a fixture or mock shown as an organization's data. A workspace that renders a
  400 because no `X-Org-Id` went out. A stale workspace after a switch (old org's data on
  screen with the new org's name in the bar). LLM output saved without the user seeing it.

## Constraints (what the code says today)

- **No organization selected breaks pages today.** Nothing in the console picks an org;
  `selectOrg` (`lib/org-select.ts`) runs only on `/dev`. Without the `deal_os_org` cookie,
  `serverApi` sends no `X-Org-Id` and the backend answers 400.
- **The cookie is the selection.** `lib/org.ts` reads/writes `deal_os_org` (one year,
  `Path=/`), `lib/org.server.ts` reads it on the server, `orgMiddleware` in `lib/api.ts`
  is the only place that sets `X-Org-Id`. Both clients already carry it on every request,
  so AC3's header part is the existing middleware; reload persistence is the cookie.
- **Workspaces read data in server components** (`CreatorList` via `serverApi`). After a
  cookie change the client must call `router.refresh()` so they re-render for the new org.
- **Backend endpoints exist** (#51): `GET/POST /api/orgs` (409 duplicate name, 422 bad
  name), `GET/POST /api/entities`, `DELETE /api/entities/{id}` (409 when still used),
  `POST /api/sponsors/suggest` → `CompetitorExpansion` (category, competitors,
  adjacent_categories, cooldown_days, name_variants), `GET/POST /api/sponsors` (409 on a
  clash), `DELETE /api/sponsors/{id}`, `GET /api/creators`. Types are in `lib/types.ts`.
- **Category must be one of the backend's shared list.** An unknown one is a 422 "Unknown
  category: X". There is no endpoint for the list. The suggestion always returns a valid
  one.
- **Suggest is an LLM call** (fast tier, cached by the backend). It can take seconds and can
  fail (LLM errors map to HTTP errors through `llm_http_errors`).
- Next.js 16 with `cacheComponents`: request-time data goes behind `await io()` and inside
  `<Suspense>`, as in `ConsoleTopBar` and `CreatorList`. Read `frontend/AGENTS.md` and the
  bundled docs before writing route code.
- UI rules: Apple HIG sizes (44 px targets), `/impeccable audit` after the UI change.

## Approaches

1. **An organization gate inside the console layout (chosen).** A server component wraps
   every workspace's content: it reads the cookie and `GET /api/orgs`; when no org is
   selected, or the cookie names one that no longer exists, it renders the first-run screen
   ("Create your organization" plus "or open an existing one") in place of the workspace.
   Sidebar and top bar stay; the URL does not change. Catches stale cookies after
   `pnpm data:pull` or a DB reset. Same pattern as `ConsoleTopBar`.
2. A separate `/welcome` route with a redirect from `proxy.ts` when the cookie is missing.
   Cleaner full-screen first run, but the proxy cannot see whether the org still exists, so
   a stale cookie still breaks pages and approach 1's check would be needed as well.
3. A client-side check after load. Dropped: a broken page flashes first and it goes against
   the server-rendered workspaces.

Emanuel picked 1, and for the no-selection case picked "create screen plus a pick list of
existing organizations" over auto-selecting the first org.

## Design

### Organization gate (AC1)

- `OrgGate` (server component) in `app/(console)/layout.tsx`, wrapping `{children}` inside
  `<Suspense>`. It reads the cookie and `GET /api/orgs`.
  - Cookie names an existing org → renders children.
  - Otherwise → renders `FirstRun`: heading "Create your organization", the create form,
    and below it "Or open an existing one" with one button per org (none shown when the
    list is empty).
  - Backend unreachable or 5xx → `LoadError` with the existing message, not the first run
    (the create form could not work anyway).
- Creating: `POST /api/orgs` → `setOrgId(id)` → navigate to `/setup` and refresh. 409 and
  422 show the backend's message under the field; the field keeps its text.
- Picking an existing org: `setOrgId(id)` → `router.refresh()`; the current page loads.

### Switcher (AC3)

- `TopBar` shows the org name as a menu button instead of plain text. The menu lists every
  org (current one checked) and a "New organization" item.
- Selecting an org: `setOrgId(id)` → `router.refresh()`. "New organization": opens the same
  create form in a dialog (`components/ui/dialog.tsx`); on success it selects the new org
  and goes to `/setup`.
- `ConsoleTopBar` already fetches orgs; it passes the list and the current id down.

### Setup page (AC2, AC4, AC5)

- Route `app/(console)/setup/page.tsx`; "Setup" added to `WORKSPACES` in
  `lib/workspaces.ts` (last item, a settings-like icon).
- Three sections, each read on the server through `serverApi` behind `io()` and its own
  `<Suspense>` with a skeleton and `LoadError` on failure, as `CreatorList` does:
  - **Your brands:** `GET /api/entities`; rows show name and kind (Label, Agency,
    Production company, Event) and a delete button. Add form above: name field + kind
    select + Add. On success the form clears and the list refreshes. 409/422 show the
    backend message; a delete refused with 409 ("still used by N creators…") shows that
    message on the row.
  - **Sponsors:** `GET /api/sponsors`; rows show brand, category, competitors (first few,
    then "+N"), cooldown in days, and a delete button. Add flow below.
  - **Creators:** `GET /api/creators`; read-only rows (name, roster or watchlist); empty
    state says creators are added in the next step (H7–H8 task).
- "Shows at once" (AC4) = the add call resolves, then `router.refresh()` re-renders the
  list from the API. No optimistic rows: the list always shows what the backend holds.

### Add sponsor (AC5)

1. A brand name field and a "Suggest details" button (Enter submits). Blank names are not
   sent.
2. While `POST /api/sponsors/suggest` runs: the button shows a spinner and "Suggesting…",
   the field is disabled, and a skeleton of the draft sits below (`aria-busy`).
3. The draft appears, labelled as a suggestion to check. The brand name is locked once
   the draft shows (the suggestion's name variants include the typed name); to change the
   name, Discard and suggest again. Save sends the locked name.
   - **Category:** one chip, editable (remove it and type another). Exactly one required
     before Save. *Builder's call (no categories endpoint, and adding one would cross into
     Dev 1's lane):* the field is free text with a `<datalist>` of the categories already
     in this org's sponsor list plus the suggested one; an unknown name gets the backend's
     422 under the field. A `GET /api/categories` endpoint is a follow-up for Dev 1 if
     hand entry turns out to be common.
   - **Competitors:** `ChipInput`, add/remove.
   - **Cooldown:** shown as a chip "60 days"; tapping it turns it into a number field
     (whole days, 0–365); a single editable value, styled to match the chips.
   - **Name variants:** removable chips (`ChipInput`), since the backend checks every
     variant for clashes and the user must be able to drop one that collides. They feed
     Layer 1's brand dictionary.
   - Adjacent categories are kept from the suggestion and sent on Save unchanged, shown as
     small read-only text so nothing goes out unseen.
4. **Save:** `POST /api/sponsors` with brand, category, competitors, cooldown_days,
   adjacent_categories, name_variants (budget tier and partner flag take backend defaults).
   Success → draft clears, list refreshes. 422 "Unknown category: X" shows under the
   category chip; 409 "X is already in the catalog" shows as a form message above Save
   (X can be the brand or one of its variants; the user removes the variant chip or
   discards). Save shows a
   pending state: the backend reruns Layer 1 before answering.
5. **Suggest fails:** the message shows under the field with a Retry button, and the user
   can still fill the draft by hand (empty category, competitors, cooldown 60, variants
   empty).
6. "Discard" clears the draft.

### Cross-workspace isolation (AC3)

No new code beyond the refresh: every workspace reads through `serverApi`, which carries
the cookie's org. Verified by hand on real data: switch to the new org → Creators shows its
(empty) roster; switch back → the demo roster.

## Testing

- Unit (vitest, as in `lib/*.test.ts`): gate decision (cookie + orgs → show children /
  first run), sponsor draft from a suggestion and to a `SponsorCreate` body, cooldown
  parsing, error message mapping.
- Components (Testing Library, as in `components/*.test.tsx`): create form (success,
  409), switcher (lists orgs, selecting calls `setOrgId` + refresh, New organization opens
  the dialog), add brand form, add sponsor (loading state, chips editable, Save body, suggest
  failure path). `fetch` is injected or mocked at the client boundary.
- Real data, by hand, recorded in the PR: create an org in the UI, add one own brand and
  two sponsors, one of them not in the seed catalog; reload; switch to the demo org and back.
- `pnpm check:fe`, then `/impeccable audit` on the new screens.

## Left to the builder

- Component and file names, how the client forms share code, the menu implementation
  (shadcn dropdown or a small custom one), icon choices, skeleton shapes.
- Whether the gate and the top bar share one `GET /api/orgs` call per request.
