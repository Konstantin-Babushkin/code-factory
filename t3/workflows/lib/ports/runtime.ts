// The product runtime port (L61 task 2, cf-ports): the product's own Compose stack on the host Docker daemon. The docker
// binary is run only in this file, with argument arrays and no shell, every call under a timeout that ends its whole
// process group. The adapter owns the shape of `docker compose config --format json`, `compose ls --format json` and
// `network ls --format json`; the rest of cf sees the typed model of policy.ts and result values, never a thrown error.
// Secrets: the adapter reads /run/project.env and the files under /run/secrets (through the host port) and returns
// text only after replacing their values; the values themselves never leave it.
// Safety: stop, connect, disconnect and logs act only on a project this instance owns (policy.isOwnedProject), and refuse
// without calling Docker otherwise. The unit that matters is the refusal, so the docker runner is injected: nothing but
// the wiring and t3/tests/live/ builds the real one (`execDocker`), which ESLint enforces.
// The pure decisions (names, ownership, conflicts, host visibility, redaction) are policy.ts; the real adapter and the fake
// (t3/tests/fakes/runtime.ts) run one contract suite (t3/tests/contract/runtime.contract.ts).
import { spawn } from "node:child_process";
import type * as PolicyModule from "../policy.ts";
import type { HostPort } from "./host.ts";

export type DockerRun = {
  // null: the process did not end by itself (timeout) or did not start.
  readonly exitCode: number | null;
  readonly stdout: string;
  readonly stderr: string;
  readonly isTimedOut: boolean;
  // Why the process could not start (no `docker` binary); null when it ran.
  readonly spawnError: string | null;
};
export type DockerCall = {
  readonly cwd?: string;
  readonly timeoutMs: number;
  // Added to the server's environment for this call only.
  readonly env?: Readonly<Record<string, string>>;
};
export type DockerRunner = (args: ReadonlyArray<string>, call: DockerCall) => Promise<DockerRun>;

const MILLISECONDS_PER_MINUTE = 60_000;
const KEPT_OUTPUT_CHARS = 16 * 1024 * 1024;

// A process of its own group, so a timeout ends the whole tree (compose, its helpers), not only the first process.
export const runProcess = (command: string, args: ReadonlyArray<string>, call: DockerCall): Promise<DockerRun> =>
  new Promise<DockerRun>((resolve) => {
    let stdout = "";
    let stderr = "";
    let isSettled = false;
    const finish = (run: Omit<DockerRun, "stdout" | "stderr">): void => {
      if (isSettled) return;
      isSettled = true;
      clearTimeout(timer);
      resolve({ ...run, stdout, stderr });
    };
    const child = spawn(command, [...args], {
      ...(call.cwd === undefined ? {} : { cwd: call.cwd }),
      env: { ...process.env, ...call.env },
      detached: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    const timer = setTimeout(() => {
      // the group may already be gone: nothing left to kill
      if (child.pid !== undefined) try { process.kill(-child.pid, "SIGKILL"); } catch { /* already exited */ }
      finish({ exitCode: null, isTimedOut: true, spawnError: null });
    }, Math.max(1, call.timeoutMs));
    child.stdout.setEncoding("utf8").on("data", (chunk: string) => { stdout = (stdout + chunk).slice(0, KEPT_OUTPUT_CHARS); });
    child.stderr.setEncoding("utf8").on("data", (chunk: string) => { stderr = (stderr + chunk).slice(0, KEPT_OUTPUT_CHARS); });
    child.on("error", (error) => finish({ exitCode: null, isTimedOut: false, spawnError: error.message }));
    child.on("close", (exitCode) => finish({ exitCode, isTimedOut: false, spawnError: null }));
  });

// Stryker disable all: it only names the binary; no test may run the real docker (a mutant of the ownership rule would reach other people's containers).
export const execDocker: DockerRunner = (args, call) => runProcess("docker", args, call);
// Stryker restore all

// The product's Compose setup: where it is and which of its files and profile to use.
export type ComposeSetup = {
  // Absolute; the Compose project directory, and the working directory of every Compose call.
  readonly projectDir: string;
  // As given to `-f`, relative to projectDir; empty: Compose's own default file.
  readonly composeFiles: ReadonlyArray<string>;
  readonly profile: string | null;
  // For Compose interpolation only (`--env-file`); its values are redacted like every other known secret.
  readonly envFile: string | null;
};
export type StackRun = {
  readonly runId: string;
  readonly phase: PolicyModule.RuntimePhase;
  readonly setup: ComposeSetup;
  // Bounds the whole `up` (build, start, wait for healthy).
  readonly timeoutMinutes: number;
};

// What is missing on this host (CF_INSTANCE, the docker binary, a daemon that answers).
export type Unavailable = { readonly kind: "unavailable"; readonly missing: string };
// The request itself is refused before anything touches Docker (a project that is not ours, a directory the daemon cannot see).
export type Refused = { readonly kind: "refused"; readonly reason: string };
export type Failed = { readonly kind: "failed"; readonly reason: string };

export type DescribeResult = { readonly kind: "described"; readonly model: PolicyModule.ComposeModel } | Failed | Refused | Unavailable;
export type StartResult =
  | { readonly kind: "started"; readonly project: string; readonly services: ReadonlyArray<PolicyModule.StartedService>; readonly networks: ReadonlyArray<string> }
  // The stack is left for `stop`. logTail is redacted.
  | { readonly kind: "failed"; readonly project: string; readonly reason: string; readonly logTail: string }
  | { readonly kind: "timedOut"; readonly project: string; readonly logTail: string }
  | Refused
  | Unavailable;
export type ConnectResult = { readonly kind: "connected" } | Failed | Refused | Unavailable;
export type DisconnectResult = { readonly kind: "disconnected" } | Failed | Refused | Unavailable;
export type LogsResult = { readonly kind: "logs"; readonly text: string } | Failed | Refused | Unavailable;
export type StopResult = { readonly kind: "stopped" } | Failed | Refused | Unavailable;
export type InstanceResult = { readonly kind: "instance"; readonly instance: string } | Unavailable;
export type ListOwnedResult = { readonly kind: "listed"; readonly projects: ReadonlyArray<string> } | Failed | Unavailable;

export type LogsRequest = { readonly tailLines: number; readonly service?: string };
export type StopOptions = { readonly timeoutMinutes?: number };

export interface ProductRuntimePort {
  // The instance that owns the projects of this cf (CF_INSTANCE): what run-bound project names and the orphan test are built from.
  instance(): InstanceResult;
  // The text with every known secret value replaced (the sources of `logs`, plus the setup's env file); when a source cannot be
  // read the text is replaced whole: no text comes out that might hold a secret.
  redact(text: string, extraEnvFile?: string | null): string;
  // The normalized Compose model of the setup, as Compose itself computes it (no YAML parsing here).
  describe(setup: ComposeSetup): Promise<DescribeResult>;
  // `up -d --build --wait` under a project name that is stable for the run and phase. A stack that failed or timed out is
  // left for `stop`; start does not clean up.
  start(run: StackRun): Promise<StartResult>;
  // Join / leave the networks of the stack as the cf container itself. Idempotent: already joined, or not joined, is success.
  connect(project: string): Promise<ConnectResult>;
  disconnect(project: string): Promise<DisconnectResult>;
  // The end of the stack's logs with every known secret value replaced.
  logs(project: string, request: LogsRequest): Promise<LogsResult>;
  // Leave the networks, then `down --volumes --remove-orphans` by project name (no Compose files needed). Never removes images.
  // `timeoutMinutes` bounds the `down` (default 5).
  stop(project: string, options?: StopOptions): Promise<StopResult>;
  // The cf-owned projects of this instance on the daemon, running or not.
  listOwned(): Promise<ListOwnedResult>;
}

export type RuntimeConfig = {
  // policy.ts comes in as an argument (a static import would be served from the T3 module cache after a change there).
  readonly policy: typeof PolicyModule;
  readonly host: HostPort;
  readonly runner: DockerRunner;
  readonly log?: (line: string) => void;
};

// `describe` asks Compose under this name: the network and volume names of a described model are those of a placeholder project.
export const DESCRIBE_PROJECT = "cf-describe";
export const PROJECT_ENV_FILE = "/run/project.env";
export const SECRETS_DIR = "/run/secrets";
export const HOSTNAME_FILE = "/etc/hostname";
const COMPOSE_PROJECT_LABEL = "com.docker.compose.project";
const PROBE_TIMEOUT_MS = 15_000;
const CONFIG_TIMEOUT_MS = 60_000;
const LIST_TIMEOUT_MS = 30_000;
const NETWORK_TIMEOUT_MS = 30_000;
const LOGS_TIMEOUT_MS = 60_000;
const DOWN_TIMEOUT_MS = 5 * MILLISECONDS_PER_MINUTE;
const FAILURE_LOG_LINES = 50;
const FAILURE_TAIL_CHARS = 4000;
const REASON_CHARS = 300;
// Compose's progress lines are plain text, one per line, so a failure's last line says what failed.
const COMPOSE_ENV: Readonly<Record<string, string>> = { COMPOSE_PROGRESS: "plain", NO_COLOR: "1" };
const SERVICE_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;

type Parsed<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly reason: string };

// Parsers throw this to say which field is missing or has the wrong type; the entry point of each parser catches it.
class FieldError extends Error {}

const object = (value: unknown, where: string): Record<string, unknown> => {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new FieldError(`${where} is missing or not an object`);
  return value as Record<string, unknown>;
};
const array = (value: unknown, where: string): ReadonlyArray<unknown> => {
  if (!Array.isArray(value)) throw new FieldError(`${where} is missing or not a list`);
  return value as ReadonlyArray<unknown>;
};
const text = (value: unknown, where: string): string => {
  if (typeof value !== "string") throw new FieldError(`${where} is missing or not a string`);
  return value;
};
const whole = (value: unknown, where: string): number => {
  if (typeof value !== "number" || !Number.isInteger(value)) throw new FieldError(`${where} is missing or not a whole number`);
  return value;
};

const parseJson = (raw: string, what: string): unknown => {
  try {
    return JSON.parse(raw) as unknown;
  } catch (error) {
    throw new FieldError(`${what} is not JSON: ${error instanceof Error ? error.message : String(error)}`);
  }
};

const parseValue = <T>(what: string, body: () => T): Parsed<T> => {
  try {
    return { ok: true, value: body() };
  } catch (error) {
    if (error instanceof FieldError) return { ok: false, reason: `${what}: ${error.message}` };
    throw error;
  }
};

const portOf = (item: unknown, where: string): PolicyModule.PublishedPort & { readonly isPublished: boolean } => {
  const port = object(item, where);
  const published = port.published;
  if (published !== undefined && typeof published !== "string" && typeof published !== "number") throw new FieldError(`${where}.published is not a string or a number`);
  const hostPort = published === undefined ? "" : String(published);
  return {
    hostPort,
    containerPort: whole(port.target, `${where}.target`),
    protocol: port.protocol === undefined ? "tcp" : text(port.protocol, `${where}.protocol`),
    isPublished: hostPort !== "",
  };
};

const exposedPort = (item: unknown, where: string): number => {
  const written = typeof item === "number" ? String(item) : text(item, where);
  const leading = /^\d+/.exec(written)?.[0];
  if (leading === undefined) throw new FieldError(`${where} is not a port`);
  return Number(leading);
};

const mountsOf = (service: Record<string, unknown>, where: string): { readonly bindSources: string[]; readonly volumes: string[] } => {
  const bindSources: string[] = [];
  const volumes: string[] = [];
  for (const [i, item] of (service.volumes === undefined ? [] : array(service.volumes, `${where}.volumes`)).entries()) {
    const mount = object(item, `${where}.volumes[${i}]`);
    const type = text(mount.type, `${where}.volumes[${i}].type`);
    if (type === "bind") bindSources.push(text(mount.source, `${where}.volumes[${i}].source`));
    // an anonymous volume has no source and nothing to collide with
    else if (type === "volume" && mount.source !== undefined) volumes.push(text(mount.source, `${where}.volumes[${i}].source`));
  }
  return { bindSources, volumes };
};

const networkKeysOf = (service: Record<string, unknown>, where: string): string[] => {
  const networks = service.networks;
  if (networks === undefined) return [];
  return Array.isArray(networks) ? networks.map((n, i) => text(n, `${where}.networks[${i}]`)) : Object.keys(object(networks, `${where}.networks`));
};

// `healthcheck: { disable: true }` and `test: ["NONE"]` both mean no healthcheck.
const hasHealthcheck = (service: Record<string, unknown>, where: string): boolean => {
  if (service.healthcheck === undefined) return false;
  const check = object(service.healthcheck, `${where}.healthcheck`);
  if (check.disable === true) return false;
  const test = check.test;
  return !(Array.isArray(test) && test.length === 1 && test[0] === "NONE");
};

const serviceOf = (name: string, item: unknown): PolicyModule.ComposeService => {
  const where = `services.${name}`;
  const service = object(item, where);
  const ports = (service.ports === undefined ? [] : array(service.ports, `${where}.ports`)).map((p, i) => portOf(p, `${where}.ports[${i}]`));
  const exposed = (service.expose === undefined ? [] : array(service.expose, `${where}.expose`)).map((p, i) => exposedPort(p, `${where}.expose[${i}]`));
  const mounts = mountsOf(service, where);
  return {
    name,
    containerName: service.container_name === undefined ? null : text(service.container_name, `${where}.container_name`),
    publishedPorts: ports.filter((p) => p.isPublished).map(({ hostPort, containerPort, protocol }) => ({ hostPort, containerPort, protocol })),
    containerPorts: [...new Set([...ports.map((p) => p.containerPort), ...exposed])].sort((a, b) => a - b),
    bindSources: mounts.bindSources,
    networks: networkKeysOf(service, where),
    volumes: mounts.volumes,
    hasHealthcheck: hasHealthcheck(service, where),
  };
};

const resourcesOf = (value: unknown, where: string): ReadonlyArray<PolicyModule.ComposeResource> => {
  if (value === undefined) return [];
  return Object.entries(object(value, where)).map(([key, item]) => {
    const resource = item === null ? {} : object(item, `${where}.${key}`);
    const external = resource.external;
    return {
      key,
      name: resource.name === undefined ? key : text(resource.name, `${where}.${key}.name`),
      isExternal: external === true || (typeof external === "object" && external !== null),
    };
  });
};

// Unknown fields are ignored; a field cf reads that is missing or of another type is a typed error naming it.
export const parseComposeConfig = (raw: string): Parsed<PolicyModule.ComposeModel> =>
  parseValue("docker compose config", () => {
    const config = object(parseJson(raw, "the output"), "the output");
    return {
      services: Object.entries(object(config.services, "services")).map(([name, item]) => serviceOf(name, item)),
      networks: resourcesOf(config.networks, "networks"),
      volumes: resourcesOf(config.volumes, "volumes"),
    };
  });

// `docker compose ls --all --format json`: a list of { Name, Status, ConfigFiles }.
export const parseProjectList = (raw: string): Parsed<ReadonlyArray<string>> =>
  parseValue("docker compose ls", () => array(parseJson(raw, "the output"), "the output").map((item, i) => text(object(item, `[${i}]`).Name, `[${i}].Name`)));

// `docker network ls --format json`: one JSON object per line (Docker's format), or a list.
export const parseNetworkNames = (raw: string): Parsed<ReadonlyArray<string>> =>
  parseValue("docker network ls", () => {
    const trimmed = raw.trim();
    if (trimmed === "") return [];
    const items = trimmed.startsWith("[") ? array(parseJson(trimmed, "the output"), "the output") : trimmed.split("\n").map((line) => parseJson(line, "a line of the output"));
    return items.map((item, i) => text(object(item, `[${i}]`).Name, `[${i}].Name`));
  });

const lastLine = (output: string): string => {
  const lines = output.split("\n").map((l) => l.trim()).filter((l) => l !== "");
  return lines.at(-1) ?? "";
};

const NETWORK_MEMBERSHIP_OK = {
  connect: /already exists in network/i,
  // Not connected, or the network is already gone with the stack.
  disconnect: /is not connected to network|network .* not found|no such network/i,
};

export const createRuntime = (cfg: RuntimeConfig): ProductRuntimePort => {
  const { policy, host, runner } = cfg;
  const log = cfg.log ?? ((line: string): void => console.error(line));
  const say = (line: string): void => log(`runtime: ${line}`);
  const unavailable = (missing: string): Unavailable => {
    say(`unavailable: ${missing}`);
    return { kind: "unavailable", missing };
  };
  const refused = (reason: string): Refused => {
    say(`refused: ${reason}`);
    return { kind: "refused", reason };
  };

  const instanceName = (): { readonly instance: string } | Unavailable => {
    const instance = host.env("CF_INSTANCE");
    if (instance === null || instance === "") return unavailable("CF_INSTANCE (set by host-docker.override.yml)");
    return policy.isValidInstance(instance) ? { instance } : unavailable(`a usable CF_INSTANCE (got "${instance}": lowercase letters, digits, - and _, at most ${policy.MAX_INSTANCE_LENGTH} characters)`);
  };

  const dockerMissing = async (): Promise<Unavailable | null> => {
    const probe = await runner(["version", "--format", "{{.Server.Version}}"], { timeoutMs: PROBE_TIMEOUT_MS });
    if (probe.spawnError !== null) return unavailable(`the docker binary (${probe.spawnError})`);
    if (probe.isTimedOut || probe.exitCode !== 0) return unavailable(`a docker daemon that answers (${probe.isTimedOut ? "timed out" : lastLine(probe.stderr)})`);
    return null;
  };

  const afterProbe = async <T>(instance: string, body: (instance: string) => Promise<T>): Promise<T | Unavailable> => {
    const missing = await dockerMissing();
    return missing ?? body(instance);
  };

  // For a request that names no project. Order: the instance, then the probe of docker itself.
  const anyProject = async <T>(body: (instance: string) => Promise<T>): Promise<T | Unavailable> => {
    const named = instanceName();
    return "kind" in named ? named : afterProbe(named.instance, body);
  };

  // For a request about one project. Order matters: the instance, then the ownership refusal (no Docker call yet), then the probe.
  const guarded = async <T>(project: string, body: (instance: string) => Promise<T>): Promise<T | Refused | Unavailable> => {
    const named = instanceName();
    if ("kind" in named) return named;
    if (!policy.isOwnedProject(named.instance, project)) return refused(`"${project}" is not a cf project of instance ${named.instance}`);
    return afterProbe(named.instance, body);
  };

  // Every known secret value, or why they cannot be known (then nothing from Docker may be returned as text).
  const knownSecrets = (extraEnvFile: string | null): Parsed<ReadonlyArray<string>> => {
    const values: string[] = [];
    for (const path of [PROJECT_ENV_FILE, ...(extraEnvFile === null ? [] : [extraEnvFile])]) {
      if (!host.pathExists(path)) continue;
      const read = host.readText(path);
      if (!read.ok) return { ok: false, reason: read.reason };
      values.push(...policy.dotenvValues(read.value));
    }
    if (host.pathExists(SECRETS_DIR)) {
      const names = host.listFiles(SECRETS_DIR, "");
      if (!names.ok) return { ok: false, reason: names.reason };
      for (const name of names.value) {
        const read = host.readText(`${SECRETS_DIR}/${name}`);
        if (!read.ok) return { ok: false, reason: read.reason };
        values.push(read.value.trim());
      }
    }
    return { ok: true, value: values };
  };

  const withheld = (secrets: Parsed<ReadonlyArray<string>> & { readonly ok: false }): string => `output withheld, the secret sources cannot be read: ${secrets.reason}`;

  const failureReason = (what: string, run: DockerRun, extraEnvFile: string | null = null): string => {
    const how = run.isTimedOut ? "timed out" : `exited ${run.exitCode}`;
    const secrets = knownSecrets(extraEnvFile);
    if (!secrets.ok) return `${what} ${how}; ${withheld(secrets)}`;
    const said = policy.redactSecrets(lastLine(run.stderr === "" ? run.stdout : run.stderr), secrets.value);
    return `${what} ${how}${said === "" ? "" : `: ${policy.tail(said, REASON_CHARS)}`}`;
  };

  const composeArgs = (setup: ComposeSetup, project: string): ReadonlyArray<string> => [
    "compose",
    "-p", project,
    ...setup.composeFiles.flatMap((file) => ["-f", file]),
    ...(setup.profile === null ? [] : ["--profile", setup.profile]),
    "--project-directory", setup.projectDir,
    ...(setup.envFile === null ? [] : ["--env-file", setup.envFile]),
  ];

  const readModel = async (setup: ComposeSetup, project: string): Promise<Parsed<PolicyModule.ComposeModel>> => {
    const run = await runner([...composeArgs(setup, project), "config", "--format", "json"], { cwd: setup.projectDir, timeoutMs: CONFIG_TIMEOUT_MS, env: COMPOSE_ENV });
    if (run.isTimedOut || run.exitCode !== 0) return { ok: false, reason: failureReason("docker compose config", run, setup.envFile) };
    return parseComposeConfig(run.stdout);
  };

  const describe = (setup: ComposeSetup): Promise<DescribeResult> =>
    anyProject(async (): Promise<DescribeResult> => {
      if (!setup.projectDir.startsWith("/")) return refused(`project directory "${setup.projectDir}" is not an absolute path`);
      const model = await readModel(setup, DESCRIBE_PROJECT);
      return model.ok ? { kind: "described", model: model.value } : { kind: "failed", reason: model.reason };
    });

  // What a failed or timed-out `up` left to read: its own output and the end of the services' logs, redacted.
  const failureTail = async (project: string, setup: ComposeSetup, upOutput: string): Promise<string> => {
    const secrets = knownSecrets(setup.envFile);
    if (!secrets.ok) return withheld(secrets);
    const logs = await runner(["compose", "-p", project, "logs", "--no-color", "--tail", String(FAILURE_LOG_LINES)], { timeoutMs: LOGS_TIMEOUT_MS, env: COMPOSE_ENV });
    const joined = [upOutput, logs.exitCode === 0 ? logs.stdout : ""].map((part) => part.trim()).filter((part) => part !== "").join("\n");
    return policy.tail(policy.redactSecrets(joined, secrets.value), FAILURE_TAIL_CHARS);
  };

  const start = (run: StackRun): Promise<StartResult> =>
    anyProject(async (instance): Promise<StartResult> => {
      const project = policy.runtimeProjectName(instance, run.phase, run.runId);
      if (project === null) return refused(`run id "${run.runId}" gives no project name`);
      if (!Number.isFinite(run.timeoutMinutes) || run.timeoutMinutes <= 0 || run.timeoutMinutes > policy.RUNTIME_MAX_MINUTES) {
        return refused(`start timeout ${run.timeoutMinutes} minutes is not between 0 and ${policy.RUNTIME_MAX_MINUTES}`);
      }
      if (!run.setup.projectDir.startsWith("/")) return refused(`project directory "${run.setup.projectDir}" is not an absolute path`);
      const model = await readModel(run.setup, project);
      if (!model.ok) return { kind: "failed", project, reason: model.reason, logTail: "" };
      const visibility = policy.hostVisibility(model.value, run.setup.projectDir, policy.hostVisibleRoots(host.env("CF_LIVE_ROOT")));
      if (!visibility.ok) return refused(visibility.reason);
      const up = await runner([...composeArgs(run.setup, project), "up", "-d", "--build", "--wait"], {
        cwd: run.setup.projectDir, timeoutMs: Math.round(run.timeoutMinutes * MILLISECONDS_PER_MINUTE), env: COMPOSE_ENV,
      });
      if (up.isTimedOut) {
        say(`start ${project}: timed out after ${run.timeoutMinutes} minutes; the stack is left for stop`);
        return { kind: "timedOut", project, logTail: await failureTail(project, run.setup, `${up.stdout}\n${up.stderr}`) };
      }
      if (up.exitCode !== 0) {
        const reason = failureReason("docker compose up", up, run.setup.envFile);
        say(`start ${project}: ${reason}; the stack is left for stop`);
        return { kind: "failed", project, reason, logTail: await failureTail(project, run.setup, `${up.stdout}\n${up.stderr}`) };
      }
      say(`start ${project}: started`);
      return { kind: "started", project, services: policy.startedServices(model.value), networks: policy.joinableNetworks(model.value) };
    });

  const networksOf = async (project: string): Promise<Parsed<ReadonlyArray<string>>> => {
    const run = await runner(["network", "ls", "--filter", `label=${COMPOSE_PROJECT_LABEL}=${project}`, "--format", "json"], { timeoutMs: LIST_TIMEOUT_MS });
    if (run.isTimedOut || run.exitCode !== 0) return { ok: false, reason: failureReason("docker network ls", run) };
    return parseNetworkNames(run.stdout);
  };

  const ownContainer = (): Parsed<string> => {
    const read = host.readText(HOSTNAME_FILE);
    if (!read.ok) return read;
    const hostname = read.value.trim();
    return hostname === "" ? { ok: false, reason: `${HOSTNAME_FILE} is empty` } : { ok: true, value: hostname };
  };

  // Joins or leaves every network of the project; `isDone` says which refusals of Docker mean the wanted state already holds.
  const membership = async (project: string, verb: "connect" | "disconnect"): Promise<Failed | null> => {
    const container = ownContainer();
    if (!container.ok) return { kind: "failed", reason: `cannot tell which container cf is: ${container.reason}` };
    const networks = await networksOf(project);
    if (!networks.ok) return { kind: "failed", reason: networks.reason };
    if (verb === "connect" && networks.value.length === 0) return { kind: "failed", reason: `project ${project} has no network to join` };
    for (const network of networks.value) {
      const run = await runner(["network", verb, network, container.value], { timeoutMs: NETWORK_TIMEOUT_MS });
      if (run.exitCode === 0 && !run.isTimedOut) continue;
      if (!run.isTimedOut && NETWORK_MEMBERSHIP_OK[verb].test(`${run.stderr}\n${run.stdout}`)) continue;
      const reason = failureReason(`docker network ${verb} ${network}`, run);
      say(`${verb} ${project}: ${reason}`);
      return { kind: "failed", reason };
    }
    say(`${verb} ${project}: ${networks.value.length} network(s)`);
    return null;
  };

  const connect = (project: string): Promise<ConnectResult> =>
    guarded(project, async (): Promise<ConnectResult> => (await membership(project, "connect")) ?? { kind: "connected" });

  const disconnect = (project: string): Promise<DisconnectResult> =>
    guarded(project, async (): Promise<DisconnectResult> => (await membership(project, "disconnect")) ?? { kind: "disconnected" });

  const logs = (project: string, request: LogsRequest): Promise<LogsResult> =>
    guarded(project, async (): Promise<LogsResult> => {
      if (!Number.isInteger(request.tailLines) || request.tailLines < 1) return refused(`tailLines ${request.tailLines} is not a positive whole number`);
      if (request.service !== undefined && !SERVICE_NAME.test(request.service)) return refused(`"${request.service}" is not a service name`);
      const secrets = knownSecrets(null);
      if (!secrets.ok) return { kind: "failed", reason: withheld(secrets) };
      const run = await runner(
        ["compose", "-p", project, "logs", "--no-color", "--tail", String(request.tailLines), ...(request.service === undefined ? [] : [request.service])],
        { timeoutMs: LOGS_TIMEOUT_MS, env: COMPOSE_ENV },
      );
      if (run.isTimedOut || run.exitCode !== 0) return { kind: "failed", reason: failureReason("docker compose logs", run) };
      return { kind: "logs", text: policy.redactSecrets(run.stdout, secrets.value) };
    });

  const downTimeoutMs = (options: StopOptions): number => {
    const minutes = options.timeoutMinutes;
    return minutes !== undefined && Number.isFinite(minutes) && minutes > 0 && minutes <= policy.RUNTIME_MAX_MINUTES
      ? Math.round(minutes * MILLISECONDS_PER_MINUTE) : DOWN_TIMEOUT_MS;
  };

  const stop = (project: string, options: StopOptions = {}): Promise<StopResult> =>
    guarded(project, async (): Promise<StopResult> => {
      const left = await membership(project, "disconnect");
      // down runs anyway: a stack that cannot be left is still better removed, and its network then says why it stays
      const down = await runner(["compose", "-p", project, "down", "--volumes", "--remove-orphans"], { timeoutMs: downTimeoutMs(options), env: COMPOSE_ENV });
      const downFailed = down.isTimedOut || down.exitCode !== 0;
      const reasons = [...(left === null ? [] : [left.reason]), ...(downFailed ? [failureReason("docker compose down", down)] : [])];
      if (reasons.length > 0) {
        say(`stop ${project}: ${reasons.join("; ")}`);
        return { kind: "failed", reason: reasons.join("; ") };
      }
      say(`stop ${project}: removed`);
      return { kind: "stopped" };
    });

  const listOwned = (): Promise<ListOwnedResult> =>
    anyProject(async (instance): Promise<ListOwnedResult> => {
      const run = await runner(["compose", "ls", "--all", "--format", "json"], { timeoutMs: LIST_TIMEOUT_MS, env: COMPOSE_ENV });
      if (run.isTimedOut || run.exitCode !== 0) return { kind: "failed", reason: failureReason("docker compose ls", run) };
      const names = parseProjectList(run.stdout);
      return names.ok ? { kind: "listed", projects: policy.ownedProjects(instance, names.value) } : { kind: "failed", reason: names.reason };
    });

  const instance = (): InstanceResult => {
    const named = instanceName();
    return "kind" in named ? named : { kind: "instance", instance: named.instance };
  };

  const redact = (text: string, extraEnvFile: string | null = null): string => {
    const secrets = knownSecrets(extraEnvFile);
    return secrets.ok ? policy.redactSecrets(text, secrets.value) : withheld(secrets);
  };

  return { instance, redact, describe, start, connect, disconnect, logs, stop, listOwned };
};
