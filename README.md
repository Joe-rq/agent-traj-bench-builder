# agent-traj-bench-builder

**English summary:** A self-contained toolkit and skill for turning real agent failures into verifiable coding tasks. Each task is anchored to a fix commit: the parent snapshot must fail the hidden tests, the reference patch must pass them, and the verifier restores test files before scoring. The repo ships generic scanners, static gates, a runner contract, a synthetic runnable example, and local release/dataset builders. It does **not** ship private traces, runs, or source-project mappings.

---

从本机 agent 轨迹里挖出「AI 做错、随后被修复」的片段，做成**父提交必红、oracle 必绿、离线可复跑**的题，并走到干净实跑与本地发布包。

> 一句话：**轨迹负责提供「犯错前一刻」，修复提交负责提供判据。**

## 这是什么 / 不是什么

| 是 | 不是 |
|---|---|
| 一套可移植的挖题、打包、过闸、实跑、收集、发布工具链 | 自动挖题器——候选仍要人读会话判断 |
| 一个可跑的合成示例（`duration-cli`，stdlib 零依赖） | 一批真实题目；真实题由使用者自己的轨迹与源仓产生 |
| 公开种子/方法演示（`evaluation.rankable=false`） | 排行榜；没有私有留出集，样本也不足以排名 |
| 本地发布包与数据集生成 | 远程上传自动化；push / 公开发布仍由人执行 |

## 5 分钟跑通示例

需要：**Python 3.11+**、`git`、`bash`。示例不需要网络，也不需要 Codex。

```bash
git clone https://github.com/Joe-rq/agent-traj-bench-builder.git agent-traj-bench-builder
cd agent-traj-bench-builder

# 1) 静态闸：父红 / oracle 绿 / 改测试探针
python3 scripts/verify_meta.py examples/workspace/batch/01-duration-cli
python3 scripts/check_leaks.py examples/workspace/batch/01-duration-cli
bash scripts/selfcheck.sh --workspace examples/workspace

# 2) 扫合成会话，导出人工研判
python3 scripts/scan_claude.py --workspace examples/workspace
python3 scripts/dump_session.py examples/sessions/11111111-1111-4111-8111-111111111111.jsonl

# 3) 用 noop runner 验证实跑编排（不调模型）
BENCH_RUNNER=noop bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-noop

# 4) 收集、生成本地发布包与数据集、扫描
python3 scripts/collect_runs.py --workspace examples/workspace
python3 scripts/build_release.py --workspace examples/workspace
python3 scripts/build_dataset.py --workspace examples/workspace
python3 scripts/scan_release.py examples/workspace/release
```

完整走读见 [`skills/bench-mining/examples/minimal-task.md`](skills/bench-mining/examples/minimal-task.md)。

## 从零做一个自己的工作区

```bash
python3 scripts/init_workspace.py --dest ~/my-bench
cd ~/my-bench
# 脚本仍在本仓；在工作区里运行时，脚本会向上找 bench.toml
python3 <builder>/scripts/scan_claude.py
python3 <builder>/scripts/scan_opencode.py
python3 <builder>/scripts/scan_codex.py
```

工作区配置在 `bench.toml`（模板见 [`bench.toml.example`](bench.toml.example)）：

```toml
[scan.claude]
root = "~/.claude/projects"

[scan.opencode]
db = "~/.local/share/opencode/opencode.db"

[scan.codex]
roots = ["~/.codex/sessions", "~/.codex/archived_sessions"]

[agent]
runner = "codex"      # scripts/runners/<name>.sh
model = ""            # 空 = runner 默认
effort = "high"
timeout_seconds = 2400
```

## 七步

| 步 | 做什么 | 入口 |
|---|---|---|
| 1 建索引 | 扫 Claude / OpenCode / Codex 会话 | `scripts/scan_*.py` |
| 2 选候选 | 四维打分，回原文读 | `scripts/dump_session.py` |
| 3 切题 | `git archive` 父提交快照；修复提交做隐藏测试与 oracle | `git` |
| 4 打包 | `TASK.md` · `public/` · `private/` · `meta.json` | `skills/bench-mining/templates/` |
| 5 过闸 | 断言映射、泄漏、自检、改测试探针、指纹 | `verify_meta.py` · `check_leaks.py` · `selfcheck.sh` · `task_fingerprint.py` |
| 6 实跑 | 干净 agent；≥2 次已评分、≥1 次通过 | `run_task.sh` · `runners/` |
| 7 发布 | 收集指标、瘦身、数据集、扫描 | `collect_runs.py` · `build_release.py` · `build_dataset.py` · `scan_release.py` |

## 核心契约

- **题包**：`batch/<task>/{TASK.md, public/, private/{hidden/, oracle.patch, run_verifier.sh, setup.sh?}, meta.json}`
- **判据**：父提交红、oracle 绿；隐藏测试逐条映射到 `TASK.md`（`assertion_map`）；评分前从 pristine `public/` 还原 `verifier.test_paths`，再注入 hidden，最后核对 `verifier.expect`。
- **任务级环境**：`private/setup.sh` 只装依赖/写 `ENVIRONMENT.md`，不改产品代码与测试；`run_task.sh` 与 `selfcheck.sh` 都会核对 setup 没有改 public；失败不评分。
- **实跑**：`run_task.sh` 只做编排，runner 由 `scripts/runners/<name>.sh` 提供；Codex 是参考实现，`noop` 用于测试。参考 runner 用最小环境 + 临时输出目录，移除 `TASK_DIR`/`BENCH_ROOT`；需要 OS 级隔离时用 `container-codex`（Docker，构建 `bash docker/codex/build.sh`）。
- **收集**：自动发现 `batch/runs/*/*/run.json`，无白名单；指纹或 setup 变化即作废旧 run；每份补丁重打分复核。
- **发布**：`meta.release.keep` 决定带哪些子树；`meta.source.license` 必填；缺验证结果、结果过期、`incomplete`/`held` 默认拒绝；示例用 `allow_unvalidated=true`。公开包默认 `evaluation.rankable=false`。

## 目录

```text
scripts/            扫描、导出、指纹、meta 校验、自检、实跑、收集、发布、扫描
scripts/runners/    codex.sh（参考实现）· noop.sh（测试用）
skills/bench-mining/ 技能入口、详细流水线、模板、可跑示例走读
examples/           合成 duration-cli 源仓、合成会话、最小工作区
docs/               快速开始、配置、runner 契约、验收记录
tests/              配置、扫描、闸、端到端、发布链
.github/workflows/  CI：静态全链路，不需要 Codex 凭据
```

## 安全与合规

- **私人轨迹不进公开物**：`index/`、`batch/runs/`、`validation/`、`release/` 默认 gitignore；示例只用假 UUID、假路径、`example-model`。
- **源仓代码再分发**：题目公开的边界等于源仓代码的边界。切题前确认你有权公开 `public/`；新题必须填 `source.license`，`build_release.py` 遇到缺失或 `unknown` 直接拒绝。
- **发布扫描**：`scan_release.py` 检查本机路径（含 Windows 用户目录）、真实邮箱、疑似密钥、私有仓/内部模型名。0 命中才允许发布。
- **发布权不在 AI**：打包、验证、生成本地发布物可以自动；建公开仓、push、42plugin 发布、数据集上传必须人点头。

## 已知边界

- 不解决「自动找出第 30 道题」：候选选择仍是人 + AI 的判断。
- 公开包含 hidden 与 oracle，是**可复现种子**，不是排行榜；`evaluation.rankable=false`。
- 容器 runner 默认把 **verifier 也放进 Docker**（只挂 pristine `public`/`hidden`/`meta`/verifier + workspace，无网络，不挂 oracle/auth/runs）；宿主 `codex`/`noop` 仍是宿主 verifier，只用于可信 agent。auth 副本与网络 egress 仍是残余。
- v1 不追求 Windows 全量支持；CI 以 macOS / Linux 为主。
- 公开版从私有流水线独立分叉，存在双上游漂移；见 [`SYNC.md`](SYNC.md)。

## 文档

| 文件 | 内容 |
|---|---|
| [`docs/quickstart.md`](docs/quickstart.md) | 从 clone 到示例全绿的逐步命令 |
| [`docs/config.md`](docs/config.md) | `bench.toml` 全字段 |
| [`docs/runner-contract.md`](docs/runner-contract.md) | runner 的输入、输出、完成判定与禁区 |
| [`docs/acceptance.md`](docs/acceptance.md) | 干净房间 Level 1/2 与当前验收记录 |
| [`skills/bench-mining/reference.md`](skills/bench-mining/reference.md) | 完整方法、字段、失败模式、检查清单 |

## 许可

MIT。示例 `duration-cli` 也是 MIT。数据集的默认许可是 CC-BY-4.0（可在 `bench.toml` 改）。
