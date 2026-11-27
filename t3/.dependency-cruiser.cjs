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
      name: "policy-imports-no-node",
      severity: "error",
      comment: "lib/policy.ts is pure decision code: no node:* import, no I/O (AGENTS.md invariant).",
      from: { path: "^workflows/lib/policy\\.ts$" },
      to: { dependencyTypes: ["core"] },
    },
    {
      name: "spend-imports-only-fs-os-path",
      severity: "error",
      comment: "lib/spend.ts reads transcripts: node:fs, node:os and node:path, nothing else.",
      from: { path: "^workflows/lib/spend\\.ts$" },
      to: { dependencyTypes: ["core"], pathNot: "^(node:)?(fs|os|path)$" },
    },
  ],
  options: {
    tsConfig: { fileName: "tsconfig.json" },
    tsPreCompilationDeps: true,
    doNotFollow: { path: "node_modules" },
    exclude: { path: "^node_modules" },
  },
};
