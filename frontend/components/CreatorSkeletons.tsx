const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in shapes while the creators load. No numbers, no names. */
export function CreatorListSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading creators" className={GRID}>
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="flex flex-col gap-4 rounded-xl border border-border bg-card p-5">
          <div className="flex items-center gap-3">
            <div className={`${block} size-12 rounded-full`} />
            <div className={`${block} h-4 w-32`} />
          </div>
          <div className={`${block} h-10 w-full`} />
          <div className={`${block} h-7 w-28 rounded-full`} />
        </div>
      ))}
    </div>
  );
}

export function CreatorProfileSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading creator" className="flex flex-col gap-8">
      <div className="flex items-center gap-4">
        <div className={`${block} size-20 rounded-full`} />
        <div className="flex flex-col gap-2">
          <div className={`${block} h-6 w-48`} />
          <div className={`${block} h-4 w-32`} />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} className={`${block} h-16`} />
        ))}
      </div>
      <div className={`${block} h-40 w-full`} />
    </div>
  );
}

/** The cards' grid, shared by the list and its skeleton. */
export const GRID = "grid grid-cols-[repeat(auto-fill,minmax(18rem,1fr))] gap-4";
