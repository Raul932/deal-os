import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { cpmRange, feeRange } from "@/lib/pricing";
import { PriceSlider } from "./PriceSlider";

function setup(valueEur: number, offerCpmEur = 10) {
  const onChange = vi.fn();
  const onReset = vi.fn();
  render(
    <PriceSlider
      label="CPM for Tudor Pavel"
      unit="CPM"
      valueEur={valueEur}
      offerValueEur={offerCpmEur}
      range={cpmRange(offerCpmEur)}
      onChange={onChange}
      onReset={onReset}
    />,
  );
  return { onChange, onReset };
}

function setupFee(valueEur: number, offerFeeEur = 4000) {
  const onChange = vi.fn();
  const onReset = vi.fn();
  render(
    <PriceSlider
      label="Fee for Majii"
      unit="Fee"
      valueEur={valueEur}
      offerValueEur={offerFeeEur}
      range={feeRange(offerFeeEur)}
      onChange={onChange}
      onReset={onReset}
    />,
  );
  return { onChange, onReset };
}

describe("PriceSlider", () => {
  it("is a labelled range on the €0.50 grid", () => {
    setup(10);
    const slider = screen.getByRole("slider", { name: "CPM for Tudor Pavel" });
    expect(slider).toHaveAttribute("min", "5");
    expect(slider).toHaveAttribute("max", "20");
    expect(slider).toHaveAttribute("step", "0.5");
    expect(slider).toHaveValue("10");
    expect(screen.getByText("€10.00 CPM")).toBeInTheDocument();
  });

  it("reports a change as a number", () => {
    const { onChange } = setup(10);
    fireEvent.change(screen.getByRole("slider"), { target: { value: "10.5" } });
    expect(onChange).toHaveBeenCalledWith(10.5);
  });

  it("shows Reset only when edited", async () => {
    setup(10);
    expect(screen.queryByRole("button", { name: "Reset CPM" })).toBeNull();
  });

  it("Reset calls onReset", async () => {
    const { onReset } = setup(12);
    await userEvent.click(screen.getByRole("button", { name: "Reset CPM" }));
    expect(onReset).toHaveBeenCalledOnce();
  });

  it("keeps an off-grid own CPM", () => {
    const { onChange } = setup(12.25, 12.25);
    expect(screen.getByText("€12.25 CPM")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset CPM" })).toBeNull();
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe("PriceSlider as a fee", () => {
  it("moves the fee on a €100 grid from 50% to 200%", () => {
    setupFee(4000);
    const slider = screen.getByRole("slider", { name: "Fee for Majii" });
    expect(slider).toHaveAttribute("min", "2000");
    expect(slider).toHaveAttribute("max", "8000");
    expect(slider).toHaveAttribute("step", "100");
    expect(screen.getByText("Fee €4,000.00")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reset fee" })).toBeNull();
  });

  it("reports the fee and resets it", async () => {
    const { onChange, onReset } = setupFee(5000);
    fireEvent.change(screen.getByRole("slider"), { target: { value: "5100" } });
    expect(onChange).toHaveBeenCalledWith(5100);
    await userEvent.click(screen.getByRole("button", { name: "Reset fee" }));
    expect(onReset).toHaveBeenCalledOnce();
  });
});
