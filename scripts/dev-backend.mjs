// Starts the FastAPI backend with reload, the shared .env and the shared data directory.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { dataDir, envFile, worktreeRoot } from "./paths.mjs";

mkdirSync(dataDir, { recursive: true });

const args = ["run", "uvicorn", "app.main:app", "--reload", "--port", "8000"];
if (existsSync(envFile)) {
  args.push("--env-file", envFile);
} else {
  console.warn(`No .env at ${envFile}: starting without keys.`);
}

const child = spawn("uv", args, {
  cwd: path.join(worktreeRoot, "backend"),
  stdio: "inherit",
  env: { ...process.env, DATA_DIR: dataDir },
});

child.on("exit", (code) => process.exit(code ?? 0));
