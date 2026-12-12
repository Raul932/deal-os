/**
 * Script-to-Sponsors runs (#116): labels and the text of a script's row. Pure: no fetching,
 * no money arithmetic (every euro figure is the backend's, only formatted here).
 */
import { formatEurWhole } from "./production";
import { toCents } from "./pricing";
import { stepLabel } from "./sse";
import type { components } from "./types";

export type ProductionSummary = components["schemas"]["ProductionSummary"];
export type ProductionType = ProductionSummary["type"];

export const TYPE_LABEL: Record<ProductionType, string> = {
  film: "Film",
  youtube_show: "YouTube show",
  music_video: "Music video",
};

/** The analysis steps as the page shows them, keyed by the backend's step names. */
export const STEP_LABEL: Record<string, string> = {
  split_scenes: "Splitting the script into scenes",
  detect_opportunities: "Finding sponsor moments",
  price_slots: "Pricing the slots",
  cast_conflict_check: "Checking cast conflicts",
  sponsor_match: "Matching sponsors",
  generate_rewrites: "Writing Before / After lines",
  place_internal: "Placing your own assets",
  save_slots: "Saving the slots",
};

/** A step's label; an unknown step name as words. */
export function stepText(step: string | null | undefined): string {
  if (!step) return "Starting the analysis";
  return STEP_LABEL[step] ?? stepLabel(step);
}

const slotsWord = (n: number) => (n === 1 ? "1 slot" : `${n} slots`);

/** The second line of a script's row in "Your scripts". */
export function rowText(p: ProductionSummary): string {
  if (p.status === "analyzing") return stepText(p.step);
  if (p.status === "failed") {
    const reason = p.error ?? "The analysis failed";
    return p.step ? `Stopped at "${stepText(p.step)}": ${reason}` : reason;
  }
  let slots: string;
  if (p.draft_slots === 0) slots = slotsWord(p.slot_count);
  else if (p.draft_slots === p.slot_count) slots = `${slotsWord(p.slot_count)} to review`;
  else slots = `${slotsWord(p.slot_count)}, ${p.draft_slots} to review`;
  const parts = [slots, formatEurWhole(toCents(p.slots_value_eur))];
  if (p.type_source !== "pending") parts.unshift(TYPE_LABEL[p.type]);
  return parts.join(", ");
}

/** The productions that were analyzing in `before` and have finished (ready or failed) in `after`. */
export function finished(before: readonly ProductionSummary[], after: readonly ProductionSummary[]): ProductionSummary[] {
  const running = new Set(before.filter((p) => p.status === "analyzing").map((p) => p.id));
  return after.filter((p) => running.has(p.id) && p.status !== "analyzing");
}

/** How long ago a script was added, in words ("just now", "5 min ago", "3 h ago", "2 days ago"). */
export function timeAgo(iso: string, now: number = Date.now()): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000);
  if (!Number.isFinite(minutes) || minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}
