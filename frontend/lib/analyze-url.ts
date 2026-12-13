/**
 * The Live URL Analyzer (#43): one post URL in, transcript, contact sheet and detected
 * brands out, streamed over SSE by `POST /api/analyze-url`. That endpoint has no GET, so
 * the final event carries the whole `UrlAnalysis` in `result`.
 */
import { ApiError } from "./api";
import { isUnknownOrgError, loadErrorMessage } from "./creators";
import type { Exposure } from "./exposure";
import { RunError, streamEvents, type RunEvent } from "./sse";
import type { components } from "./types";

export type UrlAnalysis = components["schemas"]["UrlAnalysis"];
export type AnalyzeUrlEvent = components["schemas"]["AnalyzeUrlEvent"];
export type TranscriptChunk = components["schemas"]["TranscriptChunk"];
export type AudioMention = components["schemas"]["AudioMention"];
export type VisualDetection = components["schemas"]["VisualDetection"];
export type TextDetection = components["schemas"]["TextDetection"];
export type AdVerdict = components["schemas"]["AdVerdict"];
export type AdBrand = components["schemas"]["AdBrand"];
export type AdEvidence = components["schemas"]["AdEvidence"];

/** A transcript line in the excerpt; `mention` marks the line a brand is mentioned in. */
export type ExcerptLine = TranscriptChunk & { mention: boolean };

/** Everything detected about one brand, across the text, audio and visual layers. */
export interface BrandRow {
  brand: string;
  sponsored: boolean;
  mentions: AudioMention[];
  detections: VisualDetection[];
  /** Brands paid for in the title, description or tags (Layer 1). */
  textDetections: TextDetection[];
  /** The saved exposure the evidence viewer opens, when the backend saved one. */
  exposure: Exposure | null;
  confidence: number;
}

export interface AnalyzeUrlOptions {
  onEvent?: (event: RunEvent) => void;
  signal?: AbortSignal;
  /** Replaces the global `fetch`, for tests. */
  fetch?: (request: Request) => Promise<Response>;
}

/** Run the analysis and resolve with its result. */
export async function analyzeUrl(url: string, options: AnalyzeUrlOptions = {}): Promise<UrlAnalysis> {
  const event = await streamEvents<"/api/analyze-url", AnalyzeUrlEvent>("/api/analyze-url", {
    body: { url },
    ...options,
  });
  if (!event.result) throw new RunError("The analysis finished without a result.");
  return event.result;
}

const URL_MESSAGE = "Paste a link to a video, like https://www.youtube.com/watch?v=…";

/**
 * A first check before posting: an http(s) link. A link without a scheme gets https://, as
 * the backend does. The platform is the backend's call.
 */
export function checkUrl(text: string): { ok: true; url: string } | { ok: false; message: string } {
  const trimmed = text.trim();
  const url = trimmed.includes("://") ? trimmed : `https://${trimmed}`;
  try {
    const { protocol, hostname } = new URL(url);
    if ((protocol === "http:" || protocol === "https:") && hostname.includes(".")) return { ok: true, url };
  } catch {
    // Not a URL at all.
  }
  return { ok: false, message: URL_MESSAGE };
}

/** Seconds as `m:ss`. */
export function formatSecond(sec: number): string {
  const total = Math.max(0, Math.floor(sec));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** A link that opens a YouTube video at `sec`; other platforms have no deep link. */
export function videoAt(url: string, sec: number): string {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname.replace(/^www\.|^m\./, "");
    if (host !== "youtube.com" && host !== "youtu.be") return url;
    parsed.searchParams.set("t", `${Math.max(0, Math.floor(sec))}s`);
    return parsed.toString();
  } catch {
    return url;
  }
}

const EXCERPT_MAX = 8;
const EXCERPT_FALLBACK = 6;

/**
 * The transcript lines around each mention (at most 8), or the opening lines without any.
 * Every mention's own line is kept first; the room left is filled with their neighbours.
 */
export function transcriptExcerpt(transcript: TranscriptChunk[], mentions: AudioMention[]): ExcerptLine[] {
  if (transcript.length === 0) return [];
  if (mentions.length === 0) {
    return transcript.slice(0, EXCERPT_FALLBACK).map((chunk) => ({ ...chunk, mention: false }));
  }
  const anchors: number[] = [];
  for (const m of mentions) {
    let anchor = 0;
    transcript.forEach((chunk, i) => {
      if (chunk.start_sec <= m.timestamp_sec) anchor = i;
    });
    if (!anchors.includes(anchor)) anchors.push(anchor);
  }
  const anchorSet = new Set(anchors.slice(0, EXCERPT_MAX));
  const picked = new Set(anchorSet);
  for (const offset of [-1, 1]) {
    for (const anchor of anchorSet) {
      const i = anchor + offset;
      if (picked.size < EXCERPT_MAX && i >= 0 && i < transcript.length) picked.add(i);
    }
  }
  return [...picked]
    .sort((x, y) => x - y)
    .map((i) => ({ ...transcript[i], mention: anchorSet.has(i) }));
}

/** One row per brand (case-insensitive), sponsored first, then most confident first. */
export function brandRows(analysis: UrlAnalysis): BrandRow[] {
  const rows = new Map<string, BrandRow>();
  const rowFor = (brand: string): BrandRow => {
    const key = brand.trim().toLowerCase();
    let row = rows.get(key);
    if (!row) {
      row = { brand: brand.trim(), sponsored: false, mentions: [], detections: [], textDetections: [], exposure: null, confidence: 0 };
      rows.set(key, row);
    }
    return row;
  };

  for (const t of analysis.text_detections) {
    const row = rowFor(t.brand);
    row.textDetections.push(t);
    row.sponsored = true;
    row.confidence = Math.max(row.confidence, t.confidence);
  }
  for (const m of analysis.audio_mentions) {
    const row = rowFor(m.brand);
    row.mentions.push(m);
    row.sponsored ||= m.is_sponsored;
    row.confidence = Math.max(row.confidence, m.confidence);
  }
  for (const d of analysis.visual_detections) {
    const row = rowFor(d.brand);
    row.detections.push(d);
    row.confidence = Math.max(row.confidence, d.confidence);
  }
  for (const e of analysis.exposures) {
    const row = rowFor(e.brand);
    if (!row.exposure || (e.confidence ?? 0) > (row.exposure.confidence ?? 0)) row.exposure = e;
    row.confidence = Math.max(row.confidence, e.confidence ?? 0);
  }

  return [...rows.values()].sort(
    (a, b) => Number(b.sponsored) - Number(a.sponsored) || b.confidence - a.confidence,
  );
}

const BUSY_MESSAGE = "An analysis is already running for this organization. Wait for it to finish, then try again.";

/** True when the backend refused the link itself (422): the field, not the run, is at fault. */
export function isLinkError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 422;
}

/** What the drawer says when a run fails. */
export function analyzeErrorMessage(error: unknown): string {
  if (error instanceof RunError) return error.message;
  if (error instanceof ApiError) {
    if (isUnknownOrgError(error) || error.status === 400) return loadErrorMessage(error);
    if (error.status === 429) return BUSY_MESSAGE;
    if (error.status === 422) {
      const { body } = error;
      const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
      if (typeof detail === "string" && detail) return detail;
    }
  }
  return loadErrorMessage(error);
}

const INCOMPLETE = /^(Audio check failed|No contact sheet|No visual check|Visual check failed|Ad check failed)/;

/**
 * The notes of checks that did not run or failed. The backend reports those as normal steps
 * whose detail is a note, and the run still ends with a result, so a partial result must not
 * read as a clean negative.
 */
export function incompleteNotes(steps: readonly RunEvent[]): string[] {
  return steps.filter((s) => INCOMPLETE.test(s.detail)).map((s) => s.detail);
}

/** The ad check's verdict (#183), as the drawer shows it. */
export const VERDICT_LABEL: Record<AdVerdict["verdict"], string> = {
  ad: "Ad",
  likely_ad: "Likely ad",
  not_ad: "Not an ad",
};

/** Where one piece of ad evidence was found. Tiles are shown 1–9, as on the contact sheet. */
export function evidenceLabel(e: AdEvidence): string {
  switch (e.source) {
    case "paid_flag":
      return "Paid label";
    case "title":
      return "Title";
    case "description":
      return "Description";
    case "tags":
      return "Tags";
    case "speech":
      return `Speech ${formatSecond(e.timestamp_sec ?? 0)}`;
    case "screen":
      return e.tile_index != null ? `Screen, tile ${e.tile_index + 1}` : "Screen";
  }
}

/**
 * A brand that is not a roster sponsor, in a roster creator's post, can become one: a brand
 * outside the catalog is created, a market brand is promoted (#182).
 */
export function canAddSponsor(analysis: UrlAnalysis, brand: AdBrand): boolean {
  return Boolean(analysis.on_roster) && !brand.is_roster;
}

/** Where the brand stands with the roster, for the card's small label. */
export function rosterLabel(brand: AdBrand): string {
  if (brand.is_roster) return "roster sponsor";
  return brand.in_catalog ? "market brand, not a roster sponsor" : "not in catalog";
}

/** A post by a creator outside the roster that the ad check calls an ad can become Radar
 * opportunities (#199): our own roster's ads are our deals, not leads. */
export function canTurnIntoOpportunity(analysis: UrlAnalysis): boolean {
  const verdict = analysis.ad?.verdict;
  return !analysis.on_roster && (verdict === "ad" || verdict === "likely_ad");
}
