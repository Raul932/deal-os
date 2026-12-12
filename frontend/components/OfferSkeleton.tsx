const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the deal loads: header, brief, cards and the rail. No names, no euros. */
export function OfferSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading offer" className="flex flex-col gap-8">
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <div className={`${block} h-4 w-24`} />
          <div className="flex items-center gap-3">
            <div className={`${block} h-7 w-64`} />
            <div className={`${block} h-9 w-24 rounded-lg`} />
          </div>
          <div className={`${block} h-4 w-40`} />
        </div>
        <div className="grid gap-x-8 gap-y-3 rounded-xl border border-border bg-card p-5 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="flex flex-col gap-1.5">
              <div className={`${block} h-3 w-20`} />
              <div className={`${block} h-4 w-40`} />
            </div>
          ))}
        </div>
        <div className={`${block} h-11 w-48 rounded-lg`} />
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
        <div className="flex flex-col gap-4">
          <div className={`${block} h-6 w-48`} />
          <div className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
            {Array.from({ length: 4 }, (_, i) => (
              <div key={i} className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
                <div className="flex items-center gap-3">
                  <div className={`${block} size-12 rounded-full`} />
                  <div className={`${block} h-4 w-32`} />
                </div>
                <div className={`${block} h-11 w-28 rounded-full`} />
                <div className={`${block} h-20 w-full`} />
              </div>
            ))}
          </div>
        </div>
        <div className="flex flex-col gap-6">
          <div className={`${block} h-64 rounded-xl`} />
          <div className={`${block} h-40 rounded-xl`} />
        </div>
      </div>
    </div>
  );
}
