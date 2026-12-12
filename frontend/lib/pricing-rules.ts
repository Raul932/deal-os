/**
 * The organization's default price multipliers, as Setup edits them. No price is computed
 * here: the backend applies the saved rules to every creator.
 */
import { FACTOR_ERROR, MAX_FACTOR, readNumber } from "./creator-pricing";
import type { components } from "./types";

export type PricingRules = components["schemas"]["PricingRules"];
export type PricingRulesView = components["schemas"]["PricingRulesView"];

export const MIN_FACTOR = 0.01;

/** What the user typed. `rows` are the categories with their own default. */
export interface RulesDraft {
  rows: { category: string; value: string }[];
  other: string;
  partner: string;
}

/** The saved rules as a draft, the rows in the shared categories' order. */
export function rulesDraft(rules: PricingRulesView): RulesDraft {
  const factors = rules.category_factors;
  const ordered = rules.categories.filter((c) => c in factors);
  const unknown = Object.keys(factors).filter((c) => !rules.categories.includes(c));
  return {
    rows: [...ordered, ...unknown].map((category) => ({ category, value: String(factors[category]) })),
    other: String(rules.other_factor),
    partner: String(rules.partner_factor),
  };
}

/** A multiplier as typed: a number from 0.01 to 10. */
export function validFactor(text: string): boolean {
  const n = readNumber(text);
  return n !== null && n >= MIN_FACTOR && n <= MAX_FACTOR;
}

/** "Multipliers go from 0.01 to 10." for any value that is empty, not a number or out of range. */
export function rulesError(d: RulesDraft): string | null {
  const values = [...d.rows.map((r) => r.value), d.other, d.partner];
  return values.every(validFactor) ? null : FACTOR_ERROR;
}

/** Call only when `rulesError(d)` is null. */
export function toRulesBody(d: RulesDraft): PricingRules {
  return {
    other_factor: readNumber(d.other) as number,
    partner_factor: readNumber(d.partner) as number,
    category_factors: Object.fromEntries(d.rows.map((r) => [r.category, readNumber(r.value) as number])),
  };
}
