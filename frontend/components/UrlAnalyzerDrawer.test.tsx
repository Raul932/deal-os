import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import eventsFixture from "../../contracts/mocks/events_analyze_url.json";
import suggestion from "../../contracts/mocks/sponsor_suggestion.json";
import type { AnalyzeUrlEvent, AnalyzeUrlOptions, UrlAnalysis } from "@/lib/analyze-url";
import { ApiError } from "@/lib/api";
import { RunError, stepLabel } from "@/lib/sse";
import { UrlAnalyzerDrawer } from "./UrlAnalyzerDrawer";

const analyzeUrl = vi.fn<(url: string, options: AnalyzeUrlOptions) => Promise<UrlAnalysis>>();
vi.mock("@/lib/analyze-url", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/analyze-url")>();
  return { ...actual, analyzeUrl: (url: string, options: AnalyzeUrlOptions) => analyzeUrl(url, options) };
});

const answerPost = (path: string) =>
  Promise.resolve({
    data: path === "/api/sponsors/suggest" ? suggestion : { id: 9 },
    response: new Response(null, { status: 200 }),
  });
const post = vi.fn(answerPost);
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (path: string) => post(path) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const EVENTS = eventsFixture as AnalyzeUrlEvent[];
const ANALYSIS = EVENTS[EVENTS.length - 1].result as UrlAnalysis;
const LINK = "https://www.youtube.com/watch?v=abc";

/** Replays the fixture's events, then resolves with its result. */
async function replay(_url: string, { onEvent }: AnalyzeUrlOptions) {
  for (const e of EVENTS) onEvent?.(e);
  return ANALYSIS;
}

beforeEach(() => {
  post.mockImplementation(answerPost);
  analyzeUrl.mockImplementation(replay);
});
afterEach(() => vi.clearAllMocks());

function open() {
  return render(<UrlAnalyzerDrawer open onOpenChange={vi.fn()} />);
}

async function submit(text = LINK) {
  const field = screen.getByRole("textbox", { name: "Video link" });
  await userEvent.clear(field);
  await userEvent.type(field, text);
  await userEvent.click(screen.getByRole("button", { name: "Analyze" }));
}

describe("UrlAnalyzerDrawer", () => {
  it("shows the field and the Analyze button, with no mock-data banner", () => {
    open();
    const dialog = screen.getByRole("dialog", { name: "Live URL Analyzer" });
    expect(within(dialog).queryByText("Mock data")).not.toBeInTheDocument();
    expect(within(dialog).getByRole("textbox", { name: "Video link" })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Analyze" })).toBeInTheDocument();
  });

  it("rejects text that is not a link without calling the backend", async () => {
    open();
    await submit("hello");
    expect(screen.getByRole("alert")).toHaveTextContent(/Paste a link to a video/);
    expect(screen.getByRole("textbox", { name: "Video link" })).toBeInvalid();
    expect(analyzeUrl).not.toHaveBeenCalled();
  });

  it("runs, shows progress, then the result", async () => {
    let finish: (analysis: UrlAnalysis) => void = () => {};
    analyzeUrl.mockImplementation((_url, { onEvent }) => {
      for (const e of EVENTS) onEvent?.(e);
      return new Promise((resolve) => {
        finish = resolve;
      });
    });
    open();
    await submit();
    expect(analyzeUrl).toHaveBeenCalledWith(LINK, expect.anything());
    expect(within(screen.getByRole("list", { name: "Run progress" })).getByText(stepLabel(EVENTS[EVENTS.length - 1].step))).toBeInTheDocument();
    await act(async () => finish(ANALYSIS));
    expect(screen.getByRole("list", { name: "Detected brands" })).toBeInTheDocument();
    expect(screen.getByText(/^Analyzed in \d+ s$/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Analyze another link" })).toBeInTheDocument();
  });

  it("disables the form while running", async () => {
    analyzeUrl.mockImplementation(() => new Promise(() => {}));
    open();
    await submit();
    expect(screen.getByRole("button", { name: "Analyzing…" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Video link" })).toBeDisabled();
  });

  it("shows the backend message on a bad link and can run again", async () => {
    const detail = "Only YouTube and TikTok links are supported.";
    analyzeUrl.mockRejectedValueOnce(new ApiError(422, { detail }));
    open();
    await submit("https://example.com/x");
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
    const field = screen.getByRole("textbox", { name: "Video link" });
    expect(field).toHaveValue("https://example.com/x");
    expect(field).toBeEnabled();

    await submit();
    expect(await screen.findByRole("list", { name: "Detected brands" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not mark the link invalid on a 429 and says an analysis is running", async () => {
    analyzeUrl.mockRejectedValueOnce(new ApiError(429, { detail: "An analysis is already running" }));
    open();
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(/already running for this organization/);
    expect(screen.getByRole("textbox", { name: "Video link" })).not.toBeInvalid();
  });

  it("marks the link invalid on the backend's 422", async () => {
    analyzeUrl.mockRejectedValueOnce(new ApiError(422, { detail: "Only YouTube and TikTok links are supported." }));
    open();
    await submit("https://example.com/x");
    await screen.findByRole("alert");
    expect(screen.getByRole("textbox", { name: "Video link" })).toBeInvalid();
  });

  it("keeps a failed step's note with the result and does not say the video is clean", async () => {
    analyzeUrl.mockImplementation(async (_url, { onEvent }) => {
      onEvent?.({ step: "detect_audio_mentions", status: "done", detail: "Audio check failed: quota" });
      return { ...ANALYSIS, audio_mentions: [], visual_detections: [], text_detections: [], exposures: [] };
    });
    open();
    await submit();
    expect(await screen.findByText("Audio check failed: quota")).toBeInTheDocument();
    expect(screen.queryByText("No brands detected in this video.")).not.toBeInTheDocument();
    expect(screen.getByText(/some checks did not complete\.$/)).toBeInTheDocument();
  });

  it("shows a brand paid in the text", async () => {
    analyzeUrl.mockImplementation(async () => ({
      ...ANALYSIS,
      audio_mentions: [],
      visual_detections: [],
      exposures: [],
    }));
    open();
    await submit();
    expect(await screen.findByText(/Paid in the text: Vlog la mare #ad/)).toBeInTheDocument();
  });

  it("keeps progress visible when a step fails", async () => {
    analyzeUrl.mockImplementation(async (_url, { onEvent }) => {
      onEvent?.({ step: "fetch_transcript", status: "running", detail: "Fetching" });
      throw new RunError("Transcript unavailable");
    });
    open();
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Transcript unavailable");
    expect(within(screen.getByRole("list", { name: "Run progress" })).getByText("Fetch transcript")).toBeInTheDocument();
  });

  it("aborts the run on unmount and ignores its late events", async () => {
    let signal: AbortSignal | undefined;
    let late: AnalyzeUrlOptions["onEvent"];
    analyzeUrl.mockImplementation((_url, options) => {
      signal = options.signal;
      late = options.onEvent;
      return new Promise(() => {});
    });
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const { unmount } = open();
    await submit();
    unmount();
    expect(signal?.aborted).toBe(true);
    act(() => late?.({ step: "late", status: "running", detail: "" }));
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
  });

  it("cannot start a second run while one is going", async () => {
    analyzeUrl.mockImplementation(() => new Promise(() => {}));
    open();
    await submit();
    await userEvent.keyboard("{Enter}");
    expect(analyzeUrl).toHaveBeenCalledTimes(1);
  });

  it("aborts the run and resets when closed", async () => {
    let signal: AbortSignal | undefined;
    analyzeUrl.mockImplementation((_url, options) => {
      signal = options.signal;
      return new Promise(() => {});
    });
    const onOpenChange = vi.fn();
    render(<UrlAnalyzerDrawer open onOpenChange={onOpenChange} />);
    await submit();
    await userEvent.keyboard("{Escape}");
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(signal?.aborted).toBe(true);
    expect(screen.getByRole("textbox", { name: "Video link" })).toHaveValue("");
    expect(screen.getByRole("textbox", { name: "Video link" })).toBeEnabled();
  });

  it("shows an empty form when reopened after a result", async () => {
    const onOpenChange = vi.fn();
    render(<UrlAnalyzerDrawer open onOpenChange={onOpenChange} />);
    await submit();
    await screen.findByRole("list", { name: "Detected brands" });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("list", { name: "Detected brands" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Video link" })).toHaveValue("");
  });

  it("goes back to an empty form with Analyze another link", async () => {
    open();
    await submit();
    await userEvent.click(await screen.findByRole("button", { name: "Analyze another link" }));
    expect(screen.getByRole("textbox", { name: "Video link" })).toHaveValue("");
    expect(screen.queryByRole("list", { name: "Detected brands" })).not.toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Video link" })).toHaveFocus();
  });
});

describe("UrlAnalyzerDrawer: add a roster sponsor", () => {
  it("runs the same link again after the sponsor is saved", async () => {
    open();
    await submit();
    await userEvent.click(await screen.findByRole("button", { name: "Add Brand X as roster sponsor" }));
    await userEvent.click(await screen.findByRole("button", { name: /Save sponsor/ }));
    await vi.waitFor(() => expect(analyzeUrl).toHaveBeenCalledTimes(2));
    expect(analyzeUrl.mock.calls[1][0]).toBe(ANALYSIS.url);
  });

  it("does not start a run when the drawer was closed while the sponsor was saving", async () => {
    let finishSave: () => void = () => {};
    post.mockImplementation((path: string) =>
      path === "/api/sponsors/suggest"
        ? Promise.resolve({ data: suggestion, response: new Response(null, { status: 200 }) })
        : new Promise((resolve) => {
            finishSave = () => resolve({ data: { id: 9 }, response: new Response(null, { status: 200 }) });
          }),
    );
    open();
    await submit();
    await userEvent.click(await screen.findByRole("button", { name: "Add Brand X as roster sponsor" }));
    await userEvent.click(await screen.findByRole("button", { name: /Save sponsor/ }));
    await userEvent.keyboard("{Escape}");
    await act(async () => finishSave());
    expect(analyzeUrl).toHaveBeenCalledTimes(1);
  });

  it("keeps keyboard focus in the analysis after the sponsor is saved", async () => {
    open();
    await submit();
    await userEvent.click(await screen.findByRole("button", { name: "Add Brand X as roster sponsor" }));
    await userEvent.click(await screen.findByRole("button", { name: /Save sponsor/ }));
    await vi.waitFor(() => expect(analyzeUrl).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole("list", { name: "Detected brands" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Analysis" })).toHaveFocus();
  });
});
