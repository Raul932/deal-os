import Link from "next/link";
import { io } from "next/cache";
import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { categoryLabel } from "@/lib/creator-pricing";
import { loadErrorMessage } from "@/lib/creators";
import { formatCooldownEnd, type Cooldown } from "@/lib/radar";

export const NO_COOLDOWNS = "No cooldown ends in the next 30 days.";

const TH = "px-3 py-2 text-left text-xs font-medium text-muted-foreground";
// Middle-aligned: the creator link's 44 px touch target would otherwise sit below the other cells.
const TD = "px-3 sm:py-1 sm:align-middle";

/**
 * Roster creators whose cooldown ends in the next 30 days, soonest first, as the backend sorts
 * them (#37): a creator freed from a brand can be pitched to its competitors. Read only.
 */
export async function CooldownList() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let cooldowns: Cooldown[];
  try {
    cooldowns = await unwrap(serverApi.GET("/api/radar/cooldowns"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }

  if (cooldowns.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-border p-6 text-sm text-muted-foreground">
        {NO_COOLDOWNS}
      </p>
    );
  }

  return (
    <table className="w-full border-collapse text-sm">
      <caption className="sr-only">Cooldowns ending in the next 30 days</caption>
      <thead className="max-sm:sr-only">
        <tr className="border-b border-border">
          <th scope="col" className={TH}>
            Creator
          </th>
          <th scope="col" className={TH}>
            Brand
          </th>
          <th scope="col" className={TH}>
            Category
          </th>
          <th scope="col" className={TH}>
            Ends
          </th>
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {cooldowns.map((c) => {
          const end = formatCooldownEnd(c.ends_at, c.days_left);
          return (
            <tr
              key={`${c.creator_id}-${c.brand}-${c.category}`}
              className="flex flex-col gap-1 py-3 sm:table-row sm:py-0"
            >
              <td className={TD}>
                <Link
                  href={`/creators/${c.creator_id}`}
                  className="inline-flex min-h-11 items-center font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  {c.creator_name}
                </Link>
              </td>
              <td className={TD}>{c.brand}</td>
              <td className={`${TD} text-muted-foreground`}>{categoryLabel(c.category)}</td>
              <td className={`${TD} tabular-nums`}>
                <span>Ends {end.date}</span>
                <span className={c.days_left <= 0 ? "font-medium text-severity-soft" : "text-muted-foreground"}>
                  {` · ${end.left}`}
                </span>
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
