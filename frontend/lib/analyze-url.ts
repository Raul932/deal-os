/**
 * The Live URL Analyzer (#43): one post URL in, transcript, contact sheet and detected
 * brands out, streamed over SSE by `POST /api/analyze-url`. That endpoint has no GET, so
 * the final event carries the whole `UrlAnalysis` in `result`.
 */
import { ApiError } from "./api";
import { loadErrorMessage } from "./creators";
import type { Exposure } from "./exposure";
import { RunError, streamEvents, type RunEvent } from "./sse";
import type { components } from "./types";

export type UrlAnalysis = components["schemas"]["UrlAnalysis"];
export type AnalyzeUrlEvent = components["schemas"]["AnalyzeUrlEvent"];
export type TranscriptChunk = components["schemas"]["TranscriptChunk"];
export type AudioMention = components["schemas"]["AudioMention"];
export type VisualDetection = components["schemas"]["VisualDetection"];

/** A transcript line in the excerpt; `mention` marks the line a brand is mentioned in. */
export type ExcerptLine = TranscriptChunk & { mention: boolean };

/** Everything detected about one brand, across the audio and visual layers. */
export interface BrandRow {
  brand: string;
  sponsored: boolean;
  mentions: AudioMention[];
  detections: VisualDetection[];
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

const URL_MESSAGE = "Paste a full link, starting with https://";

/** A first check before posting: a full http(s) link. The platform is the backend's call. */
export function checkUrl(text: string): { ok: true; url: string } | { ok: false; message: string } {
  const url = text.trim();
  try {
    const { protocol } = new URL(url);
    if (protocol === "http:" || protocol === "https:") return { ok: true, url };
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

/** The transcript lines around each mention (at most 8), or the opening lines without any. */
export function transcriptExcerpt(transcript: TranscriptChunk[], mentions: AudioMention[]): ExcerptLine[] {
  if (transcript.length === 0) return [];
  if (mentions.length === 0) {
    return transcript.slice(0, EXCERPT_FALLBACK).map((chunk) => ({ ...chunk, mention: false }));
  }
  const anchors = new Set<number>();
  const picked = new Set<number>();
  for (const m of mentions) {
    let anchor = 0;
    transcript.forEach((chunk, i) => {
      if (chunk.start_sec <= m.timestamp_sec) anchor = i;
    });
    anchors.add(anchor);
    for (const i of [anchor - 1, anchor, anchor + 1]) {
      if (i >= 0 && i < transcript.length) picked.add(i);
    }
  }
  return [...picked]
    .sort((a, b) => a - b)
    .slice(0, EXCERPT_MAX)
    .map((i) => ({ ...transcript[i], mention: anchors.has(i) }));
}

/** One row per brand (case-insensitive), sponsored first, then most confident first. */
export function brandRows(analysis: UrlAnalysis): BrandRow[] {
  const rows = new Map<string, BrandRow>();
  const rowFor = (brand: string): BrandRow => {
    const key = brand.trim().toLowerCase();
    let row = rows.get(key);
    if (!row) {
      row = { brand: brand.trim(), sponsored: false, mentions: [], detections: [], exposure: null, confidence: 0 };
      rows.set(key, row);
    }
    return row;
  };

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
  }

  return [...rows.values()].sort(
    (a, b) => Number(b.sponsored) - Number(a.sponsored) || b.confidence - a.confidence,
  );
}

/** What the drawer says when a run fails. */
export function analyzeErrorMessage(error: unknown): string {
  if (error instanceof RunError) return error.message;
  if (error instanceof ApiError) {
    const { body } = error;
    const detail = body && typeof body === "object" && "detail" in body ? (body as { detail: unknown }).detail : null;
    if (typeof detail === "string" && detail) return detail;
  }
  return loadErrorMessage(error);
}
