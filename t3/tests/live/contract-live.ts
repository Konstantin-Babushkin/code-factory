// Entry of `make contract.live` (cf-ports task 10): node t3/tests/live/contract-live.ts [--config <dir>] [scene ...]
// Runs the live scenes (all of them, or the named ones) against the live systems of this host and exits 1 when one
// failed. A scene whose secret or system is not on this host is skipped with a line saying what is missing.
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

import { createHost } from "../../workflows/lib/ports/host.ts";
import { runScenes } from "./runner.ts";
import { allScenes } from "./scenes.ts";

const MAX_ATTEMPTS = 3;
const BACKOFF_MS = 5_000;

const args = process.argv.slice(2);
const configAt = args.indexOf("--config");
const configDir = configAt >= 0 ? args[configAt + 1] : `${process.env.T3_WORKFLOWS ?? `${homedir()}/.t3/workflows`}/config`;
const named = args.filter((a, i) => !a.startsWith("--") && args[i - 1] !== "--config");
if (configDir === undefined) {
  console.error("usage: contract-live.ts [--config <dir>] [scene ...]");
  process.exit(2);
}

const print = (line: string): void => console.log(line);
const env = {
  configDir,
  t3Dir: fileURLToPath(new URL("../..", import.meta.url)).replace(/\/$/, ""),
  host: createHost({ log: print }),
  now: Date.now,
  log: print,
};
const scenes = allScenes(env).filter((s) => named.length === 0 || named.includes(s.name));
const unknown = named.filter((n) => !scenes.some((s) => s.name === n));
if (unknown.length > 0) {
  console.error(`unknown scene: ${unknown.join(", ")}`);
  process.exit(2);
}

print(`contract.live: config ${configDir}, scenes ${scenes.map((s) => s.name).join(" ")}`);
const { exitCode } = await runScenes(scenes, { maxAttempts: MAX_ATTEMPTS, backoffMs: BACKOFF_MS, sleep: (ms) => new Promise((r) => setTimeout(r, ms)), print });
process.exit(exitCode);
