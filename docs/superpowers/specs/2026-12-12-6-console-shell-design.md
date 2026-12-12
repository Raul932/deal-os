# #6 Console shell and evidence components: design

**Issue:** #6 (frontend lane). **Approved:** 2026-12-12 by Emanuel.

## Intent

Give the console a working frame so every later workspace has somewhere to live, plus the
two evidence components every brand-safety screen reuses. The look is deliberately
minimal for now. The immersive brand-picker home screen explored this morning is parked
for later, and it will take over `/` without touching anything built here.

## Acceptance criteria (from the issue)

- AC1: From the sidebar each of the five workspaces opens its own route: `/deal-room`,
  `/radar`, `/script-to-sponsors`, `/vault`, `/creators`.
- AC2: The top bar shows the name of the selected organization from `GET /api/orgs` and a
  Live URL Analyzer button (it opens the drawer in #43).
- AC3: `EvidenceViewer` with a mock YouTube exposure plays the embed from the given
  second; with a cover image or frame it shows the image with zoom.
- AC4: The `EvidenceViewer` caption shows the brand, exposure type, post date and matched
  text, and its link opens the original post in a new tab.
- AC5: `SeverityBadge` renders red, yellow and green, each with a tooltip; a click opens
  `EvidenceViewer` on that exposure.
- AC6: The console uses the dark agency theme on every route; `pnpm check:fe` passes.

## Goals, non-goals, anti-goals

- Goals: the five routes, the shell, both components working on mock data, tested.
- Non-goals: workspace content, the Live URL Analyzer drawer (#43), the brand-picker
  home, org switching.
- Anti-goals: mock data that looks live. Colour as the only carrier of severity.

## Constraints

- `GET /api/orgs` is not in `contracts/openapi.json` on `main` yet (Raul's lane). Per
  "never present mock data as live", the top bar shows "No organization" until the
  endpoint lands. **AC2 stays open until then**; the PR says so.
- `cacheComponents: true`: anything that reads cookies or fetches per request must sit
  under `<Suspense>`. Nothing in this issue does, because AC2 waits on the backend.
- Apple HIG on the web: text contrast at least 4.5:1, click targets at least 44px. After UI
  changes, run the HIG checker and `impeccable detect`.
- No agent code reviews (CLAUDE.md rule from #59). Verify with tests and `pnpm check:fe`.
- `/dev` belongs to #3's G0 page. The mock evidence page for this issue lives at
  `/dev/evidence`.

## Approaches

1. **shadcn Dialog and Tooltip, restyled (picked).** The project already uses shadcn on
   Base UI, so focus trapping, Escape to close, and screen-reader semantics come for free.
2. Hand-rolled modal and tooltip. Full control, but accessibility has to be rebuilt by
   hand. That's slower and riskier in a 24-hour build.
3. A full shadcn `sidebar` block. It's heavy (cookies, mobile sheet, many files) for a
   sidebar with five static links.

## Design

- **Theme:** `app/globals.css` dark tokens are applied on `<html class="dark">`.
  - Colours: near-black background, neutral greys, one blue accent.
  - Severity tokens: `--severity-hard` (red), `--severity-soft` (yellow) and
    `--severity-clean` (green). Each is checked for at least 4.5:1 against the
    background.
  - Font: Geist, already loaded. Metadata title is "Deal OS".
- **Routes:**
  - `app/(console)/layout.tsx` wraps the five workspace routes. Each
    `app/(console)/<route>/page.tsx` is a placeholder with the workspace title and one
    line of copy.
  - `app/page.tsx` redirects to `/deal-room` (`redirect` from `next/navigation`).
- **Workspace list:** `lib/workspaces.ts` exports `WORKSPACES`, an ordered list of
  `{ href, label, icon }`. It's the one source for the sidebar and the tests.
- **`components/Sidebar.tsx`** (client component):
  - Renders `WORKSPACES` as links, each at least 44px tall.
  - The link matching `usePathname()` gets `aria-current="page"` and the highlighted
    style.
- **`components/TopBar.tsx`:**
  - Props: `{ orgName: string | null }`. Shows the org name, or "No organization" in
    muted text when there isn't one.
  - Has a "Live URL Analyzer" button. Its click handler is the `onAnalyzeUrl` prop,
    which is optional, and #43 wires it.
  - The layout passes `null` for now.
- **Exposure shape.** It lives at component level in `lib/exposure.ts` until Raul's
  schema exists, then it gets replaced by the generated type:
  ```ts
  type Severity = "hard_block" | "soft_warning" | "clean" | "prior_partner";
  type ExposureMedia =
    | { kind: "youtube"; videoId: string; startSeconds: number }
    | { kind: "image"; src: string; alt: string };
  interface Exposure {
    id: string;
    brand: string;
    exposureType: string; // e.g. "Paid", "Organic"
    postedAt: string;     // ISO date
    matchedText: string;
    url: string;
    severity: Severity;
    media: ExposureMedia;
  }
  ```
- **`components/SeverityBadge.tsx`:**
  - Props: `{ exposure: Exposure }`.
  - Severity mapping:

    | Severity | Colour | Icon | Label |
    |---|---|---|---|
    | hard_block | red | `OctagonX` | Hard Block |
    | soft_warning | yellow | `TriangleAlert` | Soft Warning |
    | clean | green | `CircleCheck` | Clean |
    | prior_partner | green | `Handshake` | Prior partner |

  - The tooltip text comes from `SEVERITY_META` and says what the label means: a paid
    competitor inside the cooldown, an organic mention of a competitor, no conflicts,
    or worked with this brand before.
  - The badge is a `<button>`. Clicking it opens `EvidenceViewer` for its exposure.
- **`components/EvidenceViewer.tsx`:**
  - Props: `{ exposure: Exposure; open: boolean; onOpenChange(open: boolean): void }`.
  - YouTube media: an iframe with `src` set to
    `https://www.youtube-nocookie.com/embed/<videoId>?start=<startSeconds>&autoplay=1`,
    whole seconds only.
  - Image media: an `<img>` inside a button that toggles zoom. Zoom is 2x via
    `transform: scale(2)`, with `transform-origin` at the click point, and
    `aria-pressed` reflects the zoom state.
  - The caption is a `<dl>` with brand, exposure type, post date (formatted
    `d MMM yyyy`, en-GB) and matched text, then an "Open original post" link with
    `target="_blank" rel="noopener noreferrer"`.
- **`app/dev/evidence/page.tsx`:**
  - Shows one badge per severity on mock exposures, under a visible "Mock data" label.
  - The mocks are in `lib/exposure.mocks.ts`: a YouTube video with a start time and a
    TikTok-style cover image. The image is a local `public/mock/cover.svg`; no
    third-party logos.
- **Tests:** Vitest with `@testing-library/react`, `@testing-library/user-event` and
  `@testing-library/jest-dom`.

## Left to the builder

The exact neutral and accent values (as long as they pass contrast), the icon for each
workspace, and the placeholder copy.
