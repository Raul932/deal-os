const block = "animate-pulse rounded-md bg-muted motion-reduce:animate-none";

/** Stand-in for a Setup list while it loads. No names, no counts. */
export function SetupListSkeleton({ label }: { label: string }) {
  return (
    <div aria-busy="true" aria-label={`Loading ${label}`} className="flex flex-col gap-4">
      <div className={`${block} h-6 w-36`} />
      <div className="divide-y divide-border rounded-xl border border-border">
        {Array.from({ length: 3 }, (_, i) => (
          <div key={i} className="flex min-h-14 flex-col justify-center gap-2 px-4 py-2">
            <div className={`${block} h-4 w-40`} />
            <div className={`${block} h-3 w-24`} />
          </div>
        ))}
      </div>
    </div>
  );
}
