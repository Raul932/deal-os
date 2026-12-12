"use client";

import { Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { actionErrorMessage } from "@/lib/setup";

export interface DeleteRowButtonProps {
  path: "/api/entities/{entity_id}" | "/api/sponsors/{sponsor_id}";
  id: number;
  /** The row's name, for the button's accessible name and the error. */
  label: string;
}

function remove(path: DeleteRowButtonProps["path"], id: number) {
  return path === "/api/entities/{entity_id}"
    ? api.DELETE(path, { params: { path: { entity_id: id } } })
    : api.DELETE(path, { params: { path: { sponsor_id: id } } });
}

/** Deletes one row, then re-reads the lists. A refusal (409) shows next to the row. */
export function DeleteRowButton({ path, id, label }: DeleteRowButtonProps) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onClick() {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      await unwrap(remove(path, id));
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex items-center gap-3">
      {error ? (
        <p role="alert" className="max-w-xs text-right text-sm text-destructive">
          {error}
        </p>
      ) : null}
      <Button
        variant="ghost"
        size="icon"
        className="size-11 shrink-0 text-muted-foreground hover:text-foreground"
        aria-label={`Delete ${label}`}
        disabled={pending}
        onClick={onClick}
      >
        <Trash2 aria-hidden />
      </Button>
    </div>
  );
}
