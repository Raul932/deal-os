"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { ErrorNote } from "@/components/BriefIntake";
import { Button } from "@/components/ui/button";
import { formatViews, type CreatorSummary } from "@/lib/creators";
import type { ProductionAnalysis, Slot } from "@/lib/production";
import { useProductionRuns } from "@/lib/production-runs";
import { updateProduction, type ProductionUpdate } from "@/lib/production-update";
import { actionErrorMessage } from "@/lib/setup";
import { CastPicker } from "./CastPicker";

type Production = ProductionAnalysis["production"];
type CastMember = Production["cast"][number];
type CastInput = { creator_id: number; character: string | null };
export type CharacterSlots = ProductionAnalysis["characters"][number];
export type CastSuggestion = ProductionAnalysis["cast_suggestions"][number];

export const CAST_EXPLAINER =
  "Naming who plays a character does two things: that character's slots are priced by the creator's reach, and the creator's recent paid deals block rival sponsors, with the post as proof.";

/** A character's name as the slots and the cast compare it: trimmed, case ignored. */
export const characterKey = (name: string | null | undefined) => (name ?? "").trim().toLowerCase();

const asInput = (m: CastMember): CastInput => ({ creator_id: m.creator_id, character: m.character ?? null });

/**
 * The cast after `creatorId` takes `character` (null: no character): a creator holds one row only,
 * and a character one creator, so both of their old rows go.
 */
export function withMember(cast: readonly CastMember[], creatorId: number, character: string | null): CastInput[] {
  const key = character === null ? null : characterKey(character);
  return [
    ...cast
      .filter((m) => m.creator_id !== creatorId && (key === null || characterKey(m.character) !== key))
      .map(asInput),
    { creator_id: creatorId, character },
  ];
}

export function withoutMember(cast: readonly CastMember[], creatorId: number): CastInput[] {
  return cast.filter((m) => m.creator_id !== creatorId).map(asInput);
}

/** The distinct rival brands the cast's paid deals block, over the sponsor slots. */
export function blockedBrands(slots: readonly Slot[]): string[] {
  return [...new Set(slots.flatMap((s) => s.blocked_brands.map((b) => b.brand)))];
}

function reach(member: CastMember): string {
  const views = `${formatViews(member.median_views_10)} median views`;
  return member.reach_uplift_percent > 0 ? `${views}, slots +${member.reach_uplift_percent}%` : views;
}

/**
 * Cast per character, on the results (#116): one row per character of the script that has a
 * slot, each taking one roster creator; cast members with no character follow. Roster creators
 * named in the script are suggested, never cast until "Add". Every change sends the whole cast
 * (or the dismissed list) and the analysis re-runs on the server, so prices and blocked sponsors
 * follow; the box is locked while it runs.
 */
export function CastBox({
  production,
  characters,
  suggestions,
  slots,
  roster,
  disabled = false,
}: {
  production: Production;
  characters: readonly CharacterSlots[];
  suggestions: readonly CastSuggestion[];
  slots: readonly Slot[];
  roster: readonly CreatorSummary[];
  disabled?: boolean;
}) {
  const router = useRouter();
  const runs = useProductionRuns();
  const [saving, setSaving] = useState(false);
  const [refreshing, startRefresh] = useTransition();
  const [error, setError] = useState<string | null>(null);
  const locked = disabled || saving || refreshing;
  const { cast } = production;

  async function save(body: ProductionUpdate) {
    if (saving) return;
    setSaving(true);
    setError(null);
    try {
      await updateProduction(production.id, body);
      if ("cast" in body) void runs.refresh();
      startRefresh(() => router.refresh());
    } catch (err) {
      setError(actionErrorMessage(err));
    } finally {
      setSaving(false);
    }
  }

  const setCast = (next: CastInput[]) => void save({ cast: next });
  const keys = new Set(characters.map((c) => characterKey(c.name)));
  const byCharacter = (name: string) => cast.find((m) => characterKey(m.character) === characterKey(name));
  const others = cast.filter((m) => !keys.has(characterKey(m.character)));
  const blocked = blockedBrands(slots);

  return (
    <section aria-labelledby="cast-heading" className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
      <div>
        <h3 id="cast-heading" className="text-base font-semibold">
          Cast
        </h3>
        <p className="text-sm text-muted-foreground">Optional. The characters come from the script.</p>
      </div>

      {characters.length > 0 || others.length > 0 ? (
        <ul aria-label="Cast" className="flex flex-col divide-y divide-border">
          {characters.map((character) => {
            const member = byCharacter(character.name);
            return (
              <li key={character.name} className="flex flex-wrap items-center gap-3 py-2">
                <div className="min-w-32">
                  <p className="text-sm font-medium">{character.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {character.slots === 1 ? "1 slot" : `${character.slots} slots`}
                  </p>
                </div>
                <CastPicker
                  label={`Choose who plays ${character.name}`}
                  roster={roster}
                  value={member?.creator_id ?? null}
                  disabled={locked}
                  onPick={(id) =>
                    setCast(
                      id === null
                        ? withoutMember(cast, member!.creator_id)
                        : withMember(cast, id, character.name),
                    )
                  }
                />
                {member ? <p className="text-sm text-muted-foreground tabular-nums">{reach(member)}</p> : null}
              </li>
            );
          })}
          {others.map((member) => (
            <li key={member.creator_id} className="flex flex-wrap items-center gap-3 py-2">
              <div className="min-w-32">
                <p className="text-sm font-medium">{member.character ?? "No character"}</p>
              </div>
              <CastPicker
                label="Choose a creator"
                roster={roster}
                value={member.creator_id}
                disabled={locked}
                onPick={(id) =>
                  setCast(
                    id === null
                      ? withoutMember(cast, member.creator_id)
                      : withMember(withoutMemberRows(cast, member.creator_id), id, member.character ?? null),
                  )
                }
              />
              <p className="text-sm text-muted-foreground tabular-nums">{reach(member)}</p>
            </li>
          ))}
        </ul>
      ) : null}

      <div>
        <CastPicker
          label="Add a creator with no character"
          roster={roster.filter((c) => !cast.some((m) => m.creator_id === c.id))}
          value={null}
          disabled={locked}
          onPick={(id) => id !== null && setCast(withMember(cast, id, null))}
        />
      </div>

      {suggestions.length > 0 ? (
        <ul aria-label="Suggestions" className="flex flex-col gap-2">
          {suggestions.map((s) => (
            <li key={s.creator_id} className="flex flex-wrap items-center gap-3 rounded-lg bg-muted px-3 py-2 text-sm">
              <span className="min-w-0 flex-1">
                {s.character
                  ? `${s.name} is named in the script. Add to cast as ${s.character}?`
                  : `${s.name} is named in the script. Add to cast?`}
              </span>
              <Button
                variant="outline"
                className="min-h-11 px-4"
                disabled={locked}
                aria-label={`Add ${s.name}`}
                onClick={() => setCast(withMember(cast, s.creator_id, s.character ?? null))}
              >
                Add
              </Button>
              <Button
                variant="ghost"
                className="min-h-11 px-4"
                disabled={locked}
                aria-label={`Dismiss ${s.name}`}
                onClick={() =>
                  void save({ dismissed_cast: [...new Set([...(production.dismissed_cast ?? []), s.creator_id])] })
                }
              >
                Dismiss
              </Button>
            </li>
          ))}
        </ul>
      ) : null}

      {cast.length === 0 ? (
        <p className="text-sm text-muted-foreground">{CAST_EXPLAINER}</p>
      ) : blocked.length > 0 ? (
        <p className="text-sm">
          {blocked.length === 1
            ? `1 rival sponsor is now blocked by this cast's recent paid deals: ${blocked[0]}.`
            : `${blocked.length} rival sponsors are now blocked by this cast's recent paid deals: ${blocked.join(", ")}.`}
        </p>
      ) : null}

      {error ? <ErrorNote message={error} /> : null}
    </section>
  );
}

/** The cast as inputs with one creator's row taken out, kept as members for `withMember`. */
function withoutMemberRows(cast: readonly CastMember[], creatorId: number): CastMember[] {
  return cast.filter((m) => m.creator_id !== creatorId);
}
