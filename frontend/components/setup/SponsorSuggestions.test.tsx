import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import suggestions from "../../../contracts/mocks/catalog_suggestions.json";

const get = vi.fn();
vi.mock("@/lib/api.server", () => ({ serverApi: { GET: (...args: unknown[]) => get(...args) } }));
vi.mock("next/cache", () => ({ io: async () => {} }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

import { SponsorSuggestions } from "./SponsorSuggestions";

const ok = (data: unknown) => ({ data, response: { ok: true, status: 200 } });
const fail = (status: number) => ({ error: { detail: "boom" }, response: { ok: false, status } });

function serve(list: unknown, categories: unknown = ["beauty", "fashion"]) {
  get.mockImplementation((path: string) => Promise.resolve(path === "/api/categories" ? categories : list));
}

afterEach(() => vi.clearAllMocks());

describe("SponsorSuggestions", () => {
  it("shows the Radar-linked suggestions first and the rest behind a disclosure", async () => {
    serve(ok(suggestions), ok(["beauty", "fashion"]));
    render(await SponsorSuggestions());
    expect(get).toHaveBeenCalledWith("/api/sponsors/suggestions");
    expect(screen.getByRole("heading", { name: "Suggested sponsors 3" })).toBeInTheDocument();
    const [linked] = screen.getAllByRole("list");
    const rows = within(linked).getAllByRole("listitem");
    expect(rows.map((r) => within(r).getByText(/^(Smile Provide|Feetz & Co)$/).textContent)).toEqual([
      "Smile Provide",
      "Feetz & Co",
    ]);
    expect(within(rows[0]).getByText("Radar campaign @getsmileprovide")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Chrome research")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Model suggestion")).toBeInTheDocument();
    expect(within(rows[1]).getByText("No category")).toBeInTheDocument();
    expect(screen.getByText("Show 1 more")).toBeInTheDocument();
  });

  it("renders nothing when no suggestion waits", async () => {
    serve(ok([]), ok([]));
    const { container } = render((await SponsorSuggestions()) ?? <></>);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows a load error", async () => {
    serve(fail(500), ok([]));
    render(await SponsorSuggestions());
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
