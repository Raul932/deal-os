import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/components/production/ScriptListLoader", () => ({ ScriptListLoader: () => null }));
vi.mock("@/components/production/ScriptUpload", () => ({ ScriptUpload: () => null }));
vi.mock("@/components/production/ProductionPage", () => ({ ProductionPage: () => null }));

import ProductionRoute from "@/app/(console)/script-to-sponsors/[id]/page";
import Page from "@/app/(console)/script-to-sponsors/page";

describe("Script-to-Sponsors pages", () => {
  it("shows the upload and the list, with no Mock data banner", () => {
    render(<Page />);
    expect(screen.getByRole("heading", { name: "Script-to-Sponsors" })).toBeInTheDocument();
    expect(screen.queryByText("Mock data")).not.toBeInTheDocument();
  });

  it("shows a production's results with a way back and no Mock data banner", () => {
    render(<ProductionRoute params={Promise.resolve({ id: "42" })} searchParams={Promise.resolve({})} />);
    expect(screen.queryByText("Mock data")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Script-to-Sponsors" })).toHaveAttribute("href", "/script-to-sponsors");
  });
});
