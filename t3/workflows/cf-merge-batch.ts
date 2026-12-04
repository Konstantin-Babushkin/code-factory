// cf-merge-batch (L82): `cf merge-batch <T-ids...>` starts one run of this workflow. It merges the tasks' PRs in order, every one with
// `[skip ci]` in its squash message, in chunks of `size`; after the last PR of a chunk it dispatches the workflows the chunk's changed
// files would have started, waits for their runs, and only then runs the repo's `postMerge.command`. A PR that does not merge stops
// the batch; a failed deploy or live test sets the repo hold. The body is lib/merge-batch.ts on the engine port (run on fakes in
// t3/tests); this file only wires it to T3. Its own file so a deploy and reload are independent of the others (see cf-pr-sync.ts).
import { statSync } from "node:fs";
import { fileURLToPath } from "node:url";

const load = async <M>(file: string): Promise<M> => {
  const path = fileURLToPath(new URL(`./lib/${file}`, import.meta.url));
  return (await import(`${path}?v=${statSync(path).mtimeMs}`)) as M;
};
const policyModule = await load<typeof import("./lib/policy.ts")>("policy.ts");
const planModule = await load<typeof import("./lib/merge-batch-plan.ts")>("merge-batch-plan.ts");
const { createMergeBatch } = await load<typeof import("./lib/merge-batch.ts")>("merge-batch.ts");
const { createT3Engine } = await load<typeof import("./lib/ports/engine-t3.ts")>("ports/engine-t3.ts");
const { createHost } = await load<typeof import("./lib/ports/host.ts")>("ports/host.ts");
const { createShell } = await load<typeof import("./lib/ports/shell.ts")>("ports/shell.ts");
const { createGitPort } = await load<typeof import("./lib/ports/git.ts")>("ports/git.ts");
const { createGitHub } = await load<typeof import("./lib/ports/github.ts")>("ports/github.ts");
const { createRepoOps } = await load<typeof import("./lib/repo-ops.ts")>("repo-ops.ts");

const { workflow } = T3;

const log = (line: string): void => console.error(line);
const host = createHost({ log });
const shell = createShell({ policy: policyModule, serverPath: host.env("PATH") ?? undefined });
const git = createGitPort({ log });
const t3Engine = createT3Engine({ T3, Effect, Option, Schema });
const github = createGitHub({
  policy: policyModule, effects: t3Engine.pullRequests, engine: t3Engine.engine,
  schemas: { void: Schema.Void, mergeVerdict: Schema.Struct({ kind: Schema.Literals(["merged", "conflict", "failed"]), reason: Schema.String }) },
});
const repoOps = createRepoOps({ policy: policyModule, git, shell, github, host });

const Strings = Schema.Array(Schema.String);
const Config = Schema.Struct({
  project: Schema.String,
  baseRef: Schema.String,
  mergeMethod: Schema.String,
  runtime: Schema.optional(Schema.Struct({ enabled: Schema.optional(Schema.Boolean) })),
  postMerge: Schema.optional(Schema.Struct({
    command: Schema.optional(Schema.NullOr(Schema.String)),
    timeoutMinutes: Schema.optional(Schema.Number),
  })),
  mergeBatch: Schema.optional(Schema.Struct({
    size: Schema.optional(Schema.Number),
    ignoreWorkflows: Schema.optional(Strings),
    deployTimeoutMinutes: Schema.optional(Schema.Number),
  })),
});
const Payload = Schema.Struct({
  repo: Schema.String,
  tasks: Schema.Array(Schema.Struct({ id: Schema.String, title: Schema.String })),
  size: Schema.Number,
  config: Config,
  isDryRun: Schema.optional(Schema.Boolean),
});

const PlanPr = Schema.Struct({
  id: Schema.String, url: Schema.String, number: Schema.Number, title: Schema.String, isDraft: Schema.Boolean, fileCount: Schema.Number,
});
const Dispatch = Schema.Struct({ toDispatch: Strings, cannotDispatch: Strings, unreadable: Strings, pushGated: Strings });
const Gathered = Schema.Struct({
  plan: Schema.Struct({
    size: Schema.Number,
    baseRef: Schema.String,
    chunks: Schema.Array(Schema.Struct({ prs: Schema.Array(PlanPr), files: Strings, dispatch: Dispatch })),
  }),
  problems: Strings,
});
const MergeStep = Schema.Struct({
  kind: Schema.Literals(["merged", "conflict", "failed"]), reason: Schema.String, commit: Schema.String, files: Strings,
});
const DeployPlan = Schema.Struct({ problems: Strings, toDispatch: Strings, pushGated: Strings });
const Dispatched = Schema.Struct({ ok: Schema.Boolean, reason: Schema.String, before: Schema.Array(Schema.Number) });
const DeployState = Schema.Struct({ kind: Schema.Literals(["pending", "success", "failed"]), detail: Schema.String });
const Live = Schema.Struct({ ok: Schema.Boolean, head: Schema.String, tail: Schema.String });
const Hold = Schema.Struct({
  since: Schema.String,
  reason: Schema.String,
  pr: Schema.NullOr(Schema.String),
  revertPr: Schema.NullOr(Schema.String),
  runId: Schema.NullOr(Schema.String),
});

const batch = createMergeBatch({
  engine: t3Engine.engine,
  schemas: {
    boolean: Schema.Boolean, void: Schema.Void, strings: Strings, gathered: Gathered, merge: MergeStep, deployPlan: DeployPlan,
    dispatched: Dispatched, deployState: DeployState, live: Live, hold: Hold,
  },
  policy: policyModule,
  plan: planModule,
  github,
  git,
  live: repoOps.git.live,
  clock: { now: Date.now },
});

// The version stays a literal in the `workflow(` call: live-check reads the expected name@version from the source.
workflow("cf-merge-batch", { version: 1, payload: Payload },
  Effect.fn(function* (payload: typeof Payload.Type, run: { readonly id: string }) {
    return yield* t3Engine.effectOf(() => batch.body(payload, run));
  }));
