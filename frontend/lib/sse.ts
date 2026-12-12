/**
 * Progress of long pipeline runs (brief run, production analysis, counter-campaign, URL
 * analyzer), streamed as Server-Sent Events.
 *
 * Those endpoints are POSTs with a JSON body, which `EventSource` cannot send, so this reads
 * the `text/event-stream` body of a normal fetch.
 *
 * Wire format (backend #2, FastAPI EventSourceResponse): data-only messages, one `RunEvent`
 * each, e.g. data: {"step": "parse_brief", "status": "running", "detail": "...", "result_id": null}
 * The run succeeds at the first event with a `result_id` (the offer, analysis, ... ID).
 * It fails on an event with status "error", or on a named `event: error` message.
 */
import { API_BASE_URL, ApiError, BackendUnreachableError, orgHeaders } from "./api";
import type { components } from "./types";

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
    reader.releaseLock();
  }
}

export interface StreamRunOptions {
  /** JSON request body. */
  body?: unknown;
  /** Called for every progress event, in order. */
  onEvent?: (event: RunEvent) => void;
  /** Cancels the run, for example when the page unmounts. */
  signal?: AbortSignal;
}

/**
 * POST to an SSE endpoint, report every event through `onEvent`, and resolve with the
 * `result_id` of the event that carries one.
 *
 *   const offerId = await streamRun("/api/briefs/run", {
 *     body: brief,
 *     onEvent: (e) => setSteps((steps) => upsertStep(steps, e)),
 *   });
 */
export async function streamRun(
  path: string,
  { body, onEvent, signal }: StreamRunOptions = {},
): Promise<number> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...orgHeaders(),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error instanceof TypeError) throw new BackendUnreachableError(error);
    throw error;
  }

  if (!response.ok) throw new ApiError(response.status, parseJsonOr(await response.text()));
  if (!response.body) throw new RunError("The run returned no event stream.");

  for await (const message of readSse(response.body)) {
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
    if (event.result_id != null) return event.result_id;
  }
  throw new RunError("The run ended before sending a result.");
}

function parseJsonOr(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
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
