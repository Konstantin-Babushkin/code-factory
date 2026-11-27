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

export default defineConfig(
  { ignores: ["node_modules/**", "reports/**", ".stryker-tmp/**"] },
  js.configs.recommended,
  tseslint.configs.recommended,
  { rules: { "@typescript-eslint/no-unused-vars": ["error", { ignoreRestSiblings: true }] } },
  { files: [".dependency-cruiser.cjs"], languageOptions: { globals: { module: "writable" } } },
  { linterOptions: { reportUnusedDisableDirectives: "error" } },
  { files: ["tests/**/*.ts"], rules: { "no-restricted-syntax": ["error", ...noSourceReading] } },
);
