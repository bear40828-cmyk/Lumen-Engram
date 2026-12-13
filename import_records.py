#!/usr/bin/env python3
"""Lumen Engram · 记录导入入口

    python3 import_records.py --source chatgpt <导出zip|conversations.json> [--dry-run]
    python3 import_records.py --source claude  <导出zip|conversations.json> [--dry-run]
    python3 import_records.py --source jsonl   <file.jsonl> --assistant-actor gpt
    python3 import_records.py --source md      <MEMORY.md> [--bank 名字]
    python3 import_records.py --source mem0    <mem0导出.json>

聊天记录只进 evidence，事实由 extract/distill_slice 之后整理（会话按归档文件
分组，旧聊天 occurred_at 已久、立即到点，积压量先看 dry-run 报告再决定）。
--archive-only 让聊天记录以 external 入库、distill 不碰，只作可搜存档。
别家成品记忆挂 candidate 待核（subject=import:<bank>），不冒充本人原话。
先 --dry-run 看报告，确认了再真写。重复导入幂等。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import persona  # noqa: E402
from importers import chatgpt, claude, generic  # noqa: E402
from importers.base import (Options, default_archive_dir, import_records,  # noqa: E402
                            iso_utc, open_readonly)
from store.store import DEFAULT_DB, connect, stats  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="把外部聊天记录/记忆导入 Lumen")
    ap.add_argument("--source", required=True,
                    choices=["chatgpt", "claude", "jsonl", "md", "mem0"])
    ap.add_argument("file", type=Path)
    ap.add_argument("--dry-run", action="store_true", help="只出报告，不写库不归档")
    ap.add_argument("--since", help="只导入此日期/时刻之后（含）")
    ap.add_argument("--until", help="只导入此日期/时刻之前（不含）")
    ap.add_argument("--user-only", action="store_true", help="只导入她自己的话")
    ap.add_argument("--archive-only", action="store_true",
                    help="聊天记录以 external 入库，distill 不整理")
    ap.add_argument("--assistant-actor", choices=["gpt", "claude", persona.AGENT_C],
                    help="jsonl 里 assistant 是谁（必须明说，不猜）")
    ap.add_argument("--bank", help="md 来源名（缺省用文件名）")
    ap.add_argument("--limit", type=int, help="最多处理 N 条")
    ap.add_argument("--db", type=Path, default=Path(os.environ.get("ENGRAM_DB") or DEFAULT_DB))
    ap.add_argument("--archive-dir", type=Path,
                    help="归档目录（缺省 ENGRAM_HOME/imports/<source>-<日期>-<hash8>）")
    args = ap.parse_args()

    if args.limit is not None and args.limit < 1:
        ap.error("--limit 必须为正整数")
    since, until = iso_utc(args.since), iso_utc(args.until)
    if (args.since is not None and not since) or (args.until is not None and not until):
        ap.error("日期无效，请用 YYYY-MM-DD 或 ISO 8601 时间")
    if since and until and since >= until:
        ap.error("--since 必须早于 --until")
    if args.source in ("md", "mem0") and (args.user_only or args.archive_only):
        ap.error("--user-only 和 --archive-only 只适用于聊天记录")
    if not args.file.is_file():
        print(f"文件不存在：{args.file}", file=sys.stderr)
        return 1
    try:
        if args.source == "chatgpt":
            records, adapter_stats = chatgpt.parse(args.file)
        elif args.source == "claude":
            records, adapter_stats = claude.parse(args.file)
        elif args.source == "jsonl":
            records, adapter_stats = generic.parse_jsonl(args.file, args.assistant_actor, user_only=args.user_only)
        elif args.source == "md":
            records, adapter_stats = generic.parse_markdown(args.file, args.bank)
        else:
            records, adapter_stats = generic.parse_mem0(args.file)
    except (ValueError, KeyError, zipfile.BadZipFile, NotImplementedError) as e:
        print(f"解析失败：{e}", file=sys.stderr)
        return 1

    opts = Options(
        dry_run=args.dry_run,
        since=since,
        until=until,
        user_only=args.user_only, archive_only=args.archive_only,
        limit=args.limit,
        archive_dir=args.archive_dir or default_archive_dir(args.source, args.file))

    times = sorted(r.occurred_at for r in records if r.occurred_at)
    span = f"{times[0][:10]} ~ {times[-1][:10]}" if times else "无时间戳"
    print(f"来源 {args.source}：解析 {len(records)} 条（{span}）"
          + ("，dry-run 不写库" if args.dry_run else ""))

    con = open_readonly(args.db) if args.dry_run else connect(args.db)
    try:
        tally = import_records(con, records, opts, adapter_stats)
        summary = stats(con) if not args.dry_run else None
    finally:
        if con is not None:
            con.close()
    labels = [("new", "新增证据"), ("dup", "重复跳过"), ("filtered", "过滤"),
               ("skipped_actor", "未知说话人"), ("redacted", "打码命中"),
               ("memory_new", "新增待核记忆"), ("memory_dup", "记忆重复"),
               ("archived_files", "归档文件")]
    print("  ".join(f"{label} {tally[key]}" for key, label in labels if tally.get(key))
          or "  无可导入记录")
    extra = {k: v for k, v in tally.items() if k.startswith("adapter_") and v}
    if extra:
        print("适配器：" + "  ".join(f"{k[8:]} {v}" for k, v in extra.items()))
    if not args.dry_run:
        print(f"归档目录：{opts.archive_dir}")
        s = summary
        print(f"库：证据 {s['evidence']}（已核对 {s['evidence_verified']}）"
              f"｜事实 {s['facts_by_status']}｜当下有效 {s['live']}｜钉住 {s['pinned']}")
        if tally["new"] and not args.archive_only:
            print("提示：新证据已进 distill 队列，旧聊天立即到点，"
                  "用 python -m extract.distill_slice --plan --db 指定同一库查看积压。")
    if tally["archive_dup"]:
        print(f"其中 {tally['archive_dup']} 条已纯存档，重复导入不会转入蒸馏。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, sqlite3.Error, ValueError, zipfile.BadZipFile) as exc:
        sys.exit(f"导入失败：{exc}")
    except (AttributeError, TypeError, RecursionError):
        sys.exit("导入失败，请检查导出文件的数据结构和来源类型")
