#!/usr/bin/env bash
# 任务级环境准备：只写环境说明；本题零外部依赖，不建 .venv。
set -euo pipefail
: "${WORKSPACE:?}"
cat > "$WORKSPACE/ENVIRONMENT.md" <<'EOF'
# 环境

沙箱无网络。本题只用 Python 标准库（Python 3.11+），不需要安装依赖。

运行现有测试：

```
PYTHONPATH=. python3 -m unittest discover -s tests -p 'test_duration.py' -v
```

不要修改测试文件；不要尝试联网安装依赖。
EOF
