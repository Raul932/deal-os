import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { FocusCampaign } from "./FocusCampaign";

describe("FocusCampaign", () => {
  it("scrolls the target into view and focuses it", () => {
    const target = document.createElement("article");
    target.id = "campaign-7";
    target.tabIndex = -1;
    const scroll = vi.fn();
    target.scrollIntoView = scroll;
    document.body.append(target);
    render(<FocusCampaign targetId="campaign-7" />);
    expect(scroll).toHaveBeenCalledWith({ block: "start" });
    expect(document.activeElement).toBe(target);
    target.remove();
  });

  it("does nothing when the target is missing", () => {
    expect(() => render(<FocusCampaign targetId="campaign-404" />)).not.toThrow();
  });
});
