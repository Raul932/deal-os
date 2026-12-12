import { io } from "next/cache";

import { LoadError } from "@/components/LoadError";
import { unwrap } from "@/lib/api";
import { serverApi } from "@/lib/api.server";
import { loadErrorMessage } from "@/lib/creators";
import type { VaultOverview } from "@/lib/vault";
import { VaultBoard } from "./VaultBoard";

/**
 * The organization's Vault from `GET /api/vault/overview`: totals, slots and their deals, own
 * assets. The board shows "No published slots yet" itself, so an empty Vault can still add an
 * event or a track. The sponsor categories (`GET /api/categories`) are what a catalog track
 * can be given; without them a track's categories can still be removed and read again.
 */
export async function VaultView() {
  // Request-time IO (cookie, backend): keep it out of the prerendered shell.
  await io();
  let overview: VaultOverview;
  try {
    overview = await unwrap(serverApi.GET("/api/vault/overview"));
  } catch (error) {
    return <LoadError message={loadErrorMessage(error)} />;
  }
  const categories = await unwrap(serverApi.GET("/api/categories")).catch((): string[] => []);
  return <VaultBoard overview={overview} categories={categories} />;
}
