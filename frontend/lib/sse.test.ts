import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, ORG_HEADER } from "./api";
import { setOrgId } from "./org";
import { readSse, RunError, type RunEvent, type SseMessage, stepLabel, streamEvents, streamRun, upsertStep } from "./sse";

/** A body that emits each chunk separately, as a network would. */
function stream(...chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === "string" ? encoder.encode(chunk) : chunk);
      }
      controller.close();
    },
  });
}

async function collect(body: ReadableStream<Uint8Array>): Promise<SseMessage[]> {
  const messages: SseMessage[] = [];
  for await (const message of readSse(body)) messages.push(message);
  return messages;
}

const RUN = "/api/briefs/run" as const;
const BRIEF = {
  brief: { brand: "Pepsi" } as never,
};
type Fetch = (request: Request) => Promise<Response>;

/** A fetch stand-in answering with an event-stream response made of `chunks`. */
function serveEvents(...chunks: string[]) {
  const fetch = vi.fn<Fetch>(
    async () =>
      new Response(stream(...chunks), { headers: { "Content-Type": "text/event-stream" } }),
  );
  return fetch;
}

/** Run the stubbed brief endpoint against `fetch`. */
const run = (fetch: Fetch, options: { onEvent?: (e: RunEvent) => void; signal?: AbortSignal } = {}) =>
  streamRun(RUN, { body: BRIEF, fetch, ...options });

afterEach(() => {
  setOrgId(null);
});

describe("readSse", () => {
  it("parses a frame split across chunks", async () => {
    const messages = await collect(
      stream("event: st", 'ep\ndata: {"step":"a"', ',"status":"running"}\n\n'),
    );
    expect(messages).toEqual([
      { event: "step", data: '{"step":"a","status":"running"}', id: undefined },
    ]);
  });

  it("handles CRLF and multi-line data", async () => {
    const messages = await collect(stream("data: x\r\ndata: y\r\n\r\n"));
    expect(messages.map((m) => m.data)).toEqual(["x\ny"]);
  });

  it("skips comments and keep-alives", async () => {
    expect(await collect(stream(": ping\n\n"))).toEqual([]);
  });

  it("decodes a character split across chunks", async () => {
    const bytes = new TextEncoder().encode("data: ț\n\n");
    const cut = bytes.indexOf(0xc8) + 1; // inside the two-byte "ț"
    const messages = await collect(stream(bytes.slice(0, cut), bytes.slice(cut)));
    expect(messages.map((m) => m.data)).toEqual(["ț"]);
  });
});

describe("streamRun", () => {
  // The backend (FastAPI EventSourceResponse) sends data-only messages, one RunEvent each;
  // the last carries the result ID.
  const ev = (e: RunEvent) => `data: ${JSON.stringify(e)}\n\n`;

  it("reports every event in order and returns the result_id", async () => {
    const fetch = serveEvents(
      ev({ step: "parse_brief", status: "running", detail: "Running parse brief" }),
      ev({ step: "parse_brief", status: "done", detail: "Finished parse brief" }),
      ev({ step: "save_offer", status: "done", detail: "Saved", result_id: 1 }),
    );
    const events: RunEvent[] = [];
    const result = await run(fetch, { onEvent: (e) => events.push(e) });
    expect(events.map((e) => [e.step, e.status])).toEqual([
      ["parse_brief", "running"],
      ["parse_brief", "done"],
      ["save_offer", "done"],
    ]);
    expect(result).toBe(1);
  });

  it("streamEvents resolves with the whole final event", async () => {
    const fetch = serveEvents(
      ev({ step: "a", status: "running", detail: "", result_id: null }),
      `data: ${JSON.stringify({ step: "a", status: "done", detail: "", result_id: 7, result: { x: 1 } })}\n\n`,
    );
    await expect(streamEvents(RUN, { body: BRIEF, fetch })).resolves.toEqual({
      step: "a",
      status: "done",
      detail: "",
      result_id: 7,
      result: { x: 1 },
    });
  });

  it("streamEvents stops at the first event with a result_id", async () => {
    const fetch = serveEvents(
      ev({ step: "a", status: "done", detail: "", result_id: 3 }),
      ev({ step: "b", status: "done", detail: "", result_id: 4 }),
    );
    const event = await streamEvents(RUN, { body: BRIEF, fetch });
    expect(event.result_id).toBe(3);
  });

  it("ignores a null result_id", async () => {
    const fetch = serveEvents(
      ev({ step: "a", status: "done", detail: "", result_id: null }),
      ev({ step: "b", status: "done", detail: "", result_id: 7 }),
    );
    await expect(run(fetch)).resolves.toBe(7);
  });

  it("sends X-Org-Id (through orgMiddleware) and the JSON body", async () => {
    setOrgId("1");
    const fetch = serveEvents(ev({ step: "a", status: "done", detail: "", result_id: 1 }));
    await run(fetch);
    const request = fetch.mock.calls[0][0];
    expect(request.url).toBe("http://localhost:8000/api/briefs/run");
    expect(request.method).toBe("POST");
    expect(request.headers.get(ORG_HEADER)).toBe("1");
    expect(request.headers.get("Accept")).toBe("text/event-stream");
    expect(request.headers.get("Content-Type")).toBe("application/json");
    expect(await request.text()).toBe(JSON.stringify(BRIEF));
  });

  it("throws RunError with the detail of an event whose status is error", async () => {
    const fetch = serveEvents(ev({ step: "match_creators", status: "error", detail: "LLM timeout" }));
    await expect(run(fetch)).rejects.toThrow(new RunError("LLM timeout"));
  });

  it("throws RunError on a named error event", async () => {
    const fetch = serveEvents('event: error\ndata: {"detail":"LLM timeout"}\n\n');
    await expect(run(fetch)).rejects.toThrow(new RunError("LLM timeout"));
  });

  it("throws RunError when the stream ends without a result", async () => {
    const fetch = serveEvents(ev({ step: "a", status: "running", detail: "" }));
    await expect(run(fetch)).rejects.toBeInstanceOf(RunError);
  });

  it("throws RunError on malformed JSON", async () => {
    await expect(run(serveEvents("data: {not json\n\n"))).rejects.toBeInstanceOf(RunError);
  });

  it("throws ApiError on a non-2xx response", async () => {
    const fetch = vi.fn<Fetch>(
      async () =>
        new Response('{"detail":"brief is empty"}', {
          status: 422,
          headers: { "Content-Type": "application/json" },
        }),
    );
    const error = await run(fetch).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toContain("brief is empty");
  });

  it("rejects with AbortError when aborted", async () => {
    const fetch = vi.fn<Fetch>(
      (request) =>
        new Promise<Response>((_resolve, reject) => {
          const abort = () => reject(new DOMException("aborted", "AbortError"));
          if (request.signal.aborted) abort();
          else request.signal.addEventListener("abort", abort);
        }),
    );
    const controller = new AbortController();
    const pending = run(fetch, { signal: controller.signal });
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });

  it("cancels the response body when it stops early", async () => {
    let cancelled = false;
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        // The result arrives, but the server keeps the stream open.
        controller.enqueue(
          encoder.encode(ev({ step: "a", status: "done", detail: "", result_id: 3 })),
        );
      },
      cancel() {
        cancelled = true;
      },
    });
    const fetch = vi.fn<Fetch>(
      async () => new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    );
    await expect(run(fetch)).resolves.toBe(3);
    expect(cancelled).toBe(true);
  });
});

describe("upsertStep", () => {
  it("replaces by step and keeps order", () => {
    const steps = upsertStep(
      upsertStep(upsertStep([], { step: "a", status: "running", detail: "" }), { step: "b", status: "running", detail: "" }),
      { step: "a", status: "done", detail: "" },
    );
    expect(steps).toEqual([
      { step: "a", status: "done", detail: "" },
      { step: "b", status: "running", detail: "" },
    ]);
  });
});

describe("stepLabel", () => {
  it("gives the offer pipeline's steps their plain names", () => {
    expect(stepLabel("parse_brief")).toBe("Brief");
    expect(stepLabel("audit_exposures")).toBe("Brand safety");
    expect(stepLabel("save_offer")).toBe("Saved");
  });
  it("turns any other step name into words", () => {
    expect(stepLabel("analyze_script")).toBe("Analyze script");
    expect(stepLabel("x")).toBe("X");
  });
});
