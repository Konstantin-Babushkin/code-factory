// What `T3.pullRequests.read` returns in T3 0.1.12, recorded by a probe workflow on a throwaway T3 server (cf-ports finding 7,
// t3/tests/fixtures/t3/0.1.12/README.md): the GitHub port keeps reading reviews, comments and merge status through `gh` because
// of the gaps these tests pin. If a T3 upgrade fills a gap, re-record and these fail on purpose: read the diff, then move that read.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const recorded = (name: string): Record<string, unknown> =>
  JSON.parse(readFileSync(new URL(`./fixtures/t3/0.1.12/pull-request-read-${name}.json`, import.meta.url), "utf8")) as Record<string, unknown>;

test("read covers state, draft, mergeability, the merge commit and the checks with name, status, link and required", () => {
  const merged = recorded("merged");
  assert.equal(merged.state, "merged");
  assert.equal(merged.mergeCommitSha, "04eda7629076e0ed69387d648a42b73078ad7881");
  assert.equal(recorded("conflicting").mergeability, "conflicting");
  const failing = recorded("failing-checks");
  assert.equal(failing.isDraft, true);
  assert.deepEqual((failing.checks as Array<Record<string, unknown>>)[0], {
    name: "build (windows-latest)", status: "failure", description: null,
    url: "https://github.com/cli/cli/actions/runs/41720844033/job/126212878432", required: true,
  });
});

test("read does not carry reviews or comments: a PR with four reviews has an empty reviewer list and no review or comment field", () => {
  const conflicting = recorded("conflicting");
  assert.deepEqual(conflicting.reviewers, []);
  for (const gap of ["reviews", "comments", "conversation", "inlineComments", "mergeStatus", "mergeStateStatus"]) {
    assert.equal(gap in conflicting, false, `read now has ${gap}: the GitHub port may read it through T3`);
  }
});
