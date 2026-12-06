{
  "id": "<NN-slug>",
  "title": "<标题>",
  "status": "packaged",
  "source": {
    "project": "<源项目名>",
    "license": "<MIT / Apache-2.0 / ...；公开版必填，unknown 会被拒绝>",
    "license_evidence": "<许可证据，如 public/LICENSE>",
    "session_id": "<会话 ID（只留在内部题包，发布包会剥离）>",
    "session_span": "<起 — 止>",
    "cut_commit": "<切点提交>",
    "fix_commit": "<修复提交>",
    "fix_commit_date": "<YYYY-MM-DD>",
    "trajectory_evidence": [
      "<轨迹里的犯错证据：时间、agent 的错误结论、用户纠正>",
      "<修复提交怎么修同一处行为>"
    ]
  },
  "task": {
    "instruction": "TASK.md",
    "workspace": "public/",
    "deliverable": "<改哪里、达到什么行为>"
  },
  "verifier": {
    "command": "bash private/run_verifier.sh [workspace]",
    "hidden_test": "private/hidden/<路径>（<N> 个用例）",
    "pass_criteria": "<N> passed",
    "known_skips": [
      "<为什么跳过某条用例>"
    ],
    "regression": "<回归测试范围与条数>",
    "expect": {
      "hidden": {
        "runner": "pytest",
        "passed": 0
      },
      "regression": {
        "runner": "pytest",
        "passed": 0
      }
    },
    "test_paths": [
      "<评分前从 public/ 还原的测试文件或目录>"
    ],
    "cheat_path": "<public/ 下会被改写的测试文件>"
  },
  "assertion_map": [
    {
      "test": "<hidden_test>.py::test_<name>",
      "task_md_line": 0,
      "requirement": "<TASK.md 该行要求>"
    }
  ],
  "assertion_default": null,
  "oracle": {
    "patch": "private/oracle.patch",
    "apply": "git apply -p1 private/oracle.patch"
  },
  "baseline": {
    "prefix_result": "<父提交：x failed, y passed>",
    "fix_result": "<修复后：N passed>",
    "measured_at": "<YYYY-MM-DD>"
  },
  "difficulty_hypothesis": "<难度与理由>",
  "leakage": "public 快照中无本题修复说明。",
  "risks": [
    "<已知误杀、环境差异、跳过项>"
  ],
  "validation": {},
  "evaluation": {
    "rankable": false,
    "reason": "公开包包含 hidden 与 oracle；仅作可复现种子 / 方法演示"
  },
  "release": {
    "enabled": true,
    "allow_unvalidated": false,
    "keep": [
      "<相对 public/ 的子树>"
    ],
    "tags": {
      "category": "<分类>",
      "difficulty": "<难度>"
    }
  },
  "fingerprint": {
    "algorithm": "sha256",
    "value": "<由 scripts/task_fingerprint.py --write 写入>",
    "covers": [
      "TASK.md",
      "public/",
      "private/hidden/",
      "private/oracle.patch",
      "private/run_verifier.sh",
      "meta.json#verifier.(expect|test_paths|cheat_path)"
    ]
  }
}
