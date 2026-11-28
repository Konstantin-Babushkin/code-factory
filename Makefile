.PHONY: verify test lint typecheck lint-imports py.mutation check-markers check-no-index fmt install hooks worktree.bootstrap worktree.new worktree.land factory.build factory.up factory.down factory.logs factory.shell factory.pair factory.codex-login factory.update instance.guard debt.list ideas.list t3.deploy t3.mark t3.test

install:
	uv sync

hooks:
	uv run pre-commit install

# ruff covers t3/bin and tests; pytest runs the infra and debt-label tests; t3.test the cf policy;
# lint-imports and py.mutation are the checks of the Python cf CLI package (L59), py.mutation fails below
# 80% killed mutants.
# t3.typecheck, t3.lint and t3.mutation-incremental are the TypeScript checks of t3/ (L59).
verify: lint typecheck lint-imports py.mutation check-markers check-no-index test t3.test t3.typecheck t3.lint t3.mutation-incremental

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

lint-imports: ## import-linter contracts of the cf CLI package: only cf.ports runs processes, layering of the rest
	PYTHONPATH=t3/bin uv run lint-imports

MUTATION_DIR = .mutation
py.mutation: ## mutmut over the pure modules of the cf CLI (t3/bin/cf): full run (~5 s), fails below 80% killed; survivors: cd .mutation && uv run --project .. mutmut results
	rm -rf $(MUTATION_DIR)
	mkdir -p $(MUTATION_DIR)/src
	cp -r t3/bin/cf $(MUTATION_DIR)/src/cf
	cp -r tests $(MUTATION_DIR)/tests
	cp t3/mutation/pyproject.toml $(MUTATION_DIR)/
	find $(MUTATION_DIR) -name __pycache__ -prune -exec rm -rf {} +
	cd $(MUTATION_DIR) && uv run --project .. mutmut run > mutmut.log 2>&1 || { tail -20 mutmut.log; exit 1; }
	cd $(MUTATION_DIR) && uv run --project .. mutmut export-cicd-stats > /dev/null
	uv run python t3/mutation/check_score.py $(MUTATION_DIR)/mutants/mutmut-cicd-stats.json 80

check-markers: ## fail on fake-done markers in shipped code
	@! grep -rnE --exclude-dir=node_modules --exclude-dir=reports --exclude-dir=.stryker-tmp --exclude=package-lock.json '\b(TODO|FIXME|XXX)\b|NotImplementedError' t3 infra || { echo "fake-done marker found"; exit 1; }

check-no-index: ## fail if a tech-debt or ideas INDEX.md comes back (L35)
	@! find docs/tech_debt docs/ideas -name INDEX.md | grep . || { echo "INDEX.md is dropped (L35); the directories are the index"; exit 1; }

fmt:
	uv run ruff format .
	uv run ruff check --fix .

debt.list: ## list tech-debt items by severity; the directories are the index (L35)
	@for dir in active resolved; do \
	  echo "## $$dir"; \
	  find docs/tech_debt/$$dir -name '*.md' | while read -r f; do \
	    awk -v f="$$f" 'NR==1 {t=substr($$0,3)} !s && /^Severity:/ {s=$$2} !e && /^Effort:/ {e=$$2} !st && /^Status:/ {st=$$2} \
	      END {printf "[%s] [%s]%s %s  %s\n", (s=="" ? "-" : s), (e=="" ? "-" : e), (st=="wontfix" ? " [wontfix]" : ""), t, f}' "$$f"; \
	  done | sort; \
	done

ideas.list: ## list ideas; the directory is the index (L35)
	@find docs/ideas -path docs/ideas/done -prune -o -name '20*.md' -print | sort | while read -r f; do echo "$$(head -1 "$$f" | cut -c3-)  $$f"; done

# --- Factory container (L10) ---

# The one factory instance this host runs (L46): plain `make factory.*` and the update timer target
# container factory-$(DEFAULT_INSTANCE). INSTANCE=<name> on the command line picks another; an exported
# INSTANCE is ignored so the environment cannot redirect it. Shell-exported tokens beat the instance's
# own env file in compose, so they are unset for the call.
DEFAULT_INSTANCE := radar
FACTORY_INSTANCE := $(if $(filter command line,$(origin INSTANCE)),$(INSTANCE),$(DEFAULT_INSTANCE))
ENV_FILE := instances/$(FACTORY_INSTANCE)/.env
# Host Docker access (L61) is on only for the exact line INSTANCE_HOST_DOCKER=1 in the instance .env;
# this is the one place that decides it, so every factory.* target sees the same file set.
IS_HOST_DOCKER := $(shell grep -qx 'INSTANCE_HOST_DOCKER=1' '$(ENV_FILE)' 2>/dev/null && echo 1)
FACTORY_COMPOSE := env -u FACTORY_GH_TOKEN -u FACTORY_CLAUDE_TOKEN -u TELEGRAM_BOT_TOKEN docker compose -p $(FACTORY_INSTANCE) --env-file $(CURDIR)/$(ENV_FILE) -f $(CURDIR)/infra/factory/compose.yaml -f $(CURDIR)/infra/factory/instance.override.yml$(if $(IS_HOST_DOCKER), -f $(CURDIR)/infra/factory/host-docker.override.yml)

instance.guard:
	@test "$(origin INSTANCE)" != "command line" || test -n "$(INSTANCE)" || { echo "INSTANCE= is empty"; exit 1; }
	@echo "$(FACTORY_INSTANCE)" | grep -qE '^[a-z0-9][a-z0-9_-]*$$' || { echo "Bad INSTANCE (lowercase alnum/_/- only)"; exit 1; }
	@test -f "$(ENV_FILE)" || { echo "$(ENV_FILE) is missing: copy instances/example (see its README)"; exit 1; }
	@grep -qx "INSTANCE_NAME=$(FACTORY_INSTANCE)" "$(ENV_FILE)" || { echo "INSTANCE_NAME in $(ENV_FILE) must be $(FACTORY_INSTANCE)"; exit 1; }
	@! grep '^INSTANCE_HOST_DOCKER=' "$(ENV_FILE)" | grep -qvxE 'INSTANCE_HOST_DOCKER=1?' || { echo "INSTANCE_HOST_DOCKER in $(ENV_FILE) must be 1 or empty"; exit 1; }
	@test -z "$(IS_HOST_DOCKER)" || grep -qE '^INSTANCE_DOCKER_GID=[0-9]+$$' "$(ENV_FILE)" || { echo "INSTANCE_HOST_DOCKER=1 in $(ENV_FILE) needs a numeric INSTANCE_DOCKER_GID (stat -c %g /var/run/docker.sock)"; exit 1; }

CF_ARCHIVE := infra/factory/cf/cf.tar

factory.build: ## make factory.build [REF=<commit>] : bake the cf workflow (Makefile + t3/) at that commit (default HEAD) into the image (L28, L52)
	@sha=$$(git rev-parse --verify --quiet "$(or $(REF),HEAD)^{commit}") || { echo "REF $(or $(REF),HEAD) is not a commit"; exit 1; }; \
	echo "factory.build: cf at $$sha ($(or $(REF),HEAD))"; \
	mkdir -p "$$(dirname "$(CF_ARCHIVE)")" && \
	git archive --format=tar -o "$(CF_ARCHIVE)" "$$sha" Makefile t3 && \
	CODE_FACTORY_REF=$$sha $(FACTORY_COMPOSE) build

factory.up: instance.guard
	@set -a; . ./$(ENV_FILE) 2>/dev/null; set +a; \
	  test -n "$$FACTORY_GH_TOKEN" || { echo "FACTORY_GH_TOKEN is not set in $(ENV_FILE)"; exit 1; }; \
	  test -n "$$FACTORY_CLAUDE_TOKEN" || { echo "FACTORY_CLAUDE_TOKEN is not set in $(ENV_FILE) (claude setup-token)"; exit 1; }
	$(FACTORY_COMPOSE) up -d

factory.down: instance.guard
	$(FACTORY_COMPOSE) down

factory.logs: instance.guard
	$(FACTORY_COMPOSE) logs -f factory

factory.shell: instance.guard
	$(FACTORY_COMPOSE) exec factory bash

factory.pair: instance.guard ## one-time pairing code for linking the container into host T3
	$(FACTORY_COMPOSE) exec factory t3 pair --ttl 10m --label host-desktop

factory.codex-login: instance.guard ## one-time ChatGPT device login for Codex inside the container
	$(FACTORY_COMPOSE) exec factory codex login --device-auth

factory.update: instance.guard ## host timer, every 5 min: rebuild the pinned cf image from origin/main when no cf run is busy (L31, L52)
	@infra/factory/update.sh $(FACTORY_INSTANCE)

# --- Worktrees: isolated, parallel agent work ---

worktree.bootstrap: ## once per clone: per-worktree config
	git config extensions.worktreeConfig true

worktree.new: ## make worktree.new SLUG=<slug> [BASE=<ref>] : fetch origin, branch agent/<slug> off BASE (default origin/main) into .claude/worktrees/<slug>; worktree.land still merges into the root checkout's current branch
	@test -n "$(SLUG)" || { echo "SLUG= required"; exit 1; }
	@echo "$(SLUG)" | grep -qE '^[a-zA-Z0-9_-]+$$' || { echo "Bad SLUG (alnum/_/- only)"; exit 1; }
	@START="$(or $(BASE),origin/main)"; \
	LAND_BRANCH=$$(git symbolic-ref --short HEAD) || { echo "root checkout is on a detached HEAD; check out a branch first"; exit 1; }; \
	git fetch origin || { echo "git fetch origin failed; no worktree created"; exit 1; }; \
	git rev-parse --verify --quiet "$$START^{commit}" >/dev/null || { echo "No such start ref: $$START; no worktree created"; exit 1; }; \
	git worktree add --no-track .claude/worktrees/$(SLUG) -b agent/$(SLUG) "$$START" || exit 1; \
	git -C .claude/worktrees/$(SLUG) config --worktree worktree.base $$LAND_BRANCH || exit 1; \
	echo "worktree .claude/worktrees/$(SLUG) on agent/$(SLUG) (from $$START, lands on $$LAND_BRANCH)"

worktree.land: ## make worktree.land SLUG=<slug> MSG="<commit>" : verify, squash-merge, clean up
	@test -n "$(SLUG)" || { echo "SLUG= required"; exit 1; }
	@test -n "$(MSG)" || { echo 'MSG= required'; exit 1; }
	@WT=$$(git rev-parse --show-toplevel)/.claude/worktrees/$(SLUG); \
	test -d "$$WT" || { echo "No worktree at $$WT"; exit 1; }; \
	BASE=$$(git -C $$WT config worktree.base); \
	test -n "$$BASE" || { echo "worktree.base not set; run worktree.bootstrap then recreate"; exit 1; }; \
	git -C $$WT diff --quiet && git -C $$WT diff --cached --quiet || { echo "Dirty worktree; commit/reset first"; exit 1; }; \
	test "$$(git symbolic-ref --short HEAD)" = "$$BASE" || { echo "Switch main checkout to $$BASE first"; exit 1; }; \
	LOCK=$$(git rev-parse --git-dir)/worktree-land.lock; \
	until mkdir "$$LOCK" 2>/dev/null; do echo "another land in progress on $$BASE; waiting..."; sleep 1; done; \
	trap 'rmdir "$$LOCK" 2>/dev/null' EXIT; \
	git diff --quiet && git diff --cached --quiet || { echo "Dirty $$BASE; commit/reset first"; exit 1; }; \
	: "reset --hard HEAD is safe: base verified clean just above, under the lock, so it only discards the failed squash"; \
	git merge --squash agent/$(SLUG) || { git reset --hard HEAD; echo "CONFLICT - resolve in worktree, retry"; exit 1; }; \
	$(MAKE) verify || { git reset --hard HEAD; echo "verify failed on merged result; not landing"; exit 1; }; \
	git commit -m "$(MSG)"; \
	git worktree remove --force $$WT; \
	git branch -D agent/$(SLUG); \
	echo "landed agent/$(SLUG) on $$BASE"

T3_WORKFLOWS ?= $(HOME)/.t3/workflows
T3_TOP_FILES = cf.ts $(filter-out cf.ts,$(notdir $(sort $(wildcard t3/workflows/*.ts))))

.PHONY: t3.install t3.typecheck t3.lint t3.mutation t3.mutation-incremental contract.live contract.record

t3.test: t3.install ## pure policy of the cf T3 workflow (node --test, type stripping); fails when coverage of t3/workflows/lib drops below 99% lines, 98% functions or 94% branches (measured 99.24, 98.33 and 96.63 on 2026-11-27, T-0165; V8 counts branches only in functions that ran, so lines and functions catch deleted tests): raise them as tests land, never lower them
	node --test --experimental-test-coverage --test-coverage-include='t3/workflows/lib/**' --test-coverage-lines=99 --test-coverage-functions=98 --test-coverage-branches=94 t3/tests/*.test.ts t3/tests/repo/*.test.ts

t3.install: ## npm ci for the t3/ dev tooling (L59); skipped while node_modules is newer than package.json and the lockfile
	@cd t3 && if [ ! -e node_modules/.package-lock.json ] || [ package.json -nt node_modules/.package-lock.json ] || [ package-lock.json -nt node_modules/.package-lock.json ]; then npm ci --no-audit --no-fund; fi

t3.typecheck: t3.install ## tsc --strict over t3/ with the injected globals of t3/types/t3.d.ts
	cd t3 && ./node_modules/.bin/tsc -p tsconfig.json

t3.lint: t3.install ## ESLint and dependency-cruiser over t3/
	cd t3 && ./node_modules/.bin/eslint .
	cd t3 && ./node_modules/.bin/depcruise workflows tests --config .dependency-cruiser.cjs

# One incremental file shared by every worktree, outside git: a fresh worktree seeds from it instead of a full pass
# (~6,700 mutants), and every green run publishes back, so it stays fresh. Override: make STRYKER_CACHE=<file> ...
STRYKER_CACHE ?= $(HOME)/.cache/code-factory/stryker-incremental.json
STRYKER_LOCAL = t3/reports/stryker-incremental.json
STRYKER_CACHE_TOOL = uv run python t3/mutation/incremental_cache.py

t3.mutation-incremental: t3.install ## Stryker over t3/workflows/lib, only mutants whose code or tests changed, seeded from $(STRYKER_CACHE) in a fresh worktree (what verify runs); fails below thresholds.break
	$(STRYKER_CACHE_TOOL) seed $(STRYKER_CACHE) $(STRYKER_LOCAL)
	cd t3 && ./node_modules/.bin/stryker run
	$(STRYKER_CACHE_TOOL) publish $(STRYKER_CACHE) $(STRYKER_LOCAL)

t3.mutation: t3.install ## full Stryker run of t3/workflows/lib: re-tests every mutant, refreshes the incremental file and $(STRYKER_CACHE), survivors in t3/reports/mutation.json
	cd t3 && ./node_modules/.bin/stryker run --force
	$(STRYKER_CACHE_TOOL) publish $(STRYKER_CACHE) $(STRYKER_LOCAL)

t3.deploy: ## inside the factory container: install the cf T3 workflow, prompts and CLI (configs there are kept)
	mkdir -p $(T3_WORKFLOWS)/bin $(T3_WORKFLOWS)/lib/ports $(T3_WORKFLOWS)/prompts $(T3_WORKFLOWS)/config/repos $(T3_WORKFLOWS)/config.example/repos
	cp t3/workflows/config.example/repos/example.json $(T3_WORKFLOWS)/config.example/repos/
	cp t3/workflows/config.example/watcher.json $(T3_WORKFLOWS)/config.example/
	cp t3/workflows/lib/*.ts $(T3_WORKFLOWS)/lib/
	cp t3/workflows/lib/ports/*.ts $(T3_WORKFLOWS)/lib/ports/
	cp t3/workflows/prompts/*.md $(T3_WORKFLOWS)/prompts/
	rm -rf $(T3_WORKFLOWS)/bin/cf_pkg.new
	mkdir -p $(T3_WORKFLOWS)/bin/cf_pkg.new/cf/ports
	cp t3/bin/cf/*.py $(T3_WORKFLOWS)/bin/cf_pkg.new/cf/
	cp t3/bin/cf/ports/*.py $(T3_WORKFLOWS)/bin/cf_pkg.new/cf/ports/
	rm -rf $(T3_WORKFLOWS)/bin/cf_pkg
	mv $(T3_WORKFLOWS)/bin/cf_pkg.new $(T3_WORKFLOWS)/bin/cf_pkg
	install -m 0755 t3/bin/launcher.py $(T3_WORKFLOWS)/bin/cf
	[ -f $(T3_WORKFLOWS)/config/alerts.json ] || cp t3/workflows/config.example/alerts.json $(T3_WORKFLOWS)/config/
	[ -f $(T3_WORKFLOWS)/config/watcher.json ] || cp t3/workflows/config.example/watcher.json $(T3_WORKFLOWS)/config/
	@# Top-level workflow files. First drop deployed ones this tree no longer has: an older tree's cf.ts still defines
	@# cf-watch@1, so a leftover cf-watch.ts would be a second definition. Then write cf.ts, then the rest, each only
	@# when its bytes change (the loader reloads per write). Every file ends with the same lib stamp, so a lib-only
	@# change still changes the bytes of each.
	for f in $(T3_WORKFLOWS)/*.ts; do [ ! -e "$$f" ] || [ -e "t3/workflows/$$(basename "$$f")" ] || rm -fv -- "$$f"; done
	lib=$$(cat t3/workflows/lib/*.ts t3/workflows/lib/ports/*.ts | sha256sum | cut -c1-16); stamped=$$(mktemp) || exit 1; trap 'rm -f "$$stamped"' EXIT; \
	for f in $(T3_TOP_FILES); do \
	  { cat "t3/workflows/$$f"; echo "// lib $$lib"; } > "$$stamped"; \
	  cmp -s "$$stamped" "$(T3_WORKFLOWS)/$$f" || cp "$$stamped" "$(T3_WORKFLOWS)/$$f" || exit 1; \
	done
	$(MAKE) --no-print-directory t3.mark
	@echo "deployed; the T3 server reloads the workflow files (cf.ts, cf-watch.ts, cf-watcher.ts) and lib/ on its own, no restart. Any reload interrupts and re-runs every in-flight step/agent: deploy when no long code step (verify/e2e) runs (t3 workflow list, status running). Repos: $(T3_WORKFLOWS)/config/repos/"

# --- Contracts of the ports against the live systems (cf-ports task 10, docs/design/cf-ports.md section 4 level 2) ---

contract.live: ## each port's contract against the live systems of this host (run by live-check.sh after every merge): make contract.live [SCENES="host t3cli t3log transcripts git notify github docker smoke-product engine"]. A scene whose token or system is absent prints `skipped: <what>` and passes; a failure exits 1. `notify` sends one [TEST] Telegram message, `github` opens, merges and reverts a PR on code-factory-smoke (ready, merge and the checks wait through `T3.pullRequests` in a probe run on a throwaway second T3 server), `docker` starts and stops a throwaway Compose stack on the host daemon, `smoke-product` checks out the smoke repo's base under CF_LIVE_ROOT and runs its own Compose product through the runtime port (HTTP to its service must return `code-factory-smoke: live`; needs docker, CF_INSTANCE, CF_LIVE_ROOT and the smoke repo config and checkout), `engine` runs the engine adapter in probe workflows on a throwaway second T3 server, one of them across a restart of that server (about 60 s)
	node t3/tests/live/contract-live.ts --config $(T3_WORKFLOWS)/config $(SCENES)

contract.record: ## re-record t3/tests/fixtures/{gh,t3,claude,docker} from the live systems of this host (read-only; T3, Claude, the Docker CLI and Compose must run the Dockerfile pins): make contract.record [RECORD="gh t3 claude"]; RECORD=docker re-records only `compose config` (needs no daemon), never the hand-written daemon outputs
	node t3/tests/live/record.ts $(RECORD)

t3.mark: ## record this tree's commit and commit time as the deployed one; the entrypoint compares it with the image's (L56)
	@if grep -qx '[0-9a-f]\{40\}' t3/REVISION; then sha=$$(cat t3/REVISION); ct=$$(cat t3/REVISION_TIME); \
	  else sha=$$(git rev-parse HEAD) && ct=$$(git log -1 --format=%ct) || exit 1; fi; \
	  mark="$$sha $$ct"; \
	  [ "$$(cat $(T3_WORKFLOWS)/DEPLOYED 2>/dev/null)" = "$$mark" ] || { echo "$$mark" > $(T3_WORKFLOWS)/DEPLOYED && echo "marked deployed: $$mark"; }
