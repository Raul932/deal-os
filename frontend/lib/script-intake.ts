/**
 * Which files count as a script for Script-to-Sponsors. Everything else about a script (its
 * title, type and maker) is read from it by the backend (#116).
 */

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
