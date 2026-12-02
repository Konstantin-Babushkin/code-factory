// Recorded outputs of external systems are of the version the image pins (docs/design/cf-ports.md section 4, level 1).
// Reads infra/factory/Dockerfile, which Stryker's sandbox copy of t3/ does not have: it lives in tests/repo/, which Stryker's `tests/*.test.ts` does not run.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";

import { DOCKER_FIXTURE_VERSION } from "../fakes/docker.ts";
import { dockerFixtureVersion } from "../live/record.ts";

const CLAUDE_FIXTURES = new URL("../fixtures/claude/", import.meta.url);
const GH_FIXTURES = new URL("../fixtures/gh/", import.meta.url);
const T3_FIXTURES = new URL("../fixtures/t3/", import.meta.url);
const DOCKER_FIXTURES = new URL("../fixtures/docker/", import.meta.url);
const DOCKERFILE = new URL("../../../infra/factory/Dockerfile", import.meta.url);

test("the recorded Claude Code fixtures are those of the version pinned in the Dockerfile", () => {
  const pin = /^ARG CLAUDE_CODE_VERSION=(\S+)$/m.exec(readFileSync(DOCKERFILE, "utf8"))?.[1];
  assert.ok(pin, "no CLAUDE_CODE_VERSION in the Dockerfile");
  assert.deepEqual(readdirSync(CLAUDE_FIXTURES), [pin], "bump the pin and re-record the fixtures together (docs/design/cf-ports.md section 4)");
});

test("the recorded T3 fixtures are those of the version pinned in the Dockerfile", () => {
  const pin = /^ARG T3_VERSION=(\S+)$/m.exec(readFileSync(DOCKERFILE, "utf8"))?.[1];
  assert.ok(pin, "no T3_VERSION in the Dockerfile");
  assert.deepEqual(readdirSync(T3_FIXTURES), [pin], "bump the pin and re-record the fixtures together (docs/design/cf-ports.md section 4)");
});

test("the recorded gh fixtures are those of the version pinned in the Dockerfile", () => {
  const pin = /^ARG GH_VERSION=(\S+)$/m.exec(readFileSync(DOCKERFILE, "utf8"))?.[1];
  assert.ok(pin, "no GH_VERSION in the Dockerfile");
  const versions = readdirSync(GH_FIXTURES, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
  assert.deepEqual(versions, [pin], "bump the pin and re-record the fixtures together (docs/design/cf-ports.md section 4)");
});

test("the Dockerfile installs gh at the pinned version, not whatever apt offers", () => {
  assert.match(readFileSync(DOCKERFILE, "utf8"), /install -y --no-install-recommends gh=\$\{GH_VERSION\}/);
});

test("the recorded docker fixtures are those of the Docker CLI and Compose plugin pinned in the Dockerfile", () => {
  const dockerfile = readFileSync(DOCKERFILE, "utf8");
  const versions = readdirSync(DOCKER_FIXTURES, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
  assert.deepEqual(versions, [dockerFixtureVersion(dockerfile)], "bump the pin and re-record the fixtures together (make contract.record RECORD=docker, then the hand-written ones: docker/README.md)");
  assert.equal(DOCKER_FIXTURE_VERSION, dockerFixtureVersion(dockerfile), "set DOCKER_FIXTURE_VERSION in t3/tests/fakes/docker.ts");
});

test("the Dockerfile installs the Docker CLI, the Compose plugin and the Buildx plugin at the pinned versions", () => {
  assert.match(readFileSync(DOCKERFILE, "utf8"), /docker-ce-cli=\$\{DOCKER_CLI_VERSION\} docker-compose-plugin=\$\{DOCKER_COMPOSE_VERSION\} docker-buildx-plugin=\$\{DOCKER_BUILDX_VERSION\}/);
});
