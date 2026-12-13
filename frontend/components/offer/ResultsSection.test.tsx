import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import offerFixture from "../../../contracts/mocks/offer.json";
import reportFixture from "../../../contracts/mocks/proof_report.json";
import type { Offer } from "@/lib/offer-state";
import type { ProofReport } from "@/lib/results";

const patch = vi.fn();
const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { PATCH: (...args: unknown[]) => patch(...args), POST: (...args: unknown[]) => post(...args) },
}));

import { ResultsSection } from "./ResultsSection";

const won: Offer = { ...(offerFixture as Offer), status: "won" };
const report = reportFixture as ProofReport;
const [tudor] = won.tracking;
if (!tudor) throw new Error("the fixture has tracking");
const noLanding: Offer = {
  ...won,
  landing_url: null,
  tracking: won.tracking.map((t) => ({ ...t, link: null })),
  proofs: [],
};

const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });
const failed = (status: number, detail: unknown) => ({ error: { detail }, response: new Response(null, { status }) });

/** The section as the deal page holds it: the update goes into the page's offer. */
function Page({ offer: start }: { offer: Offer }) {
  const [offer, setOffer] = useState(start);
  return <ResultsSection offer={offer} onOffer={(update) => setOffer(update)} />;
}

const row = (name: string) => within(screen.getByRole("listitem", { name }));

function stubClipboard(writeText: (text: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
}

afterEach(() => {
  patch.mockReset();
  post.mockReset();
  Reflect.deleteProperty(navigator, "clipboard");
});

describe("ResultsSection", () => {
  it("shows each creator's code before the landing page, and asks for the page", () => {
    render(<Page offer={noLanding} />);
    for (const entry of noLanding.tracking) {
      expect(row(entry.name).getByText(entry.code)).toBeInTheDocument();
      expect(row(entry.name).getByText("Add the landing page to get tracked links")).toBeInTheDocument();
    }
    expect(screen.getByRole("textbox", { name: "Landing page" })).toHaveValue("");
  });

  it("saves the landing page and shows the tracked links it gives", async () => {
    patch.mockResolvedValue(ok(won));
    render(<Page offer={noLanding} />);
    const field = screen.getByRole("textbox", { name: "Landing page" });
    await userEvent.type(field, `  ${won.landing_url}  `);
    await userEvent.click(screen.getByRole("button", { name: "Save landing page" }));
    expect(patch).toHaveBeenCalledWith("/api/offers/{offer_id}", {
      params: { path: { offer_id: won.id } },
      body: { landing_url: won.landing_url },
      signal: expect.any(AbortSignal),
    });
    expect(await row(tudor.name).findByText(tudor.link as string)).toBeInTheDocument();
    expect(screen.queryByText("Add the landing page to get tracked links")).toBeNull();
  });

  it("Copy writes the tracked link", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    stubClipboard(writeText);
    render(<Page offer={won} />);
    fireEvent.click(screen.getByRole("button", { name: `Copy ${tudor.name}'s tracked link` }));
    expect(await row(tudor.name).findByText("Copied")).toBeInTheDocument();
    expect(writeText).toHaveBeenCalledWith(tudor.link);
    fireEvent.click(screen.getByRole("button", { name: `Copy ${tudor.name}'s promo code` }));
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(tudor.code));
  });

  it("checks a post: Checking… while it runs, then the report and Check again", async () => {
    let answer: (value: unknown) => void = () => {};
    post.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    render(<Page offer={won} />);
    const creator = row(tudor.name);
    await userEvent.type(creator.getByRole("textbox"), report.url);
    await userEvent.click(creator.getByRole("button", { name: "Check post" }));
    expect(post).toHaveBeenCalledWith("/api/proof", {
      body: { offer_id: won.id, creator_id: tudor.creator_id, url: report.url },
      signal: expect.any(AbortSignal),
    });
    const busy = creator.getByRole("button", { name: "Checking…" });
    expect(busy).toBeDisabled();
    answer(ok(report));
    expect(await creator.findByRole("button", { name: "Check again" })).toBeEnabled();
    const shown = within(creator.getByRole("region", { name: "Proof report" }));
    expect(shown.getByText("Actual CPM").closest("div")).toHaveTextContent("€12.50");
    expect(post).toHaveBeenCalledTimes(1);
  });

  it.each([
    [409, "Set the deal to Won first", "Set the deal to Won first"],
    [422, "This post is not on Tudor Pavel (mock)'s channel", "This post is not on Tudor Pavel (mock)'s channel"],
    [502, "YouTube quota", "The platform did not answer. Try again."],
  ])("a %i reads as the rep's next step", async (status, detail, message) => {
    post.mockResolvedValue(failed(status, detail));
    render(<Page offer={won} />);
    const creator = row(tudor.name);
    await userEvent.type(creator.getByRole("textbox"), report.url);
    await userEvent.click(creator.getByRole("button", { name: "Check post" }));
    expect(await creator.findByRole("alert")).toHaveTextContent(message);
    expect(creator.getByRole("button", { name: "Check post" })).toBeEnabled();
  });

  it("a report already on the deal shows with its URL and Check again", () => {
    render(<Page offer={{ ...won, proofs: [report] }} />);
    const creator = row(tudor.name);
    expect(creator.getByRole("textbox")).toHaveValue(report.url);
    expect(creator.getByRole("button", { name: "Check again" })).toBeEnabled();
    expect(creator.getByRole("region", { name: "Proof report" })).toBeInTheDocument();
  });

  it("leaving the page aborts a check and ignores its answer (S4)", async () => {
    let answer: (value: unknown) => void = () => {};
    let signal: AbortSignal | undefined;
    post.mockImplementation((_path: string, options: { signal: AbortSignal }) => {
      signal = options.signal;
      return new Promise((resolve) => (answer = resolve));
    });
    const onOffer = vi.fn();
    const { unmount } = render(<ResultsSection offer={won} onOffer={onOffer} />);
    const creator = row(tudor.name);
    await userEvent.type(creator.getByRole("textbox"), report.url);
    await userEvent.click(creator.getByRole("button", { name: "Check post" }));
    unmount();
    expect(signal?.aborted).toBe(true);
    answer(ok(report));
    await Promise.resolve();
    expect(onOffer).not.toHaveBeenCalled();
  });

  it("leaving the page aborts the landing page save and ignores its answer (S4)", async () => {
    let answer: (value: unknown) => void = () => {};
    let signal: AbortSignal | undefined;
    patch.mockImplementation((_path: string, options: { signal: AbortSignal }) => {
      signal = options.signal;
      return new Promise((resolve) => (answer = resolve));
    });
    const onOffer = vi.fn();
    const { unmount } = render(<ResultsSection offer={noLanding} onOffer={onOffer} />);
    await userEvent.type(screen.getByRole("textbox", { name: "Landing page" }), "https://x.ro/p");
    await userEvent.click(screen.getByRole("button", { name: "Save landing page" }));
    unmount();
    expect(signal?.aborted).toBe(true);
    answer(ok(won));
    await Promise.resolve();
    expect(onOffer).not.toHaveBeenCalled();
  });
});
