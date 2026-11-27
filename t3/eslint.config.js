import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

// Tests assert behaviour (docs/design/cf-ports.md 4a item 2): a test never reads a file under
// t3/workflows/ (source grep, prompt text, config). Imports of lib/ modules are fine.
const SOURCE_PATH = String.raw`/^\.\.\/workflows\//`;
const noSourceReading = [
  {
    selector: `:not(ImportDeclaration, ImportExpression) > Literal[value=${SOURCE_PATH}]`,
    message: "A test must not read files under t3/workflows/; assert behaviour through an import or a fake (cf-ports 4a.2).",
  },
  {
    selector: `TemplateElement[value.raw=${SOURCE_PATH}]`,
    message: "A test must not read files under t3/workflows/; assert behaviour through an import or a fake (cf-ports 4a.2).",
  },
];

// A test that builds repo-ops without its own `tempDir` would remove run directories under the machine's /tmp
// (a Stryker mutant of liveDirName/redDirName once wiped it). t3/tests/live/ runs on the real host and is exempt.
const noRepoOpsWithoutTempDir = [
  {
    selector: "CallExpression[callee.name='createRepoOps']:not(:has(Property[key.name='tempDir']))",
    message: "Pass `tempDir: <a mkdtemp directory the test removes>` to createRepoOps; the default is the machine's /tmp.",
  },
];

// A static value import of lib/ in a top-level workflow file is served from the T3 loader's module cache
// after a lib change; cf.ts and cf-watch.ts load lib/ with `await import(\`./lib/x.ts?v=<mtime>\`)` instead.
// `import type` is erased, so it is fine.
const noStaticLibImport = [
  {
    selector: "ImportDeclaration[importKind!='type'][source.value=/^\\.\\/lib\\//]",
    message: "Import lib/ dynamically with the file's mtime in the URL (T3 module cache); see cf.ts.",
  },
];

// The pipeline and the engine port are written against ports and typed dependencies only (docs/design/cf-ports.md
// rule 1): no T3 global, no node:*, no I/O global. Only cf.ts builds the real engine from the globals; lib/ports/engine-t3.ts
// is the one lib file that names them (as arguments' types).
// git is spawned only by lib/ports/git.ts (docs/design/cf-ports.md rule 1): a "git" command name passed to a call
// (`run("git", ...)`, `execFile("git", ...)`) anywhere else under workflows/ is a bypass of the port.
const noGitSpawn = [
  {
    selector: "CallExpression > Literal.arguments:first-child[value='git']",
    message: "Spawn git only through lib/ports/git.ts (the git port); see docs/design/cf-ports.md rule 1.",
  },
];

// gh is spawned only by lib/ports/github.ts (docs/design/cf-ports.md rule 1), and T3.pullRequests is read only by the
// engine adapter (lib/ports/engine-t3.ts), which hands it to that port.
const noGhSpawn = [
  {
    selector: "CallExpression > Literal.arguments:first-child[value='gh']",
    message: "Spawn gh only through lib/ports/github.ts (the GitHub port); see docs/design/cf-ports.md rule 1.",
  },
];
const noPullRequestsGlobal = [
  {
    selector: "MemberExpression[object.name='T3'][property.name='pullRequests']",
    message: "T3.pullRequests is read only in lib/ports/engine-t3.ts, which hands it to lib/ports/github.ts.",
  },
  {
    selector: "VariableDeclarator[init.name='T3'] > ObjectPattern > Property[key.name='pullRequests']",
    message: "T3.pullRequests is read only in lib/ports/engine-t3.ts, which hands it to lib/ports/github.ts.",
  },
];

// `t3` is spawned only by lib/ports/t3cli.ts and the T3 server log is read only by lib/ports/t3log.ts (cf-ports task 7).
const noT3Spawn = [
  {
    selector: "CallExpression > Literal.arguments:first-child[value='t3']",
    message: "Spawn t3 only through lib/ports/t3cli.ts (the t3 CLI port); see docs/design/cf-ports.md rule 1.",
  },
];
const SERVER_LOG_NAME = String.raw`/server\.trace\.ndjson/`;
const noServerLogRead = [
  {
    selector: `Literal[value=${SERVER_LOG_NAME}]`,
    message: "Read the T3 server log only through lib/ports/t3log.ts (the server log port); see docs/design/cf-ports.md rule 1.",
  },
  {
    selector: `TemplateElement[value.raw=${SERVER_LOG_NAME}]`,
    message: "Read the T3 server log only through lib/ports/t3log.ts (the server log port); see docs/design/cf-ports.md rule 1.",
  },
];

// docker is spawned only by lib/ports/runtime.ts (the product runtime port, L61): a "docker" command name passed to a call anywhere
// else is a bypass of the port. The real docker runner (`execDocker`) is built only by the wiring and t3/tests/live/: a test that
// ran it, even under a mutant of the ownership rule, would reach other people's containers (T-0168 deleted /tmp that way).
const noDockerSpawn = [
  {
    selector: "CallExpression > Literal.arguments:first-child[value='docker']",
    message: "Spawn docker only through lib/ports/runtime.ts (the product runtime port); see docs/design/cf-ports.md rule 1.",
  },
];
const noRealDockerRunner = [
  {
    selector: "Identifier[name='execDocker'], Literal[value='execDocker']",
    message: "Only t3/tests/live/ may use the real docker runner (execDocker); other tests inject a runner (L61, T-0168).",
  },
];

const injectedGlobals = ["T3", "Effect", "Schema", "Option"];
const noGlobals = (names) => names.map((name) => ({
  name,
  message: `${name} is read only in cf.ts, cf-watch.ts and lib/ports/engine-t3.ts; take it from the engine or a typed dependency.`,
}));
const noProcess = { name: "process", message: "process is read only in lib/ports/* (host port: env) and the two CLI entries (livecheck-cli.ts, spend-cli.ts); use the host port." };
// Files and the OS are reached through lib/ports/host.ts (cf-ports task 10). The two wiring files keep `statSync`: the
// mtime in the URL of their dynamic imports (see cf.ts).
const noFsOs = [
  { group: ["node:fs", "node:fs/*", "fs", "fs/*", "node:os", "os"], message: "Files and the OS are reached through lib/ports/host.ts (cf-ports task 10)." },
];
const noFsOsExceptStat = [
  { group: ["node:fs", "fs"], allowImportNames: ["statSync"], message: "Only statSync (the mtime of a dynamic import) may come from node:fs here; the rest goes through lib/ports/host.ts." },
  { group: ["node:fs/*", "fs/*", "node:os", "os"], message: "Files and the OS are reached through lib/ports/host.ts (cf-ports task 10)." },
];
const CLI_ENTRIES = ["workflows/lib/livecheck-cli.ts", "workflows/lib/spend-cli.ts"];
const noFetch = { name: "fetch", message: "fetch is called only in lib/ports/* (L59); add or extend a port." };
const noDynamicImport = [
  { selector: "ImportExpression", message: "pipeline.ts imports nothing at runtime; cf.ts loads it dynamically." },
];

export default defineConfig(
  { ignores: ["node_modules/**", "reports/**", ".stryker-tmp/**"] },
  js.configs.recommended,
  tseslint.configs.recommended,
  { rules: { "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }] } },
  { files: [".dependency-cruiser.cjs"], languageOptions: { globals: { module: "writable" } } },
  { linterOptions: { reportUnusedDisableDirectives: "error" } },
  { files: ["workflows/*.ts"], rules: { "no-restricted-syntax": ["error", ...noStaticLibImport, ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead] } },
  {
    files: ["workflows/lib/**/*.ts"],
    ignores: [
      "workflows/lib/ports/git.ts", "workflows/lib/ports/github.ts", "workflows/lib/ports/engine-t3.ts",
      "workflows/lib/ports/t3cli.ts", "workflows/lib/ports/t3log.ts", "workflows/lib/ports/runtime.ts",
    ],
    rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead] },
  },
  { files: ["workflows/lib/ports/git.ts"], rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead] } },
  { files: ["workflows/lib/ports/github.ts"], rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGitSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead] } },
  { files: ["workflows/lib/ports/engine-t3.ts"], rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noT3Spawn, ...noServerLogRead] } },
  { files: ["workflows/lib/ports/t3cli.ts"], rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noServerLogRead] } },
  { files: ["workflows/lib/ports/runtime.ts"], rules: { "no-restricted-syntax": ["error", ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead] } },
  { files: ["workflows/lib/ports/t3log.ts"], rules: { "no-restricted-syntax": ["error", ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn] } },
  // The GitHub fake's flows are plain generators: they run on their own state and never wait on an engine effect.
  { files: ["tests/fakes/github.ts"], rules: { "require-yield": "off" } },
  { files: ["tests/**/*.ts"], rules: { "no-restricted-syntax": ["error", ...noSourceReading, ...noRepoOpsWithoutTempDir, ...noDockerSpawn, ...noRealDockerRunner] } },
  { files: ["tests/live/**/*.ts"], rules: { "no-restricted-syntax": ["error", ...noSourceReading, ...noDockerSpawn] } },
  {
    files: ["workflows/lib/ports/**/*.ts"],
    ignores: ["workflows/lib/ports/engine-t3.ts"],
    rules: { "no-restricted-globals": ["error", ...noGlobals(injectedGlobals)] },
  },
  // fetch is network I/O: only the port adapters (lib/ports/*) call it. These blocks list it next to the injected
  // globals because a later block for the same rule replaces an earlier one instead of merging with it.
  {
    files: ["workflows/lib/**/*.ts"],
    ignores: ["workflows/lib/ports/**", ...CLI_ENTRIES],
    rules: { "no-restricted-globals": ["error", ...noGlobals(injectedGlobals), noFetch, noProcess] },
  },
  {
    files: CLI_ENTRIES,
    rules: { "no-restricted-globals": ["error", ...noGlobals(injectedGlobals), noFetch] },
  },
  { files: ["workflows/*.ts"], rules: { "no-restricted-globals": ["error", noFetch, noProcess] } },
  {
    files: ["workflows/lib/**/*.ts"],
    ignores: ["workflows/lib/ports/**"],
    rules: { "no-restricted-imports": ["error", { patterns: noFsOs }] },
  },
  { files: ["workflows/*.ts"], rules: { "no-restricted-imports": ["error", { patterns: noFsOsExceptStat }] } },
  {
    files: ["workflows/lib/pipeline.ts", "workflows/lib/ports/engine.ts"],
    rules: {
      "no-restricted-globals": ["error", ...noGlobals([...injectedGlobals, "process", "fetch", "require", "Buffer", "setTimeout"])],
      "no-restricted-imports": ["error", { patterns: [{ group: ["node:*"], message: "pipeline.ts and the engine port do no I/O; use a typed dependency." }] }],
      "no-restricted-syntax": ["error", ...noDynamicImport, ...noDockerSpawn, ...noGitSpawn, ...noGhSpawn, ...noPullRequestsGlobal, ...noT3Spawn, ...noServerLogRead],
    },
  },
);
