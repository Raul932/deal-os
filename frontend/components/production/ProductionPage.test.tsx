import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));
vi.mock("./ProductionResults", () => ({ ProductionResults: () => null }));

import { ProductionPage } from "./ProductionPage";
import { ProductionResults } from "./ProductionResults";

describe("ProductionPage", () => {
  it("calls notFound for a bad ID", async () => {
    await expect(ProductionPage({ params: Promise.resolve({ id: "abc" }) })).rejects.toThrow("NEXT_NOT_FOUND");
    await expect(ProductionPage({ params: Promise.resolve({ id: "0" }) })).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("renders the results for a numeric ID", async () => {
    const element = await ProductionPage({ params: Promise.resolve({ id: "42" }) });
    expect(element.type).toBe(ProductionResults);
    expect(element.props).toEqual({ productionId: 42 });
  });
});
