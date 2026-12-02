// The host port (cf-ports task 10, L59): the machine cf runs on, as far as cf reads it: free disk, the config JSON
// files, the prompt files, the environment, and the scratch files a worktree needs. This is the only lib file that
// calls `node:fs`/`node:os` or reads `process`; the wiring files keep `statSync` for the mtime of a dynamic import
// and nothing else. Failures are values (a reason naming the file), never a thrown fs error: the caller decides if
// a missing file is fatal. The real adapter and the fake (t3/tests/fakes/host.ts) run one contract suite
// (t3/tests/contract/host.contract.ts).
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statfsSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export type HostResult<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly reason: string };
export type HostStep = { readonly ok: true } | { readonly ok: false; readonly reason: string };

// `config/repos/<repo>.json`, parsed; the shape of `raw` is checked by the code that uses it (the cf schemas).
export type RepoConfigFile = { readonly repo: string; readonly raw: Record<string, unknown> };

// The JSON files of `config/` that cf reads besides the per-repo ones.
export type ConfigJsonName = "alerts.json" | "prices.json" | "watcher.json";

export interface HostPort {
  // Free space (GB, 1024^3) available to a non-root user on the filesystem holding `path`.
  freeDiskGb(path: string): HostResult<number>;
  // Every `*.json` in `dir`, sorted by file name; one unreadable or malformed file fails the whole read.
  repoConfigs(dir: string): HostResult<ReadonlyArray<RepoConfigFile>>;
  configJson(configDir: string, name: ConfigJsonName): HostResult<unknown>;
  // Every `*.md` in `dir`: file name without the extension -> text.
  prompts(dir: string): HostResult<Readonly<Record<string, string>>>;
  readText(path: string): HostResult<string>;
  // File names in `dir` ending in `suffix`, sorted.
  listFiles(dir: string, suffix: string): HostResult<ReadonlyArray<string>>;
  // null when the variable is unset.
  env(name: string): string | null;
  // Where a run's scratch worktrees go: CF_RUN_TMP when set (a volume in the container, off the tmpfs `/tmp`), else the OS temp dir.
  tempDir(): string;
  pathExists(path: string): boolean;
  // Creates the parent directories. All or nothing: written to a temp file next to `path`, then renamed over it.
  writeFile(path: string, text: string): HostStep;
  // `link` -> `target`, creating the parent directories of `link`.
  linkDir(target: string, link: string): HostStep;
  // Removes a file or tree; a path that is not there is fine.
  removeTree(path: string): HostStep;
}

// The prompts and the example repo config that ship next to the workflow files.
export const PROMPTS_DIR = fileURLToPath(new URL("../../prompts/", import.meta.url));
export const EXAMPLE_REPOS_DIR = fileURLToPath(new URL("../../config.example/repos/", import.meta.url));

const GB = 1024 ** 3;

const describe = (error: unknown): string => (error instanceof Error ? error.message : String(error));

const attempt = <T>(what: string, body: () => T): HostResult<T> => {
  try {
    return { ok: true, value: body() };
  } catch (error) {
    return { ok: false, reason: `${what}: ${describe(error)}` };
  }
};

const step = (what: string, body: () => void): HostStep => {
  const done = attempt(what, body);
  return done.ok ? { ok: true } : done;
};

const namesIn = (dir: string, suffix: string): HostResult<ReadonlyArray<string>> =>
  attempt(`cannot list ${dir}`, () => readdirSync(dir).filter((f) => f.endsWith(suffix)).sort());

const parseJsonFile = (path: string): HostResult<unknown> => attempt(`cannot read ${path}`, () => JSON.parse(readFileSync(path, "utf8")) as unknown);

export type HostConfig = { readonly log?: (line: string) => void };

export const createHost = (cfg: HostConfig = {}): HostPort => {
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const logged = <T extends HostResult<unknown> | HostStep>(result: T): T => {
    if (!result.ok) log(`host: ${result.reason}`);
    return result;
  };
  return {
    freeDiskGb: (path) => {
      const stat = attempt(`cannot read free space of ${path}`, () => statfsSync(path));
      return logged(stat.ok ? { ok: true, value: (stat.value.bavail * stat.value.bsize) / GB } : stat);
    },
    repoConfigs: (dir) => {
      const names = namesIn(dir, ".json");
      if (!names.ok) return logged(names);
      const configs: RepoConfigFile[] = [];
      for (const name of names.value) {
        const parsed = parseJsonFile(join(dir, name));
        if (!parsed.ok) return logged(parsed);
        const raw = parsed.value;
        if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return logged({ ok: false, reason: `${join(dir, name)} is not a JSON object` });
        configs.push({ repo: name.slice(0, -".json".length), raw: raw as Record<string, unknown> });
      }
      return { ok: true, value: configs };
    },
    // Not logged: prices.json is optional, so a missing file is normal and the caller decides.
    configJson: (configDir, name) => parseJsonFile(join(configDir, name)),
    prompts: (dir) => {
      const names = namesIn(dir, ".md");
      if (!names.ok) return logged(names);
      const out: Record<string, string> = {};
      for (const name of names.value) {
        const text = attempt(`cannot read ${join(dir, name)}`, () => readFileSync(join(dir, name), "utf8"));
        if (!text.ok) return logged(text);
        out[name.slice(0, -".md".length)] = text.value;
      }
      return { ok: true, value: out };
    },
    readText: (path) => logged(attempt(`cannot read ${path}`, () => readFileSync(path, "utf8"))),
    listFiles: (dir, suffix) => logged(namesIn(dir, suffix)),
    env: (name) => process.env[name] ?? null,
    tempDir: () => process.env.CF_RUN_TMP || tmpdir(),
    pathExists: (path) => existsSync(path),
    writeFile: (path, text) => logged(step(`cannot write ${path}`, () => {
      mkdirSync(dirname(path), { recursive: true });
      const partial = `${path}.${process.pid}.tmp`;
      try {
        writeFileSync(partial, text);
        renameSync(partial, path);
      } catch (error) {
        rmSync(partial, { force: true });
        throw error;
      }
    })),
    linkDir: (target, link) => logged(step(`cannot link ${link}`, () => {
      mkdirSync(dirname(link), { recursive: true });
      symlinkSync(target, link, "dir");
    })),
    removeTree: (path) => logged(step(`cannot remove ${path}`, () => rmSync(path, { recursive: true, force: true }))),
  };
};
