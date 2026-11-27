# Run and inspect products from cf tasks

Date: 2026-11-27
Source: operator discussion and approval of the proposed runtime-check flow
Related files:
- docs/architecture/decision_log.md (L10, L46, L48, L52, L53, L54)
- infra/factory/compose.yaml
- infra/factory/instance.override.yml
- instances/example/README.md
- t3/workflows/lib/pipeline.ts
- t3/workflows/config.example/repos/example.json

## Context

cf currently verifies a task with commands and an acceptance agent, but the agent does not start and inspect the product's real Compose stack. The operator wants agents to build, start, exercise, inspect logs, and stop the product at the task commit, then repeat a live check on the actual merged base. The developer's machine is treated as an expendable agent host. Product projects have env files. The goal for secrets is to avoid **accidental** reading or publication, not to resist a malicious agent.

## Proposed shape

- Keep cf as one Compose project per target project (L46). Run the product as a second Compose project on the same host Docker daemon. No VM, nested Docker, generic Compose validator, metarepo, or custom credential proxy.
- Give cf's agent container Docker CLI/socket access so the agent can run the product. This grants effective control of the expendable host; `cap_drop` and `no-new-privileges` do not constrain Docker API calls. Do not describe this as isolation from host secrets. The host must contain no personal or unrelated secrets.
- Keep the project's env file outside the worktree and git; retain the existing read-only `/run/project.env` mount. Agent instructions forbid opening that file, `/run/secrets`, or dumping `env` or `docker inspect`. Redact known secret values from evidence saved to the T3 journal, logs, prompts, and PR body. These are accident guards, not access controls: the agent can read the mounts or inspect product containers if it chooses. cf's own GitHub/Claude/Telegram tokens have the same residual exposure.
- Ensure worktree bind-mount paths resolve on the Docker host at the **same absolute paths** seen by cf. Today `/factory` is a named volume; merely mounting the Docker socket will not make a Compose bind source such as `.:/app` resolve from inside cf. Choose and test a host bind-backed repo/worktree location before changing the pipeline. Preserve existing data and live runs during migration.
- Use a unique Compose project name for each runtime run. Attach cf to the network that exposes the service under test; use service DNS names, not container IPs. Disconnect cf before `compose down`. Detect explicit container names, fixed host ports, external networks/volumes, or bind paths that defeat project-name isolation; serialize conflicting runs rather than assuming the name solves them.

## Developer and task flow

1. Developer adds a repo as today and provides its project env file. For an unambiguous standard Compose project, cf uses its Compose file and documented dev profile. If multiple configs or no readiness signal exist, the agent proposes a choice and the developer confirms it once; cf saves the choice in reviewed per-repo config. No mandatory command vocabulary for every repo, but no silent guess.
2. cf creates a task worktree at the exact commit to test, runs the selected build/start procedure with a bounded timeout, and records the commit, Compose project name, selected config, and startup result in a replay-safe workflow step. `docker compose --env-file` supplies interpolation to Compose; it does **not** automatically inject all variables into services. Use each project's existing `env_file`/`environment` wiring or an explicit, reviewed override.
3. An acceptance agent uses the running product through the shared Docker network: exercise the task's user-visible criteria, inspect health and sanitized logs, and report observed evidence. Existing verify/e2e/review gates stay; a green test suite alone is not a live-product verdict. Runtime check is a per-repo gate when configured, not an implied pass when no usable runtime setup exists.
4. cf always tears down the task stack after verdict, error, timeout, or cancellation. Keep image cache for heavy builds; remove task containers and networks. On startup, reconcile and clean orphaned cf-owned runtime projects left by a crash. Never delete unowned containers or volumes.
5. After **any** merge path (YOLO, human answer, or merge observed on GitHub), cf checks out the actual new base SHA, starts the selected runtime, checks the change and baseline behavior, then tears it down. Failure uses L54's revert PR and repo hold; the workflow does not merge the revert PR. Current `pipeline.ts` runs `postMerge` only on the YOLO path, so human/external merges need a new path.

## Why it matters

This lets an agent judge a real running product rather than treating `make verify` as proof that the product works. It keeps developer setup small for ordinary Compose repos and makes the accepted risk explicit: host Docker access plus product env files means secrets are technically readable. Prompt rules and redaction reduce accidental leaks; they do not establish confidentiality against deliberate access or against code that prints its own environment.

## Decisions and validation needed

- Operator must explicitly amend L10 and L53 before implementation: host Docker access and host-backed worktrees reverse the current container-only boundary. Confirm whether L46's one-instance-per-project layout remains the unit of runtime isolation (recommended).
- Spike one representative bind-mount-heavy project before adding pipeline steps: exact-SHA build/up, env wiring, agent-to-service network access, health/browser/API check, teardown, cold/warm build time, RAM/disk peak, and secret redaction. Include a deliberate `docker inspect` probe to document residual access, not to claim prevention.
- Test replay/crash cleanup and both YOLO and human-merge post-merge paths. Version the T3 workflow without changing live steps, per AGENTS.md. Add pure policy tests for when live checks are required, skipped, failed, or held; integration-test real Docker lifecycle on the expendable host.

## Next step

Ask operator to approve the explicit L10/L53 boundary change, then run the single-project spike. Do not implement the full pipeline until bind mounts, env wiring, networking, resource use, and cleanup pass on a real target.
