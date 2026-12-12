"use client";

import { FileText, Upload } from "lucide-react";
import { useId, useRef, useState, type DragEvent } from "react";

import { Button } from "@/components/ui/button";
import { checkScriptFile } from "@/lib/script-intake";
import { cn } from "@/lib/utils";

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * The script: dropped on the zone or chosen with the file picker. Only a PDF or a .txt up to
 * 10 MB is passed on; anything else is refused here with the reason.
 */
export function ScriptDropzone({
  file,
  onFile,
  disabled = false,
}: {
  file: File | null;
  onFile: (file: File | null) => void;
  disabled?: boolean;
}) {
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
          // Picking the same file again after Remove must fire change again.
          event.target.value = "";
        }}
      />
      {file ? (
        <div
          {...dropHandlers}
          data-dragging={dragging || undefined}
          className={cn(
            "flex min-h-16 flex-wrap items-center gap-3 rounded-xl border border-border bg-card/60 px-4 py-3",
            dragging && "border-primary bg-primary/5",
          )}
        >
          <FileText aria-hidden className="size-5 shrink-0 text-muted-foreground" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{file.name}</p>
            <p className="text-sm text-muted-foreground tabular-nums">{formatBytes(file.size)}</p>
          </div>
          <Button type="button" variant="outline" className="min-h-11 px-4" disabled={disabled} onClick={choose}>
            Replace
          </Button>
          <Button
            type="button"
            variant="ghost"
            className="min-h-11 px-4"
            disabled={disabled}
            onClick={() => {
              setRefusal(null);
              onFile(null);
            }}
          >
            Remove
          </Button>
        </div>
      ) : (
        <button
          type="button"
          {...dropHandlers}
          disabled={disabled}
          onClick={choose}
          aria-labelledby={nameId}
          aria-describedby={refusal ? `${hintId} ${refusalId}` : hintId}
          data-dragging={dragging || undefined}
          className={cn(
            "flex min-h-40 w-full flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-border px-6 py-8 text-center transition-colors",
            "hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-50",
            dragging && "border-primary bg-primary/5",
            refusal && "border-destructive/60",
          )}
        >
          <Upload aria-hidden className="size-6 text-muted-foreground" />
          <span id={hintId} className="text-sm text-muted-foreground">
            Drop a PDF or .txt script here, up to 10 MB
          </span>
          <span id={nameId} className="rounded-full border border-border px-4 py-2 text-sm font-medium">
            Choose a script
          </span>
        </button>
      )}
      {refusal ? (
        <p id={refusalId} role="alert" className="text-sm text-destructive">
          {refusal}
        </p>
      ) : null}
    </div>
  );
}
