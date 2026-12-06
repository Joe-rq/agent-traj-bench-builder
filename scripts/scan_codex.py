#!/usr/bin/env python3
"""扫描 Codex 会话目录，输出与其它扫描器对齐的索引 JSONL。只读。

默认读 ~/.codex/sessions 与 ~/.codex/archived_sessions，写到工作区 index/codex_sessions.jsonl。
`.jsonl.zst` 用本机 node（>=22）或 zstd CLI 解压。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
from collections import Counter

import _config

NODE_READ = (
    "const z=require('node:zlib'),fs=require('fs');"
    "process.stdout.write(z.zstdDecompressSync(fs.readFileSync(process.argv[1])))"
)

NEG = re.compile(
    r"不对|错了|搞错|不是这样|不是这个|不是我要|重来|重新做|还是不行|又错|你确定|"
    r"为什么|怎么回事|有问题|失败了|跑偏|胡说|离谱|不满意|什么玩意|垃圾|别这样|"
    r"停|等等|wait|wrong|incorrect|redo|again|fix this|not what",
    re.I,
)
# Codex 把环境/AGENTS 指令也作为 role=user 的消息写入，按前缀排除。
INJECTED = (
    "<",
    "# AGENTS.md instructions",
    "The following is the Codex agent history",
    "## Referenced ChatGPT conversation:",
)


def decompress(path):
    """Returns the session bytes; prefers node's zstd, then the zstd CLI."""
    errors = []
    node = shutil.which("node")
    if node:
        p = subprocess.run([node, "-e", NODE_READ, path], capture_output=True)
        if p.returncode == 0:
            return p.stdout
        errors.append(p.stderr.decode("utf-8", "replace").strip())
    zstd = shutil.which("zstd")
    if zstd:
        p = subprocess.run([zstd, "-dc", path], capture_output=True)
        if p.returncode == 0:
            return p.stdout
        errors.append(p.stderr.decode("utf-8", "replace").strip())
    raise RuntimeError("; ".join(errors) or "需要 node>=22 或 zstd 才能解压 .jsonl.zst")


def read_lines(path):
    if path.endswith(".zst"):
        raw = decompress(path)
    else:
        with open(path, "rb") as f:
            raw = f.read()
    return raw.decode("utf-8", "replace").splitlines()


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and c.get("type") in ("input_text", "output_text", "text"):
                parts.append(c.get("text", ""))
        return "\n".join(parts)
    return ""


def title_map():
    p = os.path.join(os.path.expanduser("~"), ".codex", "session_index.jsonl")
    out = {}
    if not os.path.isfile(p):
        return out
    with open(p, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") and d.get("thread_name"):
                out[d["id"]] = d["thread_name"]
    return out


def scan(roots, out) -> int:
    existing = [r for r in roots if r.is_dir()]
    if not existing:
        print("codex: skipped (no session roots found)")
        return 0
    titles = title_map()
    records = []
    for root in existing:
        for dirpath, _, filenames in os.walk(root):
            for fn in filenames:
                if not (fn.endswith(".jsonl") or fn.endswith(".jsonl.zst")):
                    continue
                path = os.path.join(dirpath, fn)
                m = re.search(
                    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl",
                    fn,
                )
                rec = {
                    "schema": 1,
                    "source": "codex",
                    "session": m.group(1) if m else fn.split(".")[0],
                    "title": "",
                    "path": path,
                    "archived": "archived_sessions" in str(root),
                    "cwd": None,
                    "git_branch": None,
                    "git_commit": None,
                    "repository_url": None,
                    "version": None,
                    "originator": None,
                    "thread_source": None,
                    "first_ts": None,
                    "last_ts": None,
                    "n_lines": 0,
                    "n_user_text": 0,
                    "n_user_corrections": 0,
                    "n_assistant": 0,
                    "n_tool_calls": 0,
                    "n_compact": 0,
                    "tools": Counter(),
                    "models": Counter(),
                    "tokens_in": 0,
                    "tokens_out": 0,
                    "first_user": "",
                    "last_assistant": "",
                    "user_texts": [],
                    "correction_samples": [],
                }
                try:
                    for line in read_lines(path):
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
                        typ = d.get("type")
                        p = d.get("payload") or {}
                        ptyp = p.get("type")
                        if typ == "session_meta":
                            rec["session"] = p.get("session_id") or p.get("id") or rec["session"]
                            rec["cwd"] = rec["cwd"] or p.get("cwd")
                            rec["version"] = p.get("cli_version")
                            rec["originator"] = p.get("originator")
                            rec["thread_source"] = p.get("thread_source")
                            git = p.get("git") or {}
                            rec["git_branch"] = git.get("branch")
                            rec["git_commit"] = git.get("commit_hash")
                            rec["repository_url"] = git.get("repository_url")
                        elif typ == "turn_context":
                            rec["cwd"] = rec["cwd"] or p.get("cwd")
                            if p.get("model"):
                                rec["models"][p["model"]] += 1
                        elif typ == "event_msg":
                            if ptyp == "thread_settings_applied":
                                model = (p.get("thread_settings") or {}).get("model")
                                if model:
                                    rec["models"][model] += 1
                            elif ptyp == "token_count":
                                total = ((p.get("info") or {}).get("total_token_usage") or {})
                                rec["tokens_in"] = total.get("input_tokens", rec["tokens_in"]) or 0
                                rec["tokens_out"] = total.get("output_tokens", rec["tokens_out"]) or 0
                            elif ptyp in ("compacted", "context_compacted"):
                                rec["n_compact"] += 1
                        elif typ == "response_item":
                            if ptyp == "message" and p.get("role") == "user":
                                txt = text_of(p.get("content")).strip()
                                if not txt or txt.startswith(INJECTED):
                                    continue
                                rec["n_user_text"] += 1
                                if not rec["first_user"]:
                                    rec["first_user"] = txt[:500]
                                if NEG.search(txt):
                                    rec["n_user_corrections"] += 1
                                    if len(rec["correction_samples"]) < 12:
                                        rec["correction_samples"].append(txt[:200])
                                if len(txt) <= 300:
                                    rec["user_texts"].append(txt[:300])
                            elif ptyp == "message" and p.get("role") == "assistant":
                                rec["n_assistant"] += 1
                                t = text_of(p.get("content")).strip()
                                if t:
                                    rec["last_assistant"] = t[:400]
                            elif isinstance(ptyp, str) and ptyp.endswith("_call"):
                                rec["n_tool_calls"] += 1
                                rec["tools"][p.get("name", "?")] += 1
                except Exception as e:
                    rec["error"] = str(e)
                rec["title"] = titles.get(rec["session"], "")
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
    parser = argparse.ArgumentParser(description="扫描 Codex 会话")
    _config.add_workspace_arg(parser)
    parser.add_argument("--root", action="append", help="会话目录，可重复；缺省读 bench.toml")
    parser.add_argument("--out", help="输出 JSONL；缺省 <workspace>/index/codex_sessions.jsonl")
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=False)
    roots = [pathlib.Path(os.path.expanduser(r)) for r in args.root] if args.root else cfg.scan_roots("codex")
    out = pathlib.Path(os.path.expanduser(args.out)) if args.out else (cfg.path("index") / "codex_sessions.jsonl")
    return scan(roots, out)


if __name__ == "__main__":
    raise SystemExit(main())
