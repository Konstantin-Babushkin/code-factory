// live-check.sh's decisions, one subcommand per call: node livecheck-cli.ts <cmd> <args...>. The server log is
// read by ports/t3log.ts; the only other file reads of live-check are here; every decision is in livecheck.ts (and watch.ts for load failures).
// Standalone process, so static imports are fine (no T3 module cache).
import {
  chooseRegistration, duplicateWorkflows, latestRegistered, missingWorkflows, parseRegistrationRecord, registerSince,
  registrationRecordText, workflowVersions,
} from "./livecheck.ts";
import { createHost } from "./ports/host.ts";
import { createT3Log } from "./ports/t3log.ts";
import { loadFailuresSince } from "./watch.ts";

const host = createHost();

// All rotated files (10 MB each, a rotation every few minutes under load), so a registration
// from before the last rotations is still found when the run skipped the deploy.
const serverLog = (dir: string) => createT3Log({ dir });

const lines = (text: string | undefined): string[] => (text ?? "").split("\n").filter(Boolean);

const savedRegistration = (file: string) => {
  if (!host.pathExists(file)) return parseRegistrationRecord(null);
  const text = host.readText(file);
  return parseRegistrationRecord(text.ok ? text.value : "");
};

const field = (json: string, path: string): string => {
  let parsed: unknown;
  try {
    parsed = JSON.parse(json);
  } catch (e) {
    console.error(`field ${path}: input is not JSON: ${e instanceof Error ? e.message : String(e)}`.split("\n")[0]);
    process.exit(1);
  }
  const value = path.split(".").reduce<unknown>((o, k) => (o == null ? o : (o as Record<string, unknown>)[k]), parsed);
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
  const texts: string[] = [];
  for (const f of names.value) {
    const text = host.readText(`${dir}/${f}`);
    if (!text.ok) {
      console.error(text.reason);
      process.exit(1);
    }
    texts.push(text.value);
  }
  console.log(workflowVersions(texts.join("\n")).join("\n"));
} else if (cmd === "evidence") {
  // evidence <logDir> <sinceMs> <workflowsHash> <recordFile>: `event`|`record`, its time, its workflows (one per line), or `none` and why.
  const [logDir, sinceText, currentHash, recordFile] = [a[0]!, a[1]!, a[2]!, a[3]!];
  const since = Number(sinceText);
  const event = latestRegistered(serverLog(logDir).events({ modifiedSinceMs: since }), since);
  const evidence = chooseRegistration(event, savedRegistration(recordFile), currentHash, since);
  console.log(evidence.source === "none" ? `none\n${evidence.reason}` : `${evidence.source}\n${evidence.atMs}\n${evidence.workflows.join("\n")}`);
} else if (cmd === "save-record") {
  // save-record <recordFile> <workflowsHash> <atMs> <workflows, one per line>
  const written = host.writeFile(a[0]!, registrationRecordText({ workflowsHash: a[1]!, atMs: Number(a[2]), workflows: lines(a[3]) }));
  if (!written.ok) {
    console.error(written.reason);
    process.exit(1);
  }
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
  console.error("usage: livecheck-cli.ts expected|evidence|save-record|missing|duplicates|load-failures|since|field <args>");
  process.exit(2);
}
