// The walkthrough I/O (L82): the render adapter against scripts that act like render.py, and the ops composite (facts, reset,
// render, link) over the fake git and the fake host.
import assert from "node:assert/strict";
import { chmodSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { after, test } from "node:test";

import * as policy from "../workflows/lib/policy.ts";
import { createWalkthroughRender } from "../workflows/lib/ports/walkthrough.ts";
import { createWalkthroughOps } from "../workflows/lib/walkthrough-ops.ts";
import { FakeGit } from "./fakes/git.ts";
import { FakeHost } from "./fakes/host.ts";
import { makeTempDir, removeTempDirs } from "./fakes/temp-dirs.ts";

after(removeTempDirs);

const script = (body: string): string => {
  const path = join(makeTempDir("cf-walkthrough-"), "render.mjs");
  writeFileSync(path, body);
  chmodSync(path, 0o755);
  return path;
};
const renderer = (body: string, timeoutMinutes = 1) =>
  createWalkthroughRender({ python: process.execPath, script: script(body), timeoutMinutes });
const cwd = (): string => makeTempDir("cf-walkthrough-cwd-");

test("the renderer runs the script with --data in the given directory and says ok on exit 0", async () => {
  const dir = cwd();
  const port = renderer(`import { writeFileSync } from "node:fs";
writeFileSync("seen.json", JSON.stringify({ argv: process.argv.slice(2), cwd: process.cwd() }));`);
  assert.deepEqual(await port.render({ cwd: dir, dataPath: "/pages/7.json" }), { ok: true });
  const { readFileSync, realpathSync } = await import("node:fs");
  const seen = JSON.parse(readFileSync(join(dir, "seen.json"), "utf8")) as { argv: string[]; cwd: string };
  assert.deepEqual(seen.argv, ["--data", "/pages/7.json"]);
  assert.equal(seen.cwd, realpathSync(dir));
});

test("a script that exits 1 gives its problems back as the reason, from either stream", async () => {
  const bad = renderer('console.error("notes: no such path in the diff: a.ts"); console.log("1 problem"); process.exit(1);');
  const result = await bad.render({ cwd: cwd(), dataPath: "/x.json" });
  assert.equal(result.ok, false);
  assert.ok(!result.ok && result.reason.includes("notes: no such path in the diff: a.ts") && result.reason.includes("1 problem"), JSON.stringify(result));
});

test("a script that dies silently, a missing interpreter, a missing directory and a timeout are reasons, not throws", async () => {
  const silent = await renderer("process.exit(3);").render({ cwd: cwd(), dataPath: "/x.json" });
  assert.equal(silent.ok, false);
  assert.ok(!silent.ok && silent.reason !== "");
  const noPython = await createWalkthroughRender({ python: "/no/such/python", script: "x.py", timeoutMinutes: 1 }).render({ cwd: cwd(), dataPath: "/x.json" });
  assert.ok(!noPython.ok && /ENOENT/.test(noPython.reason), JSON.stringify(noPython));
  const noDir = await renderer("").render({ cwd: "/no/such/dir", dataPath: "/x.json" });
  assert.equal(noDir.ok, false);
  const slow = await renderer("setTimeout(() => {}, 30000);", 0.002).render({ cwd: cwd(), dataPath: "/x.json" });
  assert.equal(slow.ok, false);
});

const opsOver = () => {
  const git = FakeGit.forScenario("a".repeat(40), "main");
  const host = new FakeHost();
  const rendered: { cwd: string; dataPath: string }[] = [];
  const ops = createWalkthroughOps({
    policy, git, host, skillPath: "/skills/pr-walkthrough/SKILL.md",
    render: { render: async (args) => { rendered.push(args); return { ok: true }; } },
  });
  return { git, host, ops, rendered };
};

test("facts: whether the main checkout gitignores the page, and how many lines the branch changed against origin/<base>", async () => {
  const { git, ops } = opsOver();
  const remote = await git.createRemote({ ".gitignore": "/.pr-walkthroughs/\n", "a.txt": "1\n" });
  const main = await git.clone(remote);
  const worktree = await git.clone(remote);
  await git.checkout(worktree, "feat", true);
  await git.commit(worktree, { "b.txt": "1\n2\n3\n" }, "work");
  assert.deepEqual(await ops.facts({ project: main, worktree, baseRef: "main", prNumber: 7 }), { isIgnored: true, changedLines: 3 });
  const open = await git.createRemote({ "a.txt": "1\n" });
  const unprotected = await git.clone(open);
  assert.deepEqual(await ops.facts({ project: unprotected, worktree, baseRef: "main", prNumber: 7 }), { isIgnored: false, changedLines: 3 });
  assert.deepEqual(await ops.facts({ project: await git.plainDir(), worktree: await git.plainDir(), baseRef: "main", prNumber: 7 }), { isIgnored: null, changedLines: null });
});

test("reset removes the page's old diff and html and keeps its data; a path that is not there is fine", async () => {
  const { host, ops } = opsOver();
  for (const file of ["7.json", "7.diff", "7.html", "8.html"]) host.writeFile(`/repo/.pr-walkthroughs/${file}`, "x");
  await ops.reset({ project: "/repo/", prNumber: 7 });
  const left = ["7.json", "7.diff", "7.html", "8.html"].filter((f) => host.pathExists(`/repo/.pr-walkthroughs/${f}`));
  assert.deepEqual(left, ["7.json", "8.html"]);
  await ops.reset({ project: "/repo", prNumber: 7 });
});

test("reset throws when the host cannot remove a file", async () => {
  const { host, ops } = opsOver();
  host.removeTree = () => ({ ok: false, reason: "read-only" });
  await assert.rejects(() => ops.reset({ project: "/repo", prNumber: 7 }), /removing the old diff of PR #7 failed: read-only/);
});

test("render goes to the port from the worktree with the data path in the main checkout, and the link follows CF_WALKTHROUGH_PORT", async () => {
  const { host, ops, rendered } = opsOver();
  assert.deepEqual(await ops.render({ worktree: "/wt/task", project: "/factory/repos/app", prNumber: 7 }), { ok: true });
  assert.deepEqual(rendered, [{ cwd: "/wt/task", dataPath: "/factory/repos/app/.pr-walkthroughs/7.json" }]);
  assert.equal(ops.dataPath("/factory/repos/app", 7), "/factory/repos/app/.pr-walkthroughs/7.json");
  assert.equal(ops.pageUrl("/factory/repos/app", 7), "/app/7.html");
  host.setEnv("CF_WALKTHROUGH_PORT", "7771");
  assert.equal(ops.pageUrl("/factory/repos/app", 7), "http://localhost:7771/app/7.html");
  assert.equal(ops.skillPath, "/skills/pr-walkthrough/SKILL.md");
});
