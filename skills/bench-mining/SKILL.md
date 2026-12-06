---
name: bench-mining
description: |
  从本机 agent 轨迹里挖出可验证的修复任务，做成父提交红、oracle 绿、离线可复跑的题，并走到干净实跑与本地发布包。
  Use when the user wants to mine benchmark tasks from agent sessions, turn a fix commit into a verifiable coding task, or port the bench pipeline to another machine.
  Triggers: 挖题、轨迹、benchmark、可验证任务、bench-mining、agent 评测题。
license: MIT
metadata:
  author: Joe-rq
  version: 2.0.0
  title: 轨迹挖题与 bench 发布
  description_zh: 从 agent 轨迹挖出可验证的修复任务，打包、验证并发布成 benchmark。
---

# bench-mining · 从轨迹到可发布题

> 一句话：**轨迹负责提供「犯错前一刻」，修复提交负责提供判据。**

## 什么时候用

- 手上有一批 agent 会话（Claude Code / OpenCode / Codex）和对应源仓库，想把「AI 做错、随后被修复」的片段做成题。
- 已有题包，要补干净实跑、验证记录或本地发布包。
- 换一台机器，把同一套方法应用到那边的轨迹上。

**不适用**：没有确定性 verifier 的题（纯内容生成、开放审计）、依赖外部服务/凭证的题、拿不到修复提交的片段。

## 输入 / 输出

| | 内容 |
|---|---|
| 输入 | agent 会话原文 · 源仓库（含修复提交）· Python 3.11+ · git · bash；实跑可选 Codex CLI |
| 输出 | `batch/<id>/` 题包 · `batch/runs/` 实跑记录 · `validation/results.json` · `release/` 本地发布包与数据集 |

## 七步

| 步 | 做什么 | 命令 | 验证 |
|---|---|---|---|
| 1 建索引 | 扫会话 → `index/*.jsonl` | `python3 scripts/scan_claude.py` 等 | 每条有 session / cwd / 时间 / 纠偏信号 |
| 2 选候选 | 四维打分 → `candidates/CANDIDATES.md` | `python3 scripts/dump_session.py <会话>` | 四维不过关的明确写「不推荐」 |
| 3 切题 | 父提交快照 + 修复提交的隐藏测试与 oracle | `git archive <cut>` | **父提交红、oracle 绿** |
| 4 打包 | `TASK.md` · `public/` · `private/` · `meta.json` | 见 [templates/](templates/) | 目录完整，`meta.json` 字段齐 |
| 5 过闸 | 断言映射、泄漏检查、自检、改测试探针、指纹 | `python3 scripts/verify_meta.py batch/<id>` · `bash scripts/selfcheck.sh` | 全绿 |
| 6 实跑 | 干净 agent 跑题并评分 | `bash scripts/run_task.sh <task> run-01` | ≥2 次已评分、≥1 次通过；0 通过进 `held` |
| 7 发布 | 瘦身到本地发布包、生成数据集与指标 | `collect_runs.py` → `build_release.py` → `build_dataset.py` → `scan_release.py` | `scan_release.py` 0 命中；人点头才推 |

详细命令、字段与 runner 契约见 [reference.md](reference.md)。

## 硬标准（做不到就不是题）

1. **父提交红、oracle 绿**：修复提交是判据的最高事实。
2. **切点在犯错前**：题面只给修复前的工作区，不给解法。
3. **隐藏测试只断言题面写明的行为，并逐条映射到 `TASK.md` 行（`assertion_map`）**：不钉内部实现，不误杀等价解；没有映射不开闸。
4. **离线可复跑**：不依赖网络、凭证、外部服务。
5. **public/ 无答案侧材料**：`.git`、`private/`、`hidden/`、`oracle*.patch`、`run_verifier.sh` 一律不许出现。
6. **评分前先还原测试、再校验期望数量**：按 `verifier.test_paths` 从原 `public/` 还原，跑完核对 `verifier.expect`；只认退出码会被掏空测试骗过。
7. **新题至少 2 次已评分实跑、至少 1 次通过**；0 通过进 `held`，不直接发布；题面/快照/判据一改，旧验证记录作废（指纹闸）。公开包标 `evaluation.rankable=false`，不用于模型排名。

## 六个最容易翻车的点

- **harness 不干净**：用户级 `AGENTS.md` 会漏进上下文；`--ignore-rules` 挡不住它。Codex 参考 runner 用 fresh `CODEX_HOME`，只链 `auth.json`。
- **隐藏测试钉实现**：先问题面有没有写这个行为；没写就删或放宽。
- **只认退出码**：agent 把回归测试掏空，verifier 仍 rc=0；先按 `test_paths` 还原，再对 `verifier.expect` 校验数量，并用 `cheat_path` 做一次掏空探针。
- **快照带 `.git` 或依赖**：用 `git archive`，发布前跑 `check_leaks.py`。
- **网络假设**：评分器里 `uv run --with …` 冷缓存要联网；离线机器先热缓存，或像示例一样只用 stdlib。
- **指纹过期**：改任何题面/测试/oracle 后重跑 `task_fingerprint.py --write`。

## 目录

```
skills/bench-mining/
  SKILL.md          本文件
  README.md         使用入口与文件说明
  reference.md      详细流水线、配置、runner 契约、常见失败
  templates/        TASK.md / meta.json / run_verifier.sh / setup.sh 骨架
  examples/         可跑示例的走读
```

脚本不在本目录复制：本仓 `scripts/` 是唯一执行入口；在目标工作区运行，或用 `--workspace` 指向它。
可跑示例见 `examples/workspace/batch/01-duration-cli/`。

## 边界

- **方法可带走，数据不带走**：换机器时只搬本仓；别把本机的 `index/`、`batch/runs/`、私人轨迹复制过去。
- **发布权不在 AI**：打包、验证、生成发布物可以自动；推送、公开发布、数据集上传必须人点头。
- **不承诺自动挖题**：真正的瓶颈仍是人读会话、判断哪一段值得成题；工具链把「切题后的验证」变成确定性闸门。
