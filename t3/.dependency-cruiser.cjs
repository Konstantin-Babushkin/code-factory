/** @type {import('dependency-cruiser').IConfiguration} */
module.exports = {
  forbidden: [
    {
      name: "no-cycles",
      severity: "error",
      comment: "A module cycle means two files share a design secret; split or invert.",
      from: {},
      to: { circular: true },
    },
    {
      name: "pure-lib-imports-no-node",
      severity: "error",
      comment: "policy, watch, budget, debt and livecheck are pure decision code: no node:* import, no I/O (AGENTS.md invariant).",
      from: { path: "^workflows/lib/(policy|watch|budget|debt|livecheck)\\.ts$" },
      to: { dependencyTypes: ["core"] },
    },
    {
      name: "spend-imports-only-fs-os-path",
      severity: "error",
      comment: "lib/spend.ts reads transcripts: node:fs, node:os and node:path, nothing else.",
      from: { path: "^workflows/lib/spend\\.ts$" },
      to: { dependencyTypes: ["core"], pathNot: "^(node:)?(fs|os|path)$" },
    },
    {
      name: "pipeline-no-node",
      severity: "error",
      comment: "lib/pipeline.ts does no I/O: no node:* import. The engine and the I/O helpers come in as typed arguments (cf-ports, L59).",
      from: { path: "^workflows/lib/(pipeline|ports/engine)\\.ts$" },
      to: { dependencyTypes: ["core"] },
    },
    {
      name: "pipeline-imports-types-only",
      severity: "error",
      comment: "pipeline.ts and the engine port import types only (erased at runtime), so a lib change is never served from the T3 module cache, and only the port, policy and budget types.",
      from: { path: "^workflows/lib/pipeline\\.ts$" },
      to: { pathNot: "^workflows/lib/(ports/engine|policy|budget)\\.ts$" },
    },
    {
      name: "pipeline-runtime-imports-nothing",
      severity: "error",
      comment: "Every import of pipeline.ts and ports/engine.ts must be `import type`.",
      from: { path: "^workflows/lib/(pipeline|ports/engine)\\.ts$" },
      to: { dependencyTypesNot: ["type-only"] },
    },
    {
      name: "child-process-only-in-adapters",
      severity: "error",
      comment: "Only the I/O modules (repo-ops, later lib/ports/*) spawn processes; pure lib code and the pipeline never do.",
      from: { path: "^workflows/lib/", pathNot: "^workflows/lib/(repo-ops|ports/[^/]+)\\.ts$" },
      to: { path: "^(node:)?child_process$" },
    },
    {
      name: "engine-adapter-imports-port-types-only",
      severity: "error",
      comment: "The real engine adapter sees the port's types and the injected globals, nothing else.",
      from: { path: "^workflows/lib/ports/engine-t3\\.ts$" },
      to: { pathNot: "^workflows/lib/ports/engine\\.ts$" },
    },
    {
      name: "tests-do-not-load-workflow-files",
      severity: "error",
      comment: "A top-level workflow file registers workflows on import; tests go through lib/ and the fakes.",
      from: { path: "^tests/" },
      to: { path: "^workflows/[^/]+\\.ts$" },
    },
  ],
  options: {
    tsConfig: { fileName: "tsconfig.json" },
    tsPreCompilationDeps: true,
    doNotFollow: { path: "node_modules" },
    exclude: { path: "^node_modules" },
  },
};
