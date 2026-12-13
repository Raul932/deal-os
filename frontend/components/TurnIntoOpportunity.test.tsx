import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import opportunities from "../../contracts/mocks/analyze_url_opportunities.json";

const post = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: { POST: (...args: unknown[]) => post(...args) },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));

import { TurnIntoOpportunity } from "./TurnIntoOpportunity";

afterEach(() => vi.clearAllMocks());

const button = () => screen.getByRole("button", { name: /Turn into opportunity|Finding opportunities/ });

describe("TurnIntoOpportunity", () => {
  it("posts to the analysis route and shows Radar's cards with a Build button", async () => {
    post.mockResolvedValue({ data: opportunities, response: new Response(null, { status: 200 }) });
    render(<TurnIntoOpportunity analysisId={7} />);
    await userEvent.click(button());
    expect(post).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0]![0]).toBe("/api/analyze-url/{analysis_id}/opportunities");
    expect(post.mock.calls[0]![1]).toMatchObject({ params: { path: { analysis_id: 7 } } });
    expect(await screen.findByRole("heading", { name: "Monster Energy" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Red Bull" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /Build/ })).toHaveLength(2);
    expect(screen.getByRole("link", { name: /Open in Market Radar/ })).toHaveAttribute("href", "/radar");
    expect(screen.queryByRole("button", { name: /Turn into opportunity/ })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Opportunities" })).toHaveFocus();
  });

  it("disables while it works and ignores a double click", async () => {
    post.mockReturnValue(new Promise(() => {}));
    render(<TurnIntoOpportunity analysisId={7} />);
    await userEvent.dblClick(button());
    expect(post).toHaveBeenCalledTimes(1);
    expect(button()).toBeDisabled();
    expect(button()).toHaveAccessibleName("Finding opportunities…");
  });

  it("shows the API message and lets the rep retry", async () => {
    post.mockResolvedValue({
      error: { detail: "Analyze the link again: this analysis did not record who posted it" },
      response: new Response(null, { status: 409 }),
    });
    render(<TurnIntoOpportunity analysisId={7} />);
    await userEvent.click(button());
    expect(await screen.findByRole("alert")).toHaveTextContent("Analyze the link again");
    expect(button()).toBeEnabled();
  });

  it("says so when no opportunity comes back", async () => {
    post.mockResolvedValue({ data: [], response: new Response(null, { status: 200 }) });
    render(<TurnIntoOpportunity analysisId={7} />);
    await userEvent.click(button());
    expect(await screen.findByText("No opportunity found for this post.")).toBeInTheDocument();
  });
});
