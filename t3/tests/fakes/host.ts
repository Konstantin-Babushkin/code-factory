// An in-memory host (cf-ports task 10): the HostPort over files the test puts there. It models what the contract
// (tests/contract/host.contract.ts) pins and nothing else; the same contract runs on the real adapter, so a
// behaviour this fake has wrong fails there.
import { dirname, join } from "node:path";

import type { ConfigJsonName, HostPort, HostResult, HostStep, RepoConfigFile } from "../../workflows/lib/ports/host.ts";
import type { HostScene } from "../contract/host.contract.ts";

const ROOT = "/fake/host";

export class FakeHost implements HostPort, HostScene {
  readonly port: HostPort = this;
  readonly dir = `${ROOT}/scene`;
  readonly missingDir = `${ROOT}/missing`;
  // The free space freeDiskGb reports for every existing path.
  freeGb = 12.5;
  private readonly files = new Map<string, string>();
  private readonly dirs = new Set<string>([ROOT, this.dir, `${ROOT}/tmp`]);
  private readonly env_ = new Map<string, string>();

  setEnv(name: string, value: string | null): void {
    if (value === null) this.env_.delete(name);
    else this.env_.set(name, value);
  }

  freeDiskGb(path: string): HostResult<number> {
    return this.pathExists(path) ? { ok: true, value: this.freeGb } : { ok: false, reason: `cannot read free space of ${path}: no such path` };
  }

  repoConfigs(dir: string): HostResult<ReadonlyArray<RepoConfigFile>> {
    const names = this.listFiles(dir, ".json");
    if (!names.ok) return names;
    const configs: RepoConfigFile[] = [];
    for (const name of names.value) {
      const path = join(dir, name);
      const parsed = this.json(path);
      if (!parsed.ok) return parsed;
      if (typeof parsed.value !== "object" || parsed.value === null || Array.isArray(parsed.value)) return { ok: false, reason: `${path} is not a JSON object` };
      configs.push({ repo: name.slice(0, -".json".length), raw: parsed.value as Record<string, unknown> });
    }
    return { ok: true, value: configs };
  }

  configJson(configDir: string, name: ConfigJsonName): HostResult<unknown> {
    return this.json(join(configDir, name));
  }

  prompts(dir: string): HostResult<Readonly<Record<string, string>>> {
    const names = this.listFiles(dir, ".md");
    if (!names.ok) return names;
    return { ok: true, value: Object.fromEntries(names.value.map((n) => [n.slice(0, -".md".length), this.files.get(join(dir, n)) ?? ""])) };
  }

  readText(path: string): HostResult<string> {
    const text = this.files.get(path);
    return text === undefined ? { ok: false, reason: `cannot read ${path}: no such file` } : { ok: true, value: text };
  }

  listFiles(dir: string, suffix: string): HostResult<ReadonlyArray<string>> {
    if (!this.dirs.has(dir)) return { ok: false, reason: `cannot list ${dir}: no such directory` };
    const names = [...this.files.keys()].filter((p) => dirname(p) === dir).map((p) => p.slice(dir.length + 1)).filter((n) => n.endsWith(suffix));
    return { ok: true, value: names.sort() };
  }

  env(name: string): string | null {
    return this.env_.get(name) ?? null;
  }

  tempDir(): string {
    return `${ROOT}/tmp`;
  }

  pathExists(path: string): boolean {
    return this.files.has(path) || this.dirs.has(path);
  }

  writeFile(path: string, text: string): HostStep {
    this.makeDirs(dirname(path));
    this.files.set(path, text);
    return { ok: true };
  }

  linkDir(_target: string, link: string): HostStep {
    this.makeDirs(link);
    return { ok: true };
  }

  removeTree(path: string): HostStep {
    for (const p of [...this.files.keys()]) if (p === path || p.startsWith(`${path}/`)) this.files.delete(p);
    for (const d of [...this.dirs]) if (d === path || d.startsWith(`${path}/`)) this.dirs.delete(d);
    return { ok: true };
  }

  private json(path: string): HostResult<unknown> {
    const text = this.readText(path);
    if (!text.ok) return text;
    try {
      return { ok: true, value: JSON.parse(text.value) as unknown };
    } catch (error) {
      return { ok: false, reason: `cannot read ${path}: ${error instanceof Error ? error.message : String(error)}` };
    }
  }

  private makeDirs(dir: string): void {
    for (let d = dir; d !== "/" && d !== "."; d = dirname(d)) this.dirs.add(d);
  }
}
