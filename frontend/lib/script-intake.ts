/**
 * Rules for the Script-to-Sponsors intake: which files count as a script, the title taken from
 * the file name, when Analyze is allowed, and the `POST /api/productions` multipart body.
 */
import type { Entity } from "./setup";
import type { components } from "./types";

export type ProductionType = components["schemas"]["Body_create_production"]["type"];

export const PRODUCTION_TYPES: readonly { value: ProductionType; label: string }[] = [
  { value: "film", label: "Film" },
  { value: "youtube_show", label: "YouTube show" },
  { value: "music_video", label: "Music video" },
];

/** The backend's limit (`MAX_PDF_BYTES`), checked here so a big file is refused at once. */
export const MAX_SCRIPT_BYTES = 10 * 1024 * 1024;

const EXTENSIONS = new Set(["pdf", "txt"]);
const TYPES = new Set(["application/pdf", "text/plain"]);

function extension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot + 1).toLowerCase();
}

/** Why the file cannot be the script, or null when it can. Windows often sends no type. */
export function checkScriptFile(file: { name: string; type: string; size: number }): string | null {
  if (!EXTENSIONS.has(extension(file.name)) && !TYPES.has(file.type)) {
    return "Use a PDF or a .txt file";
  }
  if (file.size > MAX_SCRIPT_BYTES) return "The script is over 10 MB";
  return null;
}

export function titleFromFileName(name: string): string {
  const dot = name.lastIndexOf(".");
  const stem = dot > 0 ? name.slice(0, dot) : name;
  return stem.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
}

/** The title after a new file is picked: a typed title is kept, a derived or blank one follows. */
export function nextTitle(current: string, previousFileName: string | null, newFileName: string): string {
  const derived = previousFileName === null ? null : titleFromFileName(previousFileName);
  if (!current.trim() || current === derived) return titleFromFileName(newFileName);
  return current;
}

export interface IntakeForm {
  file: File | null;
  title: string;
  type: ProductionType | null;
  entityId: number | null;
  budget: number | null;
  castIds: number[];
}

/** A blank form; the entity is preset when exactly one own brand is a production company. */
export function emptyIntake(entities: Entity[]): IntakeForm {
  const companies = entities.filter((e) => e.kind === "production_company");
  return {
    file: null,
    title: "",
    type: null,
    entityId: companies.length === 1 ? companies[0].id : null,
    budget: null,
    castIds: [],
  };
}

const validBudget = (budget: number | null): budget is number =>
  budget !== null && Number.isFinite(budget) && budget > 0;

/** What still stops Analyze, in the order the form asks for it. */
export function missingFields(form: IntakeForm): string[] {
  const missing: string[] = [];
  if (!form.file) missing.push("a script");
  if (!form.title.trim()) missing.push("a title");
  if (!form.type) missing.push("the type");
  if (form.entityId === null) missing.push("who makes it");
  if (!validBudget(form.budget)) missing.push("the budget");
  return missing;
}

export const canAnalyze = (form: IntakeForm): boolean => missingFields(form).length === 0;

export function missingHint(missing: string[]): string {
  const list =
    missing.length <= 1
      ? missing.join("")
      : `${missing.slice(0, -1).join(", ")} and ${missing[missing.length - 1]}`;
  return `Add ${list} to analyze.`;
}

/** The multipart body for `POST /api/productions`. Only for a form that `canAnalyze`. */
export function productionFormData(form: IntakeForm): FormData {
  if (!canAnalyze(form) || !form.file || !form.type || form.entityId === null || form.budget === null) {
    throw new Error("The intake form is incomplete");
  }
  const data = new FormData();
  data.set("file", form.file);
  data.set("title", form.title.trim());
  data.set("type", form.type);
  data.set("budget_eur", String(form.budget));
  data.set("entity_id", String(form.entityId));
  data.set("cast", JSON.stringify(form.castIds.map((id) => ({ creator_id: id }))));
  return data;
}
