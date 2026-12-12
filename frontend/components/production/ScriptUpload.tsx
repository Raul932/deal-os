"use client";

import { useRef, useState } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { api, unwrap } from "@/lib/api";
import { briefErrorMessage } from "@/lib/brief-form";
import { useProductionRuns } from "@/lib/production-runs";
import { ScriptDropzone } from "./ScriptDropzone";

/**
 * Drop a script and its analysis starts on the server (#116): one `POST /api/productions` with
 * the file alone, then the list of scripts is read again so the new row shows at once. Nothing
 * else to fill in: the backend reads the title, the type and the maker from the script.
 */
export function ScriptUpload() {
  const { refresh } = useProductionRuns();
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A ref, not state: the same drop must not upload twice before the re-render.
  const busyRef = useRef(false);

  async function upload(file: File) {
    if (busyRef.current) return;
    busyRef.current = true;
    setUploading(true);
    setError(null);
    try {
      const body = new FormData();
      body.set("file", file);
      await unwrap(
        api.POST("/api/productions", {
          // Multipart: openapi-fetch sends the FormData from bodySerializer untouched. The body
          // object only satisfies the generated type.
          body: { file: "", cast: "[]" },
          bodySerializer: () => body,
        }),
      );
      await refresh();
    } catch (err) {
      setError(briefErrorMessage(err));
    } finally {
      busyRef.current = false;
      setUploading(false);
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-3">
      <ScriptDropzone onFile={(file) => void upload(file)} busy={uploading} />
      {error ? <ErrorNote message={error} /> : null}
      <p className="text-sm text-muted-foreground">
        Nothing else to fill in. The title, the type and who makes it are read from the script, and you can correct
        them on the results.
      </p>
    </div>
  );
}
