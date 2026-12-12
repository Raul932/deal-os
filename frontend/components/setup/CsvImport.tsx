"use client";

import { Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type ChangeEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { actionErrorMessage, importSummary, type ImportCounts } from "@/lib/setup";

/** Uploads a CSV with the seed columns to an import endpoint and shows what it imported. */
export function CsvImport({
  path,
  label,
  columns,
}: {
  path: "/api/creators/import" | "/api/sponsors/import";
  label: string;
  columns: string;
}) {
  const router = useRouter();
  const input = useRef<HTMLInputElement>(null);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<ImportCounts | null>(null);
  const [error, setError] = useState<string | null>(null);
  const hintId = useId();

  async function onChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Reset so picking the same file again fires another change.
    event.target.value = "";
    if (!file || pending) return;
    setResult(null);
    setError(null);
    if (file.size === 0) {
      setError("The file is empty.");
      return;
    }
    setPending(true);
    const form = new FormData();
    form.set("file", file);
    try {
      const counts = await unwrap(
        api.POST(path, {
          // The endpoint is multipart; openapi-fetch passes FormData through untouched.
          body: { file } as never,
          bodySerializer: () => form,
        }),
      );
      setResult(counts);
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <input
          ref={input}
          type="file"
          accept=".csv,text/csv"
          aria-label={label}
          aria-describedby={hintId}
          disabled={pending}
          onChange={(e) => void onChange(e)}
          className="sr-only"
          tabIndex={-1}
        />
        <Button
          type="button"
          variant="outline"
          className="min-h-11 gap-2 px-4"
          disabled={pending}
          onClick={() => input.current?.click()}
        >
          <Upload aria-hidden />
          {pending ? "Importing…" : label}
        </Button>
      </div>
      <p id={hintId} className="text-sm text-muted-foreground">
        Columns: {columns}
      </p>
      {result ? (
        <div role="status" className="text-sm">
          <p>{importSummary(result)}</p>
          {result.errors.length > 0 ? (
            <ul className="mt-1 list-disc pl-5 text-destructive">
              {result.errors.map((e, i) => (
                <li key={`${i}-${e}`}>{e}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
