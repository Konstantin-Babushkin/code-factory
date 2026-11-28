// A `gh` that answers from the outputs recorded in t3/tests/fixtures/gh/<version>/ (see its README): the real GitHub
// adapter runs over it unchanged, so its parsers meet what `gh` really printed. Only `pr create` has no recording
// (it writes to GitHub); its answers are written by hand in the test that uses them.
import { readFileSync } from "node:fs";

import type { GhRun, GhRunner } from "../../workflows/lib/ports/github.ts";

export const GH_FIXTURE_VERSION = "2.106.0";
const FIXTURE_DIR = new URL(`../fixtures/gh/${GH_FIXTURE_VERSION}/`, import.meta.url);
export const fixture = (name: string): string => readFileSync(new URL(name, FIXTURE_DIR), "utf8");

// What `gh` printed for a PR: its `pr view` JSON, its `pr checks` JSON (null = no checks reported) and its inline comments.
export type GhScene = { readonly url: string; readonly view: string; readonly checks: string | null; readonly inline: string };

export type GhOptions = {
  readonly scenes: ReadonlyArray<GhScene>;
  // branch name -> PR url, for `pr view <branch>`
  readonly branches?: Readonly<Record<string, string>>;
  // `pr view <url>` answers in order (the last repeats), instead of the scene's recording: a PR whose mergeability settles.
  readonly viewSequence?: Readonly<Record<string, ReadonlyArray<string>>>;
  // the recording `pr list` answers
  readonly revertList?: "listed" | "none";
  readonly create?: GhRun;
  // every call fails like this (no network, no auth)
  readonly failWith?: GhRun;
};

const ok = (stdout: string): GhRun => ({ code: 0, stdout, stderr: "" });
const recordedFailure = (name: string): GhRun => ({ code: Number(fixture(`${name}.exit`)), stdout: fixture(`${name}.stdout`), stderr: fixture(`${name}.stderr`) });

export const fixtureGh = (options: GhOptions): { readonly gh: GhRunner; readonly calls: string[][] } => {
  const calls: string[][] = [];
  const views = new Map<string, number>();
  const sceneOf = (url: string): GhScene | undefined => options.scenes.find((s) => s.url === url);
  const gh: GhRunner = async (args) => {
    calls.push([...args]);
    if (options.failWith) return options.failWith;
    const [group, verb, target = ""] = args;
    if (group === "pr" && verb === "view") {
      const url = options.branches?.[target] ?? target;
      const sequence = options.viewSequence?.[url];
      if (sequence) {
        const at = views.get(url) ?? 0;
        views.set(url, at + 1);
        return ok(fixture(sequence[Math.min(at, sequence.length - 1)]));
      }
      const isUrlOnly = args[4] === "url";
      if (isUrlOnly) return options.branches?.[target] !== undefined ? ok(`{"url":"${url}"}\n`) : recordedFailure("view-branch-not-found");
      const scene = sceneOf(url);
      return scene ? ok(fixture(scene.view)) : recordedFailure("view-number-not-found");
    }
    if (group === "pr" && verb === "checks") {
      const scene = sceneOf(target);
      if (!scene) return recordedFailure("view-number-not-found");
      return scene.checks === null ? recordedFailure("checks-none") : ok(fixture(scene.checks));
    }
    if (group === "api") {
      const endpoint = args.find((a) => a.startsWith("repos/")) ?? "";
      const scene = options.scenes.find((s) => endpoint.startsWith(`repos/${s.url.replace("https://github.com/", "").replace("/pull/", "/pulls/")}/comments`));
      // a recording is one page; --slurp wraps the pages in one array
      return ok(scene ? `[${fixture(scene.inline)}]` : "[[]]");
    }
    if (group === "pr" && verb === "list") return ok(fixture(options.revertList === "listed" ? "list-reverts.json" : "list-reverts-none.json"));
    if (group === "pr" && verb === "create") return options.create ?? { code: 1, stdout: "", stderr: "fixtureGh: no create answer given" };
    return { code: 1, stdout: "", stderr: `fixtureGh: unexpected gh ${args.join(" ")}` };
  };
  return { gh, calls };
};
