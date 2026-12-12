import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, ORG_HEADER } from "./api";
import { setOrgId } from "./org";
import { readSse, RunError, type RunEvent, type SseMessage, streamRun, upsertStep } from "./sse";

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

/** Stub global fetch with an event-stream response made of `chunks`. */
function serveEvents(...chunks: string[]) {
  const fetch = vi.fn<(url: string, init: RequestInit) => Promise<Response>>(
    async () =>
      new Response(stream(...chunks), { headers: { "Content-Type": "text/event-stream" } }),
  );
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => {
  vi.unstubAllGlobals();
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
    serveEvents(
      ev({ step: "parse_brief", status: "running", detail: "Running parse brief" }),
      ev({ step: "parse_brief", status: "done", detail: "Finished parse brief" }),
      ev({ step: "save_offer", status: "done", detail: "Saved", result_id: 1 }),
    );
    const events: RunEvent[] = [];
    const result = await streamRun("/api/briefs/run", { onEvent: (e) => events.push(e) });
    expect(events.map((e) => [e.step, e.status])).toEqual([
      ["parse_brief", "running"],
      ["parse_brief", "done"],
      ["save_offer", "done"],
    ]);
    expect(result).toBe(1);
  });

  it("ignores a null result_id", async () => {
    serveEvents(
      ev({ step: "a", status: "done", detail: "", result_id: null }),
      ev({ step: "b", status: "done", detail: "", result_id: 7 }),
    );
    await expect(streamRun("/x")).resolves.toBe(7);
  });

  it("sends X-Org-Id and the JSON body", async () => {
    setOrgId("1");
    const fetch = serveEvents(ev({ step: "a", status: "done", detail: "", result_id: 1 }));
    await streamRun("/api/briefs/run", { body: { brand: "Pepsi" } });
    const [url, init] = fetch.mock.calls[0];
    const headers = new Headers(init.headers);
    expect(url).toBe("http://localhost:8000/api/briefs/run");
    expect(init.method).toBe("POST");
    expect(headers.get(ORG_HEADER)).toBe("1");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(init.body).toBe('{"brand":"Pepsi"}');
  });

  it("throws RunError with the detail of an event whose status is error", async () => {
    serveEvents(ev({ step: "match_creators", status: "error", detail: "LLM timeout" }));
    await expect(streamRun("/x")).rejects.toThrow(new RunError("LLM timeout"));
  });

  it("throws RunError on a named error event", async () => {
    serveEvents('event: error\ndata: {"detail":"LLM timeout"}\n\n');
    await expect(streamRun("/x")).rejects.toThrow(new RunError("LLM timeout"));
  });

  it("throws RunError when the stream ends without a result", async () => {
    serveEvents(ev({ step: "a", status: "running", detail: "" }));
    await expect(streamRun("/x")).rejects.toBeInstanceOf(RunError);
  });

  it("throws RunError on malformed JSON", async () => {
    serveEvents("data: {not json\n\n");
    await expect(streamRun("/x")).rejects.toBeInstanceOf(RunError);
  });

  it("throws ApiError on a non-2xx response", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response('{"detail":"brief is empty"}', { status: 422 })),
    );
    const error = await streamRun("/x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toContain("brief is empty");
  });

  it("rejects with AbortError when aborted", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        (_url: string, init: RequestInit) =>
          new Promise<Response>((_resolve, reject) => {
            init.signal?.addEventListener("abort", () =>
              reject(new DOMException("aborted", "AbortError")),
            );
          }),
      ),
    );
    const controller = new AbortController();
    const run = streamRun("/x", { signal: controller.signal });
    controller.abort();
    await expect(run).rejects.toMatchObject({ name: "AbortError" });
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
