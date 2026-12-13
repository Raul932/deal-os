/**
 * The pitch modal's building blocks (#37): the text each copy button puts on the clipboard,
 * and the hand-off of an edited pitch to its print page through `localStorage`.
 */
import type { components } from "./types";

export type PitchRequest = components["schemas"]["PitchRequest"];
export type PitchEmail = components["schemas"]["PitchEmail"];
export type PitchContact = NonNullable<PitchEmail["contact"]>;

/** The parts of a pitch the rep can copy: the subject and body as edited, the evidence as given. */
export interface PitchText {
  subject: string;
  body: string;
  evidence: string[];
}

const LINK_SEGMENT = / · https?:\/\/\S+\s*$/;

/** An evidence line without its trailing ` · <url>`; a line with no link comes back unchanged. */
export function stripLink(line: string): string {
  return line.replace(LINK_SEGMENT, "");
}

function joinBlocks(blocks: string[]): string {
  return blocks.map((b) => b.trim()).filter(Boolean).join("\n\n");
}

/** "Copy email": subject, body, then the evidence lines with their links. */
export function emailText(p: PitchText): string {
  return joinBlocks([p.subject, p.body, p.evidence.join("\n")]);
}

/**
 * "Copy for contact form": the body and the evidence without links, since many forms refuse
 * them. No subject. The named-person notice is part of the body, so it stays (a legal line).
 */
export function formText(p: Pick<PitchText, "body" | "evidence">): string {
  return joinBlocks([p.body, p.evidence.map(stripLink).join("\n")]);
}

export const PRINT_KEY_PREFIX = "pitch-print:";

/** What the print page shows: the pitch as edited in the modal. */
export interface PrintPayload {
  brand: string;
  to: string | null;
  subject: string;
  body: string;
  evidence: string[];
}

function browserStorage(): Storage {
  return window.localStorage;
}

/** Stores the payload for the print page and returns its key (a uuid). */
export function savePrintPayload(p: PrintPayload, storage: Storage = browserStorage()): string {
  const key = crypto.randomUUID();
  storage.setItem(PRINT_KEY_PREFIX + key, JSON.stringify(p));
  return key;
}

function isPrintPayload(value: unknown): value is PrintPayload {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.brand === "string" &&
    (v.to === null || typeof v.to === "string") &&
    typeof v.subject === "string" &&
    typeof v.body === "string" &&
    Array.isArray(v.evidence) &&
    v.evidence.every((line) => typeof line === "string")
  );
}

/** Reads the payload once and removes it; null when it is missing or unreadable. */
export function takePrintPayload(key: string, storage: Storage = browserStorage()): PrintPayload | null {
  const name = PRINT_KEY_PREFIX + key;
  const raw = storage.getItem(name);
  if (raw === null) return null;
  storage.removeItem(name);
  try {
    const value: unknown = JSON.parse(raw);
    return isPrintPayload(value) ? value : null;
  } catch {
    return null;
  }
}
