import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { type ProductionAnalysis } from "@/lib/production";
import { approvedCount } from "@/lib/slot-review";
import { BudgetRecoveryBar } from "./BudgetRecoveryBar";
import { PublishToVault } from "./PublishToVault";
import { SceneList } from "./SceneList";
import { SlotRequestsProvider } from "./SlotRequests";

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * One production's analysis from `GET /api/productions/{id}`: the Budget Recovery Bar and the
 * scenes with their sponsor slots. Internal slots get their own panel in Phase 3.
 */
export async function ProductionResults({ productionId }: { productionId: number }) {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let analysis: ProductionAnalysis;
  try {
    analysis = await unwrap(
      serverApi.GET("/api/productions/{production_id}", {
        params: { path: { production_id: productionId } },
      }),
    );
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  const { production, scenes, slots } = analysis;
  const details = [
    capitalize(production.type.replaceAll("_", " ")),
    production.entity_name,
    production.cast.length > 0 &&
      `Cast: ${production.cast.map((c) => (c.character ? `${c.name} as ${c.character}` : c.name)).join(", ")}`,
  ].filter(Boolean);

  return (
    <div className="flex flex-col gap-6">
      <header>
        <h2 className="text-xl font-semibold tracking-tight">{production.title}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{details.join(" · ")}</p>
      </header>
      <SlotRequestsProvider>
        <BudgetRecoveryBar recovery={analysis.budget_recovery}>
          <PublishToVault productionId={production.id} approved={approvedCount(slots)} />
        </BudgetRecoveryBar>
        <SceneList scenes={scenes} slots={slots} />
      </SlotRequestsProvider>
    </div>
  );
}
