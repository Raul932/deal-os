// Shares the gitignored data directory between laptops through a GitHub Release asset.
//   pnpm data:push   zip the data directory and upload it
//   pnpm data:pull   download the latest snapshot and unpack it over the data directory
// Stop the backend before pulling: SQLite keeps the database file open.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, statSync } from "node:fs";
import path from "node:path";
import { dataDir, worktreeRoot } from "./paths.mjs";

const RELEASE = "data-snapshot";
const ARCHIVE = "data-snapshot.tar.gz";
// image-store holds every generated picture once (#219), so no laptop pays for one twice.
// Raw MP4s (media/tiktok) stay local: they are large and can be downloaded again.
const ENTRIES = ["deal_os.db", "chroma", "cache", "image-store", "image-store", "media/sheets", "media/frames", "media/previews"];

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
  if (present.length === 0) {
    console.error(`Nothing to push: none of ${ENTRIES.join(", ")} exist in ${dataDir}`);
    process.exit(1);
  }
  rmSync(path.join(dataDir, ARCHIVE), { force: true });
  run(tar, ["-czf", ARCHIVE, ...present], dataDir);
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
  run(tar, ["-xzf", ARCHIVE], dataDir);
  rmSync(path.join(dataDir, ARCHIVE), { force: true });
  console.log(`Snapshot unpacked into ${dataDir}`);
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
