// The host port on the fake and on a real temp dir, and what only the real adapter does.
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import { createHost, EXAMPLE_REPOS_DIR, PROMPTS_DIR } from "../workflows/lib/ports/host.ts";
import { hostContract, type HostScene } from "./contract/host.contract.ts";
import { FakeHost } from "./fakes/host.ts";

hostContract({ name: "fake", open: () => new FakeHost() });

const tmp = mkdtempSync(join(tmpdir(), "cf-host-"));
after(() => rmSync(tmp, { recursive: true, force: true }));

const logs: string[] = [];
const openReal = (): HostScene => {
  const dir = mkdtempSync(join(tmp, "scene-"));
  return {
    port: createHost({ log: (line) => logs.push(line) }),
    dir,
    missingDir: join(dir, "not-there"),
    setEnv: (name, value) => {
      if (value === null) delete process.env[name];
      else process.env[name] = value;
    },
  };
};
hostContract({ name: "real, on a temp dir", open: openReal });

test("the run scratch dir is CF_RUN_TMP when set, else the OS temp dir", () => {
  const host = createHost({ log: () => {} });
  const saved = process.env.CF_RUN_TMP;
  try {
    process.env.CF_RUN_TMP = "/home/factory/cf-tmp";
    assert.equal(host.tempDir(), "/home/factory/cf-tmp");
    process.env.CF_RUN_TMP = "";
    assert.equal(host.tempDir(), tmpdir());
    delete process.env.CF_RUN_TMP;
    assert.equal(host.tempDir(), tmpdir());
  } finally {
    if (saved === undefined) delete process.env.CF_RUN_TMP;
    else process.env.CF_RUN_TMP = saved;
  }
});

test("the prompts and the example repo config that ship with the workflow are found", () => {
  const host = createHost({ log: () => {} });
  const prompts = host.prompts(PROMPTS_DIR);
  assert.ok(prompts.ok);
  for (const name of ["discuss", "plan", "implement", "review", "acceptance", "rules"]) assert.ok(name in prompts.value, name);
  const repos = host.repoConfigs(EXAMPLE_REPOS_DIR);
  assert.ok(repos.ok);
  assert.deepEqual(repos.value.map((r) => r.repo), ["example"]);
});

test("a failure is logged with its reason, a success is not", () => {
  const seen: string[] = [];
  const host = createHost({ log: (line) => seen.push(line) });
  host.readText(join(tmp, "absent.txt"));
  host.pathExists(tmp);
  assert.equal(seen.length, 1);
  assert.match(seen[0]!, /^host: cannot read .*absent\.txt/);
});

test("writing into a directory that cannot be written is a failure value, not a throw", { skip: process.getuid?.() === 0 }, () => {
  const locked = mkdtempSync(join(tmp, "locked-"));
  chmodSync(locked, 0o500);
  const host = createHost({ log: () => {} });
  const written = host.writeFile(join(locked, "x.txt"), "x");
  assert.equal(written.ok, false);
  chmodSync(locked, 0o700);
});

test("writeFile replaces a file whole and leaves no temp file next to it", () => {
  const dir = mkdtempSync(join(tmp, "atomic-"));
  const host = createHost({ log: () => {} });
  assert.equal(host.writeFile(join(dir, "r.json"), "first").ok, true);
  assert.equal(host.writeFile(join(dir, "r.json"), "second").ok, true);
  assert.equal(readFileSync(join(dir, "r.json"), "utf8"), "second");
  assert.deepEqual(readdirSync(dir), ["r.json"]);
});

test("a write that cannot replace its target leaves no temp file", () => {
  const dir = mkdtempSync(join(tmp, "norename-"));
  mkdirSync(join(dir, "taken"));
  const written = createHost({ log: () => {} }).writeFile(join(dir, "taken"), "x");
  assert.equal(written.ok, false);
  assert.deepEqual(readdirSync(dir), ["taken"]);
});

test("a repo config whose name is a directory is a failure value", () => {
  const dir = mkdtempSync(join(tmp, "dirnamed-"));
  mkdirSync(join(dir, "odd.json"));
  writeFileSync(join(dir, "ok.json"), "{}");
  const result = createHost({ log: () => {} }).repoConfigs(dir);
  assert.equal(result.ok, false);
});
