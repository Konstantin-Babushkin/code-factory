// The contract's world on real git: a bare repo as the remote and plain clones under one temp directory, built with
// the `git` binary. Test setup only; the code under test spawns git through ports/git.ts.
import { execFileSync } from "node:child_process";
import { mkdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

import { createGitPort } from "../../workflows/lib/ports/git.ts";
import { makeTempDir } from "../fakes/temp-dirs.ts";
import type { Files, GitScene, OpenScene } from "./git.contract.ts";

// What makes the temp repos independent of the machine's git configuration (identity, signing, hooks).
const ISOLATED_ENV = {
  GIT_CONFIG_GLOBAL: "/dev/null",
  GIT_CONFIG_NOSYSTEM: "1",
  GIT_AUTHOR_NAME: "contract",
  GIT_AUTHOR_EMAIL: "contract@example.invalid",
  GIT_COMMITTER_NAME: "contract",
  GIT_COMMITTER_EMAIL: "contract@example.invalid",
  GIT_TERMINAL_PROMPT: "0",
} as const;

// A git hook runs with GIT_DIR, GIT_INDEX_FILE and the like pointing at the committing repo; the temp repos must not inherit them.
const inheritedRepoLocation = (): string[] =>
  Object.keys(process.env).filter((key) => key.startsWith("GIT_") && !(key in ISOLATED_ENV));

export const useIsolatedGitEnv = (): (() => void) => {
  const keys = [...Object.keys(ISOLATED_ENV), ...inheritedRepoLocation()];
  const saved = keys.map((key) => [key, process.env[key]] as const);
  for (const key of inheritedRepoLocation()) delete process.env[key];
  Object.assign(process.env, ISOLATED_ENV);
  return () => {
    for (const [key, value] of saved) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  };
};

export type RealGitLog = { readonly lines: string[] };

export const openRealScene = (log: RealGitLog): OpenScene => async () => {
  const root = realpathSync(makeTempDir("cf-git-contract-"));
  let counter = 0;
  const next = (kind: string): string => join(root, `${kind}-${++counter}`);
  const git = (cwd: string, args: ReadonlyArray<string>, env: Record<string, string> = {}): string =>
    execFileSync("git", [...args], { cwd, encoding: "utf8", env: { ...process.env, ...env }, stdio: ["ignore", "pipe", "pipe"] }).trim();
  const write = (dir: string, files: Files): void => {
    for (const [path, text] of Object.entries(files)) {
      const target = join(dir, path);
      if (text === null) {
        rmSync(target, { force: true });
        continue;
      }
      mkdirSync(dirname(target), { recursive: true });
      writeFileSync(target, text);
    }
  };
  const commitAll = (dir: string, files: Files, message: string, at: number | undefined): string => {
    write(dir, files);
    git(dir, ["add", "-A"]);
    const when: Record<string, string> = at === undefined ? {} : { GIT_AUTHOR_DATE: `${at} +0000`, GIT_COMMITTER_DATE: `${at} +0000` };
    git(dir, ["commit", "-q", "-m", message], when);
    return git(dir, ["rev-parse", "HEAD"]);
  };

  const scene: GitScene = {
    port: createGitPort({ log: (line) => log.lines.push(line) }),
    createRemote: async (files) => {
      const remote = next("remote");
      git(root, ["init", "-q", "--bare", "-b", "main", remote]);
      const seed = next("seed");
      git(root, ["clone", "-q", remote, seed]);
      git(seed, ["checkout", "-q", "-b", "main"]);
      commitAll(seed, files, "initial", undefined);
      git(seed, ["push", "-q", "origin", "main"]);
      return remote;
    },
    clone: async (remote) => {
      const dir = next("clone");
      git(root, ["clone", "-q", remote, dir]);
      return dir;
    },
    plainDir: async () => {
      const dir = next("plain");
      mkdirSync(dir);
      return dir;
    },
    newDir: async () => next("worktree"),
    commit: async (dir, files, message, at) => commitAll(dir, files, message, at),
    checkout: async (dir, branch, create) => {
      git(dir, create ? ["checkout", "-q", "-b", branch] : ["checkout", "-q", branch]);
    },
    pushBranch: async (dir, branch) => {
      git(dir, ["push", "-q", "-u", "origin", branch]);
    },
    mergeNoFastForward: async (dir, branch) => {
      git(dir, ["merge", "-q", "--no-ff", "-m", `merge ${branch}`, branch]);
      return git(dir, ["rev-parse", "HEAD"]);
    },
    writeUntracked: async (dir, path, text) => write(dir, { [path]: text }),
    remoteHead: async (remote, branch) => {
      try {
        return git(remote, ["rev-parse", "--verify", "--quiet", `refs/heads/${branch}`]);
      } catch {
        return null;
      }
    },
  };
  return { scene, dispose: async () => rmSync(root, { recursive: true, force: true }) };
};
