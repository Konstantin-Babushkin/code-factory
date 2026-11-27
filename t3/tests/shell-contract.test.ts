import * as policy from "../workflows/lib/policy.ts";
import { createShell } from "../workflows/lib/ports/shell.ts";
import { shellContract } from "./contract/shell.contract.ts";
import { FakeShell } from "./fakes/shell.ts";

shellContract({
  name: "fake",
  make: (serverPath) => new FakeShell(serverPath),
  teach: (port, command, program) => (port as FakeShell).teach(command, program),
});
shellContract({ name: "real", make: (serverPath) => createShell({ policy, serverPath }) });
