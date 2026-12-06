# 最小可验证题：`duration-cli` 的多单位解析

这是一个**可以真跑**的合成示例。源项目在 `examples/duration-cli/`，工作区在 `examples/workspace/`；所有路径都相对本仓根目录。

## 场景

- 源项目：`duration-cli`，把 `"1h30m"` 这类时长字符串解析成秒。
- 轨迹里的错误：agent 改完解析器后，`parse_duration("1h30m")` 仍抛 `ValueError`；用户回「还是不行，1h30m 这种组合没处理」。
- 修复提交：`fix: support multi-unit durations`，只改 `duration_cli/parser.py`。

合成会话在 `examples/sessions/11111111-1111-4111-8111-111111111111.jsonl`，假 UUID、假 cwd `/workspace/duration-cli`、`example-model`，不含本机路径。

## 1. 生成源仓的两个状态

```bash
bash examples/duration-cli/make_repo.sh /tmp/duration-cli-demo
```

它会建一个临时 git 仓：`cut`（只支持单单位）与 `fix`（支持多单位），并打印只含产品代码的 oracle。实际题包里的 `private/oracle.patch` 就是这条 diff。

## 2. 题包

```
examples/workspace/batch/01-duration-cli/
  TASK.md
  public/                       # cut 快照：duration_cli/ + tests/ + LICENSE + README
  private/
    hidden/test_duration_hidden.py   # 3 个 unittest 用例
    oracle.patch                     # 只改 duration_cli/parser.py
    run_verifier.sh                  # 先还原 tests，再注入 hidden，核对 expect
    setup.sh                         # 只写 ENVIRONMENT.md
  meta.json
```

`TASK.md` 的验收标准在 23–25 行；`meta.json.assertion_map` 的三条映射分别指向这三行。

## 3. 过闸

```bash
python3 scripts/verify_meta.py examples/workspace/batch/01-duration-cli
python3 scripts/check_leaks.py examples/workspace/batch/01-duration-cli
bash scripts/selfcheck.sh --workspace examples/workspace
```

期望：

- 父提交：hidden `1 failed, 2 passed` → 红；regression `1 passed`。
- oracle：hidden `3 passed`；regression `1 passed` → 绿。
- `cheat+oracle` → 绿（测试被还原）；`cheat+broken` → 红（删测试救不了错解）。

## 4. 干净实跑（可选，需要 Codex）

```bash
bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-01
```

没有 Codex 时，用 `noop` runner 验证编排：

```bash
BENCH_RUNNER=noop bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-01
```

`noop` 不改工作区，所以 verifier 判红；`run.json.completed` 仍为 `true`，用来证明「复制 → setup → runner → verifier → run.json」这条链路通了。

## 5. 收集 / 发布

```bash
python3 scripts/collect_runs.py --workspace examples/workspace
python3 scripts/build_release.py --workspace examples/workspace
python3 scripts/build_dataset.py --workspace examples/workspace
python3 scripts/scan_release.py examples/workspace/release
```

`collect_runs.py` 会对每份 agent 补丁重打分；`build_release.py` 只带 `meta.release.keep` 指定的子树；`scan_release.py` 必须 0 命中。

## 这个例子说明了什么

- 切点在**犯错前**：题面只给修复前的工作区。
- 隐藏测试只断言**题面写明的行为**，每条都映射到 `TASK.md` 行。
- oracle 只含**产品代码**，不含测试改动。
- 父提交红、oracle 绿；评分前还原 `tests` 并核对 hidden 3 + regression 1。
- 公开包标 `evaluation.rankable=false`，不用于模型排名。
