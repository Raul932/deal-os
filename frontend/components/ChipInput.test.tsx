import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { countryCode } from "@/lib/brief-form";
import { ChipInput } from "./ChipInput";

function setup(props: Partial<Parameters<typeof ChipInput>[0]> = {}) {
  const onChange = vi.fn();
  render(<ChipInput label="Competitors" values={["Coca-Cola"]} onChange={onChange} {...props} />);
  return { onChange, input: screen.getByRole("textbox", { name: "Add to Competitors" }) };
}

describe("ChipInput", () => {
  it("adds a chip on Enter and clears the field", async () => {
    const { onChange, input } = setup();
    await userEvent.type(input, "Bolt Food{Enter}");
    expect(onChange).toHaveBeenCalledWith(["Coca-Cola", "Bolt Food"]);
    expect(input).toHaveValue("");
  });

  it("adds a chip on comma", async () => {
    const { onChange, input } = setup();
    await userEvent.type(input, "Fanta,");
    expect(onChange).toHaveBeenCalledWith(["Coca-Cola", "Fanta"]);
  });

  it("removes a chip with its button", async () => {
    const { onChange } = setup();
    await userEvent.click(screen.getByRole("button", { name: "Remove Coca-Cola" }));
    expect(onChange).toHaveBeenCalledWith([]);
  });

  it("rejects a value the normalizer refuses and says why", async () => {
    const { onChange, input } = setup({ values: [], normalize: countryCode, invalidHint: "Use a two-letter code" });
    await userEvent.type(input, "ROU{Enter}");
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByText("Use a two-letter code")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, "ro{Enter}");
    expect(onChange).toHaveBeenCalledWith(["RO"]);
  });

  it("does not remove a chip on Backspace in an empty field", async () => {
    const { onChange, input } = setup();
    await userEvent.type(input, "{Backspace}");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("disables the field and the remove buttons", () => {
    const { input } = setup({ disabled: true });
    expect(input).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove Coca-Cola" })).toBeDisabled();
  });
});
