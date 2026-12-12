import { offerTotalCents, toCents } from "./pricing";
import type { components } from "./types";

export type ProductionAnalysis = components["schemas"]["ProductionAnalysis"];
export type Slot = components["schemas"]["Slot"];
export type SceneAnalysis = components["schemas"]["SceneAnalysis"];
export type SceneRewrite = components["schemas"]["SceneRewrite"];

/** Statuses at which a sponsor slot's money counts as covering the budget. */
export const COVERED_STATUSES: ReadonlySet<Slot["status"]> = new Set([
  "approved",
  "published",
  "reserved",
  "sold",
]);

/** A sponsor slot that counts in the Budget Recovery Bar. Internal slots never do. */
export function isCovered(slot: Slot): boolean {
  return !slot.is_internal && COVERED_STATUSES.has(slot.status);
}

export interface BudgetFigures {
  budgetCents: number;
  coveredCents: number;
  slots: number;
  /** Whole percent of the budget covered; may pass 100. */
  percent: number;
  /** `percent` capped at 100, for the bar's width. */
  barPercent: number;
}

/** The bar's figures from backend values: an exact cents sum, no other arithmetic on money. */
export function budgetFigures(budgetEur: number, coveredValuesEur: readonly number[]): BudgetFigures {
  const budgetCents = toCents(budgetEur);
  const coveredCents = offerTotalCents(coveredValuesEur);
  const percent = budgetCents > 0 ? Math.round((coveredCents / budgetCents) * 100) : 0;
  return {
    budgetCents,
    coveredCents,
    slots: coveredValuesEur.length,
    percent,
    barPercent: Math.min(percent, 100),
  };
}

const EUR_WHOLE = new Intl.NumberFormat("en-IE", {
  style: "currency",
  currency: "EUR",
  maximumFractionDigits: 0,
});
const EUR_CENTS = new Intl.NumberFormat("en-IE", {
  style: "currency",
  currency: "EUR",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Euros without ".00" when the amount is whole; display only. */
export function formatEurWhole(cents: number): string {
  return cents % 100 === 0 ? EUR_WHOLE.format(cents / 100) : EUR_CENTS.format(cents / 100);
}

export function budgetSentence(f: BudgetFigures): string {
  const noun = f.slots === 1 ? "approved slot" : "approved slots";
  return `Budget ${formatEurWhole(f.budgetCents)} → ${formatEurWhole(f.coveredCents)} covered by ${f.slots} ${noun} (${f.percent}%)`;
}

export function slotsByScene(slots: readonly Slot[]): Map<number, Slot[]> {
  const byScene = new Map<number, Slot[]>();
  for (const slot of slots) {
    const list = byScene.get(slot.scene_number);
    if (list) list.push(slot);
    else byScene.set(slot.scene_number, [slot]);
  }
  return byScene;
}

export type DiffToken = { text: string; changed: boolean };

/**
 * The rewritten line as tokens, words outside the word-level LCS with the original marked
 * `changed`. Whitespace tokens are kept (unchanged) so the tokens rejoin to the exact line.
 */
export function diffWords(original: string, rewritten: string): DiffToken[] {
  const a = original.split(/\s+/).filter(Boolean);
  const parts = rewritten.split(/(\s+)/).filter((p) => p !== "");
  const b = parts.filter((p) => !/^\s+$/.test(p));

  // lcs[i][j] = LCS length of a[i:] and b[j:].
  const lcs = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i]![j] = a[i] === b[j] ? lcs[i + 1]![j + 1]! + 1 : Math.max(lcs[i + 1]![j]!, lcs[i]![j + 1]!);
    }
  }
  const kept = new Set<number>();
  for (let i = 0, j = 0; i < a.length && j < b.length; ) {
    if (a[i] === b[j]) {
      kept.add(j);
      i++;
      j++;
    } else if (lcs[i + 1]![j]! >= lcs[i]![j + 1]!) i++;
    else j++;
  }

  let word = 0;
  return parts.map((text) => {
    if (/^\s+$/.test(text)) return { text, changed: false };
    return { text, changed: !kept.has(word++) };
  });
}
