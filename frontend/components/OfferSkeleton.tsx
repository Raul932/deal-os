const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the offer loads. No names, no euros. */
export function OfferSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading offer" className="flex flex-col gap-8">
      <div className="flex flex-col gap-2">
        <div className={`${block} h-7 w-64`} />
        <div className={`${block} h-4 w-48`} />
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-[1fr_20rem]">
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
        <div className={`${block} h-48 rounded-xl`} />
      </div>
    </div>
  );
}
