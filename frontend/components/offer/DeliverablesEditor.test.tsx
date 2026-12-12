import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { PackageCreator, Quantities } from "@/lib/deliverables";
import { DeliverablesEditor } from "./DeliverablesEditor";

const CREATOR: PackageCreator & { name: string } = {
  name: "Tudor",
  formats: [
    { format: "youtube_integration", share: 1, max_quantity: 10 },
    { format: "youtube_dedicated", share: 2, max_quantity: 10 },
    { format: "youtube_short", share: 0.25, max_quantity: 10 },
  ],
  deliverables: [{ format: "youtube_integration", quantity: 1 }],
};

function editor(quantities: Quantities, creator = CREATOR) {
  const onQuantity = vi.fn();
  render(<DeliverablesEditor creator={creator} quantities={quantities} priceEur={3500} onQuantity={onQuantity} />);
  return { onQuantity };
}

describe("DeliverablesEditor", () => {
  it("shows the main format at full price, with no − on the last deliverable", () => {
    editor({ youtube_integration: 1 });
    const group = within(screen.getByRole("group", { name: "Deliverables for Tudor" }));
    expect(group.getByText("YouTube integration")).toBeInTheDocument();
    expect(group.getByText("main format · full price")).toBeInTheDocument();
    expect(group.getByRole("button", { name: "One less YouTube integration" })).toBeDisabled();
    expect(group.getByRole("button", { name: "One more YouTube integration" })).toBeEnabled();
    // One line costs the card's price: no line total repeats it.
    expect(group.queryByText("€3,500.00")).toBeNull();
  });

  it("the buttons report the next quantity", async () => {
    const { onQuantity } = editor({ youtube_integration: 1, youtube_short: 2 });
    await userEvent.click(screen.getByRole("button", { name: "One more YouTube Short" }));
    expect(onQuantity).toHaveBeenLastCalledWith("youtube_short", 3);
    await userEvent.click(screen.getByRole("button", { name: "One less YouTube Short" }));
    expect(onQuantity).toHaveBeenLastCalledWith("youtube_short", 1);
    await userEvent.click(screen.getByRole("button", { name: "One less YouTube integration" }));
    expect(onQuantity).toHaveBeenLastCalledWith("youtube_integration", 0);
  });

  it("shows each line's share and total with more than one line", () => {
    editor({ youtube_integration: 1, youtube_short: 2 });
    expect(screen.getByText("× 0.25 of the price each")).toBeInTheDocument();
    expect(screen.getByText("€3,500.00")).toBeInTheDocument();
    expect(screen.getByText("€1,750.00")).toBeInTheDocument(); // 2 × €875.00
    expect(screen.getByLabelText("YouTube Short quantity")).toHaveTextContent("2");
  });

  it("stops + at ten", () => {
    editor({ youtube_integration: 1, youtube_short: 10 });
    expect(screen.getByRole("button", { name: "One more YouTube Short" })).toBeDisabled();
  });

  it("stops + at the format's max_quantity from the config", () => {
    const capped = {
      ...CREATOR,
      formats: CREATOR.formats?.map((f) => ({ ...f, max_quantity: 3 })),
    };
    editor({ youtube_integration: 1, youtube_short: 3 }, capped);
    expect(screen.getByRole("button", { name: "One more YouTube Short" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "One more YouTube integration" })).toBeEnabled();
  });

  it("adds a format from the select", async () => {
    const { onQuantity } = editor({ youtube_integration: 1 });
    const add = screen.getByRole("combobox", { name: "Add a deliverable" });
    expect(within(add).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Add a deliverable",
      "Dedicated YouTube video · × 2",
      "YouTube Short · × 0.25",
    ]);
    await userEvent.selectOptions(add, "youtube_short");
    expect(onQuantity).toHaveBeenCalledWith("youtube_short", 1);
  });

  it("renders nothing for a creator with no formats", () => {
    const { container } = render(
      <DeliverablesEditor
        creator={{ name: "Old", formats: [], deliverables: [] }}
        quantities={{}}
        priceEur={3500}
        onQuantity={vi.fn()}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
