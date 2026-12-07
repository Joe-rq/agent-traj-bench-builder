# 快速开始

## 0. 环境

- Python 3.11+（`tomllib`）
- `git`
- `bash`
- 可选：Codex CLI（真实干净实跑）；没有也能做静态题包与 noop 编排

示例本身**不需要网络**，也不需要任何模型凭据。

## 1. 拿到本仓

```bash
git clone https://github.com/Joe-rq/agent-traj-bench-builder.git agent-traj-bench-builder
cd agent-traj-bench-builder
```

## 2. 跑示例静态闸

```bash
python3 scripts/verify_meta.py examples/workspace/batch/01-duration-cli
python3 scripts/check_leaks.py examples/workspace/batch/01-duration-cli
bash scripts/selfcheck.sh --workspace examples/workspace
```

期望最后一行是 `✓ selfcheck 通过（1 道题）`。中间会看到：

- 父提交：hidden 红、regression 绿；
- oracle：hidden 3 passed / regression 1 passed；
- `cheat+oracle` 绿（测试被还原）；
- `cheat+broken` 红（删测试救不了错解）。

## 3. 扫合成会话

```bash
python3 scripts/scan_claude.py --workspace examples/workspace
python3 scripts/dump_session.py examples/sessions/11111111-1111-4111-8111-111111111111.jsonl
cat examples/workspace/index/claude_sessions.jsonl
```

`scan_claude.py` 会读 `examples/workspace/bench.toml` 的 `scan.claude.root`（示例指向 `../sessions`），输出到 `examples/workspace/index/`。
索引里应看到 `n_user_corrections: 1`，`correction_samples` 里有「还是不行，1h30m 这种组合没处理」。

`scan_opencode.py` / `scan_codex.py` 在示例里会打印 `skipped`，因为示例不提供那两类会话库。

## 4. 验证实跑编排（不需要模型）

```bash
BENCH_RUNNER=noop bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-noop-01
cat examples/workspace/batch/runs/01-duration-cli/run-noop-01/run.json
```

`noop` 不调用模型，也不改工作区；verifier 会判红，这是预期结果。它证明「复制 → setup → runner → verifier → run.json」链路通了。

有 Codex 且已登录时，可以跑真实 agent：

```bash
bash scripts/run_task.sh --workspace examples/workspace 01-duration-cli run-01
```

## 5. 收集 / 生成发布包 / 数据集

```bash
python3 scripts/collect_runs.py --workspace examples/workspace
python3 scripts/build_release.py --workspace examples/workspace
python3 scripts/build_dataset.py --workspace examples/workspace
python3 scripts/scan_release.py examples/workspace/release
```

`collect_runs.py` 会把每份 agent 补丁重打到 pristine `public/` 上复核；`scan_release.py` 必须 0 命中。
如果只跑过 1 次 noop，`collect_runs` 会把示例题标为 `incomplete`；示例题设了 `release.allow_unvalidated=true`，所以 `build_release` 仍能打包。真实题默认拒绝缺结果 / 过期 / `incomplete` / `held`。

## 6. 建自己的工作区

```bash
python3 scripts/init_workspace.py --dest ~/my-bench
cd ~/my-bench
```

编辑 `bench.toml` 里的 `scan.*` 路径，然后运行本仓脚本（脚本会向上找 `bench.toml`）：

```bash
python3 <builder>/scripts/scan_claude.py
python3 <builder>/scripts/scan_opencode.py
python3 <builder>/scripts/scan_codex.py
```

接下来按 [`skills/bench-mining/reference.md`](../skills/bench-mining/reference.md) 的第 4–10 节选候选、切题、过闸、实跑、发布。

如果只想用合成会话验证扫描链：

```bash
python3 scripts/init_workspace.py --dest /tmp/bench-demo --claude-root "$PWD/examples/sessions"
python3 scripts/scan_claude.py --workspace /tmp/bench-demo
cat /tmp/bench-demo/index/claude_sessions.jsonl
```

## 常见卡点

| 现象 | 处理 |
|---|---|
| `找不到 bench.toml` | 到工作区根目录运行，或加 `--workspace <dir>` |
| `需要 Python 3.11+` | 升级 Python；`tomllib` 是 3.11 起自带 |
| OpenCode / Codex 扫描 `skipped` | 正常：示例没有那两类会话库；在 `bench.toml` 配自己的路径 |
| `agent rc≠0` | 先看 `agent.stderr`；断网/额度/超时都会让这次 run 不评分 |
| verifier 红但解法等价 | 误杀；按 `reference.md` 第 13 节放宽断言后重算指纹 |
