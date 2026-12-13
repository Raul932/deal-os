const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the creators load. No numbers, no names. */
export function CreatorListSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading creators" className={GRID}>
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4">
          <div className="flex items-center gap-3">
            <div className={`${block} size-14 rounded-xl`} />
            <div className="flex flex-col gap-1.5">
              <div className={`${block} h-4 w-32`} />
              <div className={`${block} h-3 w-24`} />
            </div>
          </div>
          <div className={`${block} h-10 w-full`} />
          <div className={`${block} h-3 w-48`} />
          <div className={`${block} h-5 w-28 rounded-full`} />
        </div>
      ))}
    </div>
  );
}

export function CreatorProfileSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading creator" className="flex flex-col gap-8">
      <div className="flex items-center gap-4">
        <div className={`${block} size-16 rounded-2xl`} />
        <div className="flex flex-col gap-2">
          <div className={`${block} h-6 w-48`} />
          <div className={`${block} h-4 w-32`} />
          <div className={`${block} h-3 w-40`} />
        </div>
      </div>
      <div className={`${block} h-48 w-full rounded-xl`} />
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className={`${block} h-12`} />
        ))}
      </div>
      <div className={`${block} h-32 w-full`} />
    </div>
  );
}

/** The cards' grid, shared by the list and its skeleton. */
export const GRID = "grid gap-3 sm:grid-cols-2 xl:grid-cols-3";
