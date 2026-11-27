// The contract of the product runtime port (cf-ports 4a.3): one suite, run on the fake and on the real adapter over
// recorded Docker outputs (t3/tests/runtime-contract.test.ts). What the pipeline may rely on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import * as policy from "../../workflows/lib/policy.ts";
import type { ComposeSetup, ProductRuntimePort, StackRun } from "../../workflows/lib/ports/runtime.ts";
import type { DockerState, ServiceLine, UpOutcome } from "../fakes/docker.ts";
import { FakeHost } from "../fakes/host.ts";

export const INSTANCE = "spike";
export const WORKTREES = "/home/factory/.t3/worktrees/product";
export const LIVE_ROOT = "/home/factory/cf-live";
export const ELSEWHERE = "/srv/elsewhere";
export const HOSTNAME = "cf0123456789";
const RUN = "run:thread:abcdef0123456789";
export const PROJECT_SECRET = "sup3r-secret-value";
export const FILE_SECRET = "db-pass-12345678";
const SHORT_SECRET = "1234";

export type RuntimeWorld = {
  readonly instance: string | null;
  readonly liveRoot: string | null;
  readonly docker: DockerState;
  readonly up: UpOutcome;
  readonly foreign: ReadonlyArray<string>;
  readonly serviceLines: ReadonlyArray<ServiceLine>;
};

export type RuntimeScene = {
  readonly port: ProductRuntimePort;
  // Requests that reached Docker (the real adapter: runner calls; the fake: requests past the refusals).
  readonly dockerCalls: () => number;
  // Every project on the daemon, ours and foreign.
  readonly projects: () => ReadonlyArray<string>;
  readonly host: FakeHost;
};

export type RuntimeSubject = {
  readonly name: string;
  readonly make: (world: RuntimeWorld, host: FakeHost) => Omit<RuntimeScene, "host">;
};

const DEFAULT_LINES: ReadonlyArray<ServiceLine> = [
  { service: "web", text: `starting with token ${PROJECT_SECRET}` },
  { service: "web", text: `db password is ${FILE_SECRET}, pin ${SHORT_SECRET}` },
  { service: "web", text: "listening" },
  { service: "db", text: "db ready" },
];

const DEFAULT_WORLD: RuntimeWorld = { instance: INSTANCE, liveRoot: LIVE_ROOT, docker: "ready", up: "ok", foreign: [], serviceLines: DEFAULT_LINES };

// The model Compose computes for each recorded setup (t3/tests/fixtures/docker-setups/), written out by hand.
export const modelOf = (setup: string, projectDir: string, project: string): policy.ComposeModel | null => {
  const service = (name: string, extra: Partial<policy.ComposeService> = {}): policy.ComposeService => ({
    name, containerName: null, publishedPorts: [], containerPorts: [], bindSources: [], networks: ["default"], volumes: [], hasHealthcheck: false, ...extra,
  });
  const defaultNetwork = [{ key: "default", name: `${project}_default`, isExternal: false }];
  if (setup === "web") return { services: [service("web", { containerPorts: [80, 3000], bindSources: [`${projectDir}/site`], hasHealthcheck: true })], networks: defaultNetwork, volumes: [] };
  if (setup === "plain") return { services: [service("api", { containerPorts: [3000] }), service("worker")], networks: defaultNetwork, volumes: [] };
  if (setup === "conflicts") {
    return {
      services: [
        service("web", {
          publishedPorts: [{ hostPort: "8080", containerPort: 80, protocol: "tcp" }],
          containerPorts: [80],
          bindSources: [`${projectDir}/site`, "/etc/hostname"],
          networks: ["front", "shared"],
          volumes: ["cache", "shared-data"],
        }),
        service("worker", { containerName: "fixed-worker", networks: ["front"] }),
      ],
      networks: [{ key: "front", name: `${project}_front`, isExternal: false }, { key: "shared", name: "shared-net", isExternal: true }],
      volumes: [{ key: "cache", name: `${project}_cache`, isExternal: false }, { key: "shared-data", name: "shared-data", isExternal: true }],
    };
  }
  return null;
};

export const setupIn = (name: string, base: string = WORKTREES, envFile: string | null = null): ComposeSetup => ({
  projectDir: `${base}/${name}`, composeFiles: ["compose.yaml"], profile: null, envFile,
});
export const stackRun = (setup: ComposeSetup, phase: policy.RuntimePhase = "pre", timeoutMinutes = 10): StackRun => ({ runId: RUN, phase, setup, timeoutMinutes });

const OWNED_PRE = policy.runtimeProjectName(INSTANCE, "pre", RUN)!;
const OWNED_POST = policy.runtimeProjectName(INSTANCE, "post", RUN)!;

// Names the instance `owner` must never touch.
const notOwnedBy = (owner: string): ReadonlyArray<string> => [
  "cf-other-pre-0123abcd",
  `cf-${owner}-b-pre-0123abcd`,
  `cf-${owner.split("-").slice(0, -1).join("-") || "x"}-pre-0123abcd`,
  "postgres",
  `${owner}-pre-0123abcd`,
  "",
  `cf-${owner}-staging-0123abcd`,
  `cf-${owner}-pre-`,
  `cf-${owner}-pre-ab-cd`,
  `cf-${owner}-pre-0123ABCD`,
];

export const runtimeContract = (subject: RuntimeSubject): void => {
  const scene = (change: Partial<RuntimeWorld> = {}, files: (host: FakeHost) => void = () => {}): RuntimeScene => {
    const world = { ...DEFAULT_WORLD, ...change };
    const host = new FakeHost();
    host.setEnv("CF_INSTANCE", world.instance);
    host.setEnv("CF_LIVE_ROOT", world.liveRoot);
    host.writeFile("/etc/hostname", `${HOSTNAME}\n`);
    host.writeFile("/run/project.env", `# the product's env\nexport API_TOKEN="${PROJECT_SECRET}"\nPIN=${SHORT_SECRET}\n`);
    host.writeFile("/run/secrets/db_password", `${FILE_SECRET}\n`);
    files(host);
    return { ...subject.make(world, host), host };
  };

  const started = async (s: RuntimeScene, name = "web"): Promise<string> => {
    const result = await s.port.start(stackRun(setupIn(name)));
    assert.equal(result.kind, "started", JSON.stringify(result));
    return (result as { project: string }).project;
  };

  describe(`runtime port: ${subject.name}`, () => {
    describe("what is unavailable", () => {
      const everyMethod = (s: RuntimeScene): ReadonlyArray<[string, () => Promise<{ readonly kind: string; readonly missing?: string }>]> => [
        ["describe", () => s.port.describe(setupIn("web"))],
        ["start", () => s.port.start(stackRun(setupIn("web")))],
        ["connect", () => s.port.connect(OWNED_PRE)],
        ["disconnect", () => s.port.disconnect(OWNED_PRE)],
        ["logs", () => s.port.logs(OWNED_PRE, { tailLines: 5 })],
        ["stop", () => s.port.stop(OWNED_PRE)],
        ["listOwned", () => s.port.listOwned()],
      ];

      test("without CF_INSTANCE every method says CF_INSTANCE is missing, and Docker is not called", async () => {
        const s = scene({ instance: null });
        for (const [method, call] of everyMethod(s)) {
          const result = await call();
          assert.equal(result.kind, "unavailable", `${method}: ${JSON.stringify(result)}`);
          assert.match(result.missing ?? "", /CF_INSTANCE/, method);
        }
        assert.equal(s.dockerCalls(), 0);
      });

      test("a CF_INSTANCE that cannot name projects is unavailable too", async () => {
        for (const instance of ["Spike Two", "-spike", "x".repeat(60)]) {
          const s = scene({ instance });
          const result = await s.port.listOwned();
          assert.equal(result.kind, "unavailable", `${instance}: ${JSON.stringify(result)}`);
          assert.equal(s.dockerCalls(), 0);
        }
      });

      test("without a docker binary every method says the docker binary is missing", async () => {
        const s = scene({ docker: "missing" });
        for (const [method, call] of everyMethod(s)) {
          const result = await call();
          assert.equal(result.kind, "unavailable", `${method}: ${JSON.stringify(result)}`);
          assert.match(result.missing ?? "", /docker binary/, method);
        }
      });

      test("without a daemon that answers every method says the daemon is missing", async () => {
        const s = scene({ docker: "no-daemon" });
        for (const [method, call] of everyMethod(s)) {
          const result = await call();
          assert.equal(result.kind, "unavailable", `${method}: ${JSON.stringify(result)}`);
          assert.match(result.missing ?? "", /daemon/, method);
        }
        assert.deepEqual(s.projects(), []);
      });
    });

    describe("describe", () => {
      test("a one-service setup is described: ports, bind sources, networks, no explicit container name", async () => {
        const s = scene();
        const result = await s.port.describe(setupIn("web"));
        assert.deepEqual(result, { kind: "described", model: modelOf("web", `${WORKTREES}/web`, "cf-describe") });
      });

      test("a setup with conflicting settings is described with each of them", async () => {
        const s = scene();
        const result = await s.port.describe(setupIn("conflicts"));
        assert.deepEqual(result, { kind: "described", model: modelOf("conflicts", `${WORKTREES}/conflicts`, "cf-describe") });
      });

      test("a setup Compose cannot read fails with Compose's own reason", async () => {
        const result = await scene().port.describe(setupIn("broken"));
        assert.equal(result.kind, "failed");
      });

      test("a project directory that is not absolute is refused before Docker runs it", async () => {
        const result = await scene().port.describe({ ...setupIn("web"), projectDir: "web" });
        assert.equal(result.kind, "refused");
      });
    });

    describe("instance and redact", () => {
      test("the instance is CF_INSTANCE, without calling Docker", () => {
        const s = scene();
        assert.deepEqual(s.port.instance(), { kind: "instance", instance: INSTANCE });
        assert.equal(s.dockerCalls(), 0);
      });

      test("a missing or unusable CF_INSTANCE is unavailable", () => {
        for (const instance of [null, "Spike Two"]) {
          const result = scene({ instance }).port.instance();
          assert.equal(result.kind, "unavailable", `${instance}: ${JSON.stringify(result)}`);
          assert.match((result as { missing: string }).missing, /CF_INSTANCE/);
        }
      });

      test("redact replaces the values of the project env file and of the secrets directory, and leaves other text", () => {
        const s = scene();
        const text = `a ${PROJECT_SECRET} b ${FILE_SECRET} c plain`;
        assert.equal(s.port.redact(text), `a ${policy.REDACTED} b ${policy.REDACTED} c plain`);
        assert.equal(s.dockerCalls(), 0);
      });

      test("redact also replaces the values of the env file given for interpolation", () => {
        const secret = "interpolated-secret-77";
        const s = scene({}, (host) => host.writeFile("/run/interp.env", `DB_URL=${secret}\n`));
        assert.equal(s.port.redact(`url ${secret}`, "/run/interp.env"), `url ${policy.REDACTED}`);
        assert.equal(s.port.redact(`url ${secret}`), `url ${secret}`);
      });

      test("when a secret source cannot be read the text is withheld whole", () => {
        const s = scene({}, (host) => { host.removeTree("/run/project.env"); host.writeFile("/run/project.env/inner", "x"); });
        const text = s.port.redact(`before ${PROJECT_SECRET} after`);
        assert.ok(!text.includes("before") && !text.includes(PROJECT_SECRET), text);
      });
    });

    describe("start", () => {
      test("a started stack names its services by DNS name with their container ports, and the network to join", async () => {
        const s = scene();
        const result = await s.port.start(stackRun(setupIn("web")));
        assert.deepEqual(result, {
          kind: "started",
          project: OWNED_PRE,
          services: [{ name: "web", dnsName: "web", containerPorts: [80, 3000] }],
          networks: [`${OWNED_PRE}_default`],
        });
        assert.deepEqual(s.projects(), [OWNED_PRE]);
      });

      test("the same run and phase get the same project name, another phase another", async () => {
        const s = scene();
        const first = await started(s, "plain");
        const again = await started(s, "plain");
        const post = await s.port.start(stackRun(setupIn("plain"), "post"));
        assert.equal(first, OWNED_PRE);
        assert.equal(again, first);
        assert.equal((post as { project: string }).project, OWNED_POST);
      });

      test("bind mounts from a directory the host daemon cannot see are refused and create nothing", async () => {
        const s = scene();
        const result = await s.port.start(stackRun(setupIn("web", ELSEWHERE)));
        assert.equal(result.kind, "refused");
        assert.match((result as { reason: string }).reason, new RegExp(`${ELSEWHERE}/web`));
        assert.match((result as { reason: string }).reason, /\/home\/factory\/\.t3\/worktrees/);
        assert.deepEqual(s.projects(), []);
      });

      test("a setup without bind mounts may start from any directory", async () => {
        const result = await scene().port.start(stackRun(setupIn("plain", ELSEWHERE)));
        assert.equal(result.kind, "started", JSON.stringify(result));
      });

      test("CF_LIVE_ROOT is a host-visible root, and without it only the worktrees are", async () => {
        const within = await scene().port.start(stackRun(setupIn("web", LIVE_ROOT)));
        assert.equal(within.kind, "started", JSON.stringify(within));
        const without = await scene({ liveRoot: null }).port.start(stackRun(setupIn("web", LIVE_ROOT)));
        assert.equal(without.kind, "refused");
      });

      test("a setup Compose cannot read fails the start and creates nothing", async () => {
        const s = scene();
        const result = await s.port.start(stackRun(setupIn("broken")));
        assert.equal(result.kind, "failed");
        assert.deepEqual(s.projects(), []);
      });

      test("a start timeout outside 0 to 120 minutes is refused", async () => {
        const s = scene();
        for (const minutes of [0, -1, 121, Number.NaN]) {
          const result = await s.port.start(stackRun(setupIn("plain"), "pre", minutes));
          assert.equal(result.kind, "refused", `${minutes}: ${JSON.stringify(result)}`);
        }
        assert.deepEqual(s.projects(), []);
      });

      test("a run id with no letter or digit gives no project name and is refused", async () => {
        const result = await scene().port.start({ ...stackRun(setupIn("plain")), runId: ":::" });
        assert.equal(result.kind, "refused");
      });

      test("a failed start gives its reason and a log tail with every known secret replaced, and leaves the stack for stop", async () => {
        const s = scene({ up: "fails" });
        const result = await s.port.start(stackRun(setupIn("web")));
        assert.equal(result.kind, "failed", JSON.stringify(result));
        const failed = result as { project: string; reason: string; logTail: string };
        assert.equal(failed.project, OWNED_PRE);
        assert.match(failed.reason, /\S/);
        assert.ok(failed.logTail.includes(policy.REDACTED), failed.logTail);
        for (const secret of [PROJECT_SECRET, FILE_SECRET]) assert.ok(!failed.logTail.includes(secret), failed.logTail);
        assert.deepEqual((await s.port.listOwned()), { kind: "listed", projects: [OWNED_PRE] });
        assert.equal((await s.port.stop(OWNED_PRE)).kind, "stopped");
      });

      test("a start that outlives its timeout is timedOut, with a redacted tail, and leaves the stack for stop", async () => {
        const s = scene({ up: "times-out" });
        const result = await s.port.start(stackRun(setupIn("web")));
        assert.equal(result.kind, "timedOut", JSON.stringify(result));
        const timedOut = result as { project: string; logTail: string };
        assert.equal(timedOut.project, OWNED_PRE);
        assert.ok(!timedOut.logTail.includes(PROJECT_SECRET), timedOut.logTail);
        assert.deepEqual(s.projects(), [OWNED_PRE]);
      });

      test("the values of the env file given for interpolation are redacted from the tail of a failed start", async () => {
        const secret = "interpolated-secret-77";
        const s = scene({ up: "fails", serviceLines: [{ service: "web", text: `url=https://u:${secret}@db` }] }, (host) => host.writeFile("/run/interp.env", `DB_URL=${secret}\n`));
        const result = await s.port.start(stackRun(setupIn("web", WORKTREES, "/run/interp.env")));
        assert.equal(result.kind, "failed", JSON.stringify(result));
        assert.ok(!(result as { logTail: string }).logTail.includes(secret));
        assert.ok((result as { logTail: string }).logTail.includes(policy.REDACTED));
      });
    });

    describe("connect and disconnect", () => {
      test("connect joins the stack's network, and joining again is success", async () => {
        const s = scene();
        const project = await started(s);
        assert.deepEqual(await s.port.connect(project), { kind: "connected" });
        assert.deepEqual(await s.port.connect(project), { kind: "connected" });
      });

      test("disconnect leaves the network, and leaving again or without ever joining is success", async () => {
        const s = scene();
        const project = await started(s);
        assert.deepEqual(await s.port.disconnect(project), { kind: "disconnected" });
        await s.port.connect(project);
        assert.deepEqual(await s.port.disconnect(project), { kind: "disconnected" });
        assert.deepEqual(await s.port.disconnect(project), { kind: "disconnected" });
      });

      test("connect to a project that has no network on the daemon fails", async () => {
        const result = await scene().port.connect(OWNED_PRE);
        assert.equal(result.kind, "failed", JSON.stringify(result));
      });

      test("connect fails when cf cannot tell which container it is", async () => {
        const s = scene({}, (host) => host.removeTree("/etc/hostname"));
        const project = await started(s);
        assert.equal((await s.port.connect(project)).kind, "failed");
      });
    });

    describe("a project that is not cf-owned for this instance", () => {
      const instances: ReadonlyArray<string> = [INSTANCE, "a", "a-b"];
      for (const instance of instances) {
        test(`stop, connect, disconnect and logs refuse every name instance ${instance} does not own, without calling Docker`, async () => {
          const names = notOwnedBy(instance);
          const s = scene({ instance, foreign: names.filter((n) => n !== "") });
          const before = s.projects();
          for (const name of names) {
            for (const [method, call] of [
              ["stop", () => s.port.stop(name)],
              ["connect", () => s.port.connect(name)],
              ["disconnect", () => s.port.disconnect(name)],
              ["logs", () => s.port.logs(name, { tailLines: 5 })],
            ] as const) {
              const result = await call();
              assert.equal(result.kind, "refused", `${method} "${name}": ${JSON.stringify(result)}`);
            }
          }
          assert.equal(s.dockerCalls(), 0);
          assert.deepEqual(s.projects(), before);
        });
      }
    });

    describe("logs", () => {
      test("every known secret is replaced: the project env file (export, quotes) and each file under /run/secrets; a value under 8 characters is not", async () => {
        const s = scene();
        const project = await started(s);
        const result = await s.port.logs(project, { tailLines: 100 });
        assert.equal(result.kind, "logs", JSON.stringify(result));
        const text = (result as { text: string }).text;
        assert.ok(text.includes(policy.REDACTED), text);
        assert.ok(!text.includes(PROJECT_SECRET), text);
        assert.ok(!text.includes(FILE_SECRET), text);
        assert.ok(text.includes(`pin ${SHORT_SECRET}`), text);
        assert.ok(text.includes("listening"), text);
      });

      test("only the last tailLines lines come back", async () => {
        const s = scene();
        const project = await started(s);
        const result = await s.port.logs(project, { tailLines: 2 });
        const text = (result as { text: string }).text;
        assert.ok(text.includes("listening") && text.includes("db ready"), text);
        assert.ok(!text.includes("pin"), text);
      });

      test("one service's logs can be asked for", async () => {
        const s = scene();
        const project = await started(s);
        const text = ((await s.port.logs(project, { tailLines: 10, service: "db" })) as { text: string }).text;
        assert.ok(text.includes("db ready"), text);
        assert.ok(!text.includes("listening"), text);
      });

      test("a tail that is not a positive whole number, or a service name that could be an option, is refused", async () => {
        const s = scene();
        const project = await started(s);
        for (const tailLines of [0, -3, 1.5, Number.NaN]) assert.equal((await s.port.logs(project, { tailLines })).kind, "refused", String(tailLines));
        assert.equal((await s.port.logs(project, { tailLines: 5, service: "--all" })).kind, "refused");
      });

      test("when a secret source cannot be read no log text comes back at all", async () => {
        const s = scene({}, (host) => { host.removeTree("/run/project.env"); host.writeFile("/run/project.env/inner", "x"); });
        const project = await started(s);
        const result = await s.port.logs(project, { tailLines: 100 });
        assert.equal(result.kind, "failed", JSON.stringify(result));
        assert.ok(!JSON.stringify(result).includes(PROJECT_SECRET));
      });
    });

    describe("stop and listOwned", () => {
      test("stop removes the stack and leaves every other project of the daemon alone", async () => {
        const foreign = ["cf-other-pre-0123abcd", "postgres", `cf-${INSTANCE}-b-pre-0123abcd`];
        const s = scene({ foreign });
        const project = await started(s);
        assert.deepEqual(await s.port.stop(project), { kind: "stopped" });
        assert.deepEqual(s.projects(), foreign);
        assert.deepEqual(await s.port.listOwned(), { kind: "listed", projects: [] });
      });

      test("a stack the cf container is still attached to is left first, so it is removed", async () => {
        const s = scene();
        const project = await started(s);
        await s.port.connect(project);
        assert.deepEqual(await s.port.stop(project), { kind: "stopped" });
        assert.deepEqual(s.projects(), []);
      });

      test("stopping a project that is already gone is success", async () => {
        const s = scene();
        assert.deepEqual(await s.port.stop(OWNED_PRE), { kind: "stopped" });
      });

      test("listOwned lists the owned projects of this instance, including ones a crashed run left, and no other", async () => {
        const orphan = `cf-${INSTANCE}-post-deadbeef01`;
        const s = scene({ foreign: ["cf-other-pre-0123abcd", `cf-${INSTANCE}-b-pre-0123abcd`, "postgres", `cf-${INSTANCE}-staging-0123abcd`, orphan] });
        const project = await started(s);
        const result = await s.port.listOwned();
        assert.equal(result.kind, "listed");
        assert.deepEqual([...(result as { projects: ReadonlyArray<string> }).projects].sort(), [orphan, project].sort());
      });
    });
  });
};
