"use client";

import { Loader2, Upload } from "lucide-react";
import { useId, useRef, useState, type DragEvent } from "react";

import { checkScriptFile } from "@/lib/script-intake";
import { cn } from "@/lib/utils";

/**
 * The script: dropped on the zone or chosen with the file picker. A PDF or a .txt up to 10 MB is
 * handed to `onFile` at once; anything else is refused here with the reason. The zone keeps no
 * file: it is ready for the next script straight away (#116). `busy` shows the upload.
 */
export function ScriptDropzone({
  onFile,
  busy = false,
}: {
  onFile: (file: File) => void;
  busy?: boolean;
}) {
  const disabled = busy;
  const [refusal, setRefusal] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const nameId = useId();
  const hintId = useId();
  const refusalId = useId();

  function take(picked: File | undefined) {
    if (!picked) return;
    const reason = checkScriptFile(picked);
    setRefusal(reason);
    if (reason === null) onFile(picked);
  }

  const choose = () => inputRef.current?.click();

  function onDragOver(event: DragEvent) {
    event.preventDefault();
    if (!disabled) setDragging(true);
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (disabled) return;
    take(event.dataTransfer.files[0]);
  }

  const dropHandlers = { onDragOver, onDragLeave: () => setDragging(false), onDrop };

  return (
    <div className="flex flex-col gap-2">
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,.txt,application/pdf,text/plain"
        aria-label="Script file"
        tabIndex={-1}
        disabled={disabled}
        className="sr-only"
        onChange={(event) => {
          take(event.target.files?.[0]);
          // Picking the same file again must fire change again.
          event.target.value = "";
        }}
      />
      <button
        type="button"
        {...dropHandlers}
        disabled={disabled}
        onClick={choose}
        aria-labelledby={nameId}
        aria-describedby={refusal ? `${hintId} ${refusalId}` : hintId}
        aria-busy={busy || undefined}
        data-dragging={dragging || undefined}
        className={cn(
          "flex min-h-40 w-full flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-border px-6 py-8 text-center transition-colors",
          "hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50",
          dragging && "border-primary bg-primary/5",
          refusal && "border-destructive/60",
        )}
      >
        {busy ? (
          <Loader2 aria-hidden className="size-6 animate-spin text-muted-foreground motion-reduce:animate-none" />
        ) : (
          <Upload aria-hidden className="size-6 text-muted-foreground" />
        )}
        <span id={hintId} className="text-sm text-muted-foreground">
          Drop a PDF or .txt script here, up to 10 MB
        </span>
        <span id={nameId} className="rounded-full border border-border px-4 py-2 text-sm font-medium">
          {busy ? "Uploading…" : "Choose a script"}
        </span>
      </button>
      {refusal ? (
        <p id={refusalId} role="alert" className="text-sm text-destructive">
          {refusal}
        </p>
      ) : null}
    </div>
  );
}
