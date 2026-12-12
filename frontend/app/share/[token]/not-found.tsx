export default function NotFound() {
  return (
    <main className="light-sheet min-h-screen bg-muted px-4 py-12">
      <section className="mx-auto flex w-full max-w-3xl flex-col gap-2 rounded-lg border border-border bg-card p-10">
        <h1 className="text-2xl font-semibold tracking-tight">Offer not found</h1>
        <p className="text-sm text-muted-foreground">
          This link doesn&apos;t open an offer. Ask the person who sent it for a new one.
        </p>
      </section>
    </main>
  );
}
