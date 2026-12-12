import { Check, Circle, Play } from "lucide-react";
import { io } from "next/cache";
import Link from "next/link";

import { buttonVariants } from "@/components/ui/button";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { getServerOrgId } from "@/lib/org.server";
import {
  canRunBrief,
  checklistSteps, type ChecklistStep,
  type CreatorSummary,
  type SetupStatus,
} from "@/lib/setup";
import { LoadError } from "../LoadError";

/** The setup checklist for the cookie's org, from its counts and its ready creators. */
export async function SetupChecklist() {
  await io();
  const orgId = await getServerOrgId();
  // The org gate shows the first-run screen before this can render without an org.
  if (!orgId) return null;
  let status: SetupStatus;
  let creators: CreatorSummary[];
  try {
    [status, creators] = await Promise.all([
      unwrap(serverApi.GET("/api/orgs/{org_id}", { params: { path: { org_id: Number(orgId) } } })),
      unwrap(serverApi.GET("/api/creators")),
    ]);
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  const ready = creators.filter((c) => c.index_status === "ready").length;
  return <ChecklistView steps={checklistSteps(status, ready)} canRun={canRunBrief(ready)} />;
}

export function ChecklistView({ steps, canRun }: { steps: ChecklistStep[]; canRun: boolean }) {
  const done = steps.filter((s) => s.done).length;
  return (
    <section className="flex flex-col gap-4 rounded-xl border border-border p-5">
      <h2 className="flex items-baseline gap-2 text-lg font-semibold">
        Get set up{" "}
        <span className="text-base font-normal text-muted-foreground tabular-nums">
          {`${done} of ${steps.length} done`}
        </span>
      </h2>
      <ol className="flex flex-col gap-3">
        {steps.map((s) => (
          <li key={s.id} className="flex items-start gap-3">
            {s.done ? (
              <Check aria-hidden className="mt-0.5 size-5 shrink-0 text-severity-clean" />
            ) : (
              <Circle aria-hidden className="mt-0.5 size-5 shrink-0 text-muted-foreground" />
            )}
            <div>
              <p className={s.done ? "text-muted-foreground" : "font-medium"}>
                {s.label}
                <span className="sr-only">{s.done ? ": Done" : ": To do"}</span>
              </p>
              {s.note ? <p className="text-sm text-muted-foreground">{s.note}</p> : null}
            </div>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-3">
        <Link
          href="/deal-room"
          className={buttonVariants({
            variant: canRun ? "default" : "outline",
            className: "min-h-11 gap-2 px-4",
          })}
        >
          <Play aria-hidden />
          Run your first brief
        </Link>
        {canRun ? null : (
          <p className="text-sm text-muted-foreground">Works once a creator is ready</p>
        )}
      </div>
    </section>
  );
}
