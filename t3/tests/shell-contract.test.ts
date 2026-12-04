import * as policy from "../workflows/lib/policy.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { shellContract } from "./contract/shell.contract.ts";
import { FakeShell } from "./fakes/shell.ts";

shellContract({
  name: "fake",
  isReal: false,
  make: (serverPath, log) => new FakeShell(serverPath, log),
  teach: (port, command, program) => (port as FakeShell).teach(command, program),
});
shellContract({ name: "real", isReal: true, make: (serverPath, log) => createShell({ policy, serverPath, log }) });
