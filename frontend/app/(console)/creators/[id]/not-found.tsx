import { BackToCreators } from "./back-link";

export default function NotFound() {
  return (
    <section className="flex flex-col gap-4">
      <BackToCreators />
      <h1 className="text-2xl font-semibold tracking-tight">Creator not found</h1>
      <p className="text-sm text-muted-foreground">
        This creator is not in the selected organization, or the link is wrong.
      </p>
    </section>
  );
}
