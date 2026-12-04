// The walkthrough render port (L83): runs the pr-walkthrough skill's `render.py --data <json>` in a worktree. The page's data
// is validated there; a failed validation is a value (the problems, for the agent), never a throw. The pure part of the
// walkthrough decision is policy.walkthroughDecision; the real adapter and the fake (t3/tests/fakes/walkthrough.ts) run one
// contract suite (t3/tests/contract/walkthrough.contract.ts).
import { execFile } from "node:child_process";

export type RenderResult = { readonly ok: true } | { readonly ok: false; readonly reason: string };

export interface WalkthroughRenderPort {
  // Renders `dataPath` to the page next to it. `cwd` is a worktree of the repo: the script finds the main checkout from there.
  render(args: { readonly cwd: string; readonly dataPath: string }): Promise<RenderResult>;
}

export type WalkthroughRenderConfig = {
  readonly python: string;
  readonly script: string;
  readonly timeoutMinutes: number;
};

const MAX_BUFFER_BYTES = 8 * 1024 * 1024;
const MILLISECONDS_PER_MINUTE = 60_000;

export const createWalkthroughRender = (cfg: WalkthroughRenderConfig): WalkthroughRenderPort => ({
  render: ({ cwd, dataPath }) =>
    new Promise<RenderResult>((resolve) => {
      execFile(cfg.python, [cfg.script, "--data", dataPath], {
        cwd, maxBuffer: MAX_BUFFER_BYTES, timeout: Math.round(cfg.timeoutMinutes * MILLISECONDS_PER_MINUTE),
      }, (error, stdout, stderr) => {
        if (!error) return resolve({ ok: true });
        // A spawn error (no python, bad cwd) has a string code and its message is the reason; a timeout has no stderr either.
        const said = `${stderr}${stdout}`.trim();
        resolve({ ok: false, reason: said === "" ? error.message : said });
      });
    }),
});
