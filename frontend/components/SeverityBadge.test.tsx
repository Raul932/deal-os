import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { SEVERITY_META, type Severity } from "@/lib/exposure";
import { MOCK_EXPOSURES } from "@/lib/exposure.mocks";
import { SeverityBadge } from "./SeverityBadge";

const bySeverity = (s: string) => MOCK_EXPOSURES.find((e) => e.severity === s)!;
const badge = (s: Severity) => <SeverityBadge exposure={bySeverity(s).exposure} severity={s} />;

describe("SeverityBadge", () => {
  it.each([
    ["hard_block", "hard"],
    ["soft_warning", "soft"],
    ["clean", "clean"],
    ["prior_partner", "clean"],
  ] as const)("renders %s with its label and %s tone", (severity, tone) => {
    render(badge(severity));
    const trigger = screen.getByRole("button", {
      name: new RegExp(SEVERITY_META[severity].label),
    });
    expect(trigger).toHaveAttribute("data-tone", tone);
  });

  it("shows a tooltip explaining the severity on hover", async () => {
    render(badge("hard_block"));
    await userEvent.hover(screen.getByRole("button", { name: /Hard Block/ }));
    expect(
      await screen.findByText(
        "Paid post for a competitor, still inside the cooldown",
      ),
    ).toBeInTheDocument();
  });

  it("opens the evidence for its exposure on click and returns focus on Escape", async () => {
    const { exposure } = bySeverity("soft_warning");
    render(badge("soft_warning"));
    const trigger = screen.getByRole("button", { name: /Soft Warning/ });
    await userEvent.click(trigger);
    expect(await screen.findByRole("dialog")).toHaveTextContent(exposure.brand);
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(trigger).toHaveFocus());
  });
});

describe("SeverityBadge preconnect", () => {
  it("warms up the YouTube connection on hover for a video exposure", async () => {
    document.head.innerHTML = "";
    render(badge("hard_block"));
    await userEvent.hover(screen.getByRole("button", { name: /Hard Block/ }));
    expect(
      document.head.querySelector('link[rel="preconnect"][href="https://www.youtube-nocookie.com"]'),
    ).not.toBeNull();
  });

  it("does not preconnect for an image exposure", async () => {
    document.head.innerHTML = "";
    render(badge("soft_warning"));
    await userEvent.hover(screen.getByRole("button", { name: /Soft Warning/ }));
    expect(document.head.querySelector('link[rel="preconnect"]')).toBeNull();
  });
});
