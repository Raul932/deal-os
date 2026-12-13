/**
 * The pricing editor's draft: what the user typed, before it is saved. No price is computed
 * here: every euro figure the editor shows comes from the backend's preview.
 */
import type { CreatorSummary } from "./creators";
import type { components } from "./types";

export type CreatorPricing = components["schemas"]["CreatorPricing"];
export type CategoryPrice = components["schemas"]["CategoryPrice"];
export type CreatorPricingDraft = components["schemas"]["CreatorPricingDraft"];
export type CreatorUpdate = components["schemas"]["CreatorUpdate"];

/** A category's rule. A category with no entry in `rules` uses the default. */
export type Rule = { kind: "own"; own: string } | { kind: "never" };
export type RuleKind = "default" | Rule["kind"];

export interface PricingDraft {
  mode: "premium" | "cpm";
  fee: string; // as typed
  cpm: string; // "" = the tier's CPM
  rules: Record<string, Rule>;
  extra: string[]; // rows added with "Add a category"
}

export const MAX_FEE_EUR = 1_000_000;
export const MAX_CPM_EUR = 1000;
export const MIN_FACTOR = 0.01;
export const MAX_FACTOR = 10;

export const FEE_ERROR = "Enter a base fee above 0.";
export const FEE_MAX_ERROR = "Enter a base fee up to €1,000,000.";
export const CPM_ERROR = "Enter a CPM above 0, or leave it empty for the tier's.";
export const CPM_MAX_ERROR = "Enter a CPM up to €1,000.";
export const FACTOR_ERROR = "Multipliers go from 0.01 to 10.";

/** A number as typed, or null: `""`, `"5,"` and `"abc"` are not numbers. */
export function readNumber(text: string): number | null {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  const n = Number(trimmed);
  return Number.isFinite(n) ? n : null;
}

function inRange(text: string, max: number, min = 0): boolean {
  const n = readNumber(text);
  return n !== null && n > 0 && n >= min && n <= max;
}

export function draftFromCreator(c: CreatorSummary): PricingDraft {
  const fee = c.base_fee_eur ?? null;
  const rules: Record<string, Rule> = {};
  for (const [category, factor] of Object.entries(c.category_factors ?? {})) {
    rules[category] = { kind: "own", own: String(factor) };
  }
  for (const category of c.refused_categories ?? []) rules[category] = { kind: "never" };
  return {
    // Every creator is priced from a base fee: the editor has no views × CPM mode.
    mode: "premium",
    fee: fee === null ? "" : String(fee),
    cpm: c.default_cpm_eur == null ? "" : String(c.default_cpm_eur),
    rules,
    extra: [],
  };
}

export function ruleKind(rule: Rule | undefined): RuleKind {
  return rule ? rule.kind : "default";
}

function sameRule(a: Rule | undefined, b: Rule | undefined): boolean {
  if (ruleKind(a) !== ruleKind(b)) return false;
  if (a?.kind === "own" && b?.kind === "own") return a.own.trim() === b.own.trim();
  return true;
}

/** Mode, fee, CPM and each category whose rule differs. Added rows never count. */
export function changeCount(saved: PricingDraft, draft: PricingDraft): number {
  let n = 0;
  if (saved.mode !== draft.mode) n += 1;
  if (saved.fee.trim() !== draft.fee.trim()) n += 1;
  if (saved.cpm.trim() !== draft.cpm.trim()) n += 1;
  const categories = new Set([...Object.keys(saved.rules), ...Object.keys(draft.rules)]);
  for (const category of categories) {
    if (!sameRule(saved.rules[category], draft.rules[category])) n += 1;
  }
  return n;
}

export function draftError(d: PricingDraft): string | null {
  if (d.mode === "premium") {
    const fee = readNumber(d.fee);
    if (fee === null || fee <= 0) return FEE_ERROR;
    if (fee > MAX_FEE_EUR) return FEE_MAX_ERROR;
  }
  if (d.cpm.trim() !== "") {
    const cpm = readNumber(d.cpm);
    if (cpm === null || cpm <= 0) return CPM_ERROR;
    if (cpm > MAX_CPM_EUR) return CPM_MAX_ERROR;
  }
  for (const rule of Object.values(d.rules)) {
    if (rule.kind === "own" && !inRange(rule.own, MAX_FACTOR, MIN_FACTOR)) return FACTOR_ERROR;
  }
  return null;
}

function rulesBody(d: PricingDraft): {
  refused_categories: string[];
  category_factors: Record<string, number>;
} {
  const refused: string[] = [];
  const factors: Record<string, number> = {};
  for (const [category, rule] of Object.entries(d.rules)) {
    if (rule.kind === "never") refused.push(category);
    else factors[category] = readNumber(rule.own) as number;
  }
  return { refused_categories: refused, category_factors: factors };
}

/** The fee to send: only a valid one, so a CPM creator with an emptied fee keeps the stored fee. */
function feeBody(d: PricingDraft): { base_fee_eur?: number } {
  return inRange(d.fee, MAX_FEE_EUR) ? { base_fee_eur: readNumber(d.fee) as number } : {};
}

/** Call only when `draftError(d)` is null. */
export function toPreviewBody(d: PricingDraft): CreatorPricingDraft {
  return {
    is_premium: d.mode === "premium",
    ...feeBody(d),
    default_cpm_eur: d.cpm.trim() === "" ? null : readNumber(d.cpm),
    ...rulesBody(d),
    extra_categories: d.extra,
  };
}

/** Call only when `draftError(d)` is null. An empty CPM clears the creator's own CPM. */
export function toUpdateBody(d: PricingDraft): CreatorUpdate {
  return {
    is_premium: d.mode === "premium",
    ...feeBody(d),
    default_cpm_eur: d.cpm.trim() === "" ? null : readNumber(d.cpm),
    ...rulesBody(d),
  };
}

/** `"energy_drinks"` → `"Energy drinks"`. */
export function categoryLabel(key: string): string {
  const words = key.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const WHOLE_EUR = new Intl.NumberFormat("en-IE", {
  style: "currency",
  currency: "EUR",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});

/** One line for a creator row: `"Base fee €25,000 · Betting × 5 · never spirits"`. */
export function pricingSummary(c: CreatorSummary): string {
  const fee = c.base_fee_eur ?? null;
  const parts = [
    fee !== null && fee > 0 ? `Base fee ${WHOLE_EUR.format(fee)}` : "No base fee yet",
  ];
  for (const [category, factor] of Object.entries(c.category_factors ?? {})) {
    parts.push(`${categoryLabel(category)} × ${factor}`);
  }
  for (const category of c.refused_categories ?? []) {
    parts.push(`never ${categoryLabel(category).toLowerCase()}`);
  }
  return parts.join(" · ");
}
