#!/usr/bin/env bash
# 任务级环境准备。由 run_task.sh 调用：cwd = 工作区副本。
# 可用环境变量：TASK_DIR / WORKSPACE / PYTHON / UV
# 职责：装依赖、写 .venv、写 ENVIRONMENT.md。
# 禁区：不改产品代码与测试，不复制答案或隐藏测试。
set -euo pipefail
: "${WORKSPACE:?}"

# 示例：创建虚拟环境并装依赖（按题修改）
# uv venv --python 3.11 "$WORKSPACE/.venv"
# uv pip install --python "$WORKSPACE/.venv/bin/python" pytest==<版本> <依赖>

cat > "$WORKSPACE/ENVIRONMENT.md" <<'EOF'
# 环境

沙箱无网络。依赖已经装好（或本题零外部依赖）。

运行测试：

```
<运行测试的命令>
```

不要修改测试文件；不要尝试联网安装依赖。
EOF
