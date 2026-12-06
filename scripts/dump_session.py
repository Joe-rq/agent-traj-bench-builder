#!/usr/bin/env python3
"""打印一个会话的用户发言与助手文本（截断），用于人工研判失败点。

支持 Claude Code / Codex 的 JSONL，以及 OpenCode 的 SQLite（传 session id）。

用法:
  python3 scripts/dump_session.py <会话.jsonl> [user|all]
  python3 scripts/dump_session.py <opencode-session-id> [user|all]
"""
from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import sys

import _config
from scan_codex import INJECTED, read_lines


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            c.get("text", "") for c in content
            if isinstance(c, dict) and c.get("type") in ("text", "input_text", "output_text")
        )
    return ""


def is_codex(lines):
    for line in lines:
        try:
            return json.loads(line).get("type") in ("session_meta", "turn_context", "response_item")
        except Exception:
            continue
    return False


def dump_codex(lines, mode):
    for line in lines:
        try:
            d = json.loads(line)
        except Exception:
            continue
        p = d.get("payload") or {}
        ts = (d.get("timestamp") or "")[11:19]
        if d.get("type") != "response_item":
            continue
        ptyp = p.get("type")
        if ptyp == "message" and p.get("role") == "user":
            txt = text_of(p.get("content")).strip()
            if not txt or txt.startswith(INJECTED):
                continue
            print(f"\n[{ts}] USER: {txt[:1200]}")
        elif ptyp == "message" and p.get("role") == "assistant":
            if mode == "user":
                continue
            txt = text_of(p.get("content")).strip()
            if txt:
                print(f"[{ts}] AI: {txt[:500]}")
        elif isinstance(ptyp, str) and ptyp.endswith("_call"):
            if mode == "user":
                continue
            print(f"[{ts}]   tools: {p.get('name', '?')}")


def dump_claude(lines, mode):
    for line in lines:
        try:
            d = json.loads(line)
        except Exception:
            continue
        typ = d.get("type")
        msg = d.get("message") or {}
        ts = (d.get("timestamp") or "")[11:19]
        content = msg.get("content")
        if typ == "user":
            txt = text_of(content).strip()
            if not txt:
                continue
            if txt.startswith("<") and ("command-name" in txt[:80] or "system-reminder" in txt[:80]):
                continue
            print(f"\n[{ts}] USER: {txt[:1200]}")
        elif typ == "assistant":
            texts = []
            tools = []
            if isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("type") == "text":
                        texts.append(c.get("text", ""))
                    elif isinstance(c, dict) and c.get("type") == "tool_use":
                        tools.append(c.get("name", "?"))
            if mode == "user":
                continue
            txt = "\n".join(texts).strip()
            if txt:
                print(f"[{ts}] AI: {txt[:500]}")
            if tools:
                print(f"[{ts}]   tools: {', '.join(tools)}")


def dump_opencode(session_id: str, mode: str) -> int:
    cfg = _config.load(require=True)
    db = cfg.scan_path("opencode", "db")
    if db is None or not db.is_file():
        print(f"找不到 OpenCode 会话库: {db}", file=sys.stderr)
        return 2
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}

    title = ""
    for tbl in ("session_v2", "session"):
        if tbl not in tables:
            continue
        try:
            row = con.execute(f"select title from {tbl} where id=?", (session_id,)).fetchone()
        except sqlite3.Error:
            continue
        if row and row[0]:
            title = row[0]
            break
    if title:
        print(f"# {title}")

    printed = False
    if "session_message" in tables:
        rows = con.execute(
            "select type, data from session_message where session_id=? order by seq",
            (session_id,),
        )
        for typ, data in rows:
            try:
                d = json.loads(data)
            except Exception:
                continue
            if typ == "user":
                txt = (d.get("text") or "").strip()
                if txt:
                    printed = True
                    print(f"\nUSER: {txt[:1200]}")
            elif typ == "assistant" and mode != "user":
                content = d.get("content") or []
                texts, tools = [], []
                for c in content:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "text":
                        texts.append(c.get("text", ""))
                    elif c.get("type") == "tool":
                        tools.append(c.get("tool") or c.get("name") or "?")
                txt = "\n".join(texts).strip()
                if txt:
                    printed = True
                    print(f"AI: {txt[:500]}")
                if tools:
                    print(f"  tools: {', '.join(tools)}")

    if not printed and {"message", "part"} <= tables:
        rows = con.execute(
            """
            select json_extract(m.data,'$.role'), json_extract(p.data,'$.type'), p.data
            from message m join part p on p.message_id=m.id
            where m.session_id=?
            order by m.time_created, p.time_created
            """,
            (session_id,),
        )
        for role, ptype, data in rows:
            try:
                d = json.loads(data)
            except Exception:
                continue
            if role == "user" and ptype == "text":
                txt = (d.get("text") or "").strip()
                if txt:
                    printed = True
                    print(f"\nUSER: {txt[:1200]}")
            elif role == "assistant" and mode != "user":
                if ptype == "text" and (d.get("text") or "").strip():
                    printed = True
                    print(f"AI: {(d.get('text') or '').strip()[:500]}")
                elif ptype == "tool":
                    print(f"  tools: {d.get('tool') or d.get('name') or '?'}")

    if not printed:
        print(f"session not found or empty: {session_id}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("用法: dump_session.py <会话.jsonl | opencode-session-id> [user|all]", file=sys.stderr)
        return 2
    target = argv[0]
    mode = argv[1] if len(argv) > 1 else "all"
    path = pathlib.Path(os.path.expanduser(target))
    if path.is_file():
        lines = read_lines(str(path))
        (dump_codex if is_codex(lines) else dump_claude)(lines, mode)
        return 0
    return dump_opencode(target, mode)


if __name__ == "__main__":
    raise SystemExit(main())
