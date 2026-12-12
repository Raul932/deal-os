import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { PricingRulesView } from "@/lib/pricing-rules";
import { LoadError } from "../LoadError";
import { PricingRules } from "./PricingRules";

/** The organization's default price multipliers from `GET /api/pricing-rules`. */
export async function PricingRulesSection() {
  await io();
  let rules: PricingRulesView;
  try {
    rules = await unwrap(serverApi.GET("/api/pricing-rules"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return <PricingRules initial={rules} />;
}
