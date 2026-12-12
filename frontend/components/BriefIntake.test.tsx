import { Activity } from "react";
import { act, createEvent, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import eventsFixture from "../../contracts/mocks/events_brief_run.json";
import parsedFixture from "../../contracts/mocks/parsed_brief.json";
import type { BriefRunRequest, ParsedBrief, Sponsor } from "@/lib/brief-form";
import { RunError, type RunEvent } from "@/lib/sse";
import { BriefIntake } from "./BriefIntake";

const post = vi.fn();
const get = vi.fn();
const push = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { POST: (...args: unknown[]) => post(...args), GET: (...args: unknown[]) => get(...args) } };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const streamRun = vi.fn();
vi.mock("@/lib/sse", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/sse")>();
  return { ...actual, streamRun: (...args: unknown[]) => streamRun(...args) };
});

const PARSED = parsedFixture as ParsedBrief;
const PEPSI: Sponsor = {
  id: 1,
  brand: "Pepsi",
  category: "soft_drinks",
  competitors: ["Coca-Cola", "Fanta"],
  adjacent_categories: [],
  cooldown_days: 60,
  budget_tier: "high",
  is_ecosystem_partner: false,
  name_variants: [],
};

function ok<T>(data: T) {
  return Promise.resolve({ data, response: new Response(null, { status: 200 }) });
}
function fail(status: number, error: unknown) {
  return Promise.resolve({ error, response: new Response(null, { status }) });
}

beforeEach(() => {
  post.mockImplementation(() => ok(PARSED));
  get.mockImplementation(() => ok([PEPSI]));
});
afterEach(() => vi.clearAllMocks());

async function parse(text = "Pepsi wants Gen Z in Romania") {
  await userEvent.type(screen.getByRole("textbox", { name: "Brief" }), text);
  await userEvent.click(screen.getByRole("button", { name: "Parse" }));
}

describe("BriefIntake: parse and edit", () => {
  it("keeps Parse disabled until there is text", () => {
    render(<BriefIntake />);
    expect(screen.getByRole("button", { name: "Parse" })).toBeDisabled();
  });

  it("keeps the brief box at 2 rows until it is focused or filled", async () => {
    render(<BriefIntake />);
    const box = screen.getByRole("textbox", { name: "Brief" });
    expect(box).toHaveAttribute("rows", "2");
    await userEvent.click(box);
    expect(box).toHaveAttribute("rows", "8");
    await userEvent.type(box, "Pepsi");
    await userEvent.tab();
    expect(box).toHaveAttribute("rows", "8");
    await userEvent.clear(box);
    await userEvent.tab();
    expect(box).toHaveAttribute("rows", "2");
  });

  it("parses the pasted text and reads the catalog", async () => {
    render(<BriefIntake />);
    await parse("Pepsi brief");
    expect(post).toHaveBeenCalledWith("/api/briefs/parse", expect.anything());
    const init = post.mock.calls[0][1] as { bodySerializer: () => FormData };
    expect(init.bodySerializer().get("text")).toBe("Pepsi brief");
    expect(get).toHaveBeenCalledWith("/api/sponsors", { signal: expect.any(AbortSignal) });
  });

  it("fills the form from the parse and the catalog", async () => {
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByRole("textbox", { name: "Brand" })).toHaveValue("Pepsi");
    expect(screen.getByRole("spinbutton", { name: "Budget (€)" })).toHaveValue(40000);
    expect(screen.getByRole("button", { name: "13-17" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "18-24" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "25-34" })).toHaveAttribute("aria-pressed", "false");
    const countries = screen.getByRole("group", { name: "Countries" });
    expect(within(countries).getByText("RO")).toBeInTheDocument();
    const exclusions = screen.getByRole("group", { name: "Exclusions" });
    expect(within(exclusions).getByText(PARSED.exclusions[0])).toBeInTheDocument();
    const competitors = screen.getByRole("group", { name: "Competitors" });
    expect(within(competitors).getByText("Coca-Cola")).toBeInTheDocument();
    expect(within(competitors).getByText("Fanta")).toBeInTheDocument();
    expect(screen.getByText("From your catalog (Pepsi)")).toBeInTheDocument();
  });

  it("still shows the form when the catalog cannot be read", async () => {
    get.mockImplementation(() => fail(500, { detail: "boom" }));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByText("Catalog unavailable: the run will use the catalog")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Brand" })).toHaveValue("Pepsi");
  });

  it("says when the brand is not in the catalog", async () => {
    get.mockImplementation(() => ok([]));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByText("Pepsi is not in your catalog: add competitors")).toBeInTheDocument();
  });

  it("shows the backend's detail when parsing fails", async () => {
    post.mockImplementation(() => fail(502, { detail: "Model timed out" }));
    render(<BriefIntake />);
    await parse();
    expect(await screen.findByRole("alert")).toHaveTextContent("Model timed out");
    expect(screen.queryByRole("textbox", { name: "Brand" })).not.toBeInTheDocument();
  });

  it("leaves the budget empty when cleared, never NaN", async () => {
    render(<BriefIntake />);
    await parse();
    const budget = await screen.findByRole("spinbutton", { name: "Budget (€)" });
    await userEvent.clear(budget);
    expect(budget).toHaveValue(null);
    expect(screen.queryByText(/NaN/)).not.toBeInTheDocument();
  });

  it("replaces the form when parsing again", async () => {
    render(<BriefIntake />);
    await parse();
    await screen.findByRole("textbox", { name: "Brand" });
    await userEvent.click(screen.getByRole("button", { name: "Remove Fanta" }));
    post.mockImplementation(() => ok({ ...PARSED, brand: "Glovo" }));
    await userEvent.click(screen.getByRole("button", { name: "Parse" }));
    expect(await screen.findByDisplayValue("Glovo")).toBeInTheDocument();
    expect(screen.getByText("Glovo is not in your catalog: add competitors")).toBeInTheDocument();
    expect(screen.queryByText("Coca-Cola")).not.toBeInTheDocument();
  });
});

function Toggle({ show }: { show: boolean }) {
  return (
    <Activity mode={show ? "visible" : "hidden"}>
      <BriefIntake />
    </Activity>
  );
}

const EVENTS = eventsFixture as RunEvent[];

interface RunCall {
  body: BriefRunRequest;
  onEvent: (event: RunEvent) => void;
  signal: AbortSignal;
}

/** A streamRun the test drives: emit events, then resolve or reject. */
function deferredRun() {
  let resolve!: (id: number) => void;
  let reject!: (error: unknown) => void;
  streamRun.mockImplementation(
    () =>
      new Promise<number>((res, rej) => {
        resolve = res;
        reject = rej;
      }),
  );
  const call = () => streamRun.mock.calls.at(-1)![1] as RunCall;
  return {
    call,
    emit: (event: RunEvent) => act(() => call().onEvent(event)),
    resolve: (id: number) => act(async () => resolve(id)),
    reject: (error: unknown) => act(async () => reject(error)),
  };
}

async function parsed() {
  render(<BriefIntake />);
  await parse();
  await screen.findByRole("textbox", { name: "Brand" });
}

describe("BriefIntake: run", () => {
  it("sends the edited values, not the first parse", async () => {
    streamRun.mockResolvedValue(1);
    await parsed();
    const brand = screen.getByRole("textbox", { name: "Brand" });
    await userEvent.clear(brand);
    await userEvent.type(brand, "Pepsi Max");
    await userEvent.click(screen.getByRole("button", { name: "Remove Fanta" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Competitors" }), "Bolt Food{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "25-34" }));
    await userEvent.clear(screen.getByRole("spinbutton", { name: "Budget (€)" }));
    await userEvent.click(screen.getByRole("button", { name: "Run" }));

    expect(streamRun).toHaveBeenCalledTimes(1);
    const [path, options] = streamRun.mock.calls[0] as [string, RunCall];
    expect(path).toBe("/api/briefs/run");
    expect(options.body).toEqual({
      brief: { ...PARSED, brand: "Pepsi Max", budget_eur: null, target_age_bands: ["13-17", "18-24", "25-34"] },
      competitors: ["Coca-Cola", "Bolt Food"],
    });
    expect(options.signal).toBeInstanceOf(AbortSignal);
  });

  it("shows each step as its event arrives, then opens the offer (stub run)", async () => {
    const run = deferredRun();
    await parsed();
    await userEvent.click(screen.getByRole("button", { name: "Run" }));

    run.emit(EVENTS[0]);
    let rows = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("Parse brief");
    expect(rows[0]).toHaveTextContent("Running");

    run.emit(EVENTS[1]);
    run.emit(EVENTS[2]);
    rows = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Done");
    expect(rows[1]).toHaveTextContent("Expand competitors");

    for (const event of EVENTS.slice(3)) run.emit(event);
    rows = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(rows).toHaveLength(10);
    expect(push).not.toHaveBeenCalled();

    await run.resolve(1);
    expect(push).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith("/offers/1");
  });

  it("needs a brand to run", async () => {
    await parsed();
    await userEvent.clear(screen.getByRole("textbox", { name: "Brand" }));
    expect(screen.getByRole("button", { name: "Run" })).toBeDisabled();
  });

  it("starts one run and locks the form while it goes", async () => {
    deferredRun();
    await parsed();
    await userEvent.dblClick(screen.getByRole("button", { name: "Run" }));
    expect(streamRun).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /Run/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Parse" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Brief" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Brand" })).toBeDisabled();
  });

  it("keeps the steps, shows the failure and unlocks the form when a step fails", async () => {
    const run = deferredRun();
    await parsed();
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    run.emit(EVENTS[0]);
    run.emit(EVENTS[1]);
    run.emit({ step: "audit_exposures", status: "error", detail: "Database locked", result_id: null });
    await run.reject(new RunError("audit failed"));

    const rows = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[1]).toHaveTextContent("Failed");
    expect(rows[1]).toHaveTextContent("Database locked");
    expect(screen.getByRole("alert")).toHaveTextContent("audit failed");
    expect(screen.getByRole("textbox", { name: "Brand" })).toBeEnabled();
    expect(push).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(streamRun).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("list", { name: "Run progress" })).not.toBeInTheDocument();
  });

  it("aborts the run when the page goes away", async () => {
    const run = deferredRun();
    const { unmount } = render(<BriefIntake />);
    await parse();
    await screen.findByRole("textbox", { name: "Brand" });
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    const { signal } = run.call();
    expect(signal.aborted).toBe(false);
    unmount();
    expect(signal.aborted).toBe(true);
  });
});

describe("BriefIntake: run failures and hidden pages", () => {
  it("stops the spinner of a running step when the run fails without a step error", async () => {
    const run = deferredRun();
    await parsed();
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    run.emit(EVENTS[0]);
    expect(screen.getAllByTestId("step-spinner")).toHaveLength(1);
    await run.reject(new RunError("The run took longer than 60 s"));
    expect(screen.queryByTestId("step-spinner")).not.toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Failed");
  });

  it("unlocks the form when the page is hidden mid-run and shown again (Activity)", async () => {
    const run = deferredRun();
    const { rerender } = render(<Toggle show />);
    await parse();
    await screen.findByRole("textbox", { name: "Brand" });
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(screen.getByRole("button", { name: /Running/ })).toBeDisabled();
    const { signal } = run.call();
    rerender(<Toggle show={false} />);
    expect(signal.aborted).toBe(true);
    rerender(<Toggle show />);
    expect(screen.getByRole("button", { name: "Run" })).toBeEnabled();
    expect(screen.getByRole("textbox", { name: "Brand" })).toBeEnabled();
    expect(screen.queryByRole("list", { name: "Run progress" })).not.toBeInTheDocument();
  });

  it("unlocks the form after a successful run once the page is hidden and shown again", async () => {
    streamRun.mockResolvedValue(1);
    const { rerender } = render(<Toggle show />);
    await parse();
    await screen.findByRole("textbox", { name: "Brand" });
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(push).toHaveBeenCalledWith("/offers/1");
    rerender(<Toggle show={false} />);
    rerender(<Toggle show />);
    expect(screen.getByRole("button", { name: "Run" })).toBeEnabled();
  });
});

describe("BriefIntake: chip drafts and the competitor note", () => {
  it("commits a typed competitor when the field loses focus, so Run sends it", async () => {
    streamRun.mockResolvedValue(1);
    await parsed();
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Competitors" }), "Sprite");
    await userEvent.click(screen.getByRole("button", { name: "Run" }));
    const [, options] = streamRun.mock.calls[0] as [string, RunCall];
    expect(options.body.competitors).toEqual(["Coca-Cola", "Fanta", "Sprite"]);
  });

  it("says the competitors are edited once the user changes them", async () => {
    get.mockImplementation(() => fail(500, { detail: "boom" }));
    await parsed();
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Competitors" }), "Fanta{Enter}");
    expect(screen.getByText("Edited by you")).toBeInTheDocument();
    expect(screen.queryByText(/the run will use the catalog/)).not.toBeInTheDocument();
  });
});

describe("BriefIntake: exclusions", () => {
  it("keeps a comma inside an exclusion", async () => {
    await parsed();
    await userEvent.type(screen.getByRole("textbox", { name: "Add to Exclusions" }), "no alcohol, no gambling{Enter}");
    const exclusions = screen.getByRole("group", { name: "Exclusions" });
    expect(within(exclusions).getByText("no alcohol, no gambling")).toBeInTheDocument();
  });
});

describe("BriefIntake: PDF briefs", () => {
  const pdf = () => new File(["%PDF-1.4"], "brief.pdf", { type: "application/pdf" });

  it("parses a chosen PDF into the same form", async () => {
    render(<BriefIntake />);
    const file = pdf();
    await userEvent.upload(screen.getByLabelText("Choose PDF"), file);
    expect(post).toHaveBeenCalledTimes(1);
    const [path, init] = post.mock.calls[0] as [string, { bodySerializer: () => FormData }];
    expect(path).toBe("/api/briefs/parse");
    expect(init.bodySerializer().get("file")).toBe(file);
    expect(await screen.findByRole("button", { name: "Run" })).toBeInTheDocument();
  });

  it("parses a PDF dropped on the brief", async () => {
    render(<BriefIntake />);
    const file = pdf();
    fireEvent.drop(screen.getByRole("textbox", { name: "Brief" }), { dataTransfer: { types: ["Files"], files: [file] } });
    expect(await screen.findByRole("button", { name: "Run" })).toBeInTheDocument();
    const [, init] = post.mock.calls[0] as [string, { bodySerializer: () => FormData }];
    expect(init.bodySerializer().get("file")).toBe(file);
  });

  it("rejects a file that is not a PDF without a request", async () => {
    render(<BriefIntake />);
    const docx = new File(["x"], "brief.docx", { type: "application/msword" });
    fireEvent.drop(screen.getByRole("textbox", { name: "Brief" }), { dataTransfer: { types: ["Files"], files: [docx] } });
    expect(await screen.findByText("Upload a PDF")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
  });

  it("sends a dropped PDF alone and clears the pasted text", async () => {
    render(<BriefIntake />);
    await userEvent.type(screen.getByRole("textbox", { name: "Brief" }), "Lidl wants 40k");
    fireEvent.drop(screen.getByRole("textbox", { name: "Brief" }), { dataTransfer: { types: ["Files"], files: [pdf()] } });
    await screen.findByRole("button", { name: "Run" });
    const [, init] = post.mock.calls[0] as [string, { bodySerializer: () => FormData }];
    expect(init.bodySerializer().get("text")).toBeNull();
    expect(screen.getByRole("textbox", { name: "Brief" })).toHaveValue("");
  });

  it("leaves text drags to the browser", () => {
    render(<BriefIntake />);
    const box = screen.getByRole("textbox", { name: "Brief" });
    const over = createEvent.dragOver(box, { dataTransfer: { types: ["text/plain"], files: [] } });
    fireEvent(box, over);
    expect(over.defaultPrevented).toBe(false);
    const drop = createEvent.drop(box, { dataTransfer: { types: ["text/plain"], files: [] } });
    fireEvent(box, drop);
    expect(drop.defaultPrevented).toBe(false);
  });

  it("catches a PDF dropped beside the textarea, even while parsing", async () => {
    post.mockImplementation(() => new Promise(() => {}));
    render(<BriefIntake />);
    await userEvent.upload(screen.getByLabelText("Choose PDF"), pdf());
    const section = screen.getByRole("textbox", { name: "Brief" }).closest("section")!;
    expect(screen.getByRole("textbox", { name: "Brief" })).toBeDisabled();
    const over = createEvent.dragOver(section, { dataTransfer: { types: ["Files"], files: [] } });
    fireEvent(section, over);
    expect(over.defaultPrevented).toBe(true);
    const drop = createEvent.drop(section, { dataTransfer: { types: ["Files"], files: [pdf()] } });
    fireEvent(section, drop);
    expect(drop.defaultPrevented).toBe(true);
    expect(post).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert")).toHaveTextContent("Wait for the current brief");
  });

  it("aborts the parse when the page goes away", async () => {
    post.mockImplementation(() => new Promise(() => {}));
    const { unmount } = render(<BriefIntake />);
    await userEvent.upload(screen.getByLabelText("Choose PDF"), pdf());
    const [, init] = post.mock.calls[0] as [string, { signal: AbortSignal }];
    expect(init.signal.aborted).toBe(false);
    unmount();
    expect(init.signal.aborted).toBe(true);
  });

  it("names the file while it is read", async () => {
    post.mockImplementation(() => new Promise(() => {}));
    render(<BriefIntake />);
    await userEvent.upload(screen.getByLabelText("Choose PDF"), pdf());
    expect(screen.getByText("Reading brief.pdf…")).toBeInTheDocument();
  });
});
