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
  const step = (s: RunEvent) => `event: step\ndata: ${JSON.stringify(s)}\n\n`;

  it("reports steps in order and returns the result", async () => {
    serveEvents(
      step({ step: "parse_brief", status: "running", detail: null }),
      step({ step: "parse_brief", status: "done", detail: "Pepsi" }),
      'event: result\ndata: {"offer_id":"off_1"}\n\n',
    );
    const events: RunEvent[] = [];
    const result = await streamRun<{ offer_id: string }>("/api/briefs/run", {
      onEvent: (e) => events.push(e),
    });
    expect(events).toEqual([
      { step: "parse_brief", status: "running", detail: null },
      { step: "parse_brief", status: "done", detail: "Pepsi" },
    ]);
    expect(result).toEqual({ offer_id: "off_1" });
  });

  it("treats a message without event as a step", async () => {
    serveEvents('data: {"step":"a","status":"done"}\n\n', "event: result\ndata: {}\n\n");
    const events: RunEvent[] = [];
    await streamRun("/x", { onEvent: (e) => events.push(e) });
    expect(events).toEqual([{ step: "a", status: "done" }]);
  });

  it("sends X-Org-Id and the JSON body", async () => {
    setOrgId("org_1");
    const fetch = serveEvents("event: result\ndata: {}\n\n");
    await streamRun("/api/briefs/run", { body: { brand: "Pepsi" } });
    const [url, init] = fetch.mock.calls[0];
    const headers = new Headers(init.headers);
    expect(url).toBe("http://localhost:8000/api/briefs/run");
    expect(init.method).toBe("POST");
    expect(headers.get(ORG_HEADER)).toBe("org_1");
    expect(headers.get("Content-Type")).toBe("application/json");
    expect(init.body).toBe('{"brand":"Pepsi"}');
  });

  it("throws RunError on an error event", async () => {
    serveEvents('event: error\ndata: {"detail":"LLM timeout"}\n\n');
    await expect(streamRun("/x")).rejects.toThrow(new RunError("LLM timeout"));
  });

  it("throws RunError when the stream ends without a result", async () => {
    serveEvents(step({ step: "a", status: "running" }));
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
      upsertStep(upsertStep([], { step: "a", status: "running" }), { step: "b", status: "running" }),
      { step: "a", status: "done" },
    );
    expect(steps).toEqual([
      { step: "a", status: "done" },
      { step: "b", status: "running" },
    ]);
  });
});
