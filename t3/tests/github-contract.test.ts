import * as policy from "../workflows/lib/policy.ts";
import { createGitHub } from "../workflows/lib/ports/github.ts";
import type { PullRequestEffects } from "../workflows/lib/ports/engine.ts";
import { githubContract, type GitHubWorld } from "./contract/github.contract.ts";
import { FakeClock, Fx, NO_SCHEMAS, bareEngine } from "./fakes/engine.ts";
import { FakeGitHub } from "./fakes/github.ts";
import { fixtureGh } from "./fakes/gh-fixtures.ts";

githubContract({
  name: "fake",
  make: (world: GitHubWorld) => {
    const fake = new FakeGitHub(new FakeClock());
    const engine = bareEngine();
    for (const scene of world.scenes) fake.seed(scene.seed);
    for (const [branch, url] of Object.entries(world.branches ?? {})) {
      const pr = fake.prs.find((p) => p.url === url);
      if (pr) pr.head = branch;
    }
    if (world.revert) {
      fake.seedRevertPr(world.revert.revertUrl, world.revert.title, world.revert.by === "body" ? `Reverts ${world.revert.prUrl}` : "");
    }
    fake.isRevertAvailable = world.revertRefused !== true;
    fake.createFailure = world.createFailure ?? null;
    fake.nextCreatedUrl = world.createdUrl ?? null;
    if (world.refuseMerge !== undefined) fake.refusals = [world.refuseMerge];
    fake.attach(engine.engine, { waitForChecks: () => new Fx(async () => world.standing ?? null) });
    return { port: fake, acts: () => fake.acts };
  },
});

githubContract({
  name: "real adapter over recorded gh output",
  make: (world: GitHubWorld) => {
    const acts: string[] = [];
    let refusal = world.refuseMerge;
    const effects: PullRequestEffects = {
      act: (pr, action, options) => new Fx(async () => {
        acts.push(action === "merge" ? `merge ${pr.url} ${options?.mergeMethod}` : `${action} ${pr.url}`);
        if (action === "revert" && world.revertRefused === true) throw new Error("revert is not available");
        if (action === "merge" && refusal !== undefined) {
          const message = refusal;
          refusal = undefined;
          throw new Error(message);
        }
      }),
      waitForChecks: () => new Fx(async () => world.standing ?? null),
    };
    const { gh } = fixtureGh({
      scenes: world.scenes.map((s) => s.files),
      ...(world.branches ? { branches: world.branches } : {}),
      revertList: world.revert ? "listed" : "none",
      create: world.createFailure !== undefined
        ? { code: 1, stdout: "", stderr: world.createFailure }
        : { code: 0, stdout: `${world.createdUrl ?? ""}\n`, stderr: "Creating draft pull request for cf/T-0900-the-task into main in acme/app\n" },
    });
    const port = createGitHub({ policy, effects, engine: bareEngine().engine, schemas: NO_SCHEMAS, gh, pause: async () => {} });
    return { port, acts: () => acts };
  },
});
