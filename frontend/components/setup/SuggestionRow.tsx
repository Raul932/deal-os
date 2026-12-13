"use client";

import { Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import { api, unwrap } from "@/lib/api";
import {
  actionErrorMessage,
  approvalBody,
  suggestionSourceLabel,
  type CatalogSuggestion,
} from "@/lib/setup";
import { INPUT, LABEL } from "./styles";

const SHOWN_COMPETITORS = 3;

function competitorLine(competitors: string[]): string {
  const shown = competitors.slice(0, SHOWN_COMPETITORS).join(", ");
  const rest = competitors.length - SHOWN_COMPETITORS;
  return rest > 0 ? `${shown} +${rest}` : shown;
}

/**
 * One catalog suggestion (#162). "Approve" opens a short form: the brand (editable, as a model
 * guess or a handle may need a fix) and the category (required when the research gave none).
 * Approving adds the brand to the roster and answers at once; the posts are re-checked in the
 * background, which can take a few minutes, so the row says so until the list refreshes.
 */
export function SuggestionRow({
  suggestion: s,
  categories,
}: {
  suggestion: CatalogSuggestion;
  categories: string[];
}) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [brand, setBrand] = useState(s.brand);
  const [category, setCategory] = useState(s.category ?? "");
  const [pending, setPending] = useState<"approve" | "dismiss" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rechecking, setRechecking] = useState<string | null>(null);
  const ids = { brand: useId(), category: useId() };
  const body = approvalBody(s, brand, category);

  async function run(kind: "approve" | "dismiss") {
    if (pending) return;
    setPending(kind);
    setError(null);
    const path = { suggestion_id: s.id };
    try {
      if (kind === "approve") {
        if (!body) return;
        await unwrap(
          api.POST("/api/sponsors/suggestions/{suggestion_id}/approve", {
            params: { path },
            body,
          }),
        );
        setRechecking(body.brand ?? s.brand);
      } else {
        await unwrap(api.POST("/api/sponsors/suggestions/{suggestion_id}/dismiss", { params: { path } }));
      }
      router.refresh();
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setPending(null);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void run("approve");
  }

  function cancel() {
    setOpen(false);
    setBrand(s.brand);
    setCategory(s.category ?? "");
    setError(null);
  }

  return (
    <li className="flex flex-col gap-3 px-4 py-3">
      <div className="flex min-h-11 items-center justify-between gap-4">
        <div className="min-w-0">
          <p className="flex items-baseline gap-2">
            <span className="truncate font-medium">{s.brand}</span>
            <span className="text-sm text-muted-foreground">{s.category ?? "No category"}</span>
          </p>
          <p className="text-sm text-muted-foreground">{`Competitors: ${competitorLine(s.competitors)}`}</p>
          <p className="text-sm text-muted-foreground">
            <span>{suggestionSourceLabel(s)}</span>
            {s.campaign_brand ? (
              <>
                <span aria-hidden> · </span>
                <span>{`Radar campaign @${s.campaign_brand}`}</span>
              </>
            ) : null}
            {s.reason ? (
              <>
                <span aria-hidden> · </span>
                <span>{s.reason}</span>
              </>
            ) : null}
          </p>
        </div>
        {open ? null : (
          <div className="flex shrink-0 gap-2">
            <Button className="min-h-11 px-4" disabled={pending !== null} onClick={() => setOpen(true)} aria-label={`Approve ${s.brand}`}>
              Approve
            </Button>
            <Button
              variant="ghost"
              className="min-h-11 gap-2 px-4"
              disabled={pending !== null}
              onClick={() => void run("dismiss")}
              aria-label={`Dismiss ${s.brand}`}
            >
              {pending === "dismiss" ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : null}
              Dismiss
            </Button>
          </div>
        )}
      </div>

      {open ? (
        <form
          onSubmit={onSubmit}
          onKeyDown={(e) => {
            if (e.key === "Escape" && pending === null) cancel();
          }}
          aria-label={`Approve ${s.brand}`}
          className="flex flex-col gap-4 rounded-lg border border-border p-4"
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-2">
              <label htmlFor={ids.brand} className={LABEL}>
                Brand
              </label>
              <input
                id={ids.brand}
                autoFocus
                value={brand}
                aria-invalid={brand.trim() ? undefined : true}
                onChange={(e) => setBrand(e.target.value)}
                className={INPUT}
              />
            </div>
            <div className="flex flex-col gap-2">
              <label htmlFor={ids.category} className={LABEL}>
                Category
              </label>
              <select
                id={ids.category}
                value={category}
                required
                aria-invalid={category ? undefined : true}
                onChange={(e) => setCategory(e.target.value)}
                className={INPUT}
              >
                {category ? null : <option value="">Pick a category</option>}
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
          </div>
          <p className="text-sm text-muted-foreground">
            {`Adds ${competitorLine(s.competitors)} as competitors and ${s.name_variants.join(", ")} as names. Posts are re-checked afterwards; that can take a few minutes.`}
          </p>
          <div className="flex gap-2">
            <Button type="submit" className="min-h-11 gap-2 px-4" disabled={pending !== null || !body}>
              {pending === "approve" ? <Loader2 aria-hidden className="animate-spin motion-reduce:animate-none" /> : null}
              {pending === "approve" ? "Adding…" : "Add to catalog"}
            </Button>
            <Button type="button" variant="ghost" className="min-h-11 px-4" disabled={pending !== null} onClick={cancel}>
              Cancel
            </Button>
          </div>
        </form>
      ) : null}

      {rechecking ? (
        <p role="status" className="text-sm text-muted-foreground">
          {`Added. Re-checking posts for ${rechecking}…`}
        </p>
      ) : null}

      {error ? (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ) : null}
    </li>
  );
}
