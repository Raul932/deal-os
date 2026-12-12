# #3 Typed API client and SSE helper: design

Issue: #3 (P0, frontend lane). Size: small.

## Intent

The base layer every console screen builds on: one typed way to call the backend, with
every call scoped to the selected organization, and one helper that follows the live
progress of long pipeline runs. Gate G0 proves it: a page shows the mock offer from the
backend stub. It exists so the frontend never waits on the backend and never guesses a
response shape.

## Acceptance criteria (from the issue)

1. `frontend/lib/types.ts` is the unedited output of `pnpm types`: `pnpm check:types` passes.
2. Every helper in `lib/api.ts` takes and returns types from `lib/types.ts`, with no `any`;
   `pnpm check:fe` passes.
3. Every request sent through `lib/api.ts` carries the selected organization in `X-Org-Id`,
   set in one place (visible in the browser's network tab).
4. `lib/sse.ts`, run against the stubbed `POST /api/briefs/run`, delivers each event's
   `step`, `status` and `detail` in order and returns the final `offer_id`.
5. With `pnpm dev` running, a page on http://localhost:3000 shows the brand, the creators and
   the total of the mock offer returned by the backend stub; with the backend stopped it
   shows an error instead (Gate G0).

## Goals, non-goals, anti-goals

- Goals: the five criteria above; new endpoints need no frontend code beyond `pnpm types`.
- Non-goals: the console shell, the organization switcher UI (#6, #53), real offer UI (#13).
- Anti-goals: hand-written response types; mock data in the frontend presented as live;
  more than one place that sets `X-Org-Id`.

## Approaches

1. **`openapi-fetch` over the generated `paths` type (picked).** Paths, parameters and
   responses are checked at compile time; one middleware adds `X-Org-Id`. One ~6 kB
   dependency; new endpoints work as soon as the types are regenerated.
2. Hand-written generic wrapper over `fetch` reading the same types. No dependency, but
   rewrites the type plumbing the library already gets right.
3. One hand-written function per endpoint. Easy to read, but ~30 functions to keep in sync
   by hand, and drift fails quietly.

Emanuel picked 1.

For run progress there is one sensible way: the long runs are POSTs with a JSON body, which
`EventSource` cannot send, so `lib/sse.ts` reads the `text/event-stream` body of a normal
`fetch` and parses it (~60 lines, no dependency).

## Decisions

- **Selected organization lives in a cookie** (Emanuel's call), so both server components
  and browser code can read it. Name `deal_os_org`, `Path=/`, `SameSite=Lax`, one year.
  - `lib/org.ts` (browser-safe): cookie name, `getOrgId()` from `document.cookie`,
    `setOrgId(id | null)`.
  - `lib/org.server.ts` (`server-only`): `getServerOrgId()` from `cookies()`.
- **`X-Org-Id` is set in one place:** a middleware factory in `lib/api.ts`,
  `orgMiddleware(getOrgId)`. `lib/api.ts` exports the browser client `api`;
  `lib/api.server.ts` exports `serverApi()`, the same client with the server-side org
  reader. `lib/sse.ts` takes its header from the same `getOrgId()`.
- **Base URL:** `NEXT_PUBLIC_API_URL`, default `http://localhost:8000`. The browser calls the
  backend directly; its CORS already allows `http://localhost:3000` and every header.
- **Errors:** `unwrap(call)` returns the data or throws `ApiError(status, body)` carrying the
  backend's `detail`. A network failure (backend stopped) surfaces as its own error so the
  page can say "backend unreachable".
- **SSE wire format** (as shipped by #2, updated 2026-12-12): data-only messages, one
  `RunEvent` `{step, status, detail, result_id}` each (type generated in `lib/types.ts`);
  the last event carries the result ID (an integer) in `result_id`.
  `streamRun(path, {body, onEvent, signal})` reports every event and resolves with that
  `result_id`; it throws on an event with status `error`, on a named `event: error`
  message, or on a stream that ends without a result. (The first draft proposed named
  `step`/`result`/`error` events; the backend chose the simpler shape.)
- **Gate G0 page at `/dev`**, a client component, so its requests show in the browser's
  network tab (criterion 3). It loads the stub offer and shows brand, creators and total;
  shows an error when the backend is down; and has a "Run stub brief" button that drives
  `streamRun` and lists the steps, then the `offer_id`. It stays as a smoke-test page after
  #6 replaces `/` with the console shell.

## Dependencies

- Raul's #2 provides the stubs for `GET /api/offers/{id}` and `POST /api/briefs/run`, and the
  offer schema. Until then the helpers are built and checked against a local fake; criteria
  4 and 5 are checked once #2 is on `main`.
- The offer ID the G0 page loads comes from Raul's fixture in `contracts/mocks/`.

## Left to the builder

File layout inside `app/dev/`, the page's styling, and the exact error copy.
