// `make contract.record` (cf-ports task 10, docs/design/cf-ports.md section 5): re-records the fixtures of t3/tests/fixtures/
// from the live systems of this host: `gh` (the commands of gh/recordings.tsv), `t3 workflow ... --json` and the server
// log line (t3/<T3_VERSION>/), and a Claude transcript reduced to its usage fields (claude/<CLAUDE_CODE_VERSION>/).
// Read-only everywhere: nothing is written to GitHub, T3 or the transcripts. The T3 and Claude versions on this host must
// equal the pins of infra/factory/Dockerfile (a canary runs the new pin, section 5 step 3), so the directory name tells the
// truth.
// usage: node record.ts [--out <fixtures dir>] [gh|t3|claude ...]
import { execFileSync, spawnSync } from "node:child_process";
import { mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

type Target = "gh" | "t3" | "claude";
const TARGETS: ReadonlyArray<Target> = ["gh", "t3", "claude"];

const T3_DIR = fileURLToPath(new URL("../..", import.meta.url));
const DOCKERFILE = join(T3_DIR, "..", "infra", "factory", "Dockerfile");

export const splitArgs = (line: string): string[] => [...line.matchAll(/"([^"]*)"|(\S+)/g)].map((m) => m[1] ?? m[2] ?? "");

export type Recording = { readonly name: string; readonly mode: "json" | "fail"; readonly args: ReadonlyArray<string> };

export const parseManifest = (text: string): ReadonlyArray<Recording> =>
  text.split("\n").filter((l) => l.trim() !== "" && !l.startsWith("#")).map((l) => {
    const [name, mode, args] = l.split("\t");
    if (!name || (mode !== "json" && mode !== "fail") || !args) throw new Error(`bad recordings line: ${l}`);
    return { name, mode, args: splitArgs(args) };
  });

export const pinOf = (dockerfile: string, arg: string): string => {
  const pin = new RegExp(`^ARG ${arg}=(\\S+)$`, "m").exec(dockerfile)?.[1];
  if (!pin) throw new Error(`no ${arg} in the Dockerfile`);
  return pin;
};

// A transcript line reduced to what the transcripts port and budget.ts read: type, timestamp, message id, model, usage.
export const reduceTranscriptLine = (line: string): string | null => {
  let o: Record<string, unknown>;
  try {
    o = JSON.parse(line) as Record<string, unknown>;
  } catch {
    return null;
  }
  const message = (typeof o.message === "object" && o.message !== null ? o.message : {}) as Record<string, unknown>;
  if (o.type === "assistant" && message.usage !== undefined) {
    return JSON.stringify({ type: "assistant", timestamp: o.timestamp, message: { id: message.id, model: message.model, usage: message.usage } });
  }
  return o.type === "user" ? JSON.stringify({ type: "user", timestamp: o.timestamp }) : null;
};

const run = (command: string, args: ReadonlyArray<string>) => spawnSync(command, [...args], { encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
const write = (path: string, text: string): void => {
  mkdirSync(join(path, ".."), { recursive: true });
  writeFileSync(path, text);
  console.log(`recorded ${path}`);
};

export const installedGhVersion = (versionOutput: string, pin: string): string => {
  const version = /gh version (\S+)/.exec(versionOutput)?.[1];
  if (!version) throw new Error("cannot read the gh version");
  if (version !== pin) throw new Error(`gh on this host is ${version}, the Dockerfile pins ${pin}: record on a canary that runs the pin`);
  return version;
};

const recordGh = (out: string): void => {
  const version = installedGhVersion(execFileSync("gh", ["--version"], { encoding: "utf8" }), pinOf(readFileSync(DOCKERFILE, "utf8"), "GH_VERSION"));
  const dir = join(out, "gh", version);
  for (const r of parseManifest(readFileSync(join(out, "gh", "recordings.tsv"), "utf8"))) {
    const ran = run("gh", r.args);
    if (r.mode === "json") {
      if (ran.status !== 0) throw new Error(`gh ${r.args.join(" ")} exit ${ran.status}: ${ran.stderr.trim()}`);
      write(join(dir, `${r.name}.json`), ran.stdout);
    } else {
      if (ran.status === 0) throw new Error(`gh ${r.args.join(" ")} was expected to fail and did not`);
      write(join(dir, `${r.name}.stdout`), ran.stdout);
      write(join(dir, `${r.name}.stderr`), ran.stderr);
      write(join(dir, `${r.name}.exit`), `${ran.status}\n`);
    }
  }
  console.log(`gh ${version}: after a pin bump, set GH_FIXTURE_VERSION in t3/tests/fakes/gh-fixtures.ts, move the README and delete the old directory`);
};

const recordT3 = (out: string): void => {
  const pin = pinOf(readFileSync(DOCKERFILE, "utf8"), "T3_VERSION");
  const installed = run("t3", ["--version"]).stdout.trim();
  if (!installed.includes(pin)) throw new Error(`t3 on this host is "${installed}", the Dockerfile pins ${pin}: record on a canary that runs the pin`);
  const dir = join(out, "t3", pin);
  const listed = run("t3", ["workflow", "list", "--json"]);
  if (listed.status !== 0) throw new Error(`t3 workflow list: ${listed.stderr.trim()}`);
  const runs = (JSON.parse(listed.stdout) as Array<Record<string, unknown>>).filter((r) => r.status === "completed").slice(0, 3);
  if (runs.length === 0) throw new Error("no completed run to record");
  write(join(dir, "workflow-list.json"), `${JSON.stringify(runs)}\n`);
  const shown = run("t3", ["workflow", "show", String(runs[0]!.runId), "--json"]);
  if (shown.status !== 0) throw new Error(`t3 workflow show: ${shown.stderr.trim()}`);
  write(join(dir, "workflow-show.json"), shown.stdout);
  const missing = run("t3", ["workflow", "show", "no-such-run", "--json"]);
  write(join(dir, "workflow-show-missing.stdout"), missing.stdout);
  write(join(dir, "workflow-show-missing.stderr"), missing.stderr);
  write(join(dir, "workflow-show-missing.exit"), `${missing.status}\n`);
  const questions = run("t3", ["workflow", "questions", "--json"]);
  if (questions.status !== 0) throw new Error(`t3 workflow questions: ${questions.stderr.trim()}`);
  if (questions.stdout.trim() === "[]") write(join(dir, "workflow-questions.json"), questions.stdout);
  else console.log("workflow-questions.json kept: a question is open, so the empty-list recording cannot be refreshed now");
  const logDir = join(homedir(), ".t3", "userdata", "logs");
  const logs = readdirSync(logDir).filter((f) => f.startsWith("server.trace.ndjson")).sort((a, b) => statSync(join(logDir, b)).mtimeMs - statSync(join(logDir, a)).mtimeMs);
  for (const f of logs) {
    const line = readFileSync(join(logDir, f), "utf8").split("\n").filter((l) => l.includes("Workflows registered")).at(-1);
    if (line !== undefined) return write(join(dir, "server-registered.ndjson"), `${line}\n`);
  }
  throw new Error(`no "Workflows registered" line in ${logDir}`);
};

const recordClaude = (out: string): void => {
  const pin = pinOf(readFileSync(DOCKERFILE, "utf8"), "CLAUDE_CODE_VERSION");
  const installed = run("claude", ["--version"]).stdout.trim();
  if (!installed.includes(pin)) throw new Error(`claude on this host is "${installed}", the Dockerfile pins ${pin}: record on a canary that runs the pin`);
  const root = join(homedir(), ".claude", "projects");
  const files = readdirSync(root).flatMap((d) => readdirSync(join(root, d)).filter((f) => f.endsWith(".jsonl")).map((f) => join(root, d, f)))
    .sort((a, b) => statSync(b).mtimeMs - statSync(a).mtimeMs);
  for (const file of files) {
    const reduced = readFileSync(file, "utf8").split("\n").flatMap((l) => reduceTranscriptLine(l) ?? []);
    const users = reduced.filter((l) => l.includes('"type":"user"'));
    const usage = reduced.filter((l) => l.includes('"type":"assistant"'));
    if (users.length === 0 || usage.length < 3) continue;
    write(join(out, "claude", pin, "session.jsonl"), `${[users[0]!, ...usage.slice(0, 4)].join("\n")}\n`);
    return;
  }
  throw new Error(`no transcript under ${root} with a user line and three usage lines`);
};

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const outAt = args.indexOf("--out");
  const out = outAt >= 0 ? args[outAt + 1]! : join(T3_DIR, "tests", "fixtures");
  const wanted = args.filter((a, i) => !a.startsWith("--") && args[i - 1] !== "--out");
  const targets = wanted.length === 0 ? TARGETS : TARGETS.filter((t) => wanted.includes(t));
  const record: Record<Target, (out: string) => void> = { gh: recordGh, t3: recordT3, claude: recordClaude };
  for (const t of targets) {
    console.log(`contract.record: ${t}`);
    record[t](out);
  }
}
