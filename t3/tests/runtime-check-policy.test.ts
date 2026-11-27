// The pure decisions of the cf@7 runtime check (L61 task 3): the repo config block, what the Compose model says about it,
// what a start means for the run, the lock of conflicting setups. Case names read as rules.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import {
  hasRuntimeCheck, runtimeCheckLine, runtimeConfig, runtimeLockDecision, runtimeLockReleased, runtimeModelProblems, runtimeProblemsReason,
  runtimeServicesText, runtimeSetup, runtimeVerdict, startFailureResult, RUNTIME_MAX_MINUTES,
  type ComposeModel, type RuntimeOutcome, type RuntimeSettings,
} from "../workflows/lib/policy.ts";

const block = { enabled: true, composeFiles: ["compose.yaml"], service: "web", readiness: "healthcheck" };
const on = (runtime: unknown, over: object = {}): unknown => ({ acceptance: true, runtime, ...over });

describe("which versions run the runtime check", () => {
  test("cf@7 and later do, cf@6 and earlier never", () => {
    for (const [version, expected] of [[5, false], [6, false], [7, true], [8, true]] as const) assert.equal(hasRuntimeCheck(version), expected, String(version));
  });
});

describe("the runtime block of a repo config", () => {
  test("a missing block, a null one and enabled false or missing are off, whatever else the block says", () => {
    for (const cfg of [{}, { acceptance: true }, { runtime: null }, { runtime: { enabled: false, service: 7 } }, { runtime: { composeFiles: [] } }, "text", null]) {
      assert.deepEqual(runtimeConfig(cfg), { kind: "off" }, JSON.stringify(cfg));
    }
  });

  test("an enabled block with its fields is on, and the optional ones take their defaults", () => {
    assert.deepEqual(runtimeConfig(on(block)), {
      kind: "on",
      settings: { composeFiles: ["compose.yaml"], profile: null, envFile: null, service: "web", readiness: "healthcheck", startTimeoutMinutes: 15, stopTimeoutMinutes: 5, baseline: [] },
    });
    assert.deepEqual(runtimeConfig(on({ ...block, composeFiles: ["a.yaml", "/abs/b.yaml"], profile: "dev", envFile: "/run/project.env", readiness: "running", startTimeoutMinutes: 30, stopTimeoutMinutes: 2 })), {
      kind: "on",
      settings: { composeFiles: ["a.yaml", "/abs/b.yaml"], profile: "dev", envFile: "/run/project.env", service: "web", readiness: "running", startTimeoutMinutes: 30, stopTimeoutMinutes: 2, baseline: [] },
    });
  });

  test("a baseline is the developer's sentences as written, and an empty or missing one is no sentences", () => {
    const baselineOf = (value: unknown): ReadonlyArray<string> | null => {
      const result = runtimeConfig(on({ ...block, baseline: value }));
      return result.kind === "on" ? result.settings.baseline : null;
    };
    assert.deepEqual(baselineOf(["login works", "the list page shows 3 items"]), ["login works", "the list page shows 3 items"]);
    assert.deepEqual(baselineOf([]), []);
    assert.deepEqual(baselineOf(undefined), []);
  });

  test("a timeout may be as long as the bound and no longer", () => {
    const result = runtimeConfig(on({ ...block, startTimeoutMinutes: RUNTIME_MAX_MINUTES, stopTimeoutMinutes: 0.5 }));
    assert.equal(result.kind, "on");
    if (result.kind === "on") assert.deepEqual([result.settings.startTimeoutMinutes, result.settings.stopTimeoutMinutes], [RUNTIME_MAX_MINUTES, 0.5]);
  });

  test("a missing readiness means healthcheck, the strict one; null profile and envFile mean none", () => {
    const result = runtimeConfig(on({ ...block, readiness: undefined, profile: null, envFile: null }));
    assert.equal(result.kind, "on");
    if (result.kind === "on") assert.equal(result.settings.readiness, "healthcheck");
  });

  const problemsOf = (cfg: unknown): ReadonlyArray<string> => {
    const result = runtimeConfig(cfg);
    assert.equal(result.kind, "invalid", JSON.stringify(cfg));
    return result.kind === "invalid" ? result.problems : [];
  };
  const cases: ReadonlyArray<readonly [string, unknown, RegExp]> = [
    ["no Compose file", on({ ...block, composeFiles: undefined }), /composeFiles lists no Compose file/],
    ["an empty list of Compose files", on({ ...block, composeFiles: [] }), /composeFiles lists no Compose file/],
    ["Compose files that are not a list of paths", on({ ...block, composeFiles: "compose.yaml" }), /composeFiles must be a list of file paths/],
    ["an empty Compose file name", on({ ...block, composeFiles: ["a.yaml", ""] }), /composeFiles must be a list of file paths/],
    ["no service", on({ ...block, service: undefined }), /service names no service/],
    ["an empty service", on({ ...block, service: "" }), /service names no service/],
    ["a service that is not a name", on({ ...block, service: "web --all" }), /service "web --all" is not a service name/],
    ["an unknown readiness", on({ ...block, readiness: "http" }), /readiness "http" is neither "healthcheck" nor "running"/],
    ["a profile that is not text", on({ ...block, profile: 3 }), /profile must be a non-empty text or null/],
    ["an empty env file", on({ ...block, envFile: "" }), /envFile must be a non-empty text or null/],
    ["a relative env file", on({ ...block, envFile: ".env" }), /envFile "\.env" must be an absolute path/],
    ["a start timeout of zero", on({ ...block, startTimeoutMinutes: 0 }), /startTimeoutMinutes must be a number above 0 and at most 120/],
    ["a start timeout over the bound", on({ ...block, startTimeoutMinutes: RUNTIME_MAX_MINUTES + 1 }), /startTimeoutMinutes/],
    ["a start timeout that is not a number", on({ ...block, startTimeoutMinutes: "15" }), /startTimeoutMinutes/],
    ["a stop timeout that is NaN", on({ ...block, stopTimeoutMinutes: Number.NaN }), /stopTimeoutMinutes/],
    ["a negative stop timeout", on({ ...block, stopTimeoutMinutes: -1 }), /stopTimeoutMinutes/],
    ["a baseline that is not a list", on({ ...block, baseline: "login works" }), /runtime\.baseline must be a list of non-empty sentences/],
    ["a baseline with a sentence that is not text", on({ ...block, baseline: ["login works", 3] }), /runtime\.baseline must be a list of non-empty sentences/],
    ["a baseline with a blank sentence", on({ ...block, baseline: ["login works", "  "] }), /runtime\.baseline must be a list of non-empty sentences/],
    ["a baseline that is null", on({ ...block, baseline: null }), /runtime\.baseline/],
    ["acceptance off", on(block, { acceptance: false }), /acceptance is off/],
    ["acceptance missing", { runtime: block }, /acceptance is off/],
    ["a block that is not an object", on("yes"), /runtime must be an object/],
    ["a block that is a list", on([block]), /runtime must be an object/],
    ["an enabled that is neither true nor false", on({ ...block, enabled: "true" }), /enabled must be true or false/],
  ];
  for (const [name, cfg, expected] of cases) {
    test(`${name} is a problem, never off`, () => {
      assert.ok(problemsOf(cfg).some((p) => expected.test(p)), problemsOf(cfg).join(" | "));
    });
  }

  test("every problem of a block is named at once", () => {
    const problems = problemsOf(on({ enabled: true, composeFiles: [], readiness: "http", startTimeoutMinutes: 0 }, { acceptance: false }));
    assert.equal(problems.length, 5, problems.join(" | "));
    assert.equal(problemsOf(on({ ...block, baseline: 5, startTimeoutMinutes: 0 })).length, 2);
    const reason = runtimeProblemsReason(problems);
    for (const part of ["acceptance is off", "composeFiles", "service names no service", "readiness", "startTimeoutMinutes"]) assert.ok(reason.includes(part), reason);
    assert.ok(reason.startsWith(`runtime check is switched on but cannot be used: ${problems[0]}; ${problems[1]}`), reason);
  });
});

describe("the Compose model against the block", () => {
  const settings = (readiness: "healthcheck" | "running"): RuntimeSettings => ({ composeFiles: ["compose.yaml"], profile: null, envFile: null, service: "web", readiness, startTimeoutMinutes: 15, stopTimeoutMinutes: 5, baseline: [] });
  const service = (name: string, hasHealthcheck: boolean): ComposeModel["services"][number] =>
    ({ name, containerName: null, publishedPorts: [], containerPorts: [], bindSources: [], networks: [], volumes: [], hasHealthcheck });
  const model = (...services: ComposeModel["services"][number][]): ComposeModel => ({ services, networks: [], volumes: [] });

  test("a service of the model with a healthcheck has no problem under either readiness", () => {
    for (const readiness of ["healthcheck", "running"] as const) assert.deepEqual(runtimeModelProblems(settings(readiness), model(service("web", true))), []);
  });

  test("a service without a healthcheck is a problem for healthcheck readiness and accepted for running", () => {
    const problems = runtimeModelProblems(settings("healthcheck"), model(service("web", false)));
    assert.equal(problems.length, 1);
    assert.match(problems[0]!, /"web" defines no healthcheck.*"running"/);
    assert.deepEqual(runtimeModelProblems(settings("running"), model(service("web", false))), []);
  });

  test("a service the model does not have is a problem that lists the services it has", () => {
    const problems = runtimeModelProblems(settings("running"), model(service("api", true), service("db", false)));
    assert.deepEqual(problems, [`service "web" is not in the Compose model (services: api, db)`]);
    assert.match(runtimeModelProblems(settings("running"), model())[0]!, /services: none/);
  });
});

describe("where the stack starts from", () => {
  test("the worktree is the project directory; files, profile and env file come from the block", () => {
    const s: RuntimeSettings = { composeFiles: ["a.yaml"], profile: "dev", envFile: "/run/project.env", service: "web", readiness: "running", startTimeoutMinutes: 1, stopTimeoutMinutes: 1, baseline: [] };
    assert.deepEqual(runtimeSetup(s, "/wt/x"), { projectDir: "/wt/x", composeFiles: ["a.yaml"], profile: "dev", envFile: "/run/project.env" });
  });
});

describe("what a plan or a start means for the run", () => {
  const table: ReadonlyArray<readonly [RuntimeOutcome, string]> = [
    ["ready", "go"], ["started", "go"],
    ["failed", "send-back"], ["timedOut", "send-back"],
    ["unavailable", "stop"], ["refused", "stop"], ["invalid", "stop"], ["joinFailed", "stop"],
  ];
  for (const [outcome, verdict] of table) {
    test(`${outcome} → ${verdict}${verdict === "go" ? "" : ", never a pass"}`, () => assert.equal(runtimeVerdict(outcome), verdict));
  }

  test("a product that does not start is a failed acceptance result with the reason and the log tail", () => {
    const failed = startFailureResult("abc123", "failed", "healthcheck", "docker compose up exited 1", "web | boom");
    assert.equal(failed.met, false);
    assert.equal(failed.criterion, "The product starts at commit abc123 and is healthy (docker compose up --wait)");
    assert.equal(failed.evidence, "The start failed.\ndocker compose up exited 1\nLog tail:\nweb | boom");
  });

  test("a timed-out start says so, running readiness says running, and an empty tail is left out", () => {
    const timedOut = startFailureResult("abc123", "timedOut", "running", "", " \n");
    assert.match(timedOut.criterion, /is running/);
    assert.equal(timedOut.evidence, "The start timed out.");
  });
});

describe("how the acceptance agent and the PR see the stack", () => {
  test("each service is listed with its DNS name and container ports, or says it declares none", () => {
    assert.equal(
      runtimeServicesText([{ name: "web", dnsName: "web", containerPorts: [80, 3000] }, { name: "db", dnsName: "db", containerPorts: [] }]),
      "- web: web:80, web:3000\n- db: db (no port declared)",
    );
  });

  test("the PR line names the commit, the project, the services and the verdict", () => {
    assert.equal(
      runtimeCheckLine({ commit: "abc", project: "cf-spike-pre-x", services: ["web", "db"], verdict: "passed" }),
      "Runtime check: commit abc, project cf-spike-pre-x, services web, db: acceptance passed against the running product.",
    );
    assert.match(runtimeCheckLine({ commit: "abc", project: "p", services: [], verdict: "failed" }), /services none: acceptance failed/);
  });
});

describe("the runtime lock of setups that cannot run side by side", () => {
  const live = new Set(["run:a", "run:me"]);
  const table: ReadonlyArray<readonly [string, string | null, { holder: string; kind: string }]> = [
    ["a free lock (never written) is taken", null, { holder: "run:me", kind: "taken" }],
    ["a free lock (empty) is taken", "", { holder: "run:me", kind: "taken" }],
    ["a lock this run holds is kept", "run:me", { holder: "run:me", kind: "kept" }],
    ["a lock a live run holds is waited for", "run:a", { holder: "run:a", kind: "waits" }],
    ["a lock a run that is no longer live holds is dropped and taken", "run:dead", { holder: "run:me", kind: "dropped" }],
  ];
  for (const [name, current, expected] of table) test(name, () => assert.deepEqual(runtimeLockDecision(current, live, "run:me"), expected));

  test("releasing frees only the lock this run holds", () => {
    assert.equal(runtimeLockReleased("run:me", "run:me"), "");
    assert.equal(runtimeLockReleased("run:a", "run:me"), "run:a");
    assert.equal(runtimeLockReleased("", "run:me"), "");
    assert.equal(runtimeLockReleased(null, "run:me"), "");
  });
});
