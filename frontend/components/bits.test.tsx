import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { Meter, PageHeader, Pill, Segmented } from "./bits";

describe("PageHeader", () => {
  it("shows the eyebrow, the title as the h1, the lede and the actions", () => {
    render(
      <PageHeader
        eyebrow="Inventory Vault"
        title="Everything the group can sell."
        lede="One sentence about the page."
        actions={<button type="button">Refresh</button>}
      />,
    );
    expect(screen.getByText("Inventory Vault")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Everything the group can sell." }),
    ).toBeInTheDocument();
    expect(screen.getByText("One sentence about the page.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
  });
});

describe("Segmented", () => {
  it("is a radiogroup named by its label that marks the value and reports a click", () => {
    const onChange = vi.fn();
    render(
      <Segmented
        label="Tier"
        value="a"
        onChange={onChange}
        options={[
          { value: "a", label: "A" },
          { value: "b", label: "B" },
        ]}
      />,
    );
    expect(screen.getByRole("radiogroup", { name: "Tier" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "A" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "B" })).toHaveAttribute("aria-checked", "false");
    fireEvent.click(screen.getByRole("radio", { name: "B" }));
    expect(onChange).toHaveBeenCalledWith("b");
  });
});

describe("Segmented keyboard", () => {
  function Harness() {
    const [v, setV] = useState("a");
    return (
      <Segmented
        label="Tier"
        value={v}
        onChange={setV}
        options={[
          { value: "a", label: "A" },
          { value: "b", label: "B" },
          { value: "c", label: "C" },
        ]}
      />
    );
  }

  it("is one tab stop and the arrow keys, Home and End move the choice", async () => {
    render(<Harness />);
    const radio = (n: string) => screen.getByRole("radio", { name: n });
    expect(radio("A")).toHaveAttribute("tabindex", "0");
    expect(radio("B")).toHaveAttribute("tabindex", "-1");
    radio("A").focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(radio("B")).toHaveAttribute("aria-checked", "true");
    expect(radio("B")).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(radio("C")).toHaveAttribute("aria-checked", "true");
    await userEvent.keyboard("{ArrowRight}");
    expect(radio("A")).toHaveAttribute("aria-checked", "true");
    await userEvent.keyboard("{ArrowLeft}");
    expect(radio("C")).toHaveAttribute("aria-checked", "true");
    await userEvent.keyboard("{Home}");
    expect(radio("A")).toHaveAttribute("aria-checked", "true");
    await userEvent.keyboard("{End}");
    expect(radio("C")).toHaveAttribute("aria-checked", "true");
  });
});

describe("Meter", () => {
  it("clamps the fill to 0–100%", () => {
    const { container, rerender } = render(<Meter value={140} />);
    const fill = () => container.firstElementChild?.firstElementChild as HTMLElement;
    expect(fill().style.width).toBe("100%");
    rerender(<Meter value={-5} />);
    expect(fill().style.width).toBe("0%");
  });
});

describe("Pill", () => {
  it("takes the block tone's colour", () => {
    render(<Pill tone="block">Blocked</Pill>);
    expect(screen.getByText("Blocked")).toHaveClass("text-[var(--pill-block,var(--severity-hard))]");
  });
});
