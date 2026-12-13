#!/usr/bin/env python3
"""通用格式适配器：jsonl 聊天 / markdown 记忆 / mem0 导出

jsonl：每行 {"role": "user|assistant|system", "content": "...",
              "timestamp": epoch或ISO, "id": ..., "conversation_id": ...}
       assistant 是谁必须由调用方用 --assistant-actor 明说（gpt/claude/agent_c），
       认不出就不猜——与 speakers.py 同一规矩。
md：   MEMORY.md 一类成品记忆，列表项与段落各成一条 memory 记录。
mem0： JSON 列表或 {"results": [...]}，每条 {id, memory, created_at}。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import persona  # noqa: E402
from importers.exports import identifier
from importers.base import Record, iso_utc  # noqa: E402


def parse_jsonl(path: Path, assistant_actor: str | None, *, user_only=False) -> tuple[list[Record], dict]:
    stats = {"lines": 0, "role_skipped": 0, "bad_lines": 0}
    records: list[Record] = []
    with path.open(encoding="utf-8-sig") as stream:
        return _json_lines(stream, path, assistant_actor, records, stats, user_only)


def _json_lines(stream, path, assistant_actor, records, stats, user_only):
    for n, line in enumerate(stream, 1):
        if not line.strip():
            continue
        stats["lines"] += 1
        try:
            obj = json.loads(line)
        except ValueError:
            stats["bad_lines"] += 1
            continue
        if not isinstance(obj, dict) or not isinstance(obj.get("content"), str):
            stats["bad_lines"] += 1
            continue
        role = obj.get("role")
        if role == "user":
            actor = persona.USER
        elif role == "assistant":
            if user_only:
                stats["role_skipped"] += 1
                continue
            if assistant_actor not in ("gpt", "claude", persona.AGENT_C):
                raise ValueError("jsonl 里有 assistant 消息，必须用 --assistant-actor "
                                 "明说它是谁（gpt/claude/agent_c），不猜")
            actor = assistant_actor
        else:
            stats["role_skipped"] += 1
            continue
        cid = identifier(obj.get("conversation_id") or path.stem, "chat")
        mid = identifier(obj.get("id"), f"L{n}")
        rec = Record(
            kind="message", actor=actor, text=str(obj.get("content") or ""),
            locator=f"jsonl:conv:{cid}#msg:{mid}",
            occurred_at=iso_utc(obj.get("timestamp", obj.get("created_at"))),
            archive_name=f"conv-{cid}.jsonl")
        records.append(rec)
    return records, stats


_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_HEADING = re.compile(r"^\s*#{1,6}\s+")


def parse_markdown(path: Path, bank: str | None) -> tuple[list[Record], dict]:
    bank = identifier(bank or path.stem, "markdown")
    stats = {"items": 0}
    records: list[Record] = []
    raw = path.read_text(encoding="utf-8-sig")
    items: list[str] = []
    para: list[str] = []

    def flush_para():
        if para:
            items.append(" ".join(para).strip())
            para.clear()

    for line in raw.splitlines():
        if _HEADING.match(line) or not line.strip():
            flush_para()
            continue
        m = _BULLET.match(line)
        if m:
            flush_para()
            items.append(m.group(1).strip())
        else:
            para.append(line.strip())
    flush_para()

    for i, text in enumerate([t for t in items if t], 1):
        stats["items"] += 1
        records.append(Record(
            kind="memory", actor="system", text=text, bank=bank,
            locator=f"md:{bank}:{i}",
            archive_name=path.name))
    return records, stats


def parse_mem0(path: Path) -> tuple[list[Record], dict]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = data.get("results") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("mem0 导出应为 JSON 列表或 {\"results\": [...]}")
    stats = {"items": 0, "empty_skipped": 0}
    records: list[Record] = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not isinstance(row.get("memory", ""), str):
            raise ValueError(f"mem0 第 {i} 项格式不正确")
        text = row.get("memory", "").strip()
        if not text:
            stats["empty_skipped"] += 1
            continue
        stats["items"] += 1
        mid = identifier(row.get("id"), str(i))
        records.append(Record(
            kind="memory", actor="system", text=text, bank="mem0",
            locator=f"mem0:{mid}",
            occurred_at=iso_utc(row.get("created_at") or row.get("updated_at")),
            archive_name=path.name))
    return records, stats
