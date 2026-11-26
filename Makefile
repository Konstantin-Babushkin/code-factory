.PHONY: verify test lint typecheck lint-imports check-markers check-no-index fmt smoke install hooks worktree.bootstrap worktree.new worktree.land factory.build factory.up factory.down factory.logs factory.shell factory.pair factory.codex-login factory.daemon factory.update instance.guard debt.list ideas.list t3.deploy t3.test

install:
	uv sync

hooks:
	uv run pre-commit install

verify: lint typecheck lint-imports check-markers check-no-index test t3.test

test:
	uv run pytest

lint:
	uv run ruff check .
	uv run ruff format --check .

typecheck:
	uv run mypy

lint-imports:
	uv run lint-imports

check-markers: ## fail on fake-done markers in shipped code
	@! grep -rnE '\b(TODO|FIXME|XXX)\b|NotImplementedError' src || { echo "fake-done marker found"; exit 1; }

check-no-index: ## fail if a tech-debt or ideas INDEX.md comes back (L35)
	@! find docs/tech_debt docs/ideas -name INDEX.md | grep . || { echo "INDEX.md is dropped (L35); the directories are the index"; exit 1; }

fmt:
	uv run ruff format .
	uv run ruff check --fix .

smoke: ## operator-run; needs `make factory.up`; runs only tests marked smoke
	uv run $(if $(wildcard .env),--env-file .env) pytest -m smoke -rP

debt.list: ## list tech-debt items by severity; the directories are the index (L35)
	@for dir in active resolved; do \
	  echo "## $$dir"; \
	  find docs/tech_debt/$$dir -name '*.md' | while read -r f; do \
	    awk -v f="$$f" 'NR==1 {t=substr($$0,3)} !s && /^Severity:/ {s=$$2} !e && /^Effort:/ {e=$$2} !st && /^Status:/ {st=$$2} \
	      END {printf "[%s] [%s]%s %s  %s\n", (s=="" ? "-" : s), (e=="" ? "-" : e), (st=="wontfix" ? " [wontfix]" : ""), t, f}' "$$f"; \
	  done | sort; \
	done

ideas.list: ## list ideas; the directory is the index (L35)
	@find docs/ideas -name '20*.md' | sort | while read -r f; do echo "$$(head -1 "$$f" | cut -c3-)  $$f"; done

# --- Factory container (L10) ---

# The one factory instance this host runs (L46): plain `make factory.*` and the update timer target
# container factory-$(DEFAULT_INSTANCE). INSTANCE=<name> on the command line picks another; an exported
# INSTANCE is ignored so the environment cannot redirect it. Shell-exported tokens beat the instance's
# own env file in compose, so they are unset for the call.
DEFAULT_INSTANCE := radar
CF_INSTANCE := $(if $(filter command line,$(origin INSTANCE)),$(INSTANCE),$(DEFAULT_INSTANCE))
ENV_FILE := instances/$(CF_INSTANCE)/.env
FACTORY_COMPOSE := env -u FACTORY_GH_TOKEN -u FACTORY_CLAUDE_TOKEN -u TELEGRAM_BOT_TOKEN -u CODE_FACTORY_TASKS_DIR docker compose -p $(CF_INSTANCE) --env-file $(CURDIR)/$(ENV_FILE) -f $(CURDIR)/infra/factory/compose.yaml -f $(CURDIR)/infra/factory/instance.override.yml

instance.guard:
	@test "$(origin INSTANCE)" != "command line" || test -n "$(INSTANCE)" || { echo "INSTANCE= is empty"; exit 1; }
	@echo "$(CF_INSTANCE)" | grep -qE '^[a-z0-9][a-z0-9_-]*$$' || { echo "Bad INSTANCE (lowercase alnum/_/- only)"; exit 1; }
	@test -f "$(ENV_FILE)" || { echo "$(ENV_FILE) is missing: copy instances/example (see its README)"; exit 1; }
	@grep -qx "INSTANCE_NAME=$(CF_INSTANCE)" "$(ENV_FILE)" || { echo "INSTANCE_NAME in $(ENV_FILE) must be $(CF_INSTANCE)"; exit 1; }

RUNNER_ARCHIVE := infra/factory/runner/code-factory.tar

factory.build: ## make factory.build [REF=<commit>] : bake the runner at that commit (default HEAD) into the image (L28)
	@sha=$$(git rev-parse --verify --quiet "$(or $(REF),HEAD)^{commit}") || { echo "REF $(or $(REF),HEAD) is not a commit"; exit 1; }; \
	echo "factory.build: runner at $$sha ($(or $(REF),HEAD))"; \
	mkdir -p "$$(dirname "$(RUNNER_ARCHIVE)")" && \
	git archive --format=tar -o "$(RUNNER_ARCHIVE)" "$$sha" && \
	CODE_FACTORY_REF=$$sha $(FACTORY_COMPOSE) build

factory.up: instance.guard
	@set -a; . ./$(ENV_FILE) 2>/dev/null; set +a; \
	  test -n "$$FACTORY_GH_TOKEN" || { echo "FACTORY_GH_TOKEN is not set in $(ENV_FILE)"; exit 1; }; \
	  test -n "$$FACTORY_CLAUDE_TOKEN" || { echo "FACTORY_CLAUDE_TOKEN is not set in $(ENV_FILE) (claude setup-token)"; exit 1; }; \
	  test -n "$$CODE_FACTORY_TASKS_DIR" || { echo "CODE_FACTORY_TASKS_DIR is not set in $(ENV_FILE); without it the daemon does not start"; exit 1; }
	@mkdir -p customizations/templates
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

factory.update: instance.guard ## host timer, every 5 min: rebuild the pinned runner from origin/main when quiet (L31)
	@infra/factory/update.sh $(CF_INSTANCE)

factory.daemon: instance.guard ## start the scheduler by hand; logs go to docker logs factory
	$(FACTORY_COMPOSE) exec -d factory sh -c 'exec factory-daemon >/proc/1/fd/1 2>/proc/1/fd/2'

# --- Worktrees: isolated, parallel agent work ---

worktree.bootstrap: ## once per clone: per-worktree config
	git config extensions.worktreeConfig true

worktree.new: ## make worktree.new SLUG=<slug> : branch agent/<slug> off current HEAD into .claude/worktrees/<slug>
	@test -n "$(SLUG)" || { echo "SLUG= required"; exit 1; }
	@echo "$(SLUG)" | grep -qE '^[a-zA-Z0-9_-]+$$' || { echo "Bad SLUG (alnum/_/- only)"; exit 1; }
	@BASE=$$(git symbolic-ref --short HEAD); \
	git worktree add .claude/worktrees/$(SLUG) -b agent/$(SLUG) $$BASE; \
	git -C .claude/worktrees/$(SLUG) config --worktree worktree.base $$BASE; \
	echo "worktree .claude/worktrees/$(SLUG) on agent/$(SLUG) (base $$BASE)"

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

t3.test: ## pure policy of the cf T3 workflow (node --test, type stripping)
	node --test t3/tests/*.test.ts

t3.deploy: ## inside the factory container: install the cf T3 workflow, prompts and CLI (configs there are kept)
	mkdir -p $(T3_WORKFLOWS)/bin $(T3_WORKFLOWS)/lib $(T3_WORKFLOWS)/prompts $(T3_WORKFLOWS)/config/repos
	cp t3/workflows/lib/*.ts $(T3_WORKFLOWS)/lib/
	cp t3/workflows/prompts/*.md $(T3_WORKFLOWS)/prompts/
	install -m 0755 t3/bin/cf.py $(T3_WORKFLOWS)/bin/cf
	[ -f $(T3_WORKFLOWS)/config/alerts.json ] || cp t3/workflows/config.example/alerts.json $(T3_WORKFLOWS)/config/
	cp t3/workflows/cf.ts $(T3_WORKFLOWS)/cf.ts
	@echo "deployed; the T3 server reloads cf.ts on its own (a lib/ change needs a T3 restart). Repos: $(T3_WORKFLOWS)/config/repos/"
