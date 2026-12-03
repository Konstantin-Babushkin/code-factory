# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim

ARG T3_VERSION=0.1.12
ARG CLAUDE_CODE_VERSION=2.1.322
ARG CODEX_VERSION=0.167.2
ARG GSD_VERSION=1.20.1
ARG GH_VERSION=2.106.0
ARG PNPM_VERSION=12.18.0
ARG DOCKER_CLI_VERSION=5:29.10.1-1~debian.12~bookworm
ARG DOCKER_COMPOSE_VERSION=5.8.1-1~debian.12~bookworm
ARG DOCKER_BUILDX_VERSION=0.39.1-1~debian.12~bookworm
ARG UV_VERSION=0.12.21
ARG PYTHON_VERSION=3.14

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates chromium curl git gnupg make tini \
 && install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends gh=${GH_VERSION} \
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

# Layers run slowest-changing first: the tool downloads above take minutes, so a cheap config
# edit below must not invalidate their cache.
USER root

# Agents drive chromium headless. The container drops every capability, so chromium's own sandbox
# cannot start; the container is the sandbox (L53). The Debian wrapper sources /etc/chromium.d/*.
RUN echo 'export CHROMIUM_FLAGS="$CHROMIUM_FLAGS --no-sandbox"' > /etc/chromium.d/factory-container
ENV CHROME_BIN=/usr/bin/chromium \
    PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium

# Managed settings outrank user and project settings, so no repo can switch the operator's output
# style off (L58). The style file itself comes from the ~/.t3 volume; a missing file is ignored.
RUN mkdir -p /etc/claude-code \
 && echo '{"outputStyle":"strict-realistic-agent"}' > /etc/claude-code/managed-settings.json

# Docker CLI, Compose and Buildx plugins only: no daemon, no containerd. Without Buildx, Compose
# falls back to the classic builder, which rejects RUN --mount. Without a mounted socket they do
# nothing; an instance gets the host's daemon only through host-docker.override.yml (L61).
RUN install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" > /etc/apt/sources.list.d/docker.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends docker-ce-cli=${DOCKER_CLI_VERSION} docker-compose-plugin=${DOCKER_COMPOSE_VERSION} docker-buildx-plugin=${DOCKER_BUILDX_VERSION} \
 && rm -rf /var/lib/apt/lists/*

USER factory

# Claude resumes a task thread from its session transcript; the compose file mounts a volume here
# so a container recreation does not strand every open thread (created now so it is factory-owned).
RUN mkdir -p /home/factory/.claude/projects

# Volume mount points (L79), created now so a fresh volume is factory-owned.
RUN mkdir -p /home/factory/cf-tmp /home/factory/.cache/pnpm /home/factory/.cache/uv /home/factory/.cache/code-factory

# Codex keeps refreshable ChatGPT auth in CODEX_HOME, so CODEX_HOME is a volume.
ENV CODEX_HOME=/home/factory/.codex-state

# The cf workflow is the archive of one commit, never the working tree it will modify (L06, L28, L52):
# `make factory.build REF=<commit>` archives `Makefile` and `t3/`; the entrypoint deploys them.
ARG CODE_FACTORY_REF
COPY --chown=factory:factory infra/factory/cf/cf.tar /tmp/cf.tar
RUN test -n "$CODE_FACTORY_REF" || { echo "CODE_FACTORY_REF is empty: build with make factory.build REF=<commit>"; exit 1; } \
 && mkdir /home/factory/code-factory && tar -xf /tmp/cf.tar -C /home/factory/code-factory && rm /tmp/cf.tar \
 && { test "$(cat /home/factory/code-factory/t3/REVISION)" = "$CODE_FACTORY_REF" || { echo "archive is not CODE_FACTORY_REF"; exit 1; }; } \
 && { grep -qx '[0-9]\+' /home/factory/code-factory/t3/REVISION_TIME || { echo "archive has no commit time"; exit 1; }; }
LABEL org.opencontainers.image.revision=$CODE_FACTORY_REF
ENV PATH=/home/factory/.t3/workflows/bin:$PATH

COPY --chown=factory:factory infra/factory/entrypoint.sh /usr/local/bin/factory-entrypoint
COPY --chown=factory:factory infra/factory/walkthrough_server.py /usr/local/bin/factory-walkthroughs

EXPOSE 7331 8765
ENTRYPOINT ["tini", "--", "factory-entrypoint"]
CMD ["t3", "serve", "--host", "0.0.0.0", "--port", "7331", "--no-browser", "/factory/repos"]
