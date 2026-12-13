/**
 * The funnel role of every offer line (#131, Part G). The backend sets each line's role from
 * the table in `backend/config/funnel.yaml` (`Offer.roles`, `SharedCreator.role`, ...); this
 * file only names the stages and counts the lines that serve the brief's stage. The role is
 * shown only: nothing here prices, scores or orders a line.
 */
import type { Offer, OfferState, Tier } from "./offer-state";
import type { components } from "./types";

export type FunnelStage = NonNullable<components["schemas"]["ParsedBrief"]["objective_stage"]>;

export const FUNNEL_STAGES: readonly FunnelStage[] = ["awareness", "consideration", "conversion"];

export const STAGE_LABEL: Record<FunnelStage, string> = {
  awareness: "Awareness",
  consideration: "Consideration",
  conversion: "Conversion",
};

/** A brief with no stage, as the form and the brief summary say it. */
export const STAGE_NOT_SET = "Not set";

export function stageLabel(stage: FunnelStage | null | undefined): string {
  return stage ? STAGE_LABEL[stage] : STAGE_NOT_SET;
}

/** A line serves the brief when it has a role and the brief's stage is that role. */
export function servesStage(
  role: FunnelStage | null | undefined,
  stage: FunnelStage | null | undefined,
): boolean {
  return role != null && stage != null && role === stage;
}

export function creatorRole(offer: Offer, id: number): FunnelStage | null {
  return offer.roles?.creators[String(id)] ?? null;
}

export function slotRole(offer: Offer, id: number): FunnelStage | null {
  return offer.roles?.slots[String(id)] ?? null;
}

export function assetRole(offer: Offer, key: string): FunnelStage | null {
  return offer.roles?.assets[key] ?? null;
}

/**
 * How many included lines serve the brief's stage: the creators included on screen, plus on
 * Tier 2 the Vault slots and owned events. Null when the brief has no stage (no count line).
 */
export function servingCount(
  offer: Offer,
  state: OfferState,
  tier: Tier,
): { serving: number; lines: number } | null {
  const stage = offer.parsed_brief.objective_stage;
  if (!stage) return null;
  const roles: (FunnelStage | null)[] = Object.keys(state.creators)
    .map(Number)
    .filter((id) => state.creators[id]?.included)
    .map((id) => creatorRole(offer, id));
  if (tier === 2) {
    roles.push(...offer.tier2.slots.map((s) => slotRole(offer, s.id)));
    roles.push(...offer.tier2.internal_assets.map((a) => assetRole(offer, a.id)));
  }
  return { serving: roles.filter((role) => servesStage(role, stage)).length, lines: roles.length };
}

/** The count as the totals bar says it: "1 of 3 lines serve awareness". */
export function servingLine(count: { serving: number; lines: number }, stage: FunnelStage): string {
  const verb = count.lines === 1 ? "line serves" : "lines serve";
  return `${count.serving} of ${count.lines} ${verb} ${stage}`;
}
