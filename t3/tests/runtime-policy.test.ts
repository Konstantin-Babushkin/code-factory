// The pure decisions behind the product runtime port (L61 task 2): names, ownership, isolation, host visibility, redaction.
// Case names read as rules; the ownership table is the one thing between a bug and somebody else's containers.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import {
  dotenvValues, hostVisibility, hostVisibleRoots, isOwnedProject, isolationConflicts, isUnder, isValidInstance, joinableNetworks,
  MAX_INSTANCE_LENGTH, orphanProjects, ownedProjects, PROJECT_NAME_MAX, redactSecrets, REDACTED, runtimeProjectName, startedServices, WORKTREES_ROOT,
  type ComposeModel, type ComposeService,
} from "../workflows/lib/policy.ts";

const service = (name: string, extra: Partial<ComposeService> = {}): ComposeService => ({
  name, containerName: null, publishedPorts: [], containerPorts: [], bindSources: [], networks: ["default"], volumes: [], hasHealthcheck: false, ...extra,
});
const model = (services: ReadonlyArray<ComposeService>, extra: Partial<ComposeModel> = {}): ComposeModel => ({
  services, networks: [{ key: "default", name: "p_default", isExternal: false }], volumes: [], ...extra,
});
const DIR = "/home/factory/.t3/worktrees/product";

describe("project name", () => {
  test("is cf-<instance>-<phase>-<run tail>, lowercase letters and digits of the run id", () => {
    assert.equal(runtimeProjectName("spike", "pre", "run:thread:AbCd-12"), "cf-spike-pre-runthreadabcd12");
    assert.equal(runtimeProjectName("spike", "post", "run:thread:AbCd-12"), "cf-spike-post-runthreadabcd12");
  });

  test("is stable: a replay of the same run and phase gets the same name", () => {
    assert.equal(runtimeProjectName("spike", "pre", "run:1"), runtimeProjectName("spike", "pre", "run:1"));
  });

  test("differs between two runs and between the two phases of a run", () => {
    const names = new Set([runtimeProjectName("spike", "pre", "run:1"), runtimeProjectName("spike", "pre", "run:2"), runtimeProjectName("spike", "post", "run:1")]);
    assert.equal(names.size, 3);
  });

  test("is at most 63 characters, and keeps the end of a long run id", () => {
    const name = runtimeProjectName("spike", "post", `${"x".repeat(100)}END1`)!;
    assert.equal(name.length, PROJECT_NAME_MAX);
    assert.ok(name.endsWith("xxxend1"), name);
  });

  test("is a valid Compose project name: [a-z0-9][a-z0-9_-]*", () => {
    for (const instance of ["spike", "a", "my_inst-2"]) {
      for (const runId of ["run:thread:ABC/def", "x", "ünï:cödé-99"]) {
        for (const phase of ["pre", "post"] as const) {
          const name = runtimeProjectName(instance, phase, runId);
          assert.ok(name === null || /^[a-z0-9][a-z0-9_-]*$/.test(name), `${instance} ${runId}: ${name}`);
        }
      }
    }
  });

  test("an instance that cannot own names gives none: uppercase, empty, leading dash or underscore, space, too long", () => {
    for (const instance of ["Spike", "", "-a", "_a", "a b", "a.b", "x".repeat(MAX_INSTANCE_LENGTH + 1)]) {
      assert.equal(runtimeProjectName(instance, "pre", "run:1"), null, instance);
      assert.equal(isValidInstance(instance), false, instance);
    }
  });

  test("the longest instance still leaves room for 8 characters of the run id", () => {
    const instance = "x".repeat(MAX_INSTANCE_LENGTH);
    assert.equal(isValidInstance(instance), true);
    const name = runtimeProjectName(instance, "post", "0123456789abcdefghij")!;
    assert.equal(name.length, PROJECT_NAME_MAX);
    assert.ok(name.endsWith("-post-cdefghij"), name);
  });

  test("a run id without a letter or digit gives none", () => {
    assert.equal(runtimeProjectName("spike", "pre", ":::---"), null);
    assert.equal(runtimeProjectName("spike", "pre", ""), null);
  });
});

describe("ownership", () => {
  const OWNED_BY_SPIKE: ReadonlyArray<string> = ["cf-spike-pre-abc123", "cf-spike-post-abc123", "cf-spike-pre-0"];
  for (const name of OWNED_BY_SPIKE) test(`${name} is owned by spike`, () => assert.equal(isOwnedProject("spike", name), true));

  const NOT_OWNED_BY_SPIKE: ReadonlyArray<[string, string]> = [
    ["another instance's project", "cf-other-pre-abc123"],
    ["a project of an instance whose name starts with ours", "cf-spike-b-pre-abc123"],
    ["a project of an instance whose name is ours plus a phase word", "cf-spike-pre-pre-abc123"],
    ["a project that is not cf's at all", "postgres"],
    ["a cf-looking project without the instance", "cf-pre-abc123"],
    ["the instance and tail without the cf prefix", "spike-pre-abc123"],
    ["an empty name", ""],
    ["a wrong phase", "cf-spike-staging-abc123"],
    ["an upper-case phase", "cf-spike-PRE-abc123"],
    ["a name without a run tail", "cf-spike-pre-"],
    ["a name with no phase and tail", "cf-spike-"],
    ["a run tail with a dash", "cf-spike-pre-ab-cd"],
    ["a run tail with an underscore", "cf-spike-pre-ab_cd"],
    ["a run tail in upper case", "cf-spike-pre-ABC123"],
    ["a name with a trailing newline", "cf-spike-pre-abc123\n"],
    ["a name with a path in it", "cf-spike-pre-../abc"],
    ["a name longer than 63 characters", `cf-spike-pre-${"a".repeat(51)}`],
  ];
  for (const [what, name] of NOT_OWNED_BY_SPIKE) test(`${what} (${JSON.stringify(name)}) is not owned by spike`, () => assert.equal(isOwnedProject("spike", name), false));

  test("a name that is 63 characters long is still owned", () => {
    assert.equal(isOwnedProject("spike", `cf-spike-pre-${"a".repeat(50)}`), true);
  });

  test("instance a does not own the project of instance a-b, and a-b does not own the project of a", () => {
    assert.equal(isOwnedProject("a", "cf-a-b-pre-abc123"), false);
    assert.equal(isOwnedProject("a-b", "cf-a-pre-abc123"), false);
    assert.equal(isOwnedProject("a-b", "cf-a-b-pre-abc123"), true);
  });

  test("a name belongs to one instance only, even when one instance's name ends in a phase word", () => {
    assert.equal(isOwnedProject("a", "cf-a-pre-pre-xyz"), false);
    assert.equal(isOwnedProject("a-pre", "cf-a-pre-pre-xyz"), true);
  });

  test("an instance that cannot own names owns nothing, not even a name that looks like its", () => {
    for (const instance of ["", "Spike", "-x"]) assert.equal(isOwnedProject(instance, `cf-${instance}-pre-abc123`), false, instance);
  });

  test("every name the generator makes is owned by its instance and by no other", () => {
    for (const instance of ["spike", "a", "a-b", "a-pre"]) {
      for (const phase of ["pre", "post"] as const) {
        const name = runtimeProjectName(instance, phase, "run:thread:0123456789")!;
        for (const other of ["spike", "a", "a-b", "a-pre", "b"]) assert.equal(isOwnedProject(other, name), other === instance, `${name} / ${other}`);
      }
    }
  });

  test("ownedProjects keeps the owned names in order", () => {
    assert.deepEqual(ownedProjects("spike", ["x", "cf-spike-pre-b1", "cf-other-pre-a1", "cf-spike-post-a1"]), ["cf-spike-pre-b1", "cf-spike-post-a1"]);
  });
});

describe("orphans", () => {
  const live = ["run:thread:0001"];
  const mine = (phase: "pre" | "post", runId: string): string => runtimeProjectName("spike", phase, runId)!;

  test("an owned project whose run is not live is an orphan", () => {
    assert.deepEqual(orphanProjects("spike", [mine("pre", "run:thread:0002")], live), [mine("pre", "run:thread:0002")]);
  });

  test("both phases of a live run are kept", () => {
    assert.deepEqual(orphanProjects("spike", [mine("pre", "run:thread:0001"), mine("post", "run:thread:0001")], live), []);
  });

  test("a project that is not owned is never an orphan, live run or not", () => {
    assert.deepEqual(orphanProjects("spike", ["postgres", "cf-other-pre-abc123", "cf-spike-b-pre-abc123"], []), []);
  });

  test("with no live run every owned project is an orphan, in the order given", () => {
    const names = [mine("post", "run:thread:0003"), "postgres", mine("pre", "run:thread:0002")];
    assert.deepEqual(orphanProjects("spike", names, []), [names[0], names[2]]);
  });

  test("a run that gives no project name keeps nothing alive", () => {
    assert.deepEqual(orphanProjects("spike", [mine("pre", "run:thread:0002")], [":::"]), [mine("pre", "run:thread:0002")]);
  });
});

describe("isUnder", () => {
  const CASES: ReadonlyArray<[string, string, string, boolean]> = [
    ["a directory is under itself", "/a/b", "/a/b", true],
    ["a child", "/a/b/c", "/a/b", true],
    ["a deep child", "/a/b/c/d/e", "/a/b", true],
    ["a sibling whose name starts with the directory's", "/a/bc", "/a/b", false],
    ["the parent", "/a", "/a/b", false],
    ["a trailing slash on the directory", "/a/b/c", "/a/b/", true],
    ["a trailing slash on the path", "/a/b/", "/a/b", true],
    ["a dot segment", "/a/./b/c", "/a/b", true],
    ["a dot-dot that stays inside", "/a/b/c/../d", "/a/b", true],
    ["a dot-dot that leaves", "/a/b/../c", "/a/b", false],
    ["a dot-dot above the root stays at the root", "/../a", "/a", true],
    ["doubled slashes", "/a//b//c", "/a/b", true],
    ["anything under the root", "/a/b", "/", true],
    ["the root under a directory", "/", "/a", false],
    ["a relative path is never under", "a/b", "/a", false],
    ["a relative directory holds nothing", "/a/b", "a", false],
  ];
  for (const [what, path, dir, want] of CASES) test(what, () => assert.equal(isUnder(path, dir), want));
});

describe("isolation conflicts", () => {
  test("a setup with nothing fixed has none: runs of it can run side by side", () => {
    const web = model([service("web", { containerPorts: [80], bindSources: [`${DIR}/site`, DIR] })]);
    assert.deepEqual(isolationConflicts(web, DIR), []);
  });

  test("an explicit container_name is a conflict naming the service and the name", () => {
    assert.deepEqual(isolationConflicts(model([service("worker", { containerName: "fixed-worker" })]), DIR), [{ service: "worker", setting: "container_name: fixed-worker" }]);
  });

  test("a fixed published host port is a conflict, one per port", () => {
    const ports = [{ hostPort: "8080", containerPort: 80, protocol: "tcp" }, { hostPort: "9000", containerPort: 9000, protocol: "udp" }];
    assert.deepEqual(isolationConflicts(model([service("web", { publishedPorts: ports })]), DIR), [
      { service: "web", setting: "ports: 8080:80/tcp" },
      { service: "web", setting: "ports: 9000:9000/udp" },
    ]);
  });

  test("an external network a service uses is a conflict", () => {
    const m = model([service("web", { networks: ["default", "shared"] })], {
      networks: [{ key: "default", name: "p_default", isExternal: false }, { key: "shared", name: "shared-net", isExternal: true }],
    });
    assert.deepEqual(isolationConflicts(m, DIR), [{ service: "web", setting: "networks: shared is external (shared-net)" }]);
  });

  test("an external volume a service mounts is a conflict", () => {
    const m = model([service("db", { volumes: ["data", "cache"] })], {
      volumes: [{ key: "data", name: "shared-data", isExternal: true }, { key: "cache", name: "p_cache", isExternal: false }],
    });
    assert.deepEqual(isolationConflicts(m, DIR), [{ service: "db", setting: "volumes: data is external (shared-data)" }]);
  });

  test("an external network or volume no service uses is not a conflict", () => {
    const m = model([service("web")], {
      networks: [{ key: "default", name: "p_default", isExternal: false }, { key: "shared", name: "shared-net", isExternal: true }],
      volumes: [{ key: "data", name: "shared-data", isExternal: true }],
    });
    assert.deepEqual(isolationConflicts(m, DIR), []);
  });

  test("a bind source outside the project directory is a conflict; the directory itself and what is below it are not", () => {
    const m = model([service("web", { bindSources: ["/etc/hostname", `${DIR}-other/x`, `${DIR}/../x`, DIR, `${DIR}/a/b`] })]);
    assert.deepEqual(isolationConflicts(m, DIR), [
      { service: "web", setting: "bind source /etc/hostname is outside the project directory" },
      { service: "web", setting: `bind source ${DIR}-other/x is outside the project directory` },
      { service: "web", setting: `bind source ${DIR}/../x is outside the project directory` },
    ]);
  });

  test("every conflict names its own service, services in order", () => {
    const m = model([service("a", { containerName: "one" }), service("b"), service("c", { containerName: "three" })]);
    assert.deepEqual(isolationConflicts(m, DIR).map((c) => c.service), ["a", "c"]);
  });
});

describe("host visibility", () => {
  const roots = hostVisibleRoots("/home/factory/cf-live");
  const withBind = model([service("web", { bindSources: [`${DIR}/site`] })]);
  const withoutBind = model([service("web")]);

  test("the roots are the task worktrees and CF_LIVE_ROOT when it is set", () => {
    assert.deepEqual(hostVisibleRoots("/home/factory/cf-live"), [WORKTREES_ROOT, "/home/factory/cf-live"]);
    assert.deepEqual(hostVisibleRoots(null), [WORKTREES_ROOT]);
    assert.deepEqual(hostVisibleRoots(""), [WORKTREES_ROOT]);
  });

  test("a setup with bind mounts may start from under a root", () => {
    for (const dir of [DIR, WORKTREES_ROOT, "/home/factory/cf-live/run-1"]) assert.deepEqual(hostVisibility(withBind, dir, roots), { ok: true }, dir);
  });

  test("a setup with bind mounts is refused from anywhere else, naming the directory and the roots", () => {
    for (const dir of ["/tmp/x", "/home/factory/.t3/worktrees-evil/x", "/home/factory/.t3/worktrees/../x", "relative/dir"]) {
      const answer = hostVisibility(withBind, dir, roots);
      assert.equal(answer.ok, false, dir);
      assert.ok(!answer.ok && answer.reason.includes(dir) && answer.reason.includes(WORKTREES_ROOT) && answer.reason.includes("/home/factory/cf-live"), JSON.stringify(answer));
    }
  });

  test("a setup without bind mounts may start from anywhere", () => {
    assert.deepEqual(hostVisibility(withoutBind, "/tmp/x", roots), { ok: true });
  });

  test("the live root is no root when CF_LIVE_ROOT is unset", () => {
    assert.equal(hostVisibility(withBind, "/home/factory/cf-live/run-1", hostVisibleRoots(null)).ok, false);
  });
});

describe("what a started stack tells the caller", () => {
  test("every service is reachable under its service name, with its container ports", () => {
    const m = model([service("web", { containerPorts: [80, 3000] }), service("db")]);
    assert.deepEqual(startedServices(m), [
      { name: "web", dnsName: "web", containerPorts: [80, 3000] },
      { name: "db", dnsName: "db", containerPorts: [] },
    ]);
  });

  test("the networks to join are the stack's own that a service uses, sorted, once", () => {
    const m = model([service("a", { networks: ["z", "default"] }), service("b", { networks: ["z", "shared", "default"] })], {
      networks: [
        { key: "z", name: "p_z", isExternal: false },
        { key: "default", name: "p_default", isExternal: false },
        { key: "shared", name: "shared-net", isExternal: true },
        { key: "unused", name: "p_unused", isExternal: false },
      ],
    });
    assert.deepEqual(joinableNetworks(m), ["p_default", "p_z"]);
  });

  test("a stack with no network of its own has none to join", () => {
    assert.deepEqual(joinableNetworks(model([service("web", { networks: [] })])), []);
  });
});

describe("redaction", () => {
  test("a known secret is replaced by [redacted], every time it occurs", () => {
    assert.equal(redactSecrets("a hunter2hunter2 b hunter2hunter2", ["hunter2hunter2"]), `a ${REDACTED} b ${REDACTED}`);
  });

  test("a value of 8 characters is replaced, one of 7 is not", () => {
    assert.equal(redactSecrets("12345678 1234567", ["12345678", "1234567"]), `${REDACTED} 1234567`);
  });

  test("the longest value goes first, so a secret that holds another is replaced whole", () => {
    assert.equal(redactSecrets("token abcdefghij end", ["abcdefgh", "abcdefghij"]), `token ${REDACTED} end`);
    assert.equal(redactSecrets("token abcdefghij end", ["abcdefghij", "abcdefgh"]), `token ${REDACTED} end`);
  });

  test("a value is taken literally, not as a pattern", () => {
    assert.equal(redactSecrets("p a.b*c+d?e|f(g) x aXbbbc", ["a.b*c+d?e|f(g)", "a.b*c+d?e"]), `p ${REDACTED} x aXbbbc`);
    assert.equal(redactSecrets("[x]\\y$^abc and xxxxxxxx", ["[x]\\y$^abc{1}", "[x]\\y$^abc"]), `${REDACTED} and xxxxxxxx`);
  });

  test("the marker is not scanned again", () => {
    assert.equal(redactSecrets("redacted and other-secret", ["other-secret", "redacted"]), `${REDACTED} and ${REDACTED}`);
  });

  test("duplicates and an empty list change nothing wrongly", () => {
    assert.equal(redactSecrets("abcdefgh", ["abcdefgh", "abcdefgh"]), REDACTED);
    assert.equal(redactSecrets("abcdefgh", []), "abcdefgh");
    assert.equal(redactSecrets("abcdefgh", ["", "short"]), "abcdefgh");
  });
});

describe("dotenv values", () => {
  const CASES: ReadonlyArray<[string, string, ReadonlyArray<string>]> = [
    ["KEY=value", "KEY=value", ["value"]],
    ["export", "export KEY=value", ["value"]],
    ["export with extra space", "  export   KEY=value", ["value"]],
    ["spaces around the equals sign", "KEY = value", ["value"]],
    ["double quotes keep spaces", 'KEY="a b  c"', ["a b  c"]],
    ["single quotes keep everything", "KEY='a # b \\n'", ["a # b \\n"]],
    ["escapes in double quotes", 'KEY="q\\"x \\\\ \\n \\t"', ['q"x \\ \n \t']],
    ["a comment after an unquoted value", "KEY=value # why", ["value"]],
    ["a hash without a space before it belongs to the value", "KEY=va#lue", ["va#lue"]],
    ["a comment after a quoted value", 'KEY="va lue" # why', ["va lue"]],
    ["a comment line", "# KEY=value", []],
    ["an indented comment line", "  # KEY=value", []],
    ["a blank line", "   ", []],
    ["an empty value", "KEY=", []],
    ["an empty quoted value", 'KEY=""', []],
    ["a line that is not an assignment", "just some words", []],
    ["a key that starts with a digit", "1KEY=value", []],
    ["a key with dots and dashes", "my.key-2=value", ["value"]],
    ["an unclosed quote takes the rest of the line", 'KEY="-----BEGIN', ["-----BEGIN"]],
    ["an unclosed single quote takes the rest of the line", "KEY='abc def", ["abc def"]],
    ["an equals sign inside the value", "KEY=a=b", ["a=b"]],
    ["trailing whitespace", "KEY=value   ", ["value"]],
  ];
  for (const [what, line, want] of CASES) test(what, () => assert.deepEqual(dotenvValues(line), want));

  test("a whole file: every value in order, CRLF or LF", () => {
    const text = "# env\r\nexport A=first-value\r\n\r\nB='second value'\nC=\nD=\"third\" # c\n";
    assert.deepEqual(dotenvValues(text), ["first-value", "second value", "third"]);
  });
});
