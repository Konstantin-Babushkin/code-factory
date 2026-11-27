// The real runtime adapter beyond the contract: what it sends to Docker (argument arrays, never a shell, never --rmi or prune),
// how it reads Docker's JSON (unknown fields ignored, a missing one named), what it does with Docker's failures, and the
// process runner (timeout ends the whole group). No test here starts the docker binary: the runner is injected.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import {
  createRuntime, parseComposeConfig, parseNetworkNames, parseProjectList, runProcess,
  type ComposeSetup, type DockerCall, type DockerRun, type DockerRunner, type ProductRuntimePort,
} from "../workflows/lib/ports/runtime.ts";
import { ELSEWHERE, FILE_SECRET, HOSTNAME, PROJECT_SECRET, WORKTREES, setupIn, stackRun } from "./contract/runtime.contract.ts";
import { ReplayDocker, dockerFixture } from "./fakes/docker.ts";
import { FakeHost } from "./fakes/host.ts";

const RUN_NAME = policy.runtimeProjectName("spike", "pre", "run:thread:abcdef0123456789")!;

const hostFor = (change: (host: FakeHost) => void = () => {}): FakeHost => {
  const host = new FakeHost();
  host.setEnv("CF_INSTANCE", "spike");
  host.setEnv("CF_LIVE_ROOT", "/home/factory/cf-live");
  host.writeFile("/etc/hostname", `${HOSTNAME}\n`);
  host.writeFile("/run/project.env", `API_TOKEN=${PROJECT_SECRET}\n`);
  host.writeFile("/run/secrets/db_password", `${FILE_SECRET}\n`);
  change(host);
  return host;
};

const replay = (change: (host: FakeHost) => void = () => {}) => {
  const docker = new ReplayDocker({ docker: "ready", up: "ok", foreign: [], serviceLines: [{ service: "web", text: "listening" }], hostname: HOSTNAME });
  const logs: string[] = [];
  const port = createRuntime({ policy, host: hostFor(change), runner: docker.run, log: (line) => logs.push(line) });
  return { docker, port, logs };
};

const ok = (stdout = "", stderr = ""): DockerRun => ({ exitCode: 0, stdout, stderr, isTimedOut: false, spawnError: null });
const failed = (stderr: string, stdout = ""): DockerRun => ({ exitCode: 1, stdout, stderr, isTimedOut: false, spawnError: null });

// A runner that answers the version probe and hands every other call to `answer`.
const scripted = (answer: (args: ReadonlyArray<string>) => DockerRun, probe: DockerRun = ok("29.10.1\n")) => {
  const calls: string[][] = [];
  const runner: DockerRunner = async (args) => {
    calls.push([...args]);
    return args[0] === "version" ? probe : answer(args);
  };
  const logs: string[] = [];
  const port: ProductRuntimePort = createRuntime({ policy, host: hostFor(), runner, log: (line) => logs.push(line) });
  return { port, calls, logs };
};

describe("what the adapter sends to Docker", () => {
  test("start runs config and then up with the project, files, profile, directory and env file as separate arguments, in the project directory", async () => {
    const { docker, port } = replay();
    const setup: ComposeSetup = { projectDir: `${WORKTREES}/web`, composeFiles: ["compose.yaml", "compose.dev.yaml"], profile: "dev", envFile: "/run/product-interpolation.env" };
    const result = await port.start({ ...stackRun(setup), timeoutMinutes: 7 });
    assert.equal(result.kind, "started", JSON.stringify(result));
    const flags = ["compose", "-p", RUN_NAME, "-f", "compose.yaml", "-f", "compose.dev.yaml", "--profile", "dev", "--project-directory", setup.projectDir, "--env-file", setup.envFile!];
    assert.deepEqual(docker.calls, [
      ["version", "--format", "{{.Server.Version}}"],
      [...flags, "config", "--format", "json"],
      [...flags, "up", "-d", "--build", "--wait"],
    ]);
    assert.equal(docker.options[2]!.cwd, setup.projectDir);
    assert.equal(docker.options[2]!.timeoutMs, 7 * 60_000);
    assert.equal(docker.options[1]!.cwd, setup.projectDir);
  });

  test("describe asks Compose under a placeholder project, with no profile or env file flags when there are none", async () => {
    const { docker, port } = replay();
    await port.describe({ projectDir: `${WORKTREES}/web`, composeFiles: [], profile: null, envFile: null });
    assert.deepEqual(docker.calls[1], ["compose", "-p", "cf-describe", "--project-directory", `${WORKTREES}/web`, "config", "--format", "json"]);
  });

  test("a directory with spaces and shell characters reaches Docker as one argument, untouched", async () => {
    const { docker, port } = replay();
    const dir = `${WORKTREES}/a b;$(touch x)/web`;
    await port.describe({ ...setupIn("web"), projectDir: dir });
    assert.ok(docker.calls[1]!.includes(dir));
    assert.equal(docker.options[1]!.cwd, dir);
  });

  test("stop leaves the networks, then runs down by project name with volumes and orphans removed, and nothing else", async () => {
    const { docker, port } = replay();
    await port.start(stackRun(setupIn("web")));
    docker.calls.length = 0;
    assert.deepEqual(await port.stop(RUN_NAME), { kind: "stopped" });
    assert.deepEqual(docker.calls, [
      ["version", "--format", "{{.Server.Version}}"],
      ["network", "ls", "--filter", `label=com.docker.compose.project=${RUN_NAME}`, "--format", "json"],
      ["network", "disconnect", `${RUN_NAME}_default`, HOSTNAME],
      ["compose", "-p", RUN_NAME, "down", "--volumes", "--remove-orphans"],
    ]);
  });

  test("stop bounds down by the given minutes, and by five when none or none usable is given", async () => {
    const downTimeout = async (options?: { timeoutMinutes?: number }): Promise<number> => {
      const { docker, port } = replay();
      await port.start(stackRun(setupIn("web")));
      docker.options.length = 0;
      await port.stop(RUN_NAME, options);
      return docker.options.at(-1)!.timeoutMs;
    };
    assert.equal(await downTimeout({ timeoutMinutes: 2 }), 2 * 60_000);
    assert.equal(await downTimeout({ timeoutMinutes: 120 }), 120 * 60_000);
    for (const options of [undefined, {}, { timeoutMinutes: 0 }, { timeoutMinutes: -1 }, { timeoutMinutes: 121 }, { timeoutMinutes: Number.NaN }]) {
      assert.equal(await downTimeout(options), 5 * 60_000, JSON.stringify(options));
    }
  });

  test("no call of a whole lifecycle removes images, prunes, or removes anything but the project", async () => {
    const { docker, port } = replay();
    await port.start(stackRun(setupIn("web")));
    await port.connect(RUN_NAME);
    await port.logs(RUN_NAME, { tailLines: 10 });
    await port.listOwned();
    await port.disconnect(RUN_NAME);
    await port.stop(RUN_NAME);
    const words = docker.calls.flat();
    for (const forbidden of ["--rmi", "prune", "rm", "rmi", "kill", "system", "volume", "image", "container"]) assert.ok(!words.includes(forbidden), forbidden);
    assert.ok(docker.calls.every((c) => c[0] === "version" || c[0] === "network" || c[0] === "compose"));
  });

  test("connect and disconnect name the network and the container cf runs in", async () => {
    const { docker, port } = replay();
    await port.start(stackRun(setupIn("web")));
    docker.calls.length = 0;
    await port.connect(RUN_NAME);
    assert.deepEqual(docker.calls.at(-1), ["network", "connect", `${RUN_NAME}_default`, HOSTNAME]);
    await port.disconnect(RUN_NAME);
    assert.deepEqual(docker.calls.at(-1), ["network", "disconnect", `${RUN_NAME}_default`, HOSTNAME]);
  });

  test("logs asks for the tail and the service by name; listOwned asks for all projects, stopped ones too", async () => {
    const { docker, port } = replay();
    await port.logs(RUN_NAME, { tailLines: 25, service: "web" });
    assert.deepEqual(docker.calls.at(-1), ["compose", "-p", RUN_NAME, "logs", "--no-color", "--tail", "25", "web"]);
    await port.listOwned();
    assert.deepEqual(docker.calls.at(-1), ["compose", "ls", "--all", "--format", "json"]);
  });

  test("every Compose call asks for plain progress and no colour, and every call has a timeout", async () => {
    const { docker, port } = replay();
    await port.start(stackRun(setupIn("web")));
    await port.stop(RUN_NAME);
    for (const [i, call] of docker.calls.entries()) {
      assert.ok(docker.options[i]!.timeoutMs > 0, call.join(" "));
      if (call[0] === "compose") assert.deepEqual(docker.options[i]!.env, { COMPOSE_PROGRESS: "plain", NO_COLOR: "1" }, call.join(" "));
    }
  });

  test("a setup that needs a directory outside the host-visible roots never reaches `up`", async () => {
    const { docker, port } = replay();
    assert.equal((await port.start(stackRun(setupIn("web", ELSEWHERE)))).kind, "refused");
    assert.ok(!docker.calls.some((c) => c.includes("up")));
  });
});

describe("what Docker's failures become", () => {
  test("a Compose failure is a value whose reason has the last line of its output, with known secrets replaced", async () => {
    const { port } = scripted(() => failed(`step 1\nerror: bad token ${PROJECT_SECRET} here\n`));
    const result = await port.listOwned();
    assert.equal(result.kind, "failed");
    const reason = (result as { reason: string }).reason;
    assert.ok(reason.includes("docker compose ls exited 1"), reason);
    assert.ok(reason.includes(`bad token ${policy.REDACTED} here`), reason);
    assert.ok(!reason.includes(PROJECT_SECRET) && !reason.includes("step 1"), reason);
  });

  test("when the secret sources cannot be read, the output of a failure is withheld", async () => {
    const host = hostFor((h) => { h.removeTree("/run/project.env"); h.writeFile("/run/project.env/inner", "x"); });
    const runner: DockerRunner = async (args) => (args[0] === "version" ? ok("1\n") : failed(`leaked ${PROJECT_SECRET}`));
    const result = await createRuntime({ policy, host, runner, log: () => {} }).listOwned();
    assert.equal(result.kind, "failed");
    assert.ok(!JSON.stringify(result).includes(PROJECT_SECRET), JSON.stringify(result));
    assert.match((result as { reason: string }).reason, /withheld/);
  });

  test("a call that outlives its timeout is a failure that says so", async () => {
    const { port } = scripted(() => ({ exitCode: null, stdout: "", stderr: "", isTimedOut: true, spawnError: null }));
    const result = await port.listOwned();
    assert.deepEqual(result, { kind: "failed", reason: "docker compose ls timed out" });
  });

  test("Compose output that is not what it was asked for is a typed error naming the problem, not a crash", async () => {
    const { port } = scripted(() => ok("not json"));
    const result = await port.listOwned();
    assert.equal(result.kind, "failed");
    assert.match((result as { reason: string }).reason, /docker compose ls: the output is not JSON/);
  });

  test("a probe that times out or fails says the daemon does not answer, with Docker's last line", async () => {
    const timedOut = scripted(() => ok(), { exitCode: null, stdout: "", stderr: "", isTimedOut: true, spawnError: null });
    assert.deepEqual(await timedOut.port.listOwned(), { kind: "unavailable", missing: "a docker daemon that answers (timed out)" });
    const down = scripted(() => ok(), failed(dockerFixture("version-no-daemon.stderr")));
    const result = await down.port.listOwned();
    assert.equal(result.kind, "unavailable");
    assert.match((result as { missing: string }).missing, /^a docker daemon that answers \(failed to connect to the docker API/);
  });

  test("a missing docker binary says so with the reason the process gave", async () => {
    const { port } = scripted(() => ok(), { exitCode: null, stdout: "", stderr: "", isTimedOut: false, spawnError: "spawn docker ENOENT" });
    assert.deepEqual(await port.listOwned(), { kind: "unavailable", missing: "the docker binary (spawn docker ENOENT)" });
  });

  test("connect fails on a Docker error that does not mean 'already connected'", async () => {
    const { port } = scripted((args) => (args[1] === "ls" ? ok(dockerFixture("network-ls-item.json").replace("{{network}}", "p_default")) : failed("Error response from daemon: permission denied")));
    const result = await port.connect(RUN_NAME);
    assert.equal(result.kind, "failed");
    assert.match((result as { reason: string }).reason, /docker network connect p_default exited 1: Error response from daemon: permission denied/);
  });

  test("connect treats a network that is gone as a failure, disconnect as success", async () => {
    const gone = (args: ReadonlyArray<string>): DockerRun => (args[1] === "ls" ? ok(dockerFixture("network-ls-item.json").replace("{{network}}", "p_default")) : failed("Error response from daemon: network p_default not found"));
    assert.equal((await scripted(gone).port.connect(RUN_NAME)).kind, "failed");
    assert.deepEqual(await scripted(gone).port.disconnect(RUN_NAME), { kind: "disconnected" });
  });

  test("a timed-out network call is a failure even though its message might look like success", async () => {
    const { port } = scripted((args) => (args[1] === "ls" ? ok(dockerFixture("network-ls-item.json").replace("{{network}}", "p_default")) : { exitCode: null, stdout: "", stderr: "already exists in network", isTimedOut: true, spawnError: null }));
    assert.equal((await port.connect(RUN_NAME)).kind, "failed");
  });

  test("stop still runs down when it cannot leave the network, and reports both problems", async () => {
    const { port, calls } = scripted((args) => {
      if (args[0] === "network" && args[1] === "ls") return ok(dockerFixture("network-ls-item.json").replace("{{network}}", "p_default"));
      return failed(args[0] === "network" ? "Error response from daemon: permission denied" : "network still in use");
    });
    const result = await port.stop(RUN_NAME);
    assert.equal(result.kind, "failed");
    const reason = (result as { reason: string }).reason;
    assert.match(reason, /docker network disconnect p_default exited 1/);
    assert.match(reason, /docker compose down exited 1: network still in use/);
    assert.ok(calls.some((c) => c.includes("down")));
  });

  test("stop fails when down fails, and succeeds when only the disconnect needed nothing", async () => {
    const downFails = scripted((args) => (args[0] === "network" ? ok() : failed("boom")));
    assert.equal((await downFails.port.stop(RUN_NAME)).kind, "failed");
    const clean = scripted(() => ok());
    assert.deepEqual(await clean.port.stop(RUN_NAME), { kind: "stopped" });
  });

  test("a failed up still reads the logs for the tail, and a failed log read leaves the tail with up's own output", async () => {
    const { port } = scripted((args) => {
      if (args.includes("config")) return ok(JSON.stringify({ services: { web: {} } }));
      if (args.includes("up")) return failed(`error: ${PROJECT_SECRET} rejected`);
      return failed("no logs");
    });
    const result = await port.start(stackRun(setupIn("web")));
    assert.equal(result.kind, "failed");
    const failedStart = result as { reason: string; logTail: string };
    assert.equal(failedStart.logTail, `error: ${policy.REDACTED} rejected`);
    assert.ok(failedStart.reason.includes("docker compose up exited 1"));
  });

  test("a failed start withholds its tail when the secret sources cannot be read", async () => {
    const host = hostFor((h) => { h.removeTree("/run/project.env"); h.writeFile("/run/project.env/inner", "x"); });
    const runner: DockerRunner = async (args) => {
      if (args.includes("config")) return ok(JSON.stringify({ services: {} }));
      return args[0] === "version" ? ok("1\n") : failed(`error ${PROJECT_SECRET}`);
    };
    const result = await createRuntime({ policy, host, runner, log: () => {} }).start(stackRun(setupIn("web")));
    assert.equal(result.kind, "failed");
    assert.ok(!JSON.stringify(result).includes(PROJECT_SECRET), JSON.stringify(result));
    assert.match((result as { logTail: string }).logTail, /withheld/);
  });

  test("the failure tail is cut to its end after redaction, so a secret at the cut cannot survive", async () => {
    const long = `${"x".repeat(5000)} ${PROJECT_SECRET}`;
    const { port } = scripted((args) => {
      if (args.includes("config")) return ok(JSON.stringify({ services: { web: {} } }));
      return args.includes("up") ? failed(long) : ok();
    });
    const tail = ((await port.start(stackRun(setupIn("web")))) as { logTail: string }).logTail;
    assert.ok(tail.length <= 4001, String(tail.length));
    assert.ok(tail.endsWith(policy.REDACTED), tail.slice(-40));
  });

  test("a Compose project the config call reports as invalid fails the start with the reason of the config call", async () => {
    const { port } = scripted((args) => (args.includes("config") ? failed("services.web must be a mapping") : ok()));
    const result = await port.start(stackRun(setupIn("web")));
    assert.deepEqual(result, { kind: "failed", project: RUN_NAME, reason: "docker compose config exited 1: services.web must be a mapping", logTail: "" });
  });
});

describe("decisions are logged", () => {
  test("a refusal logs the project and says refused; no log line holds a secret", async () => {
    const { port, logs } = replay();
    await port.stop("postgres");
    await port.logs(RUN_NAME, { tailLines: 5 });
    assert.ok(logs.some((l) => l.includes("refused") && l.includes("postgres")), logs.join("\n"));
    assert.ok(logs.every((l) => l.startsWith("runtime: ") && !l.includes(PROJECT_SECRET) && !l.includes(FILE_SECRET)), logs.join("\n"));
  });

  test("start, stop and an unavailable instance log what happened", async () => {
    const { port, logs } = replay();
    await port.start(stackRun(setupIn("web")));
    await port.stop(RUN_NAME);
    assert.ok(logs.some((l) => l.includes(`start ${RUN_NAME}: started`)), logs.join("\n"));
    assert.ok(logs.some((l) => l.includes(`stop ${RUN_NAME}: removed`)), logs.join("\n"));
    const bare = replay((h) => h.setEnv("CF_INSTANCE", null));
    await bare.port.listOwned();
    assert.ok(bare.logs.some((l) => l.includes("unavailable: CF_INSTANCE")), bare.logs.join("\n"));
  });

  test("a failed or timed-out start logs that the stack is left for stop", async () => {
    const failing = new ReplayDocker({ docker: "ready", up: "fails", foreign: [], serviceLines: [], hostname: HOSTNAME });
    const timing = new ReplayDocker({ docker: "ready", up: "times-out", foreign: [], serviceLines: [], hostname: HOSTNAME });
    for (const docker of [failing, timing]) {
      const logs: string[] = [];
      await createRuntime({ policy, host: hostFor(), runner: docker.run, log: (l) => logs.push(l) }).start(stackRun(setupIn("web")));
      assert.ok(logs.some((l) => l.includes("left for stop")), logs.join("\n"));
    }
  });
});

describe("parsing `docker compose config --format json`", () => {
  const base = (service: unknown, extra: object = {}): string => JSON.stringify({ name: "p", services: { web: service }, ...extra });

  test("a recorded setup is read into its model, and fields cf does not read are ignored", () => {
    const parsed = parseComposeConfig(dockerFixture("config-conflicts.json").split("/recorded/conflicts").join("/work"));
    assert.ok(parsed.ok);
    assert.deepEqual(parsed.value.services.map((s) => [s.name, s.containerName, s.networks]), [["web", null, ["front", "shared"]], ["worker", "fixed-worker", ["front"]]]);
    assert.deepEqual(parsed.value.networks, [
      { key: "front", name: "cfrecorded_front", isExternal: false },
      { key: "shared", name: "shared-net", isExternal: true },
    ]);
  });

  test("a service has a healthcheck when it defines one that is not disabled", () => {
    const has = (service: object): boolean | undefined => {
      const parsed = parseComposeConfig(base(service));
      return parsed.ok ? parsed.value.services[0]!.hasHealthcheck : undefined;
    };
    assert.equal(has({}), false);
    assert.equal(has({ healthcheck: { test: ["CMD", "true"] } }), true);
    assert.equal(has({ healthcheck: { interval: "2s" } }), true);
    assert.equal(has({ healthcheck: { disable: true } }), false);
    assert.equal(has({ healthcheck: { test: ["NONE"] } }), false);
    assert.equal(has({ healthcheck: { test: ["NONE", "x"] } }), true);
  });

  test("a healthcheck that is not an object is a typed error that names it", () => {
    const parsed = parseComposeConfig(base({ healthcheck: "yes" }));
    assert.ok(!parsed.ok);
    assert.match(parsed.reason, /services\.web\.healthcheck/);
  });

  test("a published port may be a number or a string, a port Docker picks has no host port, and expose adds container ports", () => {
    const parsed = parseComposeConfig(base({ ports: [{ target: 80, published: 8080 }, { target: 443, published: "8443", protocol: "udp" }, { target: 81 }, { target: 82, published: "" }], expose: ["3000/tcp", 9000, "7000-7002"] }));
    assert.ok(parsed.ok);
    const web = parsed.value.services[0]!;
    assert.deepEqual(web.publishedPorts, [{ hostPort: "8080", containerPort: 80, protocol: "tcp" }, { hostPort: "8443", containerPort: 443, protocol: "udp" }]);
    assert.deepEqual(web.containerPorts, [80, 81, 82, 443, 3000, 7000, 9000]);
  });

  test("networks may be a map or a list; a service with none has none; an anonymous volume is not a named volume", () => {
    const listed = parseComposeConfig(base({ networks: ["a", "b"], volumes: [{ type: "volume", target: "/data" }, { type: "volume", source: "named", target: "/n" }, { type: "tmpfs", target: "/t" }] }));
    assert.ok(listed.ok);
    assert.deepEqual(listed.value.services[0]!.networks, ["a", "b"]);
    assert.deepEqual(listed.value.services[0]!.volumes, ["named"]);
    const none = parseComposeConfig(base({ network_mode: "host" }));
    assert.ok(none.ok);
    assert.deepEqual(none.value.services[0]!.networks, []);
  });

  test("external may be true or an object (older Compose); a missing name is the key", () => {
    const parsed = parseComposeConfig(base({}, { networks: { a: { external: true }, b: { external: { name: "x" } }, c: {}, d: null }, volumes: { v: { name: "vv", external: false } } }));
    assert.ok(parsed.ok);
    assert.deepEqual(parsed.value.networks, [
      { key: "a", name: "a", isExternal: true }, { key: "b", name: "b", isExternal: true }, { key: "c", name: "c", isExternal: false }, { key: "d", name: "d", isExternal: false },
    ]);
    assert.deepEqual(parsed.value.volumes, [{ key: "v", name: "vv", isExternal: false }]);
  });

  const MISSING: ReadonlyArray<[string, string, RegExp]> = [
    ["not JSON", "services:\n  web: {}", /the output is not JSON/],
    ["not an object", "[]", /the output is missing or not an object/],
    ["no services", "{}", /services is missing or not an object/],
    ["services is a list", '{"services":[]}', /services is missing or not an object/],
    ["a service that is not an object", '{"services":{"web":"x"}}', /services\.web is missing or not an object/],
    ["a port without a target", base({ ports: [{ published: "80" }] }), /services\.web\.ports\[0\]\.target is missing or not a whole number/],
    ["a port with a text target", base({ ports: [{ target: "80" }] }), /ports\[0\]\.target/],
    ["a port with a fractional target", base({ ports: [{ target: 80.5 }] }), /ports\[0\]\.target/],
    ["ports that is not a list", base({ ports: "80" }), /services\.web\.ports is missing or not a list/],
    ["a published port that is an object", base({ ports: [{ target: 80, published: {} }] }), /ports\[0\]\.published is not a string or a number/],
    ["a protocol that is a number", base({ ports: [{ target: 80, protocol: 6 }] }), /ports\[0\]\.protocol is missing or not a string/],
    ["an expose entry that is no port", base({ expose: ["web"] }), /services\.web\.expose\[0\] is not a port/],
    ["an expose entry that is an object", base({ expose: [{}] }), /services\.web\.expose\[0\] is missing or not a string/],
    ["a container_name that is a number", base({ container_name: 5 }), /services\.web\.container_name is missing or not a string/],
    ["a volume without a type", base({ volumes: [{ source: "/x" }] }), /services\.web\.volumes\[0\]\.type is missing or not a string/],
    ["a bind mount without a source", base({ volumes: [{ type: "bind", target: "/x" }] }), /services\.web\.volumes\[0\]\.source is missing or not a string/],
    ["a named volume whose source is not text", base({ volumes: [{ type: "volume", source: 3, target: "/x" }] }), /volumes\[0\]\.source/],
    ["volumes that is not a list", base({ volumes: {} }), /services\.web\.volumes is missing or not a list/],
    ["a network name in a list that is not text", base({ networks: [1] }), /services\.web\.networks\[0\] is missing or not a string/],
    ["networks that is text", base({ networks: "a" }), /services\.web\.networks is missing or not an object/],
    ["a top-level network that is text", base({}, { networks: { a: "x" } }), /networks\.a is missing or not an object/],
    ["a top-level network name that is a number", base({}, { networks: { a: { name: 1 } } }), /networks\.a\.name is missing or not a string/],
    ["top-level networks that is a list", base({}, { networks: [] }), /networks is missing or not an object/],
  ];
  for (const [what, input, want] of MISSING) {
    test(`${what} is a typed error that names it`, () => {
      const parsed = parseComposeConfig(input);
      assert.equal(parsed.ok, false, input);
      assert.ok(!parsed.ok && /^docker compose config: /.test(parsed.reason) && want.test(parsed.reason), JSON.stringify(parsed));
    });
  }
});

describe("parsing `compose ls` and `network ls`", () => {
  test("compose ls: the names of a list of projects, other fields ignored, [] is none", () => {
    assert.deepEqual(parseProjectList('[{"Name":"a","Status":"running(1)","Extra":1},{"Name":"b"}]'), { ok: true, value: ["a", "b"] });
    assert.deepEqual(parseProjectList("[]"), { ok: true, value: [] });
  });

  test("compose ls: a project without a Name, a non-list and non-JSON are typed errors naming the problem", () => {
    assert.deepEqual(parseProjectList('[{"Name":"a"},{"Status":"x"}]'), { ok: false, reason: "docker compose ls: [1].Name is missing or not a string" });
    assert.deepEqual(parseProjectList("{}"), { ok: false, reason: "docker compose ls: the output is missing or not a list" });
    assert.equal(parseProjectList("nope").ok, false);
    assert.deepEqual(parseProjectList('["a"]'), { ok: false, reason: "docker compose ls: [0] is missing or not an object" });
  });

  test("network ls: one JSON object per line, a list, or nothing", () => {
    assert.deepEqual(parseNetworkNames(`${dockerFixture("network-ls-item.json").replace("{{network}}", "a_default")}${dockerFixture("network-ls-item.json").replace("{{network}}", "a_back")}`), { ok: true, value: ["a_default", "a_back"] });
    assert.deepEqual(parseNetworkNames('[{"Name":"x"}]'), { ok: true, value: ["x"] });
    assert.deepEqual(parseNetworkNames("\n"), { ok: true, value: [] });
  });

  test("network ls: a line without a Name or that is not JSON is a typed error", () => {
    assert.deepEqual(parseNetworkNames('{"Name":"x"}\n{"ID":"y"}'), { ok: false, reason: "docker network ls: [1].Name is missing or not a string" });
    assert.match((parseNetworkNames('{"Name":"x"}\nnope') as { reason: string }).reason, /a line of the output is not JSON/);
  });
});

describe("the process runner", () => {
  const call = (extra: Partial<DockerCall> = {}): DockerCall => ({ timeoutMs: 10_000, ...extra });

  test("a command's exit code and both streams come back separately", async () => {
    const run = await runProcess("sh", ["-c", "echo out; echo err >&2; exit 3"], call());
    assert.deepEqual(run, { exitCode: 3, stdout: "out\n", stderr: "err\n", isTimedOut: false, spawnError: null });
  });

  test("the working directory and the extra environment are used, and the arguments are not read by a shell", async () => {
    const run = await runProcess("sh", ["-c", 'printf "%s|%s|%s" "$PWD" "$CF_PROBE" "$1"', "sh", "$(echo injected)"], call({ cwd: "/tmp", env: { CF_PROBE: "yes" } }));
    assert.equal(run.stdout, "/tmp|yes|$(echo injected)");
  });

  test("a command that cannot start is a spawnError, not a throw", async () => {
    const run = await runProcess("cf-no-such-binary-xyz", [], call());
    assert.equal(run.exitCode, null);
    assert.match(run.spawnError ?? "", /ENOENT/);
    assert.equal(run.isTimedOut, false);
  });

  test("a command that outlives its timeout is timed out, the call returns at once, and its whole process group is gone", async () => {
    const started = Date.now();
    const run = await runProcess("sh", ["-c", "sleep 60 & echo $!; wait"], call({ timeoutMs: 600 }));
    assert.equal(run.isTimedOut, true);
    assert.equal(run.exitCode, null);
    assert.ok(Date.now() - started < 10_000, "the call waited for the command");
    const child = Number(run.stdout.trim());
    assert.ok(Number.isInteger(child) && child > 1, run.stdout);
    for (let i = 0; i < 40 && isAlive(child); i++) await new Promise((r) => setTimeout(r, 50));
    assert.equal(isAlive(child), false, "the grandchild outlived the timeout");
  });
});

const isAlive = (pid: number): boolean => {
  try {
    process.kill(pid, 0);
  } catch {
    return false;
  }
  try {
    // a killed process nobody has reaped yet is a zombie: dead for our purpose
    return !/^\d+ \(.*\) Z /.test(readFileSync(`/proc/${pid}/stat`, "utf8"));
  } catch {
    return false;
  }
};
