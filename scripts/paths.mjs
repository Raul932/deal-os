// Shared paths for the root scripts.
// `.env` and `data/` live in the main checkout. A git worktree resolves to the same
// two paths, so every agent working tree sees the same keys and the same data.
import { execFileSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

/** Root of the working tree this script runs from. */
export const worktreeRoot = path.resolve(here, "..");

function findMainCheckout() {
  try {
    const commonDir = execFileSync(
      "git",
      ["rev-parse", "--path-format=absolute", "--git-common-dir"],
      { cwd: worktreeRoot, encoding: "utf8" },
    ).trim();
    return path.dirname(commonDir);
  } catch {
    return worktreeRoot;
  }
}

/** Root of the main checkout (equal to worktreeRoot outside a worktree). */
export const sharedRoot = findMainCheckout();

export const envFile = path.join(sharedRoot, ".env");

/** Where every cached answer lives (the backend's `cache_root`): `CACHE_DIR`, else the main
 *  checkout's `data/cache`, whatever `DATA_DIR` is (#219). */
export const cacheDir = process.env.CACHE_DIR
  ? path.resolve(process.env.CACHE_DIR)
  : path.join(sharedRoot, "data", "cache");

export const dataDir = process.env.DATA_DIR
  ? path.resolve(process.env.DATA_DIR)
  : path.join(sharedRoot, "data");
