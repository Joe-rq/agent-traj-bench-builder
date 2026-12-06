# `bench.toml` 配置

工作区根目录放一份 `bench.toml`。脚本查找顺序：

1. `--workspace <dir>`
2. 环境变量 `BENCH_ROOT`
3. 当前目录向上查找 `bench.toml`
4. 本脚本所在仓根

配置里的相对路径都相对 `bench.toml` 所在目录解析；`~` 会展开为家目录。
优先级：命令行参数 > 环境变量 > `bench.toml` > 内置默认值。

## 全字段

```toml
[workspace]
index = "index"          # 会话索引输出目录
candidates = "candidates" # 候选池
batch = "batch"          # 题包目录
runs = "batch/runs"      # 实跑记录目录
validation = "validation" # collect_runs.py 输出
release = "release"      # build_release.py / build_dataset.py 输出

[scan.claude]
root = "~/.claude/projects"
since = ""               # 可选 ISO 日期/时间戳；空 = 不限

[scan.opencode]
db = "~/.local/share/opencode/opencode.db"
                         # 留空 = 跳过 OpenCode 扫描
since = ""               # 可选；不同机器时间窗不同，不要抄别人的值

[scan.codex]
roots = ["~/.codex/sessions", "~/.codex/archived_sessions"]
                         # 空列表 = 跳过 Codex 扫描

[agent]
runner = "codex"         # scripts/runners/<name>.sh；也接受 BENCH_RUNNER 的绝对路径
model = ""               # 空 = runner 默认；实际值写入 run.json
effort = "high"
timeout_seconds = 2400

[release]
code_license = "MIT"
data_license = "CC-BY-4.0"

[release.sources]
# 可选：源仓位置，仅用于你自己的记录，不参与发布包生成
# my-project = "~/code/my-project"
```

## 环境变量

| 变量 | 作用 |
|---|---|
| `BENCH_ROOT` | 指定工作区根目录（等价于 `--workspace`） |
| `BENCH_RUNNER` | 覆盖 `agent.runner`；可以是名字（`codex` / `noop`）或 runner 脚本的绝对路径 |
| `PYTHON` | 覆盖 `python3` |
| `UV` | 覆盖 `uv`，传给 `private/setup.sh` 与 verifier |

## 缺配置时各脚本的行为

| 脚本 | 没有 `bench.toml` 时 |
|---|---|
| `scan_claude.py` / `scan_opencode.py` / `scan_codex.py` | 用内置默认路径继续；找不到会话库就打印 `skipped` 并退出 0 |
| `verify_meta.py` / `check_leaks.py` / `task_fingerprint.py` | 只需要题包路径，不需要工作区配置 |
| `run_task.sh` / `collect_runs.py` / `build_release.py` / `build_dataset.py` | 明确报错，不静默猜 |
| `selfcheck.sh` | 明确报错；用 `--workspace` 指定 |

## 路径示例

```bash
# 在示例工作区里跑
python3 scripts/scan_claude.py --workspace examples/workspace

# 在任意目录跑，显式指定工作区
bash scripts/selfcheck.sh --workspace ~/my-bench
BENCH_RUNNER=codex bash scripts/run_task.sh --workspace ~/my-bench 01-my-task run-01

# 用环境变量
export BENCH_ROOT=~/my-bench
python3 scripts/collect_runs.py
```
