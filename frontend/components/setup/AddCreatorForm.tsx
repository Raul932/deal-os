"use client";

import { Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useRef, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import {
  actionErrorMessage,
  belongsToOptions,
  creatorCreateBody,
  defaultBelongsTo,
  type CreatorSummary,
  type Entity,
} from "@/lib/setup";
import { INPUT, LABEL } from "./styles";

/** Adds a creator: name, who it belongs to, and a YouTube or TikTok handle. */
export function AddCreatorForm({
  entities,
  onAdded,
}: {
  entities: Entity[];
  onAdded: (creator: CreatorSummary) => void;
}) {
  const router = useRouter();
  const options = belongsToOptions(entities);
  const [name, setName] = useState("");
  const [belongs, setBelongs] = useState(() => defaultBelongsTo(entities));
  const [youtube, setYoutube] = useState("");
  const [tiktok, setTiktok] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inFlight = useRef(false);
  const ids = { name: useId(), belongs: useId(), youtube: useId(), tiktok: useId(), error: useId(), hint: useId() };

  // An own brand deleted since the page loaded falls back to the default.
  const selected = options.find((o) => o.value === belongs) ?? options[0];
  const body = creatorCreateBody(name, selected.belongsTo, youtube, tiktok);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!body || inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(null);
    try {
      const created = await unwrap(api.POST("/api/creators", { body }));
      onAdded(created);
      setName("");
      setYoutube("");
      setTiktok("");
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  function text(
    id: string,
    label: string,
    value: string,
    set: (v: string) => void,
    placeholder: string,
    hint?: string,
  ) {
    const describedBy = [hint, error ? ids.error : undefined].filter(Boolean).join(" ");
    return (
      <div className="flex min-w-44 flex-1 flex-col gap-2">
        <label htmlFor={id} className={LABEL}>
          {label}
        </label>
        <input
          id={id}
          type="text"
          value={value}
          placeholder={placeholder}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          onChange={(e) => {
            set(e.target.value);
            setError(null);
          }}
          className={INPUT}
        />
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} className="flex flex-col gap-2">
      <div className="flex flex-wrap items-end gap-3">
        {text(ids.name, "Name", name, setName, "e.g. Irina Rimes")}
        <div className="flex w-52 flex-col gap-2">
          <label htmlFor={ids.belongs} className={LABEL}>
            Belongs to
          </label>
          <select
            id={ids.belongs}
            value={selected.value}
            onChange={(e) => setBelongs(e.target.value)}
            className={`${INPUT} bg-background`}
          >
            {options.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        {text(ids.youtube, "YouTube handle", youtube, setYoutube, "@handle", ids.hint)}
        {text(ids.tiktok, "TikTok handle", tiktok, setTiktok, "@handle", ids.hint)}
        <Button type="submit" className="min-h-11 gap-2 px-4" disabled={pending || !body}>
          <Plus aria-hidden />
          {pending ? "Adding…" : "Add creator"}
        </Button>
      </div>
      <p id={ids.hint} className="text-sm text-muted-foreground">
        Give a YouTube or TikTok handle, or both.
      </p>
      {error ? (
        <p id={ids.error} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </form>
  );
}
