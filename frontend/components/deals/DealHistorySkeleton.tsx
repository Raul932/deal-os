const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in for the deal history while it loads. No brands, no totals. */
export function DealHistorySkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the deals" className="flex flex-col gap-4">
      <div className={`${block} h-6 w-20`} />
      <div className="flex gap-2">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className={`${block} h-9 w-20 rounded-full`} />
        ))}
      </div>
      <div className="divide-y divide-border rounded-xl border border-border">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className="flex min-h-16 items-center gap-6 px-4 py-3">
            <div className="flex w-48 flex-col gap-2">
              <div className={`${block} h-4 w-32`} />
              <div className={`${block} h-3 w-24`} />
            </div>
            <div className={`${block} h-5 w-14 rounded-full`} />
            <div className="flex w-36 flex-col gap-2">
              <div className={`${block} h-4 w-24`} />
              <div className={`${block} h-1.5 w-full`} />
            </div>
            <div className={`${block} h-4 w-20`} />
          </div>
        ))}
      </div>
    </div>
  );
}
