"use client";

import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import { setOrgId } from "@/lib/org";
import { actionErrorMessage, type Organization } from "@/lib/setup";
import { INPUT, LABEL } from "./setup/styles";

/** Creates an organization, selects it and opens Setup. */
export function CreateOrgForm({ onCreated }: { onCreated?: (org: Organization) => void }) {
  const router = useRouter();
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
      router.push("/setup");
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="flex w-full max-w-md flex-col gap-3">
      <label htmlFor={fieldId} className={LABEL}>
        Organization name
      </label>
      <input
        id={fieldId}
        type="text"
        value={name}
        autoComplete="organization"
        placeholder="e.g. Global Records Group"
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
      <Button type="submit" className="min-h-11 self-start px-4" disabled={pending || !name.trim()}>
        {pending ? "Creating…" : "Create organization"}
      </Button>
    </form>
  );
}
