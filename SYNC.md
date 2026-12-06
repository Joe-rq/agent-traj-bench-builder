# SYNC —— 与私有工作区的分叉记录

本仓是 `bench-mining` 方法的公开实现，v1 从私有工作区独立分叉，不反向修改已验证的私有流水线。

## 分叉点

- 私有工作区：`skills/bench-mining` v1.1.0（2026-12-06，十道题已验证）。
- 公开仓：2026-12-06 从零搭建，方法一致，实现按公开需求重写。

## 有意差异

| 项 | 私有工作区 | 公开仓 |
|---|---|---|
| 配置 | 脚本常量 | `bench.toml` + `_config.py` |
| 实跑 | `run_task.sh` 内按题名分支装依赖 | `private/setup.sh` 任务级契约 |
| runner | Codex 写死在脚本里 | `scripts/runners/<name>.sh` 契约；Codex 参考实现 + noop |
| 运行记录 | `agent.jsonl` + 指纹 | 增加 `run.json`，收集器自动发现 |
| 收集 | `collect_validation.py` 维护 `RUNS` 白名单 | `collect_runs.py` 自动发现全部 `run.json` |
| 发布映射 | `make_release.py` 的 `KEEP`/`TAGS` | 题目自己的 `meta.release` |
| 源仓许可 | 脚本内映射 | `meta.source.license` 必填 |
| 示例 | 文档示例 | 合成 `duration-cli` 可跑题 |
| 发布目标 | 同级 `../agent-traj-bench` | 工作区内 `release/`，不做远程上传 |

## 同步纪律

- 公开仓的修复不自动回灌私有工作区；私有侧的修复也不自动过来。
- 每次公开版发布前，跑一次干净房间（见 `docs/acceptance.md`）。
- 方法级改动（七步、硬标准、判据）两边都要改时，先改私有工作区并验证，再按本表移植；不要直接复制脚本。
