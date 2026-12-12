import { Activity } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import raw from "../../contracts/mocks/vault_overview.json";
import type { VaultOverview } from "@/lib/vault";

const get = vi.fn();
const post = vi.fn();
const refresh = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    GET: (...args: unknown[]) => get(...args),
    POST: (...args: unknown[]) => post(...args),
  },
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

import { PreviewPanel } from "./PreviewPanel";

const { slots } = raw as VaultOverview;
// Slot 7: soft drinks, published, with a Pepsi hero preview.
const withPepsi = slots.find((s) => s.id === 7)!;
const bare = { ...withPepsi, previews: [] };

const ok = (data: unknown, status = 200) => Promise.resolve({ data, response: new Response(null, { status }) });
const failed = (status: number, detail: string) =>
  Promise.resolve({ error: { detail }, response: new Response(null, { status }) });

/** `GET /api/packshots/check` answering `hasImage` for every brand asked. */
function checks(hasImage: boolean) {
  get.mockImplementation((_path: string, init: { params: { query: { brand: string[] } } }) =>
    ok(init.params.query.brand.map((brand) => ({ brand, has_image: hasImage }))),
  );
}

const subtlePepsi = {
  slot_id: 7,
  brand: "Pepsi",
  variant: "subtle" as const,
  image_url: "http://localhost:8000/media/previews/slot-7-pepsi-subtle.png",
};

afterEach(() => vi.clearAllMocks());

describe("PreviewPanel", () => {
  it("shows the preview already made for the brand and variant, with no request", () => {
    render(<PreviewPanel slot={withPepsi} brands={["Pepsi", "Coca-Cola"]} />);
    const image = screen.getByRole("img", { name: "Pepsi hero concept preview" });
    expect(image).toHaveAttribute("src", withPepsi.previews[0]!.image_url);
    expect(screen.getAllByText("Concept preview")).toHaveLength(2); // the heading and the mark
    expect(screen.getByRole("button", { name: "Hero" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("button", { name: "Generate preview" })).not.toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });

  it("opens on the newest preview, listing its brand", () => {
    const subtle = { ...withPepsi, previews: [withPepsi.previews[0]!, { ...subtlePepsi }] };
    render(<PreviewPanel slot={subtle} brands={["Coca-Cola"]} />);
    const brand = screen.getByRole("combobox", { name: "Brand for the preview" });
    expect(within(brand).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Coca-Cola",
      "Pepsi",
      "Other brand…",
    ]);
    expect(brand).toHaveValue("Pepsi");
    expect(screen.getByRole("button", { name: "Subtle" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("img", { name: "Pepsi subtle concept preview" })).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  });

  it("generates the chosen variant: a spinner while it runs, then the image", async () => {
    let answer!: (value: unknown) => void;
    post.mockReturnValueOnce(
      new Promise((resolve) => {
        answer = resolve;
      }),
    );
    render(<PreviewPanel slot={withPepsi} brands={["Pepsi"]} />);
    await userEvent.click(screen.getByRole("button", { name: "Subtle" }));
    expect(screen.getByText("No preview for Pepsi yet")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Generate preview" }));
    expect(post).toHaveBeenCalledWith("/api/slots/{slot_id}/preview", {
      params: { path: { slot_id: 7 } },
      body: { brand: "Pepsi", variant: "subtle" },
      signal: expect.any(AbortSignal),
    });
    expect(screen.getByRole("status")).toHaveTextContent("Making the image…");

    answer({ data: subtlePepsi, response: new Response(null, { status: 200 }) });
    expect(await screen.findByRole("img", { name: "Pepsi subtle concept preview" })).toHaveAttribute(
      "src",
      subtlePepsi.image_url,
    );
    expect(refresh).toHaveBeenCalledOnce();
    expect(get).not.toHaveBeenCalled(); // Pepsi has a preview, so it has a product image
  });

  it("shows the backend's message when the image model fails and keeps what was there", async () => {
    post.mockReturnValueOnce(failed(502, "Gemini image: rate limit, try again in a minute"));
    render(<PreviewPanel slot={withPepsi} brands={["Pepsi"]} />);
    await userEvent.click(screen.getByRole("button", { name: "Subtle" }));
    await userEvent.click(screen.getByRole("button", { name: "Generate preview" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Gemini image: rate limit, try again in a minute");
    expect(screen.getByText("No preview for Pepsi yet")).toBeInTheDocument();
    expect(refresh).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Hero" }));
    expect(screen.getByRole("img", { name: "Pepsi hero concept preview" })).toBeInTheDocument();
  });

  it("offers a file picker instead of Generate for a brand with no product image", async () => {
    checks(false);
    render(<PreviewPanel slot={bare} brands={["Fanta"]} />);
    expect(await screen.findByText(/^Fanta has no product image yet\./)).toBeInTheDocument();
    expect(get).toHaveBeenCalledWith("/api/packshots/check", {
      params: { query: { brand: ["Fanta"] } },
      signal: expect.any(AbortSignal),
    });
    expect(screen.getByRole("button", { name: "Choose image" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generate preview" })).not.toBeInTheDocument();
  });

  it("shows Generate once a product image is uploaded", async () => {
    checks(false);
    post.mockReturnValueOnce(ok({ brand: "Fanta", has_image: true }, 201));
    render(<PreviewPanel slot={bare} brands={["Fanta"]} />);
    const input = await screen.findByLabelText("Product image for Fanta");
    const file = new File([new Uint8Array([137, 80, 78, 71])], "fanta.png", { type: "image/png" });
    await userEvent.upload(input, file);

    expect(post).toHaveBeenCalledOnce();
    const [path, init] = post.mock.calls[0] as [string, { bodySerializer(): FormData }];
    expect(path).toBe("/api/packshots");
    const form = init.bodySerializer();
    expect(form.get("brand")).toBe("Fanta");
    expect(form.get("file")).toBeInstanceOf(File);
    expect(await screen.findByRole("status")).toHaveTextContent("Product image added for Fanta.");
    expect(screen.getByRole("button", { name: "Generate preview" })).toBeEnabled();
    expect(screen.queryByText(/has no product image yet/)).not.toBeInTheDocument();
  });

  it("refuses a file that is not an image or is over 5 MB without sending it", async () => {
    checks(false);
    const user = userEvent.setup({ applyAccept: false });
    render(<PreviewPanel slot={bare} brands={["Fanta"]} />);
    const input = await screen.findByLabelText("Product image for Fanta");

    await user.upload(input, new File(["brand,category"], "sponsors.csv", { type: "text/csv" }));
    expect(screen.getByRole("alert")).toHaveTextContent("The file is not an image.");

    const big = new File([new Uint8Array(5 * 1024 * 1024 + 1)], "big.png", { type: "image/png" });
    await user.upload(input, big);
    expect(screen.getByRole("alert")).toHaveTextContent("The image is over 5 MB.");
    expect(post).not.toHaveBeenCalled();
  });

  it("shows the backend's refusal of an upload", async () => {
    checks(false);
    post.mockReturnValueOnce(failed(422, "The file is not an image"));
    render(<PreviewPanel slot={bare} brands={["Fanta"]} />);
    const input = await screen.findByLabelText("Product image for Fanta");
    await userEvent.upload(input, new File(["x"], "fake.png", { type: "image/png" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The file is not an image");
    expect(screen.queryByRole("button", { name: "Generate preview" })).not.toBeInTheDocument();
  });

  it("checks a brand typed under Other brand", async () => {
    checks(true);
    render(<PreviewPanel slot={bare} brands={[]} />);
    expect(screen.getByText("Type a brand to make its preview.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate preview" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Brand name"), "Tazz");
    await waitFor(() =>
      expect(get).toHaveBeenCalledWith("/api/packshots/check", {
        params: { query: { brand: ["Tazz"] } },
        signal: expect.any(AbortSignal),
      }),
    );
    expect(screen.getByText("No preview for Tazz yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate preview" })).toBeEnabled();
  });

  it("renders nothing for an internal, unsafe or rejected slot", () => {
    const { container, rerender } = render(<PreviewPanel slot={{ ...bare, is_internal: true }} brands={["Pepsi"]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<PreviewPanel slot={{ ...bare, safety_flag: true }} brands={["Pepsi"]} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<PreviewPanel slot={{ ...bare, status: "rejected" }} brands={["Pepsi"]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("is not left busy when the page is hidden mid-generate and shown again (Activity)", async () => {
    let signal: AbortSignal | undefined;
    post.mockImplementationOnce((_path: string, init: { signal: AbortSignal }) => {
      signal = init.signal;
      return new Promise(() => {});
    });
    const view = (mode: "visible" | "hidden") => (
      <Activity mode={mode}>
        <PreviewPanel slot={bare} brands={["Pepsi"]} />
      </Activity>
    );
    const { rerender } = render(view("visible"));
    await userEvent.click(screen.getByRole("button", { name: "Generate preview" }));
    expect(screen.getByRole("status")).toHaveTextContent("Making the image…");
    expect(screen.getByRole("button", { name: "Subtle" })).toBeDisabled();

    rerender(view("hidden"));
    expect(signal?.aborted).toBe(true);
    rerender(view("visible"));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate preview" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Subtle" })).toBeEnabled();
  });
});
