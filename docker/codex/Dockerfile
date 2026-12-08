# 生产构建建议把 BASE_IMAGE 固定到 digest，例如：
#   BASE_IMAGE=node:22-bookworm-slim@sha256:<digest>
ARG BASE_IMAGE=node:22-bookworm-slim
FROM ${BASE_IMAGE}

ARG CODEX_VERSION=0.174.0
ARG NPM_REGISTRY=https://registry.npmjs.org/
ARG INSTALL_TOOLS=1
RUN npm config set registry "$NPM_REGISTRY" \
    && npm install -g @openai/codex@${CODEX_VERSION}
RUN if [ "$INSTALL_TOOLS" = "1" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends git python3 python3-venv python3-pip ca-certificates \
      && pip install --break-system-packages uv \
      && rm -rf /var/lib/apt/lists/*; \
    fi

# 运行时由 runner 以宿主 UID/GID 覆盖；这里只保证目录存在。
RUN mkdir -p /workspace /out /auth

WORKDIR /workspace
