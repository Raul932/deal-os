import { toCents } from "./pricing";
import type { components } from "./types";

export type ProductionAnalysis = components["schemas"]["ProductionAnalysis"];
export type Slot = components["schemas"]["Slot"];
export type SceneAnalysis = components["schemas"]["SceneAnalysis"];
export type SceneRewrite = components["schemas"]["SceneRewrite"];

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

export const LEVEL_LABEL: Record<NonNullable<Slot["integration_level"]>, string> = {
  subtle: "Subtle",
  prop: "Prop",
  hero: "Hero",
};

export const STATUS_LABEL: Record<Slot["status"], string> = {
  draft: "Draft",
  approved: "Approved",
  rejected: "Rejected",
  published: "Published",
  reserved: "Reserved",
  sold: "Sold",
};

export type BudgetRecovery = components["schemas"]["BudgetRecovery"];

/**
 * The bar's sentence, exactly the backend's `budget_recovery` values: no money arithmetic here.
 * Without a budget (#116) it names only what the approved slots cover.
 */
export function budgetSentence(r: BudgetRecovery): string {
  const noun = r.approved_slots === 1 ? "approved slot" : "approved slots";
  const covered = `${formatEurWhole(toCents(r.covered_eur))} covered by ${r.approved_slots} ${noun}`;
  if (r.budget_eur == null || r.percent == null) return covered;
  return `Budget ${formatEurWhole(toCents(r.budget_eur))} → ${covered} (${r.percent}%)`;
}

export type CastMember = ProductionAnalysis["production"]["cast"][number];

/** Who plays the slot's character: the cast member with the same character, trimmed, case ignored. */
export function playedBy(slot: Pick<Slot, "character">, cast: readonly CastMember[]): CastMember | undefined {
  const key = slot.character?.trim().toLowerCase();
  if (!key) return undefined;
  return cast.find((m) => m.character?.trim().toLowerCase() === key);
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

/**
 * `diffWords` over a whole column: the lines are diffed as one text, so an inserted or dropped
 * line shifts the alignment only once. Returns one token list per rewritten line.
 */
export function diffLines(original: readonly string[], rewritten: readonly string[]): DiffToken[][] {
  const lines: DiffToken[][] = [[]];
  for (const token of diffWords(original.join("\n"), rewritten.join("\n"))) {
    token.text.split("\n").forEach((piece, k) => {
      if (k > 0) lines.push([]);
      if (piece !== "") lines[lines.length - 1]!.push({ text: piece, changed: token.changed });
    });
  }
  return lines;
}
