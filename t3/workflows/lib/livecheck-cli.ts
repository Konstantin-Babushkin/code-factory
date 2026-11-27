// live-check.sh's decisions, one subcommand per call: node livecheck-cli.ts <cmd> <args...>. The server log is
// read by ports/t3log.ts; the only other file reads of live-check are here; every decision is in livecheck.ts (and watch.ts for load failures).
// Standalone process, so static imports are fine (no T3 module cache).
import { missingWorkflows, duplicateWorkflows, latestRegistered, registerSince, workflowVersions } from "./livecheck.ts";
import { createHost } from "./ports/host.ts";
import { createT3Log } from "./ports/t3log.ts";
import { loadFailuresSince } from "./watch.ts";

const host = createHost();

// All rotated files (10 MB each, a rotation every few minutes under load), so a registration
// from before the last rotations is still found when the run skipped the deploy.
const serverLog = (dir: string) => createT3Log({ dir });

const lines = (text: string | undefined): string[] => (text ?? "").split("\n").filter(Boolean);

const field = (json: string, path: string): string => {
  const value = path.split(".").reduce<unknown>((o, k) => (o == null ? o : (o as Record<string, unknown>)[k]), JSON.parse(json));
  return String(value ?? "");
};

const [cmd, ...a] = process.argv.slice(2);
if (cmd === "expected") {
  const dir = `${a[0]}/workflows`;
  const names = host.listFiles(dir, ".ts");
  if (!names.ok) {
    console.error(names.reason);
    process.exit(1);
  }
  const source = names.value.map((f) => { const text = host.readText(`${dir}/${f}`); return text.ok ? text.value : ""; }).join("\n");
  console.log(workflowVersions(source).join("\n"));
} else if (cmd === "registered") {
  const since = Number(a[1]);
  const at = latestRegistered(serverLog(a[0]!).events({ modifiedSinceMs: since }), since);
  if (at !== null) console.log(`${at.atMs}\n${at.workflows.join("\n")}`);
} else if (cmd === "missing") {
  console.log(missingWorkflows(lines(a[0]), lines(a[1])).join("\n"));
} else if (cmd === "duplicates") {
  console.log(duplicateWorkflows(lines(a[0])).join("\n"));
} else if (cmd === "load-failures") {
  const since = Number(a[1]);
  console.log(loadFailuresSince(serverLog(a[0]!).events({ modifiedSinceMs: since }), since).map((f) => `${f.file}: ${f.reason}`).join("\n"));
} else if (cmd === "since") {
  console.log(registerSince(a[0]!, a[1]!, Number(a[2])));
} else if (cmd === "field") {
  console.log(field(a[0]!, a[1]!));
} else {
  console.error("usage: livecheck-cli.ts expected|registered|missing|duplicates|load-failures|since|field <args>");
  process.exit(2);
}
