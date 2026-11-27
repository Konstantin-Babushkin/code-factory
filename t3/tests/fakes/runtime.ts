// A fake of the product runtime port: an in-memory daemon with the same decisions (policy.ts) and the same result values
// as the real adapter. Compose is not run: the test says which model a setup directory has. The contract suite
// (t3/tests/contract/runtime.contract.ts) runs it next to the real adapter over recorded outputs, so a fake that drifts fails there.
import * as policy from "../../workflows/lib/policy.ts";
import {
  DESCRIBE_PROJECT, HOSTNAME_FILE, PROJECT_ENV_FILE, SECRETS_DIR,
  type ComposeSetup, type ConnectResult, type DescribeResult, type DisconnectResult, type InstanceResult, type ListOwnedResult, type LogsRequest, type LogsResult,
  type ProductRuntimePort, type StackRun, type StartResult, type StopResult, type Unavailable, type Refused,
} from "../../workflows/lib/ports/runtime.ts";
import type { HostPort } from "../../workflows/lib/ports/host.ts";
import type { DockerState, ServiceLine, UpOutcome } from "./docker.ts";

export type FakeRuntimeConfig = {
  readonly host: HostPort;
  readonly docker: DockerState;
  readonly up: UpOutcome;
  readonly foreign: ReadonlyArray<string>;
  readonly serviceLines: ReadonlyArray<ServiceLine>;
  // The model Compose would compute for the setup in `projectDir` under `project`; null: the setup does not parse.
  readonly models: (projectDir: string, project: string) => policy.ComposeModel | null;
};

type Stack = { readonly networks: ReadonlyArray<string>; readonly lines: ReadonlyArray<ServiceLine> };

export class FakeRuntime implements ProductRuntimePort {
  // How many requests got as far as the daemon.
  daemonCalls = 0;
  private readonly stacks = new Map<string, Stack>();
  private readonly attached = new Set<string>();
  private readonly cfg: FakeRuntimeConfig;
  private readonly foreign: string[];

  constructor(cfg: FakeRuntimeConfig) {
    this.cfg = cfg;
    this.foreign = [...cfg.foreign];
  }

  projects(): ReadonlyArray<string> {
    return [...this.stacks.keys(), ...this.foreign];
  }

  instance(): InstanceResult {
    const instance = this.cfg.host.env("CF_INSTANCE");
    if (instance === null || !policy.isValidInstance(instance)) return { kind: "unavailable", missing: "a usable CF_INSTANCE" };
    return { kind: "instance", instance };
  }

  redact(text: string, extraEnvFile: string | null = null): string {
    return this.redacted(text, extraEnvFile) ?? "output withheld, the secret sources cannot be read";
  }

  async describe(setup: ComposeSetup): Promise<DescribeResult> {
    return this.anyProject(() => {
      if (!setup.projectDir.startsWith("/")) return { kind: "refused", reason: `project directory "${setup.projectDir}" is not an absolute path` };
      const model = this.cfg.models(setup.projectDir, DESCRIBE_PROJECT);
      return model === null ? { kind: "failed", reason: "docker compose config exited 1" } : { kind: "described", model };
    });
  }

  async start(run: StackRun): Promise<StartResult> {
    return this.anyProject((instance): StartResult => {
      const project = policy.runtimeProjectName(instance, run.phase, run.runId);
      if (project === null) return { kind: "refused", reason: `run id "${run.runId}" gives no project name` };
      if (!(run.timeoutMinutes > 0 && run.timeoutMinutes <= 120)) return { kind: "refused", reason: `start timeout ${run.timeoutMinutes} minutes is out of bounds` };
      if (!run.setup.projectDir.startsWith("/")) return { kind: "refused", reason: `project directory "${run.setup.projectDir}" is not an absolute path` };
      const model = this.cfg.models(run.setup.projectDir, project);
      if (model === null) return { kind: "failed", project, reason: "docker compose config exited 1", logTail: "" };
      const visibility = policy.hostVisibility(model, run.setup.projectDir, policy.hostVisibleRoots(this.cfg.host.env("CF_LIVE_ROOT")));
      if (!visibility.ok) return { kind: "refused", reason: visibility.reason };
      this.stacks.set(project, { networks: policy.joinableNetworks(model), lines: this.cfg.serviceLines });
      if (this.cfg.up === "ok") return { kind: "started", project, services: policy.startedServices(model), networks: policy.joinableNetworks(model) };
      const logTail = this.redacted(this.cfg.serviceLines.map((l) => l.text).join("\n"), run.setup.envFile) ?? "output withheld";
      return this.cfg.up === "times-out" ? { kind: "timedOut", project, logTail } : { kind: "failed", project, reason: "docker compose up exited 1", logTail };
    });
  }

  async connect(project: string): Promise<ConnectResult> {
    return this.gate(project, () => {
      const hostname = this.hostname();
      const stack = this.stacks.get(project);
      if (hostname === null) return { kind: "failed", reason: `cannot read ${HOSTNAME_FILE}` };
      if (stack === undefined || stack.networks.length === 0) return { kind: "failed", reason: `project ${project} has no network to join` };
      for (const network of stack.networks) this.attached.add(network);
      return { kind: "connected" };
    });
  }

  async disconnect(project: string): Promise<DisconnectResult> {
    return this.gate(project, () => {
      if (this.hostname() === null) return { kind: "failed", reason: `cannot read ${HOSTNAME_FILE}` };
      for (const network of this.stacks.get(project)?.networks ?? []) this.attached.delete(network);
      return { kind: "disconnected" };
    });
  }

  async logs(project: string, request: LogsRequest): Promise<LogsResult> {
    return this.gate(project, () => {
      if (!Number.isInteger(request.tailLines) || request.tailLines < 1) return { kind: "refused", reason: `tailLines ${request.tailLines} is not a positive whole number` };
      if (request.service !== undefined && !/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(request.service)) return { kind: "refused", reason: `"${request.service}" is not a service name` };
      const lines = (this.stacks.get(project)?.lines ?? []).filter((l) => request.service === undefined || l.service === request.service);
      const text = lines.slice(-request.tailLines).map((l) => `${project}-${l.service}-1  | ${l.text}\n`).join("");
      const redacted = this.redacted(text, null);
      return redacted === null ? { kind: "failed", reason: "output withheld, the secret sources cannot be read" } : { kind: "logs", text: redacted };
    });
  }

  async stop(project: string): Promise<StopResult> {
    return this.gate(project, () => {
      for (const network of this.stacks.get(project)?.networks ?? []) this.attached.delete(network);
      this.stacks.delete(project);
      return { kind: "stopped" };
    });
  }

  async listOwned(): Promise<ListOwnedResult> {
    return this.anyProject((instance) => ({ kind: "listed", projects: policy.ownedProjects(instance, this.projects()) }));
  }

  private anyProject<T>(body: (instance: string) => T): T | Unavailable {
    const instance = this.cfg.host.env("CF_INSTANCE");
    if (instance === null || !policy.isValidInstance(instance)) return { kind: "unavailable", missing: "a usable CF_INSTANCE" };
    return this.reachDaemon(() => body(instance));
  }

  private gate<T>(project: string, body: () => T): T | Unavailable | Refused {
    const instance = this.cfg.host.env("CF_INSTANCE");
    if (instance === null || !policy.isValidInstance(instance)) return { kind: "unavailable", missing: "a usable CF_INSTANCE" };
    if (!policy.isOwnedProject(instance, project)) return { kind: "refused", reason: `"${project}" is not a cf project of instance ${instance}` };
    return this.reachDaemon(body);
  }

  private reachDaemon<T>(body: () => T): T | Unavailable {
    this.daemonCalls++;
    if (this.cfg.docker === "missing") return { kind: "unavailable", missing: "the docker binary" };
    if (this.cfg.docker === "no-daemon") return { kind: "unavailable", missing: "a docker daemon that answers" };
    return body();
  }

  private hostname(): string | null {
    const read = this.cfg.host.readText(HOSTNAME_FILE);
    return read.ok && read.value.trim() !== "" ? read.value.trim() : null;
  }

  // null: a secret source cannot be read, so no text may come out.
  private redacted(text: string, extraEnvFile: string | null): string | null {
    const values: string[] = [];
    for (const path of [PROJECT_ENV_FILE, ...(extraEnvFile === null ? [] : [extraEnvFile])]) {
      if (!this.cfg.host.pathExists(path)) continue;
      const read = this.cfg.host.readText(path);
      if (!read.ok) return null;
      values.push(...policy.dotenvValues(read.value));
    }
    if (this.cfg.host.pathExists(SECRETS_DIR)) {
      const names = this.cfg.host.listFiles(SECRETS_DIR, "");
      if (!names.ok) return null;
      for (const name of names.value) {
        const read = this.cfg.host.readText(`${SECRETS_DIR}/${name}`);
        if (!read.ok) return null;
        values.push(read.value.trim());
      }
    }
    return policy.redactSecrets(text, values);
  }
}
