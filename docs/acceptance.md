# 验收记录

> 这份文件记录「干净房间」验收。规则验证与判据验证可以自动；**实效验证必须由人和世界一起判**。

## Level 1 · 干净房间（人按 README 执行）

定义：新目录、无本机配置，仅按 README 的「5 分钟跑通示例」执行；静态全链路绿，记录耗时。

| 项 | 结果 |
|---|---|
| 日期 | 2026-12-06 |
| 系统 / Python | macOS 27（Darwin 27.2.0）/ Python 3.13 |
| `verify_meta.py` | 通过 |
| `check_leaks.py` | 通过 |
| `selfcheck.sh` | 通过（父红 / oracle 绿 / 两条改测试探针符合预期） |
| `scan_claude.py` | 1 条合成会话，`n_user_corrections=1` |
| `dump_session.py` | 打印 2 条用户发言与 2 条助手文本 |
| `run_task.sh` + noop | 编排走通；verifier 判红（预期）；`run.json.completed=true` |
| `collect_runs.py` | 2 次 run（noop 红 + oracle 绿）；补丁重验一致 |
| `build_release.py` | `release/tasks/01-duration-cli/` 生成；13 个文件 |
| `build_dataset.py` | 1 行 `tasks.jsonl`；字段齐全 |
| `scan_release.py` | 0 命中 |
| 单元 / 端到端测试 | 70/70 通过（容器测试在无 Docker 时 skip） |
| 仓库自扫 | `python3 scripts/scan_release.py .` 0 命中 |
| 容器 runner | 镜像构建成功（codex 0.174.0）；假 codex 端到端 run 通过（read-only / 宿主 UID / 三处挂载）；canary 确认宿主 `/secret` 不可读、`/root` 只读、UID 透传、auth 不回写、超时后无残留容器 |
| verifier 容器 | `BENCH_VERIFIER_CONTAINER=1` 时 verifier 在 Docker 内跑（只挂 pristine public/hidden/meta/verifier + workspace，无网络，不挂 oracle/auth）；父红 / oracle 绿测试通过；闭合宿主 verifier 执行 agent 代码的 P0 |
| 真实容器 Codex run | `run-container-02` **PASS**（agent 容器 + 宿主 verifier，约 61 秒）；`run-container-03` **PASS**（agent + verifier 都在容器内；collect 补丁重验也走容器 verifier；约 61 秒）。`run.json.model` 为 `codex-container-default`（需在 `bench.toml` 设 `model` 才记实际模型名） |
| 路径穿越 / 软硬链 | `test_paths`、`cheat_path`、`release.keep` 的 `..`/Windows 路径/软链/硬链均被闸拒绝；静态闸失败时 selfcheck 不再执行动态探针；agent 运行后新增软链会让 verifier 拒绝评分 |
| setup 完整性 | setup 在自检/实跑/补丁重验中按同一顺序运行；若改动 public 产品代码或测试则判失败 |
| 发布闸 | 缺 results、记录不能同时匹配当前指纹+setup、有效次数 <2、通过 <1、`held` 默认拒绝；示例用 `allow_unvalidated=true` |
| 发布包自检 | 裁剪后的题包在 staging 中跑完整 `selfcheck`；裁掉产品代码会失败；全量构建 staging + 原子替换，失败保留旧包 |
| `bench.toml` 路径搬移 | `index` / `batch` / `runs` / `validation` / `release` 改到 `alt/` 后，`verify_meta` / `selfcheck` / `run_task` / `collect_runs` / `build_release` / `build_dataset` / `scan_release` 全过 |
| 真实 Codex agent run | 2026-12-06 尝试；Codex 实跑端点持续 `Reconnecting... waiting for network`（Responses WebSocket），15 分钟外层超时，未评分。Codex 评审端点正常；待网络恢复重跑 |
| 耗时 | < 1 分钟（不含 clone） |

**说明**：示例的两次 run 分别是 `noop`（不改工作区，红）与 `oracle`（打参考解，绿），用于验证编排与收集链，不是模型评测。`metrics` 里的 `model` 是 `noop, oracle-runner`，不应当作能力数据引用。

## Level 2 · 陌生 agent 复现

定义：新上下文 agent 只拿本仓 + 合成会话 + 合成源仓，按 README 独立做出同结构题包（本次用合成 `slugify-cli`），通过静态闸；记录模型、耗时、卡点与误判。

| 项 | 结果 |
|---|---|
| 日期 | 2026-12-07 |
| 模型 / harness | DeepSeek V4.1 Flash（opencode 网关）· fresh Claude Code subagent |
| 输入 | 公开仓 clone（`085153d`）+ 合成 `slugify-cli` cut/fix + 合成 Claude 会话（本地验收夹具，未入库） |
| 耗时 | 约 5–6 分钟（含读文档、切题、返工） |
| 结果 | `verify_meta` / `check_leaks` / `selfcheck` 全 rc=0；hidden 3 + regression 1；父提交 1 passed / 2 failed，oracle 3 passed / 1 passed；`public/` 与 `git archive cut` 逐字节一致；指纹已写入 |
| 卡点 | ① `examples/duration-cli/make_repo.sh` 传相对 DEST 会失效（已修为先转绝对路径）；② 源快照可能带入 `__pycache__`/`.pyc`（`make_repo.sh` 已清理，`check_leaks.py` 已把缓存列为结构性泄漏）；③ 模板默认 uv/pytest，unittest 题应复用示例 verifier（已在模板/reference 注明） |
| 误判 | 验收说明写 hidden 3 + regression 1，而 fixture 的 fix 测试共 4 条；正确解读是「3 条新增行为做 hidden，cut 自带的 1 条做 regression」，与示例模式一致 |
| 结论 | **公开仓足以让陌生 agent 独立复现**；上述两个真实坑已在仓内修复。 |

**说明**：本次 Level 2 用 `slugify-cli` 而非 `duration-cli`，避免 agent 直接复制仓内示例答案；题包结构与 `examples/workspace/batch/01-duration-cli` 一致。

## 发布前人工确认

- [x] 许可证：代码 MIT；示例 MIT；数据集 CC-BY-4.0
- [x] 隐私：无真实会话 ID、引文、本机路径、真实邮箱
- [x] 源仓许可：示例 `source.license=MIT`；真实题逐题确认
- [x] `scan_release.py` 0 命中
- [x] 公开仓首次 push 前人点头
