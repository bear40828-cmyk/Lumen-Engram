#!/usr/bin/env python3
"""ChatGPT 官方导出适配器

输入：导出 zip（内含 conversations.json，新版可能是 conversations-000.json 分片）
或 conversations.json 本身。
格式要点：每个会话是 mapping 节点树（编辑/重新生成产生分支），只导入
current_node 沿 parent 回溯的活跃路径，分支消息计数跳过——近重复不进 evidence。
只取文本部件；图片/附件计数跳过。system/tool 角色跳过。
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

ROLE_ACTOR = {"user": persona.USER, "assistant": "gpt"}


def _active_path(conv: dict) -> tuple[list[dict], int]:
    """current_node → parent 链回溯，反转成时间序。返回 (消息列表, 分支跳过数)。"""
    mapping = conv["mapping"]
    if not isinstance(mapping, dict) or not all(isinstance(n, dict) for n in mapping.values()):
        raise ValueError("mapping 格式错误")
    node_id = conv.get("current_node")
    chain, seen = [], set()
    if mapping and not node_id:
        parents = {n.get("parent") for n in mapping.values()}
        leaves = set(mapping) - parents
        if len(leaves) != 1:
            raise ValueError("没有 current_node 且无法唯一确定活跃分支")
        node_id = leaves.pop()
    while node_id:
        if node_id not in mapping or node_id in seen:
            raise ValueError("会话的活跃路径断裂或包含循环")
        seen.add(node_id)
        node = mapping[node_id]
        if node.get("message"):
            msg = node["message"]
            if not isinstance(msg, dict):
                raise ValueError("会话消息格式错误")
            chain.append(dict(msg, id=msg.get("id") or node_id))
        node_id = node.get("parent")
    chain.reverse()
    total = sum(1 for n in mapping.values() if n.get("message"))
    return chain, max(0, total - len(chain))


def _text_of(message: dict) -> tuple[str, int]:
    content = message.get("content") or {}
    parts = content.get("parts") or []
    if not isinstance(parts, list):
        raise ValueError("消息 parts 应为列表")
    texts, skipped = [], 0
    for part in parts:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, dict) and part.get("content_type") == "text":
            texts.append(part.get("text") or "")
        else:
            skipped += 1  # 图片/音频/附件部件
    return "\n".join(t for t in texts if t.strip()).strip(), skipped


def parse(path: Path) -> tuple[list[Record], dict]:
    stats = {"conversations": 0, "branch_skipped": 0, "role_skipped": 0,
             "attachment_skipped": 0, "empty_skipped": 0}
    records: list[Record] = []
    for conv in conversations(path, "mapping"):
        cid = conv.get("conversation_id") or conv.get("id")
        if not cid:
            cid = "anon-" + sha256(json.dumps(conv, sort_keys=True, ensure_ascii=False))
        cid = identifier(cid, "")
        stats["conversations"] += 1
        messages, branch = _active_path(conv)
        stats["branch_skipped"] += branch
        for msg in messages:
            if ((msg.get("metadata") or {}).get("is_visually_hidden_from_conversation")
                    or msg.get("recipient") not in (None, "all")
                    or (msg.get("content") or {}).get("content_type") not in (None, "text", "multimodal_text")):
                stats["hidden_skipped"] = stats.get("hidden_skipped", 0) + 1
                continue
            role = (msg.get("author") or {}).get("role")
            actor = ROLE_ACTOR.get(role)
            if actor is None:
                stats["role_skipped"] += 1
                continue
            text, skipped = _text_of(msg)
            stats["attachment_skipped"] += skipped
            if not text:
                stats["empty_skipped"] += 1
                continue
            mid = identifier(msg["id"], "")
            records.append(Record(
                kind="message", actor=actor, text=text,
                locator=f"chatgpt:conv:{cid}#msg:{mid}",
                occurred_at=iso_utc(msg.get("create_time")),
                archive_name=f"conv-{cid}.json",
                meta={"title": conv.get("title") or ""}))
    return records, stats
