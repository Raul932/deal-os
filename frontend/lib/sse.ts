/**
 * Progress of long pipeline runs (brief run, production analysis, counter-campaign, URL
 * analyzer), streamed as Server-Sent Events.
 *
 * Those endpoints are POSTs with a JSON body, which `EventSource` cannot send, so this reads
 * the `text/event-stream` body of a normal fetch.
 *
 * Wire format (backend #2, FastAPI EventSourceResponse): data-only messages, one `RunEvent`
 * each, e.g. data: {"step": "parse_brief", "status": "running", "detail": "...", "result_id": null}
 * The run succeeds at the first event with a `result_id` (the offer, analysis, ... ID):
 * `streamRun` returns that ID, `streamEvents` the whole event.
 * It fails on an event with status "error", or on a named `event: error` message.
 */
import { api, ApiError, BackendUnreachableError } from "./api";
import type { components, paths } from "./types";

/** One progress update from a pipeline step, as the backend defines it. */
export type RunEvent = components["schemas"]["RunEvent"];
export type RunStatus = RunEvent["status"];

/** One raw SSE message. */
export interface SseMessage {
  event: string;
  data: string;
  id?: string;
}

/** The run failed: an error event, a malformed event, or no result before the end. */
export class RunError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "RunError";
  }
}

/** Parse a `text/event-stream` body into messages as they arrive. */
export async function* readSse(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<SseMessage, void, undefined> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "";
  let data: string[] = [];
  let id: string | undefined;

  const dispatch = (): SseMessage | null => {
    const message = data.length > 0 ? { event: event || "message", data: data.join("\n"), id } : null;
    event = "";
    data = [];
    return message;
  };

  const processLine = (line: string): SseMessage | null => {
    if (line === "") return dispatch();
    if (line.startsWith(":")) return null;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
    else if (field === "id") id = value;
    return null;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      while (true) {
        const end = buffer.search(/[\r\n]/);
        if (end === -1) break;
        // A trailing "\r" may be the first half of "\r\n": wait for the next chunk.
        if (buffer[end] === "\r" && end === buffer.length - 1) break;
        const width = buffer.startsWith("\r\n", end) ? 2 : 1;
        const message = processLine(buffer.slice(0, end));
        buffer = buffer.slice(end + width);
        if (message) yield message;
      }
    }
    buffer += decoder.decode();
    if (buffer !== "") processLine(buffer.replace(/\r$/, ""));
    const last = dispatch();
    if (last) yield last;
  } finally {
    // After an early exit (the consumer stopped, or an error) this closes the connection.
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

/** POST paths whose 200 response is a `text/event-stream`. */
export type SsePath = {
  [P in keyof paths]: paths[P] extends {
    post: { responses: { 200: { content: { "text/event-stream": unknown } } } };
  }
    ? P
    : never;
}[keyof paths];

/** The JSON request body the generated types define for an SSE path. */
export type SseBody<P extends SsePath> = paths[P] extends {
  post: { requestBody: { content: { "application/json": infer B } } };
}
  ? B
  : never;

/** The path parameters the generated types define for an SSE path. */
export type SsePathParams<P extends SsePath> = paths[P] extends {
  post: { parameters: { path: infer Q } };
}
  ? Q
  : never;

export type StreamRunOptions<P extends SsePath> = {
  /** Called for every progress event, in order. */
  onEvent?: (event: RunEvent) => void;
  /** Cancels the run, for example when the page unmounts. */
  signal?: AbortSignal;
  /** Replaces the global `fetch`, for tests. */
  fetch?: (request: Request) => Promise<Response>;
} & ([SseBody<P>] extends [never] ? { body?: undefined } : { body: SseBody<P> }) &
  ([SsePathParams<P>] extends [never] ? { params?: undefined } : { params: { path: SsePathParams<P> } });

/**
 * POST to an SSE endpoint through the typed `api` client (so `X-Org-Id` comes from
 * `orgMiddleware`), report every event through `onEvent`, and resolve with the
 * `result_id` of the event that carries one.
 *
 *   const offerId = await streamRun("/api/briefs/run", {
 *     body: brief,
 *     onEvent: (e) => setSteps((steps) => upsertStep(steps, e)),
 *   });
 */
export async function streamRun<P extends SsePath>(
  path: P,
  options: StreamRunOptions<P>,
): Promise<number> {
  const event = await streamEvents(path, options);
  // streamEvents only resolves with an event that carries a result_id.
  return event.result_id as number;
}

/**
 * Like `streamRun`, but resolves with the whole final event (the first with a `result_id`),
 * for endpoints whose last event carries the result itself (`/api/analyze-url`).
 * `E` is that endpoint's event schema.
 */
export async function streamEvents<P extends SsePath, E extends RunEvent = RunEvent>(
  path: P,
  options: StreamRunOptions<P>,
): Promise<E> {
  const { body, params, onEvent, signal, fetch: fetchOverride } = options;
  let result: { data?: unknown; error?: unknown; response: Response };
  try {
    // openapi-fetch cannot infer its options from a generic path; the types above carry them.
    const post = api.POST as unknown as (
      path: string,
      init: Record<string, unknown>,
    ) => Promise<{ data?: unknown; error?: unknown; response: Response }>;
    result = await post(path, {
      body,
      params,
      parseAs: "stream",
      headers: { Accept: "text/event-stream" },
      signal,
      fetch: fetchOverride ?? ((request: Request) => globalThis.fetch(request)),
    });
  } catch (error) {
    if (error instanceof TypeError) throw new BackendUnreachableError(error);
    throw error;
  }

  const { response } = result;
  if (!response.ok) throw new ApiError(response.status, result.error);
  const stream = result.data as ReadableStream<Uint8Array> | null | undefined;
  if (!stream) throw new RunError("The run returned no event stream.");

  for await (const message of readSse(stream)) {
    let payload: unknown;
    try {
      payload = JSON.parse(message.data);
    } catch {
      throw new RunError(`Malformed ${message.event} event from the backend.`);
    }
    if (message.event === "error") throw new RunError(errorDetail(payload));
    const event = payload as RunEvent;
    onEvent?.(event);
    if (event.status === "error") throw new RunError(errorDetail(event));
    if (event.result_id != null) return payload as E;
  }
  throw new RunError("The run ended before sending a result.");
}

function errorDetail(payload: unknown): string {
  if (payload && typeof payload === "object" && "detail" in payload) {
    return String((payload as { detail: unknown }).detail);
  }
  return "The run failed.";
}

/** Replace the event for the same step, or append it; steps keep first-seen order. */
export function upsertStep(steps: RunEvent[], event: RunEvent): RunEvent[] {
  const index = steps.findIndex((s) => s.step === event.step);
  if (index === -1) return [...steps, event];
  const next = steps.slice();
  next[index] = event;
  return next;
}

/** Plain names for the offer pipeline's steps (a brief run, or a Radar build). */
export const STEP_LABELS: Readonly<Record<string, string>> = {
  parse_brief: "Brief",
  expand_competitors: "Competitors",
  match_creators: "Creators matched",
  audit_exposures: "Brand safety",
  query_vault: "Vault",
  select_tiers: "Offer tiers",
  generate_concepts: "Concepts",
  compute_pricing: "Pricing",
  assemble_offer: "Offer",
  save_offer: "Saved",
};

/** The Deal Room run's steps, in pipeline order (backend `graphs/inbound.py` `STEPS`). */
export const OFFER_STEPS: readonly string[] = Object.keys(STEP_LABELS);

/** A Radar build's steps, in pipeline order (backend `graphs/radar.py` `COUNTER_STEPS`). */
export const COUNTER_STEPS: readonly string[] = [
  "build_synthetic_brief",
  "expand_competitors",
  "match_creators",
  "audit_exposures",
  "query_vault",
  "select_tiers",
  "compute_pricing",
  "assemble_offer",
  "save_offer",
];

/** A step's plain name; any other step as words: `analyze_script` → "Analyze script". */
export function stepLabel(step: string): string {
  const named = STEP_LABELS[step];
  if (named) return named;
  const words = step.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
