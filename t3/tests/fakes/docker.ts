// A docker that answers from the outputs recorded in t3/tests/fixtures/docker/<version>/ (see its README): the real runtime
// adapter runs over it unchanged, so its parsers meet what compose really printed (config) or what Docker's documentation
// says it prints (everything that needs a daemon, marked ASSUMPTION there). It keeps a small daemon: projects, their networks
// and which of them the cf container is attached to. It never starts a process: it is the injected runner of the tests.
import { readFileSync } from "node:fs";

import type { DockerCall, DockerRun, DockerRunner } from "../../workflows/lib/ports/runtime.ts";
import { RECORDED_PROJECT, recordedDir } from "../live/record.ts";

export const DOCKER_FIXTURE_VERSION = "29.10.1-compose-5.8.1";
const FIXTURE_DIR = new URL(`../fixtures/docker/${DOCKER_FIXTURE_VERSION}/`, import.meta.url);
export const dockerFixture = (name: string): string => readFileSync(new URL(name, FIXTURE_DIR), "utf8");

const fill = (template: string, values: Readonly<Record<string, string>>): string =>
  template.replace(/\{\{(\w+)\}\}/g, (match, key: string) => values[key] ?? match);

export type DockerState = "ready" | "missing" | "no-daemon";
export type UpOutcome = "ok" | "fails" | "times-out";
export type ServiceLine = { readonly service: string; readonly text: string };

type Stack = { readonly networks: ReadonlyArray<string>; readonly lines: ReadonlyArray<ServiceLine> };

const ran = (exitCode: number, stdout = "", stderr = ""): DockerRun => ({ exitCode, stdout, stderr, isTimedOut: false, spawnError: null });

export type ReplayConfig = {
  readonly docker: DockerState;
  readonly up: UpOutcome;
  // Projects on the daemon that nothing here created (another instance, a non-cf project, ...).
  readonly foreign: ReadonlyArray<string>;
  // What the stack's services print; every stack that is started has these lines.
  readonly serviceLines: ReadonlyArray<ServiceLine>;
  // The container cf runs in: the name `network connect` is given.
  readonly hostname: string;
  // Which recorded setup a project directory holds; by default the last segment of its path.
  readonly setupFor?: (projectDir: string) => string;
};

export class ReplayDocker {
  readonly calls: string[][] = [];
  // The options of each call, in the same order as `calls`.
  readonly options: DockerCall[] = [];
  private readonly stacks = new Map<string, Stack>();
  private readonly foreign: string[];
  private readonly attached = new Set<string>();
  private readonly cfg: ReplayConfig;

  constructor(cfg: ReplayConfig) {
    this.cfg = cfg;
    this.foreign = [...cfg.foreign];
  }

  readonly run: DockerRunner = async (args: ReadonlyArray<string>, call: DockerCall): Promise<DockerRun> => {
    this.calls.push([...args]);
    this.options.push(call);
    if (this.cfg.docker === "missing") return { exitCode: null, stdout: "", stderr: "", isTimedOut: false, spawnError: "spawn docker ENOENT" };
    const [command, ...rest] = args;
    if (command === "version") return this.cfg.docker === "ready" ? ran(0, "29.10.1\n") : ran(Number(dockerFixture("version-no-daemon.exit")), "", dockerFixture("version-no-daemon.stderr"));
    if (command === "network") return this.network(rest);
    if (command === "compose") return this.compose(rest);
    throw new Error(`ReplayDocker does not know \`docker ${args.join(" ")}\``);
  };

  // Every project on the daemon, ours and foreign.
  projects(): ReadonlyArray<string> {
    return [...this.stacks.keys(), ...this.foreign];
  }

  private setupOf(projectDir: string): string {
    return (this.cfg.setupFor ?? ((dir: string): string => dir.split("/").at(-1) ?? ""))(projectDir);
  }

  isAttached(network: string): boolean {
    return this.attached.has(network);
  }

  private compose(args: ReadonlyArray<string>): DockerRun {
    const flags = new Map<string, string>();
    let at = 0;
    while (args[at]?.startsWith("-")) {
      flags.set(args[at]!, args[at + 1] ?? "");
      at += 2;
    }
    const sub = args[at];
    const rest = args.slice(at + 1);
    if (sub === "config") return this.config(flags);
    if (this.cfg.docker === "no-daemon") return ran(1, "", dockerFixture("version-no-daemon.stderr"));
    const project = flags.get("-p") ?? "";
    if (sub === "ls") return ran(0, `[${this.projects().map((name) => fill(dockerFixture("compose-ls-item.json").trim(), { name })).join(",")}]\n`);
    if (sub === "up") return this.up(project, flags.get("--project-directory") ?? "");
    if (sub === "down") return this.down(project);
    if (sub === "logs") return this.logs(project, rest);
    throw new Error(`ReplayDocker does not know \`docker compose ${args.join(" ")}\``);
  }

  private config(flags: ReadonlyMap<string, string>): DockerRun {
    const projectDir = flags.get("--project-directory") ?? "";
    const setup = this.setupOf(projectDir);
    if (setup === "broken") return ran(Number(dockerFixture("config-broken.exit")), dockerFixture("config-broken.stdout"), dockerFixture("config-broken.stderr").split(recordedDir(setup)).join(projectDir));
    const recorded = dockerFixture(`config-${setup}.json`);
    return ran(0, recorded.split(RECORDED_PROJECT).join(flags.get("-p") ?? "product").split(recordedDir(setup)).join(projectDir));
  }

  // The networks Compose creates for the project: the non-external ones of the recorded setup.
  private networksOf(project: string, projectDir: string): ReadonlyArray<string> {
    const recorded = JSON.parse(dockerFixture(`config-${this.setupOf(projectDir)}.json`)) as { readonly networks: Record<string, { readonly name: string; readonly external?: boolean }> };
    return Object.values(recorded.networks).filter((n) => n.external !== true).map((n) => n.name.split(RECORDED_PROJECT).join(project));
  }

  private up(project: string, projectDir: string): DockerRun {
    this.stacks.set(project, { networks: this.networksOf(project, projectDir), lines: this.cfg.serviceLines });
    if (this.cfg.up === "times-out") return { exitCode: null, stdout: "", stderr: fill(dockerFixture("up-ok.stderr"), { project }).split("\n").slice(0, 4).join("\n"), isTimedOut: true, spawnError: null };
    if (this.cfg.up === "fails") return ran(1, "", fill(dockerFixture("up-unhealthy.stderr"), { project }));
    return ran(0, "", fill(dockerFixture("up-ok.stderr"), { project }));
  }

  private down(project: string): DockerRun {
    const stack = this.stacks.get(project);
    const network = stack?.networks.find((n) => this.attached.has(n));
    if (network !== undefined) return ran(1, "", fill(dockerFixture("down-network-in-use.stderr"), { project, network }));
    this.stacks.delete(project);
    const at = this.foreign.indexOf(project);
    if (at >= 0) this.foreign.splice(at, 1);
    return ran(0);
  }

  private logs(project: string, args: ReadonlyArray<string>): DockerRun {
    const tail = Number(args[args.indexOf("--tail") + 1]);
    const service = args.filter((a, i) => !a.startsWith("-") && args[i - 1] !== "--tail")[0];
    const lines = (this.stacks.get(project)?.lines ?? []).filter((l) => service === undefined || l.service === service);
    return ran(0, lines.slice(-tail).map((l) => `${project}-${l.service}-1  | ${l.text}\n`).join(""));
  }

  private network(args: ReadonlyArray<string>): DockerRun {
    if (this.cfg.docker === "no-daemon") return ran(1, "", dockerFixture("version-no-daemon.stderr"));
    const [sub, ...rest] = args;
    if (sub === "ls") {
      const project = /label=com\.docker\.compose\.project=(.+)$/.exec(rest[rest.indexOf("--filter") + 1] ?? "")?.[1] ?? "";
      const networks = this.stacks.get(project)?.networks ?? [];
      return ran(0, networks.map((network) => `${fill(dockerFixture("network-ls-item.json").trim(), { project, network })}\n`).join(""));
    }
    const [network = "", container = ""] = rest;
    const exists = [...this.stacks.values()].some((s) => s.networks.includes(network));
    if (!exists) return ran(1, "", fill(dockerFixture("network-not-found.stderr"), { network }));
    if (sub === "connect") {
      if (this.attached.has(network)) return ran(1, "", fill(dockerFixture("network-connect-exists.stderr"), { network, container }));
      this.attached.add(network);
      return ran(0, `${container}\n`);
    }
    if (sub === "disconnect") {
      if (!this.attached.has(network)) return ran(1, "", fill(dockerFixture("network-disconnect-not-connected.stderr"), { network, container }));
      this.attached.delete(network);
      return ran(0);
    }
    throw new Error(`ReplayDocker does not know \`docker network ${args.join(" ")}\``);
  }
}
