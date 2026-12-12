import { BriefIntake } from "@/components/BriefIntake";

export default function Page() {
  return (
    <section className="flex flex-col gap-8">
      <header className="max-w-2xl">
        <h1 className="text-2xl font-semibold tracking-tight">Deal Room</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          Turn an inbound brief into a priced offer with brand-safe creators.
        </p>
      </header>
      <BriefIntake />
    </section>
  );
}
