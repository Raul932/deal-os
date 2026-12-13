/**
 * Campaign results on a Won deal (#131 Part C, #41): each included creator's tracked link and
 * promo code, and the proof report of their published post. Every figure is the backend's.
 */
import { ApiError } from "./api";
import { loadErrorMessage } from "./creators";
import type { Offer } from "./offer-state";
import type { components } from "./types";

export type ProofReport = components["schemas"]["ProofReport"];
export type CreatorTracking = components["schemas"]["CreatorTracking"];
export type MessageCheck = components["schemas"]["MessageCheck"];
export type SentimentSplit = components["schemas"]["SentimentSplit"];

/** The creator's last proof report on this deal, or null before the first check. */
export function proofFor(offer: Pick<Offer, "proofs">, creatorId: number): ProofReport | null {
  return offer.proofs.find((p) => p.creator_id === creatorId) ?? null;
}

export type TrackingLine = "Link found · code found" | "Link found" | "Code found" | "Neither found";

/** Whether the post carries the creator's tracked link, promo code, both or neither. */
export function trackingLine(report: Pick<ProofReport, "link_found" | "code_found">): TrackingLine {
  if (report.link_found && report.code_found) return "Link found · code found";
  if (report.link_found) return "Link found";
  if (report.code_found) return "Code found";
  return "Neither found";
}

/** "0:23", "1:02:05": a second in the video, as the player shows it. */
export function clock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** "Message found at 0:23", "Message found in the description", "Message not found". */
export function messageLine(check: Pick<MessageCheck, "found" | "timestamp_sec">): string {
  if (!check.found) return "Message not found";
  return check.timestamp_sec == null ? "Message found in the description" : `Message found at ${clock(check.timestamp_sec)}`;
}

/** "60% positive · 30% neutral · 10% negative", over the comments about one side. */
export function sentimentLine(split: SentimentSplit): string {
  if (split.comments === 0) return "No comments";
  const pct = (share: number) => `${Math.round(share * 100)}%`;
  return `${pct(split.positive)} positive · ${pct(split.neutral)} neutral · ${pct(split.negative)} negative`;
}

function detailOf(error: ApiError): string | null {
  const body = error.body;
  const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
  return typeof detail === "string" ? detail : null;
}

/** Why a check did not run, in words the rep can act on. */
export function proofErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return "Set the deal to Won first";
    if (error.status === 502) return "The platform did not answer. Try again.";
    if (error.status === 422 || error.status === 503) {
      const detail = detailOf(error);
      if (detail) return detail;
      if (error.status === 422) return "Paste a YouTube or TikTok video link";
    }
  }
  return loadErrorMessage(error);
}
