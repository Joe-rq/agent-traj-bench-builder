# 容器版 Codex runner

`scripts/runners/container-codex.sh` 用 Docker 给 agent 一个 OS 级文件系统边界：

- 只挂载 `workspace`（rw）、本次输出目录（rw）、auth 副本（rw）；
- 根文件系统 `--read-only`，`/tmp` 用 tmpfs；
- `--user <宿主 UID>:<GID>`，`--cap-drop ALL`，`no-new-privileges`；
- Codex 内层 sandbox 用 `danger-full-access`（Docker 内 bwrap 无用户命名空间权限），**容器本身是边界**；
- 不挂载宿主 `$HOME`、工作区外的题包、`private/`、`batch/runs/`。

## 构建

```bash
bash docker/codex/build.sh
# 固定版本
CODEX_VERSION=0.174.0 bash docker/codex/build.sh
# 国内网络 / 离线：用本地已有 node22 镜像 + npm 镜像
NPM_REGISTRY=https://registry.npmmirror.com \
BENCH_BUILD_PLATFORM=linux/amd64 \
BASE_IMAGE=<本地 node22 镜像:tag> \
INSTALL_TOOLS=0 \
CODEX_VERSION=0.174.0 bash docker/codex/build.sh
```

## 使用

```bash
BENCH_RUNNER=container-codex bash scripts/run_task.sh <task> run-01
```

或在 `bench.toml` 设：

```toml
[agent]
runner = "container-codex"
```

## 隔离承诺与残余

**已隔离**：宿主文件系统（除三个挂载点）、其他题包、`private/`、宿主 home、宿主环境变量。

**未隔离**：
- `auth.json` 以副本挂到 `/auth`，agent 仍可读；Codex 刷新 token 时副本会变。默认**不**同步回真实 `~/.codex`；需要同步时设 `BENCH_SYNC_AUTH=1`，且只对可信 agent 使用。
- 容器默认有网络，agent 可以把可读内容发到网络；对不可信 agent，请用专用低权限 Codex 账号，或在宿主机上做 egress 白名单/代理注入（v1 未内置）。
- 容器不能阻止 agent 在 workspace 内执行代码；评分仍在宿主机进行，verifier 只接受无软链的工作区（见 runner 契约）。

## 冒烟

```bash
# 不需要 Docker daemon，只检查 docker 参数
BENCH_CONTAINER_DRY_RUN=1 WORKSPACE=/tmp RUN_DIR=/tmp PROMPT=hi \
  bash scripts/runners/container-codex.sh

# 真实构建 + 一次示例 run（需要 Docker daemon 与网络）
bash docker/codex/build.sh
tmp=$(mktemp -d); cp -R examples/workspace/. "$tmp/"
BENCH_RUNNER=container-codex bash scripts/run_task.sh --workspace "$tmp" 01-duration-cli run-container-01
```

## 已验证

2026-12-07：镜像 `agent-traj-bench-codex:latest`（codex 0.174.0）构建成功；示例 `run-container-02` **PASS**（agent 在容器内改 `duration_cli/parser.py`，verifier rc=0，约 61 秒）。第一次 run 因 Docker 内 bwrap 无用户命名空间权限失败，改为容器内 `danger-full-access` 后通过。假 codex canary 确认宿主 `/secret` 在容器内不可读。
