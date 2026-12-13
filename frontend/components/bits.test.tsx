import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Meter, PageContainer, PageHeader, Pill, Segmented } from "./bits";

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

  it("lights no option when the value is null, and a click still picks one", () => {
    const onChange = vi.fn();
    render(
      <Segmented<"a" | "b">
        label="Stage"
        value={null}
        onChange={onChange}
        options={[
          { value: "a", label: "A" },
          { value: "b", label: "B" },
        ]}
      />,
    );
    for (const radio of screen.getAllByRole("radio")) {
      expect(radio).toHaveAttribute("aria-checked", "false");
    }
    fireEvent.click(screen.getByRole("radio", { name: "A" }));
    expect(onChange).toHaveBeenCalledWith("a");
  });
});

describe("PageContainer", () => {
  it("adds its className after the column classes", () => {
    const { container } = render(
      <PageContainer size="6xl" className="gap-10">
        <p>x</p>
      </PageContainer>,
    );
    expect(container.firstElementChild).toHaveClass("max-w-6xl", "gap-10");
    expect(container.firstElementChild).not.toHaveClass("gap-8");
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
    expect(screen.getByText("Blocked")).toHaveClass("text-block");
  });
});
