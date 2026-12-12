"use client";

import { Clapperboard, ImageUp, LoaderCircle } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState, type ChangeEvent } from "react";

import { Button } from "@/components/ui/button";
import { ApiError, api, unwrap } from "@/lib/api";
import { brandKey, foldName } from "@/lib/brief-form";
import type { Slot } from "@/lib/production";
import { actionErrorMessage } from "@/lib/setup";
import { cn } from "@/lib/utils";
import type { components } from "@/lib/types";

type SlotPreview = components["schemas"]["SlotPreview"];
type Variant = SlotPreview["variant"];
export type PreviewSlot = Pick<Slot, "id" | "previews" | "status" | "safety_flag" | "is_internal">;

const OTHER = "__other__";
const VARIANTS: readonly { value: Variant; label: string }[] = [
  { value: "subtle", label: "Subtle" },
  { value: "hero", label: "Hero" },
];
/** The backend's limit (`images.MAX_PACKSHOT_BYTES`): a bigger file is refused before sending. */
const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const TOO_BIG = "The image is over 5 MB. Choose a smaller one.";
/** How long a typed brand waits before its product image is looked up. */
const TYPING_DELAY_MS = 300;

/** The last preview made for `brand` (folded, as the backend compares) and `variant`. */
function findPreview(previews: readonly SlotPreview[], brand: string, variant: Variant): SlotPreview | undefined {
  const key = foldName(brand);
  return previews.findLast((p) => p.variant === variant && foldName(p.brand) === key);
}

/** `brands`, then the brands of the slot's previews that are not among them, each once. */
function brandOptions(brands: readonly string[], previews: readonly SlotPreview[]): string[] {
  const seen = new Set(brands.map(brandKey));
  const options = [...brands];
  for (const p of previews) {
    const key = brandKey(p.brand);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    options.push(p.brand);
  }
  return options;
}

/**
 * A slot's concept preview: pick a brand and Subtle or Hero, see the preview already made, or
 * make it. A brand with no product image gets a file picker instead of Generate. Renders nothing
 * for an internal, unsafe or rejected slot, which the backend never previews. It opens on the
 * newest preview, whose brand is listed even when `brands` leaves it out.
 */
export function PreviewPanel({
  slot,
  brands,
  heading = "h3",
}: {
  slot: PreviewSlot;
  /** The brands to offer, in order; "Other brand" lets the user type any name. */
  brands: readonly string[];
  /** The heading element, to fit the page's outline. */
  heading?: "h3" | "h5";
}) {
  if (slot.is_internal || slot.safety_flag || slot.status === "rejected") return null;
  return <PreviewBlock slot={slot} brands={brands} heading={heading} />;
}

function PreviewBlock({
  slot,
  brands,
  heading: Heading,
}: {
  slot: PreviewSlot;
  brands: readonly string[];
  heading: "h3" | "h5";
}) {
  const router = useRouter();
  const headingId = useId();
  const otherId = useId();
  const fileInput = useRef<HTMLInputElement>(null);
  const lock = useRef(false);
  const abort = useRef<AbortController | null>(null);
  const options = brandOptions(brands, slot.previews);
  const [picked, setPicked] = useState<string>(() => {
    const newest = slot.previews.at(-1);
    const key = newest ? brandKey(newest.brand) : null;
    return options.find((o) => brandKey(o) === key) ?? options[0] ?? OTHER;
  });
  const [typed, setTyped] = useState("");
  const [variant, setVariant] = useState<Variant>(() => slot.previews.at(-1)?.variant ?? "hero");
  // Previews made on this visit, shown at once (the page's refresh brings them in too).
  const [made, setMade] = useState<SlotPreview[]>([]);
  // Whether a brand has a product image, by folded name; null when the check failed.
  const [images, setImages] = useState<Record<string, boolean | null>>({});
  const [pending, setPending] = useState<"generate" | "upload" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // A refresh can bring a new brand list: a choice no longer in it falls back to the first.
  const choice = picked === OTHER || options.includes(picked) ? picked : (options[0] ?? OTHER);
  const brand = (choice === OTHER ? typed : choice).trim();
  const key = foldName(brand);
  const previews = [...slot.previews, ...made];
  const shown = brand ? findPreview(previews, brand, variant) : undefined;
  // A brand that already has a preview had a product image: no need to ask.
  const hasImage = key in images ? images[key] : previews.some((p) => foldName(p.brand) === key) || undefined;
  const busy = pending !== null;

  // Ask whether the chosen brand has a product image, once per brand.
  useEffect(() => {
    if (!brand || hasImage !== undefined) return;
    const controller = new AbortController();
    const timer = setTimeout(
      () => {
        void (async () => {
          let answer: boolean | null;
          try {
            const [check] = await unwrap(
              api.GET("/api/packshots/check", { params: { query: { brand: [brand] } }, signal: controller.signal }),
            );
            answer = check?.has_image ?? null;
          } catch {
            answer = null; // Unknown: Generate stays, and the backend says what is missing.
          }
          if (!controller.signal.aborted) setImages((known) => ({ ...known, [foldName(brand)]: answer }));
        })();
      },
      choice === OTHER ? TYPING_DELAY_MS : 0,
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [brand, choice, hasImage]);

  // Leaving the page (or hiding it in Activity) stops the request in flight and drops the
  // transient state, so coming back never shows a panel stuck busy.
  useEffect(
    () => () => {
      abort.current?.abort();
      abort.current = null;
      lock.current = false;
      setPending(null);
      setError(null);
      setNotice(null);
    },
    [],
  );

  /** One request at a time; the result, or null when it failed or was abandoned. */
  async function run<T>(
    kind: "generate" | "upload",
    request: (signal: AbortSignal) => Promise<T>,
    onError: (err: unknown) => string,
  ): Promise<T | null> {
    if (lock.current) return null;
    lock.current = true;
    const controller = new AbortController();
    abort.current = controller;
    setPending(kind);
    setError(null);
    setNotice(null);
    try {
      const result = await request(controller.signal);
      return controller.signal.aborted ? null : result;
    } catch (err) {
      if (!controller.signal.aborted) setError(onError(err));
      return null;
    } finally {
      if (abort.current === controller) {
        abort.current = null;
        lock.current = false;
        setPending(null);
      }
    }
  }

  async function generate() {
    if (!brand) return;
    const preview = await run(
      "generate",
      (signal) =>
        unwrap(
          api.POST("/api/slots/{slot_id}/preview", {
            params: { path: { slot_id: slot.id } },
            body: { brand, variant },
            signal,
          }),
        ),
      actionErrorMessage,
    );
    if (!preview) return;
    setMade((list) => [...list, preview]);
    router.refresh();
  }

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Reset so picking the same file again fires another change.
    event.target.value = "";
    if (!file || !brand || lock.current) return;
    setNotice(null);
    if (file.type && !file.type.startsWith("image/")) {
      setError("The file is not an image. Choose a PNG or a JPEG.");
      return;
    }
    if (file.size > MAX_IMAGE_BYTES) {
      setError(TOO_BIG);
      return;
    }
    const form = new FormData();
    form.set("brand", brand);
    form.set("file", file);
    const target = brand;
    const saved = await run(
      "upload",
      (signal) =>
        unwrap(
          api.POST("/api/packshots", {
            // The endpoint is multipart; openapi-fetch passes FormData through untouched.
            body: { brand: target, file } as never,
            bodySerializer: () => form,
            signal,
          }),
        ),
      (err) => (err instanceof ApiError && err.status === 413 ? TOO_BIG : actionErrorMessage(err)),
    );
    if (!saved) return;
    setImages((known) => ({ ...known, [foldName(target)]: true }));
    setNotice(`Product image added for ${target}.`);
  }

  const needsImage = !shown && hasImage === false;

  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <Heading id={headingId} className="text-xs font-medium text-muted-foreground">
          Concept preview
        </Heading>
        <div role="group" aria-label="Variant" className="ml-auto inline-flex overflow-hidden rounded-lg border border-input">
          {VARIANTS.map((v) => (
            <button
              key={v.value}
              type="button"
              aria-pressed={variant === v.value}
              disabled={busy}
              onClick={() => {
                setVariant(v.value);
                setError(null);
              }}
              className={cn(
                "min-h-8 px-3 text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
                variant === v.value ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {v.label}
            </button>
          ))}
        </div>
      </div>

      <div className="relative aspect-video overflow-hidden rounded-lg bg-muted" aria-busy={pending === "generate"}>
        {pending === "generate" ? (
          <p role="status" className="flex size-full items-center justify-center gap-2 text-sm text-muted-foreground">
            <LoaderCircle aria-hidden className="size-5 animate-spin text-primary motion-reduce:animate-none" />
            Making the image…
          </p>
        ) : shown ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element -- remote preview, any host */}
            <img
              src={shown.image_url}
              alt={`${shown.brand} ${shown.variant} concept preview`}
              className="size-full object-cover"
            />
            <span className="absolute bottom-2 left-2 rounded-md bg-background/85 px-2 py-0.5 text-xs font-medium">
              Concept preview
            </span>
          </>
        ) : (
          <p className="flex size-full flex-col items-center justify-center gap-1.5 px-4 text-center text-xs text-muted-foreground">
            <Clapperboard aria-hidden className="size-5" />
            {brand ? `No preview for ${brand} yet` : "Type a brand to make its preview."}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Brand for the preview"
          value={choice}
          disabled={busy}
          onChange={(e) => {
            setPicked(e.target.value);
            setError(null);
            setNotice(null);
          }}
          className="h-9 min-w-0 max-w-full rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {options.map((b) => (
            <option key={b} value={b}>
              {b}
            </option>
          ))}
          <option value={OTHER}>Other brand…</option>
        </select>
        {choice === OTHER && (
          <>
            <label htmlFor={otherId} className="sr-only">
              Brand name
            </label>
            <input
              id={otherId}
              value={typed}
              disabled={busy}
              placeholder="Brand name"
              autoComplete="off"
              onChange={(e) => {
                setTyped(e.target.value);
                setError(null);
                setNotice(null);
              }}
              className="h-9 w-40 min-w-0 rounded-lg border border-input bg-background px-2.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </>
        )}
        {!needsImage && !shown && (
          <Button
            type="button"
            variant="outline"
            disabled={busy || !brand}
            onClick={() => void generate()}
            className="min-h-9 px-3"
          >
            Generate preview
          </Button>
        )}
      </div>

      {shown && <p className="text-xs text-muted-foreground">Made once per brand and variant, then kept.</p>}

      {needsImage && (
        <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-dashed border-input p-3 text-xs text-muted-foreground">
          <p className="min-w-0 flex-1">{`${brand} has no product image yet. Add one (PNG or JPEG, up to 5 MB) to make its preview.`}</p>
          <input
            ref={fileInput}
            type="file"
            accept="image/png,image/jpeg"
            aria-label={`Product image for ${brand}`}
            disabled={busy}
            onChange={(e) => void upload(e)}
            className="sr-only"
            tabIndex={-1}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => fileInput.current?.click()}
            className="min-h-8 gap-1.5 px-3"
          >
            <ImageUp aria-hidden className="size-3.5" />
            {pending === "upload" ? "Adding…" : "Choose image"}
          </Button>
        </div>
      )}

      {notice && (
        <p role="status" className="text-xs text-severity-clean">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </section>
  );
}
