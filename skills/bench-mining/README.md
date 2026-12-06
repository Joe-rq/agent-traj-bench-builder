# bench-mining

从 agent 轨迹里挖出可验证的修复任务，做成 benchmark。核心判据是**父提交必红、oracle 必绿**——轨迹提供「犯错前一刻」，源仓库的修复提交提供判据。评分侧再加三道闸：隐藏测试逐条映射到 `TASK.md`（`assertion_map`）、评分前还原测试并核对期望数量（`verifier.expect` / `test_paths`）、公开包标 `evaluation.rankable=false` 并报告 pass^k。

## 怎么用

1. 读 [SKILL.md](SKILL.md)——七步流水线、硬标准、最容易翻车的点。
2. 要动手时读 [reference.md](reference.md)——每步的命令、`meta.json` 字段、`bench.toml` 配置、runner 契约。
3. 从 [templates/](templates/) 复制题面、`meta.json`、评分器与 `setup.sh` 骨架。
4. 跑一遍可执行示例：`examples/workspace/batch/01-duration-cli/`（见 [examples/minimal-task.md](examples/minimal-task.md)）。

## 适用

- 有一批 agent 会话和对应源仓库，想把「AI 做错、随后被修复」的片段做成题。
- 已有题包，要补干净实跑、验证记录或本地发布包。
- 换一台机器，把同一套方法应用到那边的轨迹上。

**不适用**：没有确定性 verifier 的题、依赖外部服务/凭证的题、拿不到修复提交的片段。

## 边界

- 方法可带走，数据不带走。换机器只搬本仓，不搬 `index/`、`batch/runs/`、私人轨迹。
- 打包、验证、生成发布物可以自动；推送、公开发布、数据集上传必须人点头。

## 文件

| 路径 | 内容 |
|---|---|
| `SKILL.md` | 技能入口：七步、硬标准、坑 |
| `reference.md` | 详细流水线、配置、runner 契约、移植说明 |
| `templates/` | `TASK.md` / `meta.json` / `run_verifier.sh` / `setup.sh` 模板 |
| `examples/` | 可跑示例的走读 |

脚本不在本目录复制：本仓根目录的 `scripts/` 是唯一执行入口。
