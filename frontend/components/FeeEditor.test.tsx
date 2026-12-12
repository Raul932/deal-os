import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FeeEditor } from "./FeeEditor";

function setup() {
  const onChange = vi.fn();
  render(<FeeEditor label="Base fee for Sorina" valueEur={10_000} runFeeEur={10_000} onChange={onChange} onReset={vi.fn()} />);
  const input = screen.getByRole("spinbutton", { name: "Base fee for Sorina" });
  return { input, onChange };
}

describe("FeeEditor", () => {
  it("reports a fee above 0 up to the backend's 1,000,000", () => {
    const { input, onChange } = setup();
    fireEvent.change(input, { target: { value: "1000000" } });
    expect(onChange).toHaveBeenLastCalledWith(1_000_000);
    fireEvent.change(input, { target: { value: "0.01" } });
    expect(onChange).toHaveBeenLastCalledWith(0.01);
  });

  it("never reports a fee the backend would refuse", () => {
    const { input, onChange } = setup();
    for (const value of ["0", "-5", "1000001", ""]) fireEvent.change(input, { target: { value } });
    expect(onChange).not.toHaveBeenCalled();
  });
});
