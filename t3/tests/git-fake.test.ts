import { defineGitContract } from "./contract/git.contract.ts";
import { FakeGit } from "./fakes/git.ts";

defineGitContract(async () => ({ scene: new FakeGit(), dispose: async () => {} }));
