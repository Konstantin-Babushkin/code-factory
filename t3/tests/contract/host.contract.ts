// The contract of the host port (cf-ports 4a.3): one suite, run on the fake and on the real adapter over a temp dir
// (t3/tests/host.test.ts). What cf may rely on from the machine it runs on, in cases a person would name.
import assert from "node:assert/strict";
import { describe, test } from "node:test";

import type { HostPort } from "../../workflows/lib/ports/host.ts";

export type HostScene = {
  readonly port: HostPort;
  // An existing, empty directory of this scene, and one that does not exist.
  readonly dir: string;
  readonly missingDir: string;
  setEnv(name: string, value: string | null): void;
};

export type HostSubject = { readonly name: string; readonly open: () => HostScene };

const failureNaming = (result: { readonly ok: boolean; readonly reason?: string }, what: string): void => {
  assert.equal(result.ok, false);
  assert.match(result.reason ?? "", new RegExp(what.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")));
};

export const hostContract = (subject: HostSubject): void => {
  describe(`host port: ${subject.name}`, () => {
    test("free disk of an existing path is a non-negative number of GB; a missing path is a failure naming it", () => {
      const { port, dir, missingDir } = subject.open();
      const free = port.freeDiskGb(dir);
      assert.ok(free.ok && Number.isFinite(free.value) && free.value >= 0, JSON.stringify(free));
      failureNaming(port.freeDiskGb(missingDir), missingDir);
    });

    test("a written file is read back, its parent directories are created, and it exists", () => {
      const { port, dir } = subject.open();
      assert.deepEqual(port.writeFile(`${dir}/a/b/note.txt`, "hello"), { ok: true });
      assert.deepEqual(port.readText(`${dir}/a/b/note.txt`), { ok: true, value: "hello" });
      assert.equal(port.pathExists(`${dir}/a/b`), true);
      assert.equal(port.pathExists(`${dir}/a/c`), false);
    });

    test("reading a file that is not there fails with its path", () => {
      const { port, dir } = subject.open();
      failureNaming(port.readText(`${dir}/none.txt`), `${dir}/none.txt`);
    });

    test("repo configs come back by repo name, sorted, and only the .json files count", () => {
      const { port, dir } = subject.open();
      port.writeFile(`${dir}/b.json`, '{"project":"/p/b"}');
      port.writeFile(`${dir}/a.json`, '{"project":"/p/a","yolo":true}');
      port.writeFile(`${dir}/notes.txt`, "not json at all");
      assert.deepEqual(port.repoConfigs(dir), {
        ok: true,
        value: [{ repo: "a", raw: { project: "/p/a", yolo: true } }, { repo: "b", raw: { project: "/p/b" } }],
      });
    });

    test("a directory with no config is an empty list; a missing directory is a failure naming it", () => {
      const { port, dir, missingDir } = subject.open();
      assert.deepEqual(port.repoConfigs(dir), { ok: true, value: [] });
      failureNaming(port.repoConfigs(missingDir), missingDir);
    });

    test("one malformed repo config fails the whole read and names the file", () => {
      const { port, dir } = subject.open();
      port.writeFile(`${dir}/good.json`, "{}");
      port.writeFile(`${dir}/bad.json`, "{not json");
      failureNaming(port.repoConfigs(dir), `${dir}/bad.json`);
    });

    test("a repo config that is not a JSON object fails and names the file", () => {
      const { port, dir } = subject.open();
      port.writeFile(`${dir}/list.json`, "[1,2]");
      failureNaming(port.repoConfigs(dir), `${dir}/list.json`);
    });

    test("the alerts, prices and watcher files are read by name; a missing or malformed one is a failure naming it", () => {
      const { port, dir } = subject.open();
      port.writeFile(`${dir}/alerts.json`, '{"diskMinFreeGb":2}');
      assert.deepEqual(port.configJson(dir, "alerts.json"), { ok: true, value: { diskMinFreeGb: 2 } });
      failureNaming(port.configJson(dir, "prices.json"), `${dir}/prices.json`);
      failureNaming(port.configJson(dir, "watcher.json"), `${dir}/watcher.json`);
      port.writeFile(`${dir}/watcher.json`, '{"instanceId":"claudeAgent"}');
      assert.deepEqual(port.configJson(dir, "watcher.json"), { ok: true, value: { instanceId: "claudeAgent" } });
      port.writeFile(`${dir}/prices.json`, "{oops");
      failureNaming(port.configJson(dir, "prices.json"), `${dir}/prices.json`);
    });

    test("prompts are the .md files by name without the extension; a missing directory is a failure", () => {
      const { port, dir, missingDir } = subject.open();
      port.writeFile(`${dir}/plan.md`, "PLAN");
      port.writeFile(`${dir}/rules.md`, "RULES");
      port.writeFile(`${dir}/readme.txt`, "skip me");
      assert.deepEqual(port.prompts(dir), { ok: true, value: { plan: "PLAN", rules: "RULES" } });
      failureNaming(port.prompts(missingDir), missingDir);
    });

    test("files are listed by suffix, sorted; a missing directory is a failure", () => {
      const { port, dir, missingDir } = subject.open();
      for (const name of ["z.ts", "a.ts", "m.md"]) port.writeFile(`${dir}/${name}`, "");
      assert.deepEqual(port.listFiles(dir, ".ts"), { ok: true, value: ["a.ts", "z.ts"] });
      failureNaming(port.listFiles(missingDir, ".ts"), missingDir);
    });

    test("an environment variable is its value, empty when set empty, null when unset", () => {
      const scene = subject.open();
      scene.setEnv("CF_HOST_CONTRACT", "value");
      assert.equal(scene.port.env("CF_HOST_CONTRACT"), "value");
      scene.setEnv("CF_HOST_CONTRACT", "");
      assert.equal(scene.port.env("CF_HOST_CONTRACT"), "");
      scene.setEnv("CF_HOST_CONTRACT", null);
      assert.equal(scene.port.env("CF_HOST_CONTRACT"), null);
    });

    test("the temp directory exists", () => {
      const { port } = subject.open();
      assert.equal(port.pathExists(port.tempDir()), true);
    });

    test("a linked directory exists and its parent directories are created", () => {
      const { port, dir } = subject.open();
      assert.deepEqual(port.linkDir(dir, `${dir}/deep/er/node_modules`), { ok: true });
      assert.equal(port.pathExists(`${dir}/deep/er/node_modules`), true);
    });

    test("removing a tree removes everything under it; removing what is not there is fine", () => {
      const { port, dir } = subject.open();
      port.writeFile(`${dir}/t/x/one.txt`, "1");
      assert.deepEqual(port.removeTree(`${dir}/t`), { ok: true });
      assert.equal(port.pathExists(`${dir}/t`), false);
      assert.equal(port.pathExists(`${dir}/t/x/one.txt`), false);
      assert.deepEqual(port.removeTree(`${dir}/t`), { ok: true });
    });
  });
};
