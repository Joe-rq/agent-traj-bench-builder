#!/usr/bin/env python3
"""扫描 Claude Code 会话目录，输出统一索引 JSONL。只读，不修改原始数据。

默认读 ~/.claude/projects，写到工作区 index/claude_sessions.jsonl。
可用 --root / --out 覆盖；工作区由 --workspace、BENCH_ROOT 或当前目录的 bench.toml 决定。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
from collections import Counter

import _config

NEG = re.compile(
    r"不对|错了|搞错|不是这样|不是这个|不是我要|重来|重新做|还是不行|又错|你确定|"
    r"为什么|怎么回事|有问题|失败了|跑偏|胡说|离谱|不满意|什么玩意|垃圾|别这样|"
    r"停|等等|wait|wrong|incorrect|redo|again|fix this|not what",
    re.I,
)


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                parts.append(c.get("text", ""))
            elif isinstance(c, dict) and c.get("type") == "tool_result":
                return ""  # 工具结果不算用户发言
        return "\n".join(parts)
    return ""


def scan(root, out, since=""):
    if not root.is_dir():
        print(f"claude: skipped (root not found: {root})")
        return 0
    records = []
    for dirpath, dirnames, filenames in os.walk(root):
        if "/subagents" in dirpath.replace("\\", "/"):
            continue
        for fn in filenames:
            if not fn.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, fn)
            rec = {
                "schema": 1,
                "source": "claude",
                "session": fn[:-6],
                "project_dir": os.path.basename(dirpath),
                "path": path,
                "cwd": None,
                "git_branch": None,
                "version": None,
                "first_ts": None,
                "last_ts": None,
                "n_lines": 0,
                "n_user_text": 0,
                "n_user_corrections": 0,
                "n_assistant": 0,
                "n_tool_calls": 0,
                "tools": Counter(),
                "models": Counter(),
                "tokens_in": 0,
                "tokens_out": 0,
                "first_user": "",
                "last_assistant": "",
                "user_texts": [],
                "correction_samples": [],
                "n_compact": 0,
                "n_sidechain": 0,
            }
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        rec["n_lines"] += 1
                        try:
                            d = json.loads(line)
                        except Exception:
                            continue
                        ts = d.get("timestamp")
                        if ts:
                            if rec["first_ts"] is None or ts < rec["first_ts"]:
                                rec["first_ts"] = ts
                            if rec["last_ts"] is None or ts > rec["last_ts"]:
                                rec["last_ts"] = ts
                        if d.get("cwd") and not rec["cwd"]:
                            rec["cwd"] = d["cwd"]
                        if d.get("gitBranch"):
                            rec["git_branch"] = d["gitBranch"]
                        if d.get("version"):
                            rec["version"] = d["version"]
                        if d.get("isSidechain"):
                            rec["n_sidechain"] += 1
                        if d.get("isCompactSummary") or d.get("type") == "summary":
                            rec["n_compact"] += 1
                        typ = d.get("type")
                        msg = d.get("message") or {}
                        if typ == "user":
                            txt = text_of(msg.get("content")).strip()
                            if not txt:
                                continue
                            if txt.startswith("<command-name>") or txt.startswith("<local-command"):
                                continue
                            if txt.startswith("Caveat:") or txt.startswith("<system-reminder>"):
                                continue
                            rec["n_user_text"] += 1
                            if not rec["first_user"]:
                                rec["first_user"] = txt[:500]
                            if len(txt) <= 300:
                                rec["user_texts"].append(txt[:300])
                                if NEG.search(txt):
                                    rec["n_user_corrections"] += 1
                                    if len(rec["correction_samples"]) < 12:
                                        rec["correction_samples"].append(txt[:200])
                        elif typ == "assistant":
                            rec["n_assistant"] += 1
                            m = msg.get("model")
                            if m:
                                rec["models"][m] += 1
                            usage = msg.get("usage") or {}
                            rec["tokens_in"] += usage.get("input_tokens", 0) or 0
                            rec["tokens_out"] += usage.get("output_tokens", 0) or 0
                            content = msg.get("content")
                            if isinstance(content, list):
                                for c in content:
                                    if isinstance(c, dict) and c.get("type") == "tool_use":
                                        rec["n_tool_calls"] += 1
                                        rec["tools"][c.get("name", "?")] += 1
                                    elif isinstance(c, dict) and c.get("type") == "text":
                                        t = (c.get("text") or "").strip()
                                        if t:
                                            rec["last_assistant"] = t[:400]
            except Exception as e:
                rec["error"] = str(e)
            if since and rec.get("last_ts") and rec["last_ts"] < since:
                continue
            rec["tools"] = dict(rec["tools"].most_common(8))
            rec["models"] = dict(rec["models"])
            rec["user_texts"] = rec["user_texts"][-30:]
            records.append(rec)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"sessions={len(records)} -> {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描 Claude Code 会话")
    _config.add_workspace_arg(parser)
    parser.add_argument("--root", help="会话目录；缺省读 bench.toml 的 scan.claude.root")
    parser.add_argument("--out", help="输出 JSONL；缺省 <workspace>/index/claude_sessions.jsonl")
    parser.add_argument("--since", help="只保留最后时间不早于该值的会话")
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=False)
    root = (
        pathlib.Path(os.path.expanduser(args.root))
        if args.root
        else (cfg.scan_path("claude", "root") or pathlib.Path(os.path.expanduser("~/.claude/projects")))
    )
    out = (
        pathlib.Path(os.path.expanduser(args.out))
        if args.out
        else (cfg.path("index") / "claude_sessions.jsonl")
    )
    since = args.since if args.since is not None else (cfg.get("scan.claude.since", "") or "")
    return scan(root, out, since)


if __name__ == "__main__":
    raise SystemExit(main())
