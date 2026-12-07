#!/usr/bin/env bash
# 构建容器版 Codex runner 镜像。
# 用法: bash docker/codex/build.sh
#      CODEX_VERSION=0.174.0 NPM_REGISTRY=https://registry.npmmirror.com bash docker/codex/build.sh
#      BASE_IMAGE=<本地已有 node 镜像> bash docker/codex/build.sh   # 离线/内网
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${BENCH_CONTAINER_IMAGE:-agent-traj-bench-codex:latest}"
VERSION="${CODEX_VERSION:-0.174.0}"
BASE_IMAGE="${BASE_IMAGE:-node:22-bookworm-slim}"
NPM_REGISTRY="${NPM_REGISTRY:-https://registry.npmjs.org/}"
PLATFORM_ARGS=()
if [ -n "${BENCH_BUILD_PLATFORM:-}" ]; then
  PLATFORM_ARGS=(--platform "$BENCH_BUILD_PLATFORM")
fi
docker build -t "$IMAGE" \
  "${PLATFORM_ARGS[@]}" \
  --build-arg "BASE_IMAGE=$BASE_IMAGE" \
  --build-arg "CODEX_VERSION=$VERSION" \
  --build-arg "NPM_REGISTRY=$NPM_REGISTRY" \
  --build-arg "INSTALL_TOOLS=${INSTALL_TOOLS:-1}" \
  "$HERE"
echo "built $IMAGE (codex $VERSION, base $BASE_IMAGE)"
echo "image id: $(docker image inspect --format '{{.Id}}' "$IMAGE")"
