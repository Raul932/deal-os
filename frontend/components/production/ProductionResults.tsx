import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage, type CreatorSummary } from "@/lib/creators";
import { type ProductionAnalysis } from "@/lib/production";
import type { Entity } from "@/lib/setup";
import { approvedCount } from "@/lib/slot-review";
import { BudgetRecoveryBar } from "./BudgetRecoveryBar";
import { CastBox } from "./CastBox";
import { ProductionHeader } from "./ProductionHeader";
import { PublishToVault } from "./PublishToVault";
import { RunningAnalysis, RunStatusLine } from "./RunningAnalysis";
import { SceneList } from "./SceneList";
import { SlotRequestsProvider } from "./SlotRequests";

/**
 * One production from `GET /api/productions/{id}`. While its first analysis runs, or when it
 * failed before anything was saved, the page shows the run's steps (#116). Otherwise: the title,
 * type and maker, the cast per character, the Budget Recovery Bar and the scenes with their
 * sponsor slots. A re-run after a type or cast change keeps the results on screen, locked, with
 * a line saying so.
 */
export async function ProductionResults({ productionId }: { productionId: number }) {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let analysis: ProductionAnalysis;
  let entities: Entity[];
  let roster: CreatorSummary[];
  try {
    [analysis, entities, roster] = await Promise.all([
      unwrap(
        serverApi.GET("/api/productions/{production_id}", {
          params: { path: { production_id: productionId } },
        }),
      ),
      unwrap(serverApi.GET("/api/entities")),
      unwrap(serverApi.GET("/api/creators", { params: { query: { is_roster: true } } })),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  const { production, scenes, slots } = analysis;
  const { run } = production;
  if (scenes.length === 0 && run.status !== "ready") return <RunningAnalysis production={production} />;
  const locked = run.status === "analyzing";

  return (
    <div className="flex flex-col gap-6">
      <ProductionHeader production={production} entities={entities} locked={locked} />
      <RunStatusLine productionId={production.id} run={run} />
      <CastBox
        production={production}
        characters={analysis.characters}
        suggestions={analysis.cast_suggestions}
        slots={slots}
        roster={roster}
        disabled={locked}
      />
      <SlotRequestsProvider locked={locked}>
        <BudgetRecoveryBar recovery={analysis.budget_recovery} productionId={production.id}>
          <PublishToVault productionId={production.id} approved={approvedCount(slots)} />
        </BudgetRecoveryBar>
        <SceneList scenes={scenes} slots={slots} cast={production.cast} />
      </SlotRequestsProvider>
    </div>
  );
}
