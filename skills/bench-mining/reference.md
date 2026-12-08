# bench-mining · 详细流水线

> 这份文件给「换一台机器、换一批轨迹」的人/AI 用。命令都在工作区根目录（含 `bench.toml`）执行；
> 工作区可以不是本仓：用 `--workspace` 指向它，或把本仓的 `scripts/` 加进 PATH 后在工作区里调用。
> 下文命令里的 `scripts/` 指**本仓根目录**的 `scripts/`；工作区是独立目录时写成 `<builder>/scripts/...`。

## 1. 前提

| 需要 | 说明 |
|---|---|
| 源仓库 | 有 git 历史，且能找到「修复提交」——最好就是你自己的项目 |
| agent 会话 | Claude Code / Codex / OpenCode 等，能读到原始 JSONL 或 SQLite |
| `python3` 3.11+ | `tomllib` 与全部脚本 |
| `git` · `bash` | 切快照、跑自检 |
| Codex CLI（可选） | 干净实跑；没有就做静态题包，不能算「已实跑」 |

**不需要**：网络（除首次装依赖）、凭证、外部服务。题的硬标准就是离线可复跑。

## 2. 工作区与配置

```bash
python3 scripts/init_workspace.py --dest ~/my-bench
cd ~/my-bench
```

生成 `bench.toml`、`index/`、`candidates/`、`batch/`、`batch/runs/`、`validation/`、`release/`、`_tmp/` 与 `.gitignore`。
脚本仍在本仓；在工作区里运行时，脚本按以下顺序找 `bench.toml`：

1. `--workspace <dir>`
2. 环境变量 `BENCH_ROOT`
3. 当前目录向上查找
4. 本脚本所在仓根

配置里的相对路径都相对 `bench.toml` 所在目录解析；`~` 会展开。完整字段见第 11 节。

## 3. 建索引

```bash
python3 scripts/scan_claude.py      # ~/.claude/projects → index/claude_sessions.jsonl
python3 scripts/scan_opencode.py    # OpenCode SQLite → index/opencode_sessions.jsonl
python3 scripts/scan_codex.py       # ~/.codex/sessions → index/codex_sessions.jsonl
```

三个扫描器只读原始数据；目录从 `bench.toml` 读，可被 `--root` / `--db` / `--out` 覆盖。
没有对应会话库时打印 `skipped` 并退出 0，不阻塞其它来源。

索引每行一个会话，关键字段：

```json
{"schema":1,"source":"claude","session":"<uuid>","project_dir":"...","path":"...",
 "cwd":"...","first_ts":"...","last_ts":"...","n_user_text":33,"n_user_corrections":0,
 "n_assistant":687,"n_tool_calls":269,"tools":{...},"models":{...},
 "tokens_in":0,"tokens_out":0,"first_user":"...","last_assistant":"..."}
```

`n_user_corrections` 来自纠偏词正则（「不对 / 重来 / 还是不行 / 为什么 / wait / wrong …」）。**误报很高**，只用来排序，不用来定题。

人工研判某个会话：

```bash
python3 scripts/dump_session.py <会话.jsonl 路径>        # 用户发言 + 助手文本（截断）
python3 scripts/dump_session.py <opencode-session-id>     # OpenCode 会话
python3 scripts/dump_session.py <路径> user               # 只看用户
```

`dump_session.py` 支持 Claude / Codex JSONL 与 OpenCode SQLite。换运行时先补一个扫描器，或直接读原文。

## 4. 选候选

四维各 1–5 分，写进 `candidates/CANDIDATES.md`：

| 维度 | 问什么 |
|---|---|
| 价值 | 这个错误在真实工作里值不值得修？经济/认知收益 |
| 难度 | 模型现在会不会做错？太简单是校准题，太难是无解题 |
| 可验证 | 有没有确定性判据？隐藏测试能不能只断言题面行为？ |
| 环境 | 能不能离线自包含？依赖网络/凭证/大数据就低分 |

**硬淘汰**（直接写「不推荐」并说明）：

- 依赖外部服务或凭证（Kaggle、arXiv、模型端点）。
- 没有确定性 verifier（纯内容生成、开放审计）。
- 找不到修复提交，或修复提交与轨迹里的错误对不上。
- 需要把私人轨迹/会话 ID/对话引文带进题面。

**扩量的真实瓶颈**是「在几千个会话里判断哪一段值得成题」。自动信号只能缩小范围，最后仍要 `dump_session.py` 回原文读。先按 `n_user_corrections`、工具调用量、会话长度排序，读前 N 个；读到一个强信号就停下来切题，不要一次读一百个。

### 「犯错 + 修复提交」怎么对上

1. 轨迹里 agent 产出了错误结果（测试红、用户纠正、错误诊断）。
2. 源仓库后来有一个提交修了**同一个行为**。
3. 轨迹提供切点与情境；修复提交提供判据。
4. **两者对不上就不成题**——不要拿一个「看起来相关」的提交硬凑。

## 5. 切题

### 5.1 找修复提交

```bash
git log --oneline -- <目标文件>
git show <fix>
git diff <fix>^ <fix> -- <产品文件>
```

只取**产品代码**的改动做 oracle；测试改动另取做隐藏测试。

### 5.2 定切点

切点不一定是 `fix^`。若修复提交还夹带无关演进，切到「修复前最后一次改动目标文件」的提交：

```bash
git log -1 --format=%H <fix>^ -- <目标文件>     # 候选切点 cut
git diff <cut> <fix>^ -- <目标文件>              # 必须为空
```

目标文件在 `cut` 与 `fix^` 下必须字节相同；不同就换切点或放弃。

### 5.3 生成 public/

```bash
mkdir -p batch/<id>/public
git archive <cut> | tar -x -C batch/<id>/public
```

`public/` 里**不能有 `.git`**，也不要有构建产物、缓存、凭证。

### 5.4 写 TASK.md

只写四块，不写解法：

1. **背景**：这个仓库是做什么的，当前目录就是工作区。
2. **现象**：可观察到的失败——命令、退出码、报错原文、错误输出。
3. **验收标准**：编号列出**行为**，不是实现。「关键字参数名不得进入字段位」可以；「把正则改成 X」不行。
4. **交付**：改产品代码，不改测试；说明改了哪里、怎么验证。

验收标准必须逐条编号——`meta.json` 的 `assertion_map` 要用 `task_md_line` 指向这些行。

### 5.5 取隐藏测试

从 `fix` 的测试改动里取**断言了题面行为**的用例，放进 `private/hidden/`。

三条剔除规则：

- 依赖 `fix` 之后才有的功能/文件 → 删。
- 依赖网络、`.git`、工作区外目录、真实凭证 → 删或改成离线夹具。
- 钉内部实现（返回值形状、私有函数名、日志措辞）而题面没写 → 放宽或删。

**判据**：题面没写的，隐藏测试不许断言。宁可少一条，不要误杀等价解。

每条保留的隐藏测试都要在 `meta.json` 的 `assertion_map` 里登记：`test` 用 `文件::函数`（类内用 `文件::类::函数`），`task_md_line` 指向 `TASK.md` 的验收行，`requirement` 用一句话复述该行要求。新题必须逐条映射；`verify_meta.py` 会拒绝漏映射。

### 5.6 做 oracle

```bash
git diff <cut> <fix> -- <产品文件> > batch/<id>/private/oracle.patch
cd batch/<id>/public && git apply -p1 ../private/oracle.patch   # 必须干净应用
```

只含产品代码，不含测试、文档、无关格式化。

### 5.7 写评分器

`private/run_verifier.sh` 的契约：

- 参数：`$1` 是 workspace，缺省为 `public/`；同时读取 `../meta.json` 的 `verifier`。
- 复制 workspace 到临时目录，**先按 `verifier.test_paths` 从原 `public/` 还原测试文件与测试配置，再注入隐藏测试**；顺序反了会把 hidden 覆盖回去。不修改原 workspace。
- 跑 hidden 与 regression 后，解析摘要并与 `verifier.expect` 核对：pytest 核对 `passed`/`deselected`，unittest 核对 `ran`/`status`/`max_skips`；数量不符按失败处理。
- 输出里用 `== hidden ==` / `== regression ==` 分节；`collect_runs.py` 依赖这两个标记。
- 依赖用 `uv run --no-project --python <版本> --with <包>` 固定；不假设网络。装依赖单独判：失败 exit 3，不混进「父提交红」。
- 退出码：0 = 通过；1 = 测试失败/数量不符；2 = 用法或目录错误；3 = 环境/依赖准备失败。
- 只跑本题相关测试 + 必要的回归子集，不跑整个仓库。
- 在 `meta.json` 里登记 `cheat_path`（一条会被 agent 改写的测试文件），供 `selfcheck.sh` 做「掏空测试」探针。

零依赖 / unittest 题可直接复用 `examples/workspace/batch/01-duration-cli/private/run_verifier.sh`；模板默认 uv/pytest，按题替换。示例的 verifier 会先拒绝工作区里的软链，再还原 `test_paths`、注入 hidden、核对 `expect`。

### 5.8 任务级环境 `private/setup.sh`

取代「按题名写分支装依赖」：

- 位置：`batch/<task>/private/setup.sh`，可执行；没有就跳过。
- 调用：`cwd = 工作区副本`；环境变量 `TASK_DIR`、`WORKSPACE`、`PYTHON`、`UV`。
- 职责：装依赖、写 `.venv`、写 `ENVIRONMENT.md`；**不许改产品代码与测试，不许复制答案或隐藏测试**。
- 失败：退出非 0 → `run_task.sh` 记为 `completed=false`，本次不评分。
- `run_task.sh` 把 `setup.sh` 的 sha256 写进 `run.json`；`collect_runs.py` 拒收 setup 已变的旧 run。

### 5.9 记基线

```bash
bash private/run_verifier.sh public/    # 必须非 0（父提交红）
# 打上 oracle 后再跑              # 必须 0（oracle 绿）
```

把两次的数字写进 `meta.json` 的 `baseline`，并把期望数量写进 `verifier.expect`：`hidden` 与 `regression` 分开，pytest 用 `passed` / `deselected`，unittest 用 `ran` / `status` / `max_skips`。评分器会在每次运行时核对这组数字。

## 6. 打包

```
batch/<id>/
  TASK.md
  public/                 # git archive <cut>，无 .git
  private/
    hidden/               # 隐藏测试
    oracle.patch          # 只含产品代码
    run_verifier.sh
    setup.sh              # 可选：任务级环境
  meta.json
```

`meta.json` 必填字段（照 `templates/meta.json.tpl` 填）：

| 字段 | 内容 |
|---|---|
| `id` / `title` / `status` | 题号、标题、`packaged` / `validated` / `released` / `held` |
| `source` | 项目、`license`、`license_evidence`、session_id、时间跨度、`cut_commit`、`fix_commit`、轨迹证据 |
| `task` | 题面文件、工作区、交付物 |
| `verifier` | 命令、隐藏测试、通过判据、已知跳过、回归范围 |
| `verifier.expect` | 评分器要核对的期望数量：`hidden` / `regression`，runner 为 `pytest` 或 `unittest` |
| `verifier.test_paths` | 评分前从 `public/` 还原的测试文件/目录（相对路径，不许 `..`） |
| `verifier.cheat_path` | `selfcheck.sh` 用来模拟「掏空测试」的测试文件 |
| `assertion_map` | 每条 hidden 测试 → `TASK.md` 行 + 要求；新题必需 |
| `assertion_default` | 历史题的兜底映射；新题不要用 |
| `evaluation` | `rankable` 布尔值；公开种子必须 `false` 并写 `reason` |
| `release` | `enabled`、`keep`（相对 public 的子树）、`tags`（`category` / `difficulty`） |
| `oracle` | 补丁路径、应用命令 |
| `baseline` | 父提交结果、修复后结果、测量日期 |
| `difficulty_hypothesis` | 难度假设与理由 |
| `leakage` | 快照里为什么没有答案 |
| `risks` | 已知误杀、环境差异、跳过项 |
| `validation` | 每次实跑的 harness、结果、人工评语（发布时剥离） |
| `fingerprint` | 由脚本写入，不要手填 |

写指纹：

```bash
python3 scripts/task_fingerprint.py batch/<id> --write
```

覆盖 `TASK.md` · `public/` · `private/hidden/` · `private/oracle.patch` · `private/run_verifier.sh`，以及 `meta.json` 里驱动评分的 `verifier.expect` / `test_paths` / `cheat_path`；任何一处变了，指纹就变，旧验证记录自动作废。

## 7. 过闸

```bash
python3 scripts/verify_meta.py batch/<id>          # 断言映射 / 期望数量 / 许可 / 发布定位
python3 scripts/check_leaks.py batch/<id>          # 0 干净；1 结构性泄漏；2 参数错
bash scripts/selfcheck.sh                          # 全部题：父红 / oracle 绿 / 改测试探针
bash scripts/selfcheck.sh --task <id>              # 单题
```

`verify_meta.py` 校验：每条 hidden 测试都有 `assertion_map`；`verifier.expect` 的 runner 与字段合法；`test_paths` 在 `public/` 下存在且没有 `..`；`cheat_path` 是 `public/` 下的真实文件；`evaluation.rankable` 是布尔值且为 `false` 时有 `reason`；`source.license` 非空且不是 `unknown`；`release.keep` 路径存在，`release.tags` 含 `category` / `difficulty`。

`check_leaks.py` 判失败的结构性泄漏：`public/` 下出现 `.git`、`private/`、`hidden/`、`oracle*.patch`、`run_verifier.sh`、`__pycache__`、`.pyc`、`.pytest_cache`、`.venv`、`node_modules`、`.DS_Store`，或软链/硬链。文本里出现「隐藏测试 / 参考解 / 修复提交」只警告，不判失败。

`selfcheck.sh` 会先跑 `verify_meta.py` 和泄漏检查，再跑父提交（期望非 0）与 oracle（期望 0）；还会跑两条改测试探针：oracle + 掏空测试仍须绿（测试被还原），未修复 + 掏空测试仍须红（删测试救不了错解）。任一不符即 exit 1。

## 8. 干净实跑

```bash
bash scripts/run_task.sh <task> run-01
# 或指定 runner：BENCH_RUNNER=codex bash scripts/run_task.sh <task> run-01
```

工作区复制到临时目录，agent 看不到 `private/`。`run_task.sh` 只做编排：

1. 复制 `public/` 到临时工作区，放入 `TASK.md`；
2. 跑 `private/setup.sh`（若有），并核对它没有改产品代码/测试；
3. 算任务指纹与 `setup_sha256`；
4. 调 `scripts/runners/<name>.sh`；
5. 跑 `private/run_verifier.sh`；
6. 写 `changes.diff` 与 `run.json`。

> **读隔离边界**：参考 Codex runner 用 `env -i` 只传最小环境、移除 `TASK_DIR`/`BENCH_ROOT`，agent 输出先写临时目录再拷回；但它不承诺 OS 级读隔离（`workspace-write` 限制写，不保证读；`$CODEX_HOME/auth.json` 仍可被同用户进程读取）。需要 OS 级隔离时用 `container-codex`（Docker，只挂 workspace/out/auth 副本）；**容器 runner 默认把 verifier 也放进 Docker**（只挂 pristine `public`/`hidden`/`meta`/verifier + workspace，无网络，不挂 oracle/auth/runs），宿主 `codex`/`noop` 仍是宿主 verifier（仅可信 agent）。容器仍不隔离 auth 副本与网络。

runner 契约（`docs/runner-contract.md` 写死）：

| 项 | 约定 |
|---|---|
| 输入 | 环境变量 `TASK_DIR`、`WORKSPACE`、`RUN_DIR`、`PROMPT`、`MODEL`、`EFFORT`、`TIMEOUT_SECONDS`、`BENCH_ROOT` |
| 输出 | `RUN_DIR/agent.jsonl`、`agent.stdout`、`agent.stderr`；可选 `model.txt` |
| 完成判定 | 退出 0 仅当 agent 完整跑完一轮；非 0 一律不评分 |
| 禁区 | 不读 `private/`；不修改工作区外的路径；不联网抓题（模型端点除外） |
| 参考实现 | `codex.sh`：fresh `CODEX_HOME`、`--ignore-user-config --ignore-rules`、`web_search=disabled`、auth 副本轮换、Windows 沙箱；`container-codex.sh`：Docker 文件系统隔离 |

`run.json`（`collect_runs.py` 的唯一入口）：

```json
{
  "schema": 1,
  "task": "01-duration-cli",
  "run": "run-01",
  "package": "workspace",
  "runner": "codex",
  "model": "<实际模型>",
  "effort": "high",
  "started_at": "<ISO8601>",
  "finished_at": "<ISO8601>",
  "agent_rc": 0,
  "completed": true,
  "setup_rc": 0,
  "setup_sha256": "<sha256>",
  "fingerprint": "<sha256>",
  "verifier_rc": 0,
  "verifier_pass": true,
  "notes": ""
}
```

**失败怎么读**：

| 现象 | 含义 | 动作 |
|---|---|---|
| `agent rc≠0` | 断网/额度/超时/读 stdin 挂起 | `completed=false`，不评分；看 `agent.stderr`，换 run-id 重跑 |
| 隐藏测试红 | agent 没做对，或题太难 | 看 `verifier.log` 与 `changes.diff` |
| 隐藏测试红但解法等价 | **误杀** | 放宽断言，改指纹，重跑 |
| 回归红 | agent 弄坏了别的 | 记录，不要为此改题 |

## 9. 收集验证

```bash
python3 scripts/collect_runs.py
```

自动发现 `batch/runs/*/*/run.json`，不维护白名单：

- 只认 `completed=true` 且 `agent_rc=0` 的 run；其余跳过并写原因。
- 指纹或 `setup_sha256` 与当前题目不符的 run 被跳过。
- 每份 agent 补丁重打到 pristine `public/` 上复核；结论与实跑不一致就中止，不写 `results.json`。
- 新题至少 2 次已评分实跑、至少 1 次通过；<2 次标 `incomplete`，0 通过进 `held`。
- 写 `validation/results.json` 与 `validation/patches/`，含 `attempts` / `passes` / `pass@1` / `pass^k`。

`pass^k` 只在 `attempts >= k` 的题上计算；样本不足明确写「不足以排名」。

## 10. 发布包与数据集

```bash
python3 scripts/build_release.py      # batch/ → release/tasks/
python3 scripts/build_dataset.py      # release/tasks/ → release/dataset/tasks.jsonl
python3 scripts/scan_release.py release/
```

- `build_release.py` 只带 `meta.release.keep` 指定的子树；剥离 `source.session_id` / `session_span` / `trajectory_evidence`；把 `release.tags` 的 `category` / `difficulty` 提升为顶层；按瘦身后的 `public/` 重算指纹；缺 `source.license` 直接拒绝。
- 打包前会跑 `verify_meta.py` 与 `check_leaks.py`；`release.keep` 为空、题包有软链/硬链、或裁掉了 `verifier.test_paths` / `cheat_path` 时直接拒绝。
- 缺 `validation/results.json`、结果指纹/setup 与当前题不符、或收集结果为 `incomplete`/`held` 的题默认拒绝打包；只有示例/调试可显式设 `release.allow_unvalidated=true` 或传 `--allow-unvalidated`。`held` 另需 `--allow-held`。
- `status=held` 或 `release.enabled=false` 的题不打包。
- `build_dataset.py` 生成一行一题的 `tasks.jsonl`，字段与公开数据集对齐。
- `scan_release.py` 必须 0 命中：本机路径、真实邮箱、疑似密钥、私有仓/内部模型名。
- **不做远程上传**；推送、公开发布、数据集上传仍由人执行。

## 11. `bench.toml` 参考

```toml
[workspace]
index = "index"
candidates = "candidates"
batch = "batch"
runs = "batch/runs"
validation = "validation"
release = "release"

[scan.claude]
root = "~/.claude/projects"
since = ""

[scan.opencode]
db = "~/.local/share/opencode/opencode.db"
since = ""

[scan.codex]
roots = ["~/.codex/sessions", "~/.codex/archived_sessions"]

[agent]
runner = "codex"         # scripts/runners/<name>.sh，或 BENCH_RUNNER 指定绝对路径
model = ""               # 空 = runner 默认；实际值写入 run.json
effort = "high"
timeout_seconds = 2400

[release]
code_license = "MIT"
data_license = "CC-BY-4.0"

[release.sources]
# my-project = "~/code/my-project"
```

优先级：命令行参数 > 环境变量（`BENCH_ROOT`）> `bench.toml` > 内置默认值。仓库根没有 `bench.toml` 时，扫描器用默认值继续；`run_task` / `collect_runs` / `build_release` 明确报错，不许静默猜。

## 12. 接入自己的会话 / 换机器

1. 新工作区：`python3 scripts/init_workspace.py --dest <dir>`。
2. 改 `bench.toml` 的 `scan.*` 路径；OpenCode 的 `since` 按那台机器的会话时间窗设，不要抄别人的。
3. 源仓库 clone 到本地；切题一律 `git archive`，不要复制工作区里的 `.git`。
4. 新题写进 `batch/<id>/`，补 `private/setup.sh`；不需要改任何 Python 常量。
5. 跑第 7、8、9 节的闸；新题不要放进任何白名单（本仓没有白名单）。
6. 发布仍走第 10 节的人审。

## 13. 常见失败模式

| 失败 | 症状 | 根因 | 修法 |
|---|---|---|---|
| 误杀 | 等价解被判红 | 隐藏测试钉了内部形状 | 放宽到题面写明的行为 |
| 假红 | 父提交红，但红在装依赖 | setup 失败也算非 0 | setup 单独记 `completed=false`；先热缓存 |
| 假绿 | oracle 绿，但没测到修复 | 隐藏测试没覆盖修复行为 | 从 `fix` 的测试里补断言 |
| 假绿·改测试 | agent 把回归测试掏空，verifier 仍 rc=0 | 只认退出码，没有还原测试 | 按 `test_paths` 还原，核对 `expect`，跑 `cheat_path` 探针 |
| 指纹漏字段 | 改了期望数/还原路径，旧 run 仍被接受 | 指纹没覆盖 `meta.verifier` | 用新版 `task_fingerprint.py` 重算，重跑 |
| 泄漏 | `public/` 里有答案 | 快照混入 `.git`/`private`/补丁 | `check_leaks.py` + 重新 `git archive` |
| 不可复现 | 换机器就红 | 网络、路径、大小写 FS、随机种子 | 固定依赖、相对路径、记录跳过项 |
| 记录过期 | 旧 run 与现题对不上 | 题面/测试改了指纹没更新 | `task_fingerprint.py --write`，重跑 |
| 隐私 | 发布包含会话 ID/引文/本机路径 | `meta.json` 未剥离 | `build_release.py` + `scan_release.py` + 人审 |

## 14. 检查清单

- [ ] 修复提交存在，`cut` 与 `fix^` 下目标文件字节相同
- [ ] `public/` 来自 `git archive`，无 `.git`、无凭证、无构建产物
- [ ] `TASK.md` 只写现象与行为判据，不写解法；验收标准逐条编号
- [ ] 隐藏测试只断言题面写明的行为，且每条都有 `assertion_map`
- [ ] `verifier.expect` 的 hidden / regression 数量与基线一致
- [ ] `verifier.test_paths` 能在 `public/` 找到；评分器先还原再注入
- [ ] `verifier.cheat_path` 已登记，改测试探针通过
- [ ] `oracle.patch` 只含产品代码，能干净应用
- [ ] 父提交红、oracle 绿
- [ ] `verify_meta.py` exit 0
- [ ] `check_leaks.py` 无结构性泄漏
- [ ] 指纹已写入 `meta.json`（含 `verifier` 评分字段）
- [ ] `private/setup.sh` 只装依赖/写环境说明，不改产品代码与测试
- [ ] 新题至少 2 次已评分实跑、至少 1 次通过；`held` 为空或有解释
- [ ] `evaluation.rankable=false` 且写明原因；pass@1 / pass^k 已记录
- [ ] 发布包 `scan_release.py` 0 命中
- [ ] 人工确认许可、隐私与发布范围
