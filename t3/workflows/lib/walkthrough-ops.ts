// The I/O of the walkthrough step (L82) over the git port, the host port and the render port: the facts the decision needs, the
// stale files of a page that is being rebuilt, the render, and the link. Plain promises, no T3 globals; pipeline.ts sees only
// the type WalkthroughOps it declares. Every method says failure as a value.
import type { GitPort } from "./ports/git.ts";
import type { HostPort } from "./ports/host.ts";
import type { WalkthroughRenderPort, RenderResult } from "./ports/walkthrough.ts";
import type * as PolicyModule from "./policy.ts";
import type { WalkthroughOps } from "./pipeline.ts";

export type WalkthroughOpsConfig = {
  readonly policy: typeof PolicyModule;
  readonly git: GitPort;
  readonly host: HostPort;
  readonly render: WalkthroughRenderPort;
  // The installed skill's SKILL.md (`make t3.deploy`): the agent reads it.
  readonly skillPath: string;
};

const PAGES_DIR = ".pr-walkthroughs";

export const createWalkthroughOps = (cfg: WalkthroughOpsConfig): WalkthroughOps => {
  const dataPath = (project: string, prNumber: number): string => `${project.replace(/\/+$/, "")}/${PAGES_DIR}/${prNumber}.json`;
  const pageFile = (project: string, prNumber: number, extension: string): string =>
    `${project.replace(/\/+$/, "")}/${PAGES_DIR}/${prNumber}.${extension}`;
  return {
    skillPath: cfg.skillPath,
    dataPath,
    facts: async ({ project, worktree, baseRef, prNumber }) => ({
      isIgnored: await cfg.git.isIgnored(project, `${PAGES_DIR}/${prNumber}.html`),
      changedLines: await cfg.git.changedLines(worktree, `origin/${baseRef}`),
    }),
    // The diff is fetched only when missing, so a rebuild after new commits starts without the old one; the old page goes too,
    // so a failed rebuild leaves no page that describes an older head.
    reset: async ({ project, prNumber }): Promise<void> => {
      for (const extension of ["diff", "html"]) {
        const removed = cfg.host.removeTree(pageFile(project, prNumber, extension));
        if (!removed.ok) throw new Error(`removing the old ${extension} of PR #${prNumber} failed: ${removed.reason}`);
      }
    },
    render: ({ worktree, project, prNumber }): Promise<RenderResult> => cfg.render.render({ cwd: worktree, dataPath: dataPath(project, prNumber) }),
    pageUrl: (project, prNumber) => cfg.policy.walkthroughPageUrl(project, prNumber, cfg.host.env("CF_WALKTHROUGH_PORT")),
  };
};
