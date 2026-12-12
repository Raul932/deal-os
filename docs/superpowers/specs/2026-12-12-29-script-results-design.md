# #29 · Script results, slot review and Publish to Vault: design

Issue: #29 (P3, H11–H12, frontend). Backend counterpart: #25 (analyze, `PATCH /api/slots/{id}`,
publish, `GET /api/vault`), still stubbed on `main` when this was written.

## Intent

Turn the Script-to-Sponsors results screen from the draft (#21) into the working review step of
the Vault loop: the producer approves, rejects and re-prices slots, sees the Budget Recovery Bar
follow, publishes the approved slots, and finds them in the Inventory Vault. This is the front
half of AC-08 and Gate G3 ("the Budget Recovery Bar updates on approval").

## Goals

- Approve, reject and price edit per slot, persisted through `PATCH /api/slots/{id}`.
- The Budget Recovery Bar follows every change and always shows the backend's `budget_recovery`.
- Publish to Vault with a confirmation, calling `POST /api/productions/{id}/publish`.
- `/vault` lists the organization's published slots: production, scene, category, level, price,
  status.
- The "Mock data" banners on the intake and results pages go once #25 is merged.

## Non-goals

- Vault filters, preview panel, internal slots panel (#31).
- Brand chips, conflict banner and `SceneDiff` changes (#30).
- Any backend change.

## Anti-goals

- Euro arithmetic in the frontend. The bar's numbers come only from the backend.
- Showing stub data as live: the banners stay until the real endpoints are merged.

## Constraints

- No LLM or frontend money arithmetic (CLAUDE.md): `frontend/lib/pricing.ts` is only for the live
  slider preview. `toCents` / `formatEurWhole` for display stay allowed.
- `SlotUpdate` accepts `status: "approved" | "rejected"` and/or `value_eur`; there is no way back
  to `draft`.
- `PATCH` returns only the `Slot`, not a new `budget_recovery`.
- Server components read through `serverApi`; client mutations go through `api` + `unwrap`, then
  `router.refresh()`, the pattern the Setup workspace already uses.

## Approaches

- **A. Save, then refresh from the server (chosen).** The slot card shows its new state at once
  (optimistic, rolled back on error); after the `PATCH` resolves, `router.refresh()` re-renders
  the server component, so the bar shows the backend's recomputed `budget_recovery`. Exact to the
  cent by construction; locally the bar moves well under a second after the click.
- **B. Client sum, then reconcile.** Sum approved slot values in the browser for an instant bar,
  then replace with the server value. Rejected: it is frontend euro arithmetic outside the slider
  exception and would mean changing the shared `pricing.ts` mirror and its backend twin.

Emanuel picked A.

## Design

### Slot card actions (`SlotCard` + a new client `SlotActions`)

- Slots with status `draft`, `approved` or `rejected` get **Approve** and **Reject** (toggle
  buttons, the current one pressed, `aria-pressed`) and **Edit price**.
- **Edit price** opens an inline euro input prefilled with the current value. Enter or Save sends
  `PATCH { value_eur }`; Escape or Cancel closes it. Only a positive number with at most two
  decimals is accepted; otherwise the input shows an inline error and nothing is sent.
- While a request is in flight the card's buttons are disabled. The status shown switches
  optimistically; on failure it rolls back and the error shows on the card (`role="alert"`).
- On success: `router.refresh()`. The bar and the card then show what the backend returned.
- `published`, `reserved` and `sold` slots show their status only: no actions.
- Unsafe scenes keep their flag and show no slot, as today.

### Budget Recovery Bar

Unchanged component: it renders `analysis.budget_recovery` as sent. It changes because the page
re-renders with fresh data after each action.

### Publish to Vault (`PublishToVault`, client)

- Sits with the bar. Disabled, with a reason, when no slot is approved.
- Opens a dialog (`components/ui/dialog.tsx`): "Publish N approved slots to the Vault?" with
  Cancel and Publish. N is a count, not money.
- Publish calls `POST /api/productions/{id}/publish`, then shows "Published N slots" (N from
  `published_slot_ids.length`) with a link to `/vault`, and `router.refresh()`. Zero published
  shows "Nothing new to publish". Errors show in the dialog.

### Inventory Vault (`/vault`)

- Server component reading `GET /api/vault` (no filters yet) for the active organization.
- One row per slot: production title, scene (`Scene N · heading`), category, integration level,
  price (`formatEurWhole(toCents(value_eur))`), status.
- Empty state: "No published slots yet" with a link to Script-to-Sponsors. Load errors use
  `LoadError`. A skeleton while streaming.

### Banners and real data

- Built and unit-tested against the stub endpoints and `contracts/mocks/`.
- The `MockDataBanner` on `/script-to-sponsors` and `/script-to-sponsors/[id]` is removed, and the
  real-data acceptance checks are run, only after #25 is merged into `main` (rebase onto it). If
  #25 is not merged when the rest is done, the PR stays a draft with that step open.

## Left to the builder

- Exact copy, spacing and icons, within the existing console style (Apple HIG rules and an
  `/impeccable audit` after the UI change).
- Whether the Vault list is a table or stacked rows at narrow widths.
