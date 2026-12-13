// Shares the gitignored data directory between laptops through a GitHub Release asset.
//   pnpm data:push   zip the data directory and upload it
//   pnpm data:pull   download the latest snapshot and unpack it over the data directory
// Stop the backend before pulling: SQLite keeps the database file open.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import { cacheDir, dataDir, worktreeRoot } from "./paths.mjs";

const RELEASE = "data-snapshot";
const ARCHIVE = "data-snapshot.tar.gz";
// Raw MP4s (media/tiktok) stay local: they are large and can be downloaded again.
// The answer cache is not in this list: it is packed from `cacheDir` (CACHE_DIR, else the main
// checkout's data/cache), the folder the backend really reads, not from `dataDir`.
const ENTRIES = ["deal_os.db", "chroma", "media/sheets", "media/frames", "media/previews"];
const CACHE_ENTRY = "cache";

// Windows ships bsdtar in System32. Git Bash puts GNU tar first on PATH, which reads "C:" as a host.
const tar =
  process.platform === "win32"
    ? path.join(process.env.SystemRoot ?? "C:\\Windows", "System32", "tar.exe")
    : "tar";

function run(command, args, cwd) {
  execFileSync(command, args, { cwd, stdio: "inherit" });
}

function releaseExists() {
  try {
    execFileSync("gh", ["release", "view", RELEASE], { cwd: worktreeRoot, stdio: "ignore" });
    return true;
  } catch {
    return false;
  }
}

function push() {
  const present = ENTRIES.filter((entry) => existsSync(path.join(dataDir, entry)));
  const withCache = existsSync(cacheDir);
  if (present.length === 0 && !withCache) {
    console.error(`Nothing to push: none of ${ENTRIES.join(", ")} exist in ${dataDir}, and no cache in ${cacheDir}`);
    process.exit(1);
  }
  if (withCache) {
    if (path.basename(cacheDir) !== CACHE_ENTRY) {
      console.error(`CACHE_DIR must end in "${CACHE_ENTRY}" to be packed: ${cacheDir}`);
      process.exit(1);
    }
    present.push(CACHE_ENTRY);
  }
  rmSync(path.join(dataDir, ARCHIVE), { force: true });
  const tarArgs = ["-czf", ARCHIVE, ...present.filter((entry) => entry !== CACHE_ENTRY)];
  if (withCache) tarArgs.push("-C", path.dirname(cacheDir), CACHE_ENTRY);
  run(tar, tarArgs, dataDir);
  const sizeMb = (statSync(path.join(dataDir, ARCHIVE)).size / 1024 / 1024).toFixed(1);
  console.log(`Packed ${present.join(", ")} (${sizeMb} MB)`);

  if (!releaseExists()) {
    run(
      "gh",
      ["release", "create", RELEASE, "--title", "Data snapshot", "--notes", "Latest indexed data. Replaced by pnpm data:push.", "--latest=false"],
      worktreeRoot,
    );
  }
  run("gh", ["release", "upload", RELEASE, path.join(dataDir, ARCHIVE), "--clobber"], worktreeRoot);
  rmSync(path.join(dataDir, ARCHIVE), { force: true });
  console.log("Snapshot uploaded. The other laptop runs: pnpm data:pull");
}

function pull() {
  mkdirSync(dataDir, { recursive: true });
  run("gh", ["release", "download", RELEASE, "--pattern", ARCHIVE, "--dir", dataDir, "--clobber"], worktreeRoot);
  // Everything but the cache goes into the data folder, the cache into the shared cache folder.
  run(tar, ["-xzf", ARCHIVE, `--exclude=${CACHE_ENTRY}`], dataDir);
  if (path.basename(cacheDir) === CACHE_ENTRY) {
    mkdirSync(path.dirname(cacheDir), { recursive: true });
    run(tar, ["-xzf", path.join(dataDir, ARCHIVE), "-C", path.dirname(cacheDir), CACHE_ENTRY], dataDir);
  }
  rmSync(path.join(dataDir, ARCHIVE), { force: true });
  console.log(`Snapshot unpacked into ${dataDir} (cache into ${cacheDir})`);
}

const action = process.argv[2];
if (action === "push") {
  push();
} else if (action === "pull") {
  pull();
} else {
  console.error("Usage: node scripts/data.mjs push|pull");
  process.exit(1);
}
