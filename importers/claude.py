#!/usr/bin/env python3
"""Claude（claude.ai）官方导出适配器

输入：导出 zip（内含 conversations.json）或 conversations.json 本身。
格式要点：会话列表，每条含 uuid / name / created_at / chat_messages[]；
消息含 uuid / sender（human|assistant）/ text 或 content[] 文本块 / created_at。
真实导出文件到手后需对着核一遍字段（按公开格式写，合成数据测试）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import persona  # noqa: E402
from common import sha256
from importers.exports import conversations, identifier
from importers.base import Record, iso_utc  # noqa: E402

SENDER_ACTOR = {"human": persona.USER, "assistant": "claude"}


def _text_of(msg: dict) -> str:
    if isinstance(msg.get("text"), str) and msg["text"].strip():
        return msg["text"].strip()
    blocks = msg.get("content") or []
    texts = [b.get("text") or "" for b in blocks
             if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(t for t in texts if t.strip()).strip()


def parse(path: Path) -> tuple[list[Record], dict]:
    stats = {"conversations": 0, "role_skipped": 0, "empty_skipped": 0}
    records: list[Record] = []
    for conv in conversations(path, "chat_messages"):
        cid = conv.get("uuid") or conv.get("id")
        if not cid:
            cid = "anon-" + sha256(json.dumps(conv, sort_keys=True, ensure_ascii=False))
        cid = identifier(cid, "")
        stats["conversations"] += 1
        if not isinstance(conv["chat_messages"], list):
            raise ValueError("chat_messages 应为列表")
        for n, msg in enumerate(conv["chat_messages"], 1):
            if not isinstance(msg, dict):
                raise ValueError("Claude 消息格式错误")
            actor = SENDER_ACTOR.get(msg.get("sender"))
            if actor is None:
                stats["role_skipped"] += 1
                continue
            text = _text_of(msg)
            if not text:
                stats["empty_skipped"] += 1
                continue
            mid = identifier(msg.get("uuid") or msg.get("id"), f"L{n}")
            records.append(Record(
                kind="message", actor=actor, text=text,
                locator=f"claude:conv:{cid}#msg:{mid}",
                occurred_at=iso_utc(msg.get("created_at")),
                archive_name=f"conv-{cid}.json",
                meta={"title": conv.get("name") or ""}))
    return records, stats
