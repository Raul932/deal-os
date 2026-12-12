"use client";

import { ChevronDown, Pencil } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, useTransition, type FormEvent, type KeyboardEvent } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { ProductionAnalysis } from "@/lib/production";
import { useProductionRuns } from "@/lib/production-runs";
import { updateProduction, type ProductionUpdate } from "@/lib/production-update";
import { TYPE_LABEL, type ProductionType } from "@/lib/script-runs";
import { actionErrorMessage, type Entity } from "@/lib/setup";

type Production = ProductionAnalysis["production"];

const NO_ONE = "none";
const TYPES = Object.keys(TYPE_LABEL) as ProductionType[];

/**
 * The results' title with Rename, and the type and "Made by" read from the script (#116), each
 * corrected in one click. Every change is one `PATCH`, then the page is read again. A new type
 * reprices every slot: the analysis re-runs, so the type is locked while a run is going.
 */
export function ProductionHeader({
  production,
  entities,
  locked = false,
}: {
  production: Production;
  entities: Entity[];
  locked?: boolean;
}) {
  const router = useRouter();
  const runs = useProductionRuns();
  const [renaming, setRenaming] = useState(false);
  const [title, setTitle] = useState(production.title);
  const [saving, setSaving] = useState(false);
  const [refreshing, startRefresh] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const busy = saving || refreshing;

  async function save(body: ProductionUpdate): Promise<boolean> {
    if (saving) return false;
    setSaving(true);
    setError(null);
    try {
      await updateProduction(production.id, body);
      if ("type" in body) void runs.refresh();
      startRefresh(() => router.refresh());
      return true;
    } catch (err) {
      setError(actionErrorMessage(err));
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function rename(event?: FormEvent) {
    event?.preventDefault();
    const next = title.trim();
    if (!next) {
      setError("The title can't be blank");
      return;
    }
    if (next === production.title || (await save({ title: next }))) setRenaming(false);
  }

  function onTitleKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setTitle(production.title);
      setError(null);
      setRenaming(false);
    }
  }

  const maker = entities.find((e) => e.id === production.entity_id);
  const pending = production.type_source === "pending";

  return (
    <header className="flex flex-col gap-2">
      {renaming ? (
        <form onSubmit={(event) => void rename(event)} className="flex flex-wrap items-center gap-2">
          <input
            aria-label="Title"
            autoFocus
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            onKeyDown={onTitleKey}
            className="h-11 min-w-0 flex-1 rounded-lg border border-input bg-transparent px-3 text-xl font-semibold tracking-tight outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
          />
          <Button type="submit" className="min-h-11 px-4" disabled={busy}>
            Save
          </Button>
        </form>
      ) : (
        <div className="flex items-center gap-2">
          <h2 className="text-xl font-semibold tracking-tight">{production.title}</h2>
          <Button
            variant="ghost"
            size="icon"
            className="size-11"
            aria-label="Rename"
            onClick={() => {
              setTitle(production.title);
              setRenaming(true);
            }}
          >
            <Pencil aria-hidden />
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <DropdownMenu>
          <DropdownMenuTrigger
            disabled={locked || busy}
            render={<Button variant="outline" className="min-h-11 px-3" />}
          >
            {pending ? "Type" : TYPE_LABEL[production.type]}
            <ChevronDown aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-48">
            <DropdownMenuRadioGroup
              value={pending ? "" : production.type}
              onValueChange={(value: string) => {
                if (value !== production.type || pending) void save({ type: value as ProductionType });
              }}
            >
              {TYPES.map((type) => (
                <DropdownMenuRadioItem key={type} value={type} closeOnClick className="min-h-11">
                  {TYPE_LABEL[type]}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
        <DropdownMenu>
          <DropdownMenuTrigger disabled={busy} render={<Button variant="outline" className="min-h-11 px-3" />}>
            {maker ? `Made by ${maker.name}` : "Made by…"}
            <ChevronDown aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-64">
            <DropdownMenuRadioGroup
              value={production.entity_id == null ? NO_ONE : String(production.entity_id)}
              onValueChange={(value: string) => {
                const entityId = value === NO_ONE ? null : Number(value);
                if (entityId !== (production.entity_id ?? null)) void save({ entity_id: entityId });
              }}
            >
              {entities.map((entity) => (
                <DropdownMenuRadioItem key={entity.id} value={String(entity.id)} closeOnClick className="min-h-11">
                  {entity.name}
                </DropdownMenuRadioItem>
              ))}
              <DropdownMenuRadioItem value={NO_ONE} closeOnClick className="min-h-11">
                No one
              </DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {production.type_source !== "user" ? (
        <p className="text-sm text-muted-foreground">
          Read from the script. Change either one if it is wrong; a different type reprices every slot.
        </p>
      ) : null}
      {error ? <ErrorNote message={error} /> : null}
    </header>
  );
}
