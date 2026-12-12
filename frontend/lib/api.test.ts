import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, BackendUnreachableError, ORG_HEADER, unwrap } from "./api";
import { setOrgId } from "./org";

/** A fetch stand-in that records the request and answers with `response`. */
function fakeFetch(response: () => Response | Promise<Response>) {
  const calls: Request[] = [];
  const fetch = vi.fn(async (input: Request) => {
    calls.push(input);
    return response();
  });
  return { fetch, calls };
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

afterEach(() => setOrgId(null));

describe("X-Org-Id", () => {
  it("sends X-Org-Id when an organization is selected", async () => {
    setOrgId("org_1");
    const { fetch, calls } = fakeFetch(() => json(200, { status: "ok" }));
    await api.GET("/health", { fetch });
    expect(calls[0].headers.get(ORG_HEADER)).toBe("org_1");
  });

  it("sends no X-Org-Id when none is selected", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, { status: "ok" }));
    await api.GET("/health", { fetch });
    expect(calls[0].headers.get(ORG_HEADER)).toBeNull();
  });

  it("keeps an explicit X-Org-Id", async () => {
    setOrgId("org_1");
    const { fetch, calls } = fakeFetch(() => json(200, { status: "ok" }));
    await api.GET("/health", { fetch, headers: { [ORG_HEADER]: "other" } });
    expect(calls[0].headers.get(ORG_HEADER)).toBe("other");
  });
});

describe("unwrap", () => {
  it("returns data on 2xx", async () => {
    const { fetch } = fakeFetch(() => json(200, { status: "ok" }));
    await expect(unwrap(api.GET("/health", { fetch }))).resolves.toEqual({ status: "ok" });
  });

  it("throws ApiError with the backend detail", async () => {
    const { fetch } = fakeFetch(() => json(404, { detail: "Offer not found" }));
    const error = await unwrap(api.GET("/health", { fetch })).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(404);
    expect((error as ApiError).message).toContain("Offer not found");
  });

  it("throws ApiError on a non-JSON error body", async () => {
    const { fetch } = fakeFetch(
      () => new Response("<html>boom</html>", { status: 500, headers: { "Content-Type": "text/html" } }),
    );
    const error = await unwrap(api.GET("/health", { fetch })).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    expect((error as ApiError).message).toContain("boom");
  });

  it("throws BackendUnreachableError when fetch fails", async () => {
    const { fetch } = fakeFetch(() => Promise.reject(new TypeError("Failed to fetch")));
    await expect(unwrap(api.GET("/health", { fetch }))).rejects.toBeInstanceOf(
      BackendUnreachableError,
    );
  });

  it("rethrows AbortError", async () => {
    const abort = new DOMException("aborted", "AbortError");
    const { fetch } = fakeFetch(() => Promise.reject(abort));
    await expect(unwrap(api.GET("/health", { fetch }))).rejects.toBe(abort);
  });
});
