const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in for the deal history while it loads, in the shape of v0's rows. No brands, no totals. */
export function DealHistorySkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the deals" className="flex flex-col gap-4">
      <div className={`${block} h-6 w-24`} />
      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <div className="flex flex-wrap gap-1">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className={`${block} h-8 w-16 rounded-full`} />
          ))}
        </div>
        <div className={`${block} h-9 w-full rounded-lg md:w-64`} />
      </div>
      <div className="flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="grid grid-cols-1 gap-4 p-4 md:grid-cols-[1.4fr_1fr_1fr_auto] md:items-center">
            <div className="flex items-center gap-3">
              <div className={`${block} size-10 shrink-0 rounded-lg`} />
              <div className="flex flex-col gap-2">
                <div className={`${block} h-4 w-32`} />
                <div className={`${block} h-3 w-40`} />
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <div className={`${block} h-4 w-full`} />
              <div className={`${block} h-1.5 w-full rounded-full`} />
            </div>
            <div className="flex flex-col gap-1.5">
              <div className={`${block} h-3 w-36`} />
              <div className={`${block} h-3 w-24`} />
            </div>
            <div className="flex items-center gap-1">
              <div className={`${block} h-8 w-14 rounded-lg`} />
              <div className={`${block} size-8 rounded-lg`} />
              <div className={`${block} size-8 rounded-lg`} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
