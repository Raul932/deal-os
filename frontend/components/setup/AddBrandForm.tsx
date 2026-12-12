"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { actionErrorMessage, ENTITY_KINDS, type EntityKind } from "@/lib/setup";
import { INPUT, LABEL } from "./styles";

/** Adds one of the organization's own brands: a name and a kind. */
export function AddBrandForm() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<EntityKind>("label");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const nameId = useId();
  const kindId = useId();
  const errorId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      await unwrap(api.POST("/api/entities", { body: { name: trimmed, kind } }));
      setName("");
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="flex min-w-56 flex-1 flex-col gap-2">
          <label htmlFor={nameId} className={LABEL}>
            Brand name
          </label>
          <input
            id={nameId}
            type="text"
            value={name}
            placeholder="e.g. Global Records"
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            onChange={(e) => {
              setName(e.target.value);
              setError(null);
            }}
            className={INPUT}
          />
        </div>
        <div className="flex w-52 flex-col gap-2">
          <label htmlFor={kindId} className={LABEL}>
            Kind
          </label>
          <select
            id={kindId}
            value={kind}
            onChange={(e) => setKind(e.target.value as EntityKind)}
            className={`${INPUT} bg-background`}
          >
            {ENTITY_KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
        </div>
        <Button type="submit" className="min-h-11 gap-2 px-4" disabled={pending || !name.trim()}>
          <Plus aria-hidden />
          {pending ? "Adding…" : "Add brand"}
        </Button>
      </div>
      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </form>
  );
}
