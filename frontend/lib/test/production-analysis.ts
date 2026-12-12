import raw from "../../../contracts/mocks/production_analysis.json";
import type { ProductionAnalysis } from "../production";

/**
 * The shared mock (`contracts/mocks/production_analysis.json`) as a `ProductionAnalysis`.
 * The JSON import widens the literal unions (`type_source`, `run.status`, ...) to `string`,
 * so a plain cast fails to compile; the one cast through `unknown` lives here, with a check
 * that the file still looks like an analysis, so the tests don't each repeat it.
 */
export function productionAnalysisFixture(): ProductionAnalysis {
  const data: unknown = raw;
  const candidate = data as Partial<ProductionAnalysis> | null;
  if (!candidate || !candidate.production || !Array.isArray(candidate.slots)) {
    throw new Error("contracts/mocks/production_analysis.json is not a ProductionAnalysis");
  }
  return data as ProductionAnalysis;
}

export const productionAnalysis: ProductionAnalysis = productionAnalysisFixture();
