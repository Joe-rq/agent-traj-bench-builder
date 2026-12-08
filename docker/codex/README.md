# 容器版 Codex runner

> 容器 runner（agent）默认把 **verifier 也放进 Docker**（`BENCH_VERIFIER_CONTAINER=1`）：只挂 pristine `public` / `hidden` / `meta` / verifier 与 agent workspace（均只读），不挂 oracle/setup/auth/runs，`--network none`。宿主 `codex` / `noop` runner 仍是宿主 verifier，只用于可信 agent。

`scripts/runners/container-codex.sh` 用 Docker 给 **agent 阶段** 一个 OS 级文件系统边界：

- 只挂载 `workspace`（rw）、本次输出目录（rw）、auth 副本（rw）；
- 根文件系统 `--read-only`，`/tmp` 用 tmpfs；
- `--user <宿主 UID>:<GID>`，`--cap-drop ALL`，`no-new-privileges`；
- Codex 内层 sandbox 用 `danger-full-access`（Docker 内 bwrap 无用户命名空间权限），**容器本身是边界**；
- 不挂载宿主 `$HOME`、工作区外的题包、`private/`、`batch/runs/`。

## 构建

```bash
bash docker/codex/build.sh
# 默认 codex 0.174.0
# 生产构建建议把 BASE_IMAGE 固定到 digest：
#   BASE_IMAGE=node:22-bookworm-slim@sha256:<digest> bash docker/codex/build.sh
# 国内网络 / 离线：用本地已有 node22 镜像 + npm 镜像
NPM_REGISTRY=https://registry.npmmirror.com \
BENCH_BUILD_PLATFORM=linux/amd64 \
BASE_IMAGE=<本地 node22 镜像:tag> \
INSTALL_TOOLS=0 \
CODEX_VERSION=0.174.0 bash docker/codex/build.sh
```

构建结束会打印 image id；正式运行请记录 image id / digest 作为供应链身份。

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

**已隔离（仅 agent 阶段）**：宿主文件系统（除三个挂载点）、其他题包、`private/`、宿主 home、宿主环境变量。
- 输出回收：先 `docker rm -f` 停容器，再只接受普通文件；拒绝软链/FIFO/设备/超大文件（`O_NOFOLLOW` + 100 MB 上限），避免输出软链把宿主文件拷进 `agent.stdout`。
- 资源：默认 memory 4g、2 CPU、512 PID、nofile 1024；可用 `BENCH_CONTAINER_MEMORY` / `BENCH_CONTAINER_CPUS` / `BENCH_CONTAINER_PIDS` 调整。workspace/out/auth 的磁盘配额 v1 未做。
- 代理：显式清空 `HTTP(S)_PROXY` / `NO_PROXY` / `ALL_PROXY`，防止 Docker 配置把代理凭据注入容器；需要代理时显式配置（v1 未内置）。
- root：拒绝宿主 UID 0；以 root 跑时 `--user 0:0` 不是隔离。

**未隔离**：
- **宿主 verifier（仅宿主 runner）**：`codex`/`noop` 路径仍在宿主机运行 `run_verifier.sh`，会 import agent 改过的产品代码；只用于可信 agent。容器 runner 默认用 verifier 容器闭合这条路径。
- `auth.json` 以副本挂到 `/auth`，agent 仍可读；Codex 刷新 token 时副本会变。默认**不**同步回真实 `~/.codex`；需要同步时设 `BENCH_SYNC_AUTH=1`，且只对可信 agent 使用（失败/超时也会同步）。
- 容器默认有网络，agent 可以把可读内容发到网络；对不可信 agent，请用专用低权限 Codex 账号，并在宿主机上做 egress 白名单/代理注入（v1 未内置）。低权限账号仍可能被盗用，不能替代凭据代理。
- 容器不能阻止 agent 在 workspace 内执行代码；评分在 verifier 容器内进行。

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

2026-12-07：镜像 `agent-traj-bench-codex:latest`（codex 0.174.0）构建成功；示例 `run-container-02` **PASS**（agent 在容器内改 `duration_cli/parser.py`，verifier rc=0，约 61 秒）。第一次 run 因 Docker 内 bwrap 无用户命名空间权限失败，改为容器内 `danger-full-access` 后通过。
假 codex 测试：宿主 `/secret` 在容器内不可读（`CANARY_BLOCKED`）、`/root` 只读（`ROOT_BLOCKED`）、UID 透传、auth 不回写、超时后无残留容器。
