#!/usr/bin/env python3
"""扫描 OpenCode SQLite 会话库，输出统一索引 JSONL。只读。

默认读 ~/.local/share/opencode/opencode.db，写到工作区 index/opencode_sessions.jsonl。
db 留空或文件不存在时跳过。
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sqlite3
from collections import Counter
from datetime import datetime, timezone

import _config

NEG = re.compile(
    r"不对|错了|搞错|不是这样|不是这个|不是我要|重来|重新做|还是不行|又错|你确定|"
    r"为什么|怎么回事|有问题|失败了|跑偏|胡说|离谱|不满意|什么玩意|垃圾|别这样|"
    r"停|等等|wait|wrong|incorrect|redo|again|not what",
    re.I,
)


def since_ms(value) -> int:
    if value in (None, ""):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        pass
    dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def scan(db: pathlib.Path | None, out: pathlib.Path, since="") -> int:
    if db is None or not str(db):
        print("opencode: skipped (db 未配置)")
        return 0
    if not db.is_file():
        print(f"opencode: skipped (db not found: {db})")
        return 0
    cut = since_ms(since)
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    tables = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    rows = {}

    for tbl in [t for t in ("session", "session_v2") if t in tables]:
        cols = {r[1] for r in con.execute(f"pragma table_info({tbl})")}
        sel = ["id", "title", "directory", "time_created", "time_updated"]
        for c in ("tokens_input", "tokens_output", "cost", "model"):
            sel.append(c if c in cols else f"null as {c}")
        for r in con.execute(
            f"select {','.join(sel)} from {tbl} where time_created>?",
            (cut,),
        ):
            sid, title, d, tc, tu, ti, to, cost, model = r
            rows[sid] = {
                "schema": 1,
                "source": "opencode",
                "table": tbl,
                "session": sid,
                "title": title or "",
                "cwd": d or "",
                "created": tc,
                "updated": tu,
                "tokens_in": ti or 0,
                "tokens_out": to or 0,
                "cost": cost or 0,
                "model": model or "",
                "n_user": 0,
                "n_assistant": 0,
                "n_tool": 0,
                "n_corrections": 0,
                "first_user": "",
                "user_texts": [],
                "correction_samples": [],
                "last_assistant": "",
            }

    if {"message", "part"} <= tables:
        q = """
        select m.session_id, p.data
        from message m join part p on p.message_id=m.id
        where json_extract(m.data,'$.role')='user' and json_extract(p.data,'$.type')='text'
        order by m.session_id, m.time_created, p.time_created
        """
        for sid, data in con.execute(q):
            rec = rows.get(sid)
            if not rec:
                continue
            try:
                txt = (json.loads(data).get("text") or "").strip()
            except Exception:
                continue
            if not txt or txt.startswith("<"):
                continue
            rec["n_user"] += 1
            if not rec["first_user"]:
                rec["first_user"] = txt[:500]
            if len(txt) <= 300:
                rec["user_texts"].append(txt[:300])
                if NEG.search(txt):
                    rec["n_corrections"] += 1
                    if len(rec["correction_samples"]) < 10:
                        rec["correction_samples"].append(txt[:200])

        for sid, n in con.execute(
            "select m.session_id, count(*) from message m join part p on p.message_id=m.id where json_extract(p.data,'$.type')='tool' group by m.session_id"
        ):
            if sid in rows:
                rows[sid]["n_tool"] = n
        for sid, n in con.execute(
            "select session_id,count(*) from message where json_extract(data,'$.role')='assistant' group by session_id"
        ):
            if sid in rows:
                rows[sid]["n_assistant"] = n

    if "session_message" in tables:
        for sid, data in con.execute(
            "select session_id,data from session_message where type='user' order by session_id,seq"
        ):
            rec = rows.get(sid)
            if not rec:
                continue
            try:
                txt = (json.loads(data).get("text") or "").strip()
            except Exception:
                continue
            if not txt or txt.startswith("<"):
                continue
            rec["n_user"] += 1
            if not rec["first_user"]:
                rec["first_user"] = txt[:500]
            if len(txt) <= 300:
                rec["user_texts"].append(txt[:300])
                if NEG.search(txt):
                    rec["n_corrections"] += 1
                    if len(rec["correction_samples"]) < 10:
                        rec["correction_samples"].append(txt[:200])

        for sid, n in con.execute(
            "select sm.session_id, count(*) from session_message sm, json_each(json_extract(sm.data,'$.content')) j "
            "where sm.type='assistant' and json_extract(j.value,'$.type')='tool' group by sm.session_id"
        ):
            if sid in rows:
                rows[sid]["n_tool"] = n
        for sid, n in con.execute(
            "select session_id,count(*) from session_message where type='assistant' group by session_id"
        ):
            if sid in rows:
                rows[sid]["n_assistant"] = n

    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in rows.values():
            r["user_texts"] = r["user_texts"][-30:]
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("sessions", len(rows), "->", out)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="扫描 OpenCode SQLite 会话库")
    _config.add_workspace_arg(parser)
    parser.add_argument("--db", help="SQLite 路径；缺省读 bench.toml 的 scan.opencode.db")
    parser.add_argument("--out", help="输出 JSONL；缺省 <workspace>/index/opencode_sessions.jsonl")
    parser.add_argument("--since", help="只保留创建时间不早于该值的会话（ISO 日期或毫秒时间戳）")
    args = parser.parse_args(argv)
    cfg = _config.load(args.workspace, require=False)
    db = pathlib.Path(os.path.expanduser(args.db)) if args.db else cfg.scan_path("opencode", "db")
    out = pathlib.Path(os.path.expanduser(args.out)) if args.out else (cfg.path("index") / "opencode_sessions.jsonl")
    since = args.since if args.since is not None else (cfg.get("scan.opencode.since", "") or "")
    return scan(db, out, since)


if __name__ == "__main__":
    raise SystemExit(main())
