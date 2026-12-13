import { io } from "next/cache";

import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import { paidPostsLine, type Sponsor } from "@/lib/setup";
import { LoadError } from "../LoadError";
import { AddSponsor } from "./AddSponsor";
import { CsvImport } from "./CsvImport";
import { DeleteRowButton } from "./DeleteRowButton";
import { ROW, SetupSection } from "./SetupSection";

const SHOWN_COMPETITORS = 3;

function competitorLine(competitors: string[]): string {
  const shown = competitors.slice(0, SHOWN_COMPETITORS).join(", ");
  const rest = competitors.length - SHOWN_COMPETITORS;
  return rest > 0 ? `${shown} +${rest}` : shown;
}

/** The roster's sponsors from `GET /api/sponsors` (#182): market brands stay out. */
export async function SponsorList() {
  await io();
  let sponsors: Sponsor[];
  try {
    sponsors = await unwrap(serverApi.GET("/api/sponsors"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  return (
    <SetupSection
      title="Sponsors"
      count={sponsors.length}
      empty="No sponsors yet."
      before={
        <>
          <AddSponsor knownCategories={[...new Set(sponsors.map((s) => s.category))]} />
          <CsvImport
            path="/api/sponsors/import"
            label="Import sponsors from CSV"
            columns="brand, category, competitors, adjacent_categories, cooldown_days, budget_tier, age_restriction, is_ecosystem_partner, notes"
          />
        </>
      }
    >
      {sponsors.map((s) => (
        <li key={s.id} className={ROW}>
          <div className="min-w-0">
            <p className="flex items-baseline gap-2">
              <span className="truncate font-medium">{s.brand}</span>
              <span className="text-sm text-muted-foreground">{s.category}</span>
            </p>
            <p className="text-sm text-muted-foreground">
              <span>{paidPostsLine(s)}</span>
              <span aria-hidden> · </span>
              {s.competitors.length > 0 ? <span>{competitorLine(s.competitors)}</span> : null}
              {s.competitors.length > 0 ? <span aria-hidden> · </span> : null}
              <span>{`${s.cooldown_days} days cooldown`}</span>
            </p>
          </div>
          <DeleteRowButton path="/api/sponsors/{sponsor_id}" id={s.id} label={s.brand} />
        </li>
      ))}
    </SetupSection>
  );
}
