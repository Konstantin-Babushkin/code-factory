# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim

ARG T3_VERSION=0.1.12
ARG CLAUDE_CODE_VERSION=2.1.322
ARG CODEX_VERSION=0.167.2
ARG GSD_VERSION=1.20.1
ARG PNPM_VERSION=12.18.0
ARG UV_VERSION=0.12.21
ARG PYTHON_VERSION=3.14

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl git gnupg make tini \
 && install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh \
 && rm -rf /var/lib/apt/lists/*

# node image ships uid 1000 as `node`; rename it so paths read as the factory user.
RUN usermod -l factory -d /home/factory -m node \
 && groupmod -n factory node \
 && install -d -o factory -g factory /factory /factory/tasks /factory/repos

USER factory
WORKDIR /home/factory
ENV PNPM_HOME=/home/factory/.local/share/pnpm \
    PATH=/home/factory/.local/share/pnpm/bin:/home/factory/.local/bin:$PATH

RUN curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 https://astral.sh/uv/${UV_VERSION}/install.sh | sh \
 && uv python install --default ${PYTHON_VERSION} && python3 --version

RUN corepack enable --install-directory /home/factory/.local/bin \
 && corepack prepare pnpm@${PNPM_VERSION} --activate \
 && pnpm add -g --allow-build=@anthropic-ai/claude-code --allow-build=@openai/codex --allow-build=t3 \
      t3@${T3_VERSION} @anthropic-ai/claude-code@${CLAUDE_CODE_VERSION} @openai/codex@${CODEX_VERSION} \
 && claude --version \
 && codex --version

# t3 fetches its self-contained binary from GitHub Releases on first run; that fetch is flaky.
RUN for attempt in 1 2 3 4 5; do t3 --version && exit 0; sleep $((attempt * 5)); done; exit 1

# gsd only for Claude: Claude implements via /gsd-quick; Codex only verifies with our own prompt.
RUN pnpm dlx @opengsd/gsd-core@${GSD_VERSION} --claude --global < /dev/null \
 && cat /home/factory/.claude/gsd-core/VERSION

# Claude resumes a task thread from its session transcript; the compose file mounts a volume here
# so a container recreation does not strand every open thread (created now so it is factory-owned).
RUN mkdir -p /home/factory/.claude/projects

# Codex keeps refreshable ChatGPT auth in CODEX_HOME, so CODEX_HOME is a volume.
ENV CODEX_HOME=/home/factory/.codex-state

# The runner is the archive of one commit, never the working tree it will modify (L06, L28).
ARG CODE_FACTORY_REF
COPY --chown=factory:factory infra/factory/runner/code-factory.tar /tmp/code-factory.tar
RUN test -n "$CODE_FACTORY_REF" || { echo "CODE_FACTORY_REF is empty: build with make factory.build REF=<commit>"; exit 1; } \
 && mkdir /tmp/code-factory && tar -xf /tmp/code-factory.tar -C /tmp/code-factory \
 && { test "$(cat /tmp/code-factory/src/code_factory/runner_sha.txt)" = "$CODE_FACTORY_REF" || { echo "archive is not CODE_FACTORY_REF"; exit 1; }; } \
 && cd /tmp/code-factory \
 && uv export --frozen --no-dev --no-emit-project --no-hashes -o constraints.txt \
 && uv build --wheel --out-dir dist \
 && python3 -c "import glob, sys, zipfile; wheel = zipfile.ZipFile(glob.glob('dist/code_factory-*.whl')[0]); sys.exit(0 if wheel.read('code_factory/runner_sha.txt').decode().strip() == sys.argv[1] else 1)" "$CODE_FACTORY_REF" \
 && uv tool install --constraints /tmp/code-factory/constraints.txt dist/code_factory-*.whl \
 && cd /home/factory && rm -rf /tmp/code-factory /tmp/code-factory.tar \
 && code-factory --help > /dev/null
LABEL org.opencontainers.image.revision=$CODE_FACTORY_REF

COPY --chown=factory:factory infra/factory/entrypoint.sh /usr/local/bin/factory-entrypoint
COPY --chown=factory:factory infra/factory/start-daemon.sh /usr/local/bin/factory-daemon
COPY --chown=factory:factory infra/factory/start-dashboard.sh /usr/local/bin/factory-dashboard

EXPOSE 7331 7332
ENTRYPOINT ["tini", "--", "factory-entrypoint"]
CMD ["t3", "serve", "--host", "0.0.0.0", "--port", "7331", "--no-browser", "/factory/repos"]
