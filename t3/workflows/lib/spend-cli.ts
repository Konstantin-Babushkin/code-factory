// `cf spend` backend: node spend-cli.ts <config dir> [T-NNNN ...] prints the spend as JSON.
// Standalone process, so a static import of the policy is fine here (no T3 module cache).
import * as policy from "./policy.ts";
import * as watch from "./watch.ts";
import { CLAUDE_PROJECTS, readSpend, spendSettings } from "./spend.ts";

const [configDir, ...taskIds] = process.argv.slice(2);
if (!configDir) {
  console.error("usage: spend-cli.ts <config dir> [T-NNNN ...]");
  process.exit(2);
}
const { timeZone, prices } = spendSettings(policy, watch, configDir);
const root = process.env.CF_CLAUDE_PROJECTS ?? CLAUDE_PROJECTS;
const spend = readSpend(policy, { root, now: Date.now(), timeZone, prices, taskIds, isDayNeeded: true });
console.log(JSON.stringify({ ...spend, timeZone }));
