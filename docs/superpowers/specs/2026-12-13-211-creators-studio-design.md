# Creators · list and profile in the Studio console look (issue #211): design

Plan: `docs/superpowers/plans/2026-12-13-211-creators-studio.md`. PR D of the v0 redesign; PR A is #205 (PR #206), PR B is #207 (PR #208).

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

