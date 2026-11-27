// The live contract runner's rules: retry bounds, what is printed, skips, and the exit code.
import assert from "node:assert/strict";
import { test } from "node:test";

import { runScenes, type RunnerConfig, type Scene } from "./live/runner.ts";

const harness = (): { cfg: RunnerConfig; lines: string[]; sleeps: number[] } => {
  const lines: string[] = [];
  const sleeps: number[] = [];
  return { lines, sleeps, cfg: { maxAttempts: 3, backoffMs: 100, sleep: async (ms) => { sleeps.push(ms); }, print: (l) => lines.push(l) } };
};
const scene = (name: string, run: (attempt: number) => Promise<void>, over: Partial<Scene> = {}): Scene => {
  let attempt = 0;
  return { name, skipReason: async () => null, run: async () => run(++attempt), ...over };
};
const boom = (text: string) => async (): Promise<void> => { throw new Error(text); };
const skipBoom = (text: string) => async (): Promise<string | null> => { throw new Error(text); };

test("a scene that passes at once prints its attempt and exits 0", async () => {
  const h = harness();
  const out = await runScenes([scene("host", async () => {})], h.cfg);
  assert.equal(out.exitCode, 0);
  assert.deepEqual(h.lines, ["scene host: passed (attempt 1/3)", "contract.live: 1 passed, 0 skipped, 0 failed"]);
});

test("a scene that fails twice and then passes is retried with a growing pause, and the run still exits 0", async () => {
  const h = harness();
  const out = await runScenes([scene("t3cli", async (n) => { if (n < 3) throw new Error(`down ${n}`); })], h.cfg);
  assert.equal(out.exitCode, 0);
  assert.deepEqual(h.lines.slice(0, 3), ["scene t3cli: attempt 1/3 failed: down 1", "scene t3cli: attempt 2/3 failed: down 2", "scene t3cli: passed (attempt 3/3)"]);
  assert.deepEqual(h.sleeps, [100, 200]);
  assert.deepEqual(out.results[0], { name: "t3cli", status: "passed", attempts: 3, lastError: "down 2", skipReason: null });
});

test("a scene that keeps failing stops after the bound, prints the last error, and the run exits 1", async () => {
  const h = harness();
  let runs = 0;
  const out = await runScenes([scene("github", async () => { runs++; throw new Error(`refused ${runs}`); })], h.cfg);
  assert.equal(runs, 3);
  assert.equal(out.exitCode, 1);
  assert.ok(h.lines.includes("scene github: FAILED after 3/3 attempts, last error: refused 3"), h.lines.join("\n"));
  assert.equal(h.lines.at(-1), "contract.live: 0 passed, 0 skipped, 1 failed");
  assert.deepEqual(h.sleeps, [100, 200], "no pause after the last attempt");
});

test("a scene that cannot run on this host is skipped with its reason, is not run, and does not fail the run", async () => {
  const h = harness();
  let ran = false;
  const out = await runScenes([scene("notify", async () => { ran = true; }, { skipReason: async () => "no Telegram token file configured" })], h.cfg);
  assert.equal(ran, false);
  assert.equal(out.exitCode, 0);
  assert.deepEqual(h.lines, ["scene notify: skipped: no Telegram token file configured", "contract.live: 0 passed, 1 skipped, 0 failed"]);
});

test("a failed attempt is cleaned up before the next one, and a failing cleanup does not stop the retries", async () => {
  const h = harness();
  const events: string[] = [];
  const s = scene("github", async (n) => { events.push(`run ${n}`); if (n < 2) throw new Error("x"); }, {
    cleanup: async () => { events.push("cleanup"); throw new Error("cleanup broke"); },
  });
  const out = await runScenes([s], h.cfg);
  assert.deepEqual(events, ["run 1", "cleanup", "run 2"]);
  assert.equal(out.exitCode, 0);
  assert.ok(h.lines.includes("scene github: cleanup after attempt 1 failed: cleanup broke"));
});

test("a scene whose skip check throws fails the run instead of being skipped", async () => {
  const h = harness();
  const out = await runScenes([scene("host", async () => {}, { skipReason: skipBoom("no idea") })], h.cfg);
  assert.equal(out.exitCode, 1);
  assert.equal(out.results[0]!.status, "failed");
});

test("one failing scene does not stop the later ones", async () => {
  const h = harness();
  const out = await runScenes([scene("a", boom("bad")), scene("b", async () => {})], h.cfg);
  assert.deepEqual(out.results.map((r) => `${r.name}:${r.status}`), ["a:failed", "b:passed"]);
  assert.equal(out.exitCode, 1);
});
