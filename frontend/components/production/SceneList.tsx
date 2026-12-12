import { ChevronRight, TriangleAlert } from "lucide-react";
import { offerTotalCents } from "@/lib/pricing";
import { formatEurWhole, slotsByScene, type SceneAnalysis, type Slot } from "@/lib/production";
import { SlotCard } from "./SlotCard";

/** Every scene in script order; scenes with slots start open. Unsafe scenes carry no slots. */
export function SceneList({ scenes, slots }: { scenes: SceneAnalysis[]; slots: Slot[] }) {
  const byScene = slotsByScene(slots);
  const ordered = [...scenes].sort((a, b) => a.scene_number - b.scene_number);

  return (
    <div className="flex flex-col gap-3">
      {ordered.map((scene) => {
        const sceneSlots = scene.safety_flag ? [] : (byScene.get(scene.scene_number) ?? []);
        const summary =
          sceneSlots.length === 0
            ? "No slots"
            : `${sceneSlots.length} ${sceneSlots.length === 1 ? "slot" : "slots"} · ${formatEurWhole(
                offerTotalCents(sceneSlots.map((s) => s.value_eur)),
              )}`;
        return (
          <details
            key={scene.scene_number}
            open={sceneSlots.length > 0}
            className="group rounded-xl border border-border bg-background"
          >
            <summary className="flex min-h-11 cursor-pointer list-none items-center gap-3 rounded-xl px-4 py-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
              <ChevronRight
                aria-hidden
                className="size-4 shrink-0 transition-transform group-open:rotate-90 motion-reduce:transition-none"
              />
              <span className="font-semibold">{`Scene ${scene.scene_number}`}</span>
              <span className="min-w-0 flex-1 truncate text-sm text-muted-foreground">
                {scene.heading}
              </span>
              <span className="shrink-0 text-sm tabular-nums text-muted-foreground">{summary}</span>
            </summary>
            <div className="flex flex-col gap-4 px-4 pb-4">
              <p className="text-sm leading-relaxed">{scene.text}</p>
              {scene.safety_flag && (
                <p className="flex items-center gap-2 rounded-lg border border-severity-hard/50 bg-severity-hard/10 p-3 text-sm font-medium">
                  <TriangleAlert aria-hidden className="size-4 shrink-0 text-severity-hard" />
                  {`Unsafe scene: ${scene.safety_reason ?? "no brand placement"}`}
                </p>
              )}
              {sceneSlots.map((slot) => (
                <SlotCard key={slot.id} slot={slot} />
              ))}
            </div>
          </details>
        );
      })}
    </div>
  );
}
