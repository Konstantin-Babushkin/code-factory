import * as policy from "../workflows/lib/policy.ts";
import { createRuntime } from "../workflows/lib/ports/runtime.ts";
import { HOSTNAME, modelOf, runtimeContract } from "./contract/runtime.contract.ts";
import { ReplayDocker } from "./fakes/docker.ts";
import { FakeRuntime } from "./fakes/runtime.ts";

const setupName = (projectDir: string): string => projectDir.split("/").at(-1) ?? "";

runtimeContract({
  name: "fake",
  make: (world, host) => {
    const fake = new FakeRuntime({ ...world, host, models: (dir, project) => modelOf(setupName(dir), dir, project) });
    return { port: fake, dockerCalls: () => fake.daemonCalls, projects: () => fake.projects() };
  },
});

runtimeContract({
  name: "real adapter over recorded docker output",
  make: (world, host) => {
    const docker = new ReplayDocker({ ...world, hostname: HOSTNAME });
    return { port: createRuntime({ policy, host, runner: docker.run, log: () => {} }), dockerCalls: () => docker.calls.length, projects: () => docker.projects() };
  },
});
