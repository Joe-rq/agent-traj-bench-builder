# Runner 契约

`run_task.sh` 只做编排：复制 `public/`、跑 `private/setup.sh`、算指纹、调用 runner、跑 verifier、写 `run.json`。
它不认识任何具体模型；具体 agent 由 `scripts/runners/<name>.sh` 提供。

## 输入

runner 由 `run_task.sh` 以子进程调用，继承以下环境变量：

| 变量 | 含义 |
|---|---|
| `TASK_DIR` | 题包绝对路径（`batch/<task>`）；runner **不得**读取其 `private/` |
| `WORKSPACE` | 本次实跑的工作区副本（已复制 `public/`，并放入 `TASK.md`） |
| `RUN_DIR` | 本次实跑输出目录（`batch/runs/<task>/<run>`） |
| `PROMPT` | 给 agent 的提示词文本；runner 应先落成文件，再经 stdin 传给模型，不拼进命令行 |
| `MODEL` | 配置或命令行给的模型；空 = runner 默认 |
| `EFFORT` | 推理强度；空 = runner 默认 |
| `TIMEOUT_SECONDS` | 超时秒数 |
| `BENCH_ROOT` | 工作区根目录 |
| `PYTHON` | Python 可执行文件 |

## 输出

runner 必须写：

| 文件 | 内容 |
|---|---|
| `RUN_DIR/agent.jsonl` | agent 事件流（JSONL）；最后一条应为 `turn.completed` 表示完整跑完 |
| `RUN_DIR/agent.stdout` | 面向人的最终输出（可为空） |
| `RUN_DIR/agent.stderr` | 错误/诊断 |
| `RUN_DIR/model.txt`（可选） | 实际使用的模型名；`run.json` 会读取它 |

## 完成判定

- **退出 0 仅当 agent 完整跑完一轮**。
- 非 0 一律视为「没跑完」：`run_task.sh` 写 `run.json.completed=false`，退出 3，**不评分**。
- 断网、额度耗尽、超时、停在读 stdin，都应返回非 0，而不是伪装成功。

## 禁区

- 不读 `TASK_DIR/private/`（隐藏测试、oracle、评分器）。
- 不修改 `WORKSPACE` 之外的路径。
- 不联网抓题；模型端点除外。
- 不在命令行里拼接提示词（用文件 + stdin）。
- 不把测试文件或 `ENVIRONMENT.md` 的改动算作 agent 的解法。

> **读隔离的边界**：参考 runner 用 `env -i` 只传最小环境，并移除 `TASK_DIR` / `BENCH_ROOT`，agent 的输出也先写临时目录再拷回；这能避免把 private 路径直接交给 agent 进程。
> 但它**不承诺 OS 级读隔离**：`workspace-write` 限制写，不保证 agent 不能搜索本机其他路径，`$CODEX_HOME/auth.json` 也仍可被同用户进程读取。
> 对不可信 agent，请用容器 / 独立用户 / 只读挂载把 workspace 隔离出来，再跑本 runner。

## 参考实现：`runners/codex.sh`

- fresh `CODEX_HOME`，只软链/复制真实 `auth.json`，隔离用户级 `AGENTS.md`、config、memories。
- `--ignore-user-config --ignore-rules`；`--ignore-rules` 只挡 `.rules`，挡不住 `AGENTS.md`。
- `-c 'web_search="disabled"'`；`-c 'model_reasoning_effort="<effort>"'`。
- 提示词写入 `RUN_DIR/prompt.md`，用 `codex exec ... - < prompt.md` 经 stdin 喂。
- 成功后把较新的 auth 副本同步回真实 `CODEX_HOME`，避免 refresh token 轮换后下一次失败。
- Windows 上额外加 `-c 'windows.sandbox="unelevated"'`（best-effort）。

## 容器版：`runners/container-codex.sh`

容器 runner（agent）默认把 verifier 也放进 Docker：`BENCH_VERIFIER_CONTAINER=1`。
verifier 容器只挂 pristine `public/`、`private/hidden/`、`meta.json`、`private/run_verifier.sh` 与 agent workspace（均只读）；**不挂 oracle.patch / setup.sh / auth / runs**，`--network none`、read-only 根、非 root UID、资源限额。

- verifier 镜像：`BENCH_VERIFIER_IMAGE`（默认 `agent-traj-bench-codex:latest`）；任务 verifier 必须离线——容器无网络，用 workspace 的 `.venv` 或镜像内固定依赖。
- 宿主 `codex` / `noop` runner 仍是宿主 verifier，只用于可信 agent；对不可信 agent 用 `container-codex`（或显式 `BENCH_VERIFIER_CONTAINER=1`）。
- `BENCH_VERIFIER_CONTAINER=0` 可强制回宿主 verifier（仅调试/可信）。

> **边界**：这闭合了「agent 改产品代码 → 宿主 verifier import 执行」的 P0，但 auth 副本与网络 egress 仍是残余；详见 `docker/codex/README.md`。

给 agent 阶段的 OS 级文件系统边界：

```bash
bash docker/codex/build.sh          # 构建 agent-traj-bench-codex:latest
BENCH_RUNNER=container-codex bash scripts/run_task.sh <task> run-01
```

- 只挂 `workspace`（rw）、本次输出（rw）、auth 副本（rw）；不挂宿主 home、题包 `private/`、`batch/runs/`。
- `--read-only` 根、`/tmp` tmpfs、宿主 UID/GID、`--cap-drop ALL`、`no-new-privileges`。
- 资源默认 memory 4g / 2 CPU / 512 PID / nofile 1024；`BENCH_CONTAINER_MEMORY` / `BENCH_CONTAINER_CPUS` / `BENCH_CONTAINER_PIDS` 可调。
- 显式清空 `HTTP(S)_PROXY` / `NO_PROXY` / `ALL_PROXY`，避免 Docker 配置把代理凭据注入；需要代理时显式配置（v1 未内置）。
- 拒绝宿主 UID 0；输出回收先 `docker rm -f` 停容器，再只接受普通文件（拒绝软链/FIFO/超大）。
- Codex 内层 sandbox 用 `danger-full-access`（Docker 内 bwrap 无用户命名空间权限）；**容器本身是边界**。
- 默认不同步 auth；`BENCH_SYNC_AUTH=1` 只对可信 agent 使用。
- **残余**：auth 副本对容器内 agent 可读；容器默认有网络。对不可信 agent 请用专用低权限 Codex 账号，并在宿主机做 egress 白名单/代理注入（v1 未内置）。
- 没有 Docker 时 runner 明确退出 2；`BENCH_CONTAINER_DRY_RUN=1` 可只打印参数做静态检查。

## 测试用：`runners/noop.sh`

不调用模型，只写一条 `turn.completed` 与空的 stdout/stderr。它不改工作区，所以 verifier 通常判红；用于验证编排链路，不用于评分。

## 加自己的 runner

1. 在 `scripts/runners/` 新建 `<name>.sh`，实现上面的输入/输出/退出码契约。
2. 在 `bench.toml` 设 `[agent] runner = "<name>"`，或运行时 `BENCH_RUNNER=<name>`。
3. 也可以让 `BENCH_RUNNER` 直接指向任意绝对路径的 runner 脚本（测试用）。
4. 用示例题跑一次：

```bash
BENCH_RUNNER=<name> bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-01
cat examples/workspace/batch/runs/01-duration-cli/run-01/run.json
```
