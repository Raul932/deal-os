"use client";

import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { reloadForOrg, setOrgId } from "@/lib/org";
import { actionErrorMessage, type Organization } from "@/lib/setup";

/** Creates an organization, selects it and opens Setup. */
export function CreateOrgForm({ onCreated }: { onCreated?: (org: Organization) => void }) {
  const [name, setName] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A ref, not only state: a second Enter can land before the re-render disables the form.
  const inFlight = useRef(false);
  const fieldId = useId();
  const errorId = useId();

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      const org = await unwrap(api.POST("/api/orgs", { body: { name: trimmed } }));
      setOrgId(String(org.id));
      onCreated?.(org);
      reloadForOrg("/setup");
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex w-full flex-col gap-3">
      <label htmlFor={fieldId} className="text-sm">
        Name
      </label>
      <input
        id={fieldId}
        type="text"
        value={name}
        autoComplete="organization"
        placeholder="Global Records Group"
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        onChange={(e) => {
          setName(e.target.value);
          setError(null);
        }}
        className={INPUT}
      />
      {error ? (
        <p id={errorId} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
      <Button type="submit" size="lg" className="w-full" disabled={pending || !name.trim()}>
        {pending ? "Creating…" : "Create organization"}
      </Button>
    </form>
  );
}

// v0 `ui/input.tsx`, as v0's first-run card uses it.
const INPUT =
  "-mt-1.5 h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base transition-colors outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80";
