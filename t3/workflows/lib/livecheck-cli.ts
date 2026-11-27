// live-check.sh's decisions, one subcommand per call: node livecheck-cli.ts <cmd> <args...>. The only file
// reads of live-check are here; every decision is in livecheck.ts (and watch.ts for load failures).
// Standalone process, so static imports are fine (no T3 module cache).
import { readdirSync, readFileSync } from "node:fs";
import { missingWorkflows, duplicateWorkflows, latestRegistered, parseRegistered, registerSince, workflowVersions } from "./livecheck.ts";
import { parseLoadFailures } from "./watch.ts";

const read = (file: string): string => {
  try {
    return readFileSync(file, "utf8");
  } catch {
    return "";
  }
};

// All rotated files (10 MB each, a rotation every few minutes under load), so a registration
// from before the last rotations is still found when the run skipped the deploy.
const serverLogs = (dir: string): string =>
  readdirSync(dir).filter((f) => f.startsWith("server.trace.ndjson")).sort().map((f) => read(`${dir}/${f}`)).join("\n");

const lines = (text: string | undefined): string[] => (text ?? "").split("\n").filter(Boolean);

const field = (json: string, path: string): string => {
  const value = path.split(".").reduce<unknown>((o, k) => (o == null ? o : (o as Record<string, unknown>)[k]), JSON.parse(json));
  return String(value ?? "");
};

const [cmd, ...a] = process.argv.slice(2);
if (cmd === "expected") {
  const dir = `${a[0]}/workflows`;
  const source = readdirSync(dir).filter((f) => f.endsWith(".ts")).map((f) => read(`${dir}/${f}`)).join("\n");
  console.log(workflowVersions(source).join("\n"));
} else if (cmd === "registered") {
  const at = latestRegistered(parseRegistered(serverLogs(a[0]!)), Number(a[1]));
  if (at !== null) console.log(`${at.atMs}\n${at.workflows.join("\n")}`);
} else if (cmd === "missing") {
  console.log(missingWorkflows(lines(a[0]), lines(a[1])).join("\n"));
} else if (cmd === "duplicates") {
  console.log(duplicateWorkflows(lines(a[0])).join("\n"));
} else if (cmd === "load-failures") {
  console.log(parseLoadFailures(serverLogs(a[0]!), Number(a[1])).map((f) => `${f.file}: ${f.reason}`).join("\n"));
} else if (cmd === "since") {
  console.log(registerSince(a[0]!, a[1]!, Number(a[2])));
} else if (cmd === "field") {
  console.log(field(a[0]!, a[1]!));
} else {
  console.error("usage: livecheck-cli.ts expected|registered|missing|duplicates|load-failures|since|field <args>");
  process.exit(2);
}
