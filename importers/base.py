#!/usr/bin/env python3
"""Lumen Engram · 记录导入入口 —— 核心

定位：导入只是又一条采集路径，不是新管线。
  · 原始聊天记录（ChatGPT / Claude 导出）只进 evidence，事实抽取继续走
    extract/distill_slice。绕过 distill 直接写 facts 等于给外部数据开后门，
    门控与防回声全被跳过——不做。
  · 别家记忆库的成品记忆（mem0 / MEMORY.md 等）是二手结论、没有原话证据：
    evidence 存一条 source_kind='external'、source_actor='system' 的原文，
    上面挂一条 status='candidate' 的 fact，subject 用 import:<bank> 命名空间、
    confidence 封顶、tier=secondary。召回钩子本来就会把 candidate 标「待核」。
    不把 actor 伪造成 user（那是回声），也不绕 store.promote 的防回声兜底；
    从 import 命名空间晋升进 subject=user 需要她确认，属后续流程，本版未启用。

适配器（importers/*.py）只做一件事：把外部格式解析成 Record 流。
本模块负责：过滤、去重预检、归档已选的打码文本、写 evidence / candidate、报告计数。
幂等靠 evidence 的 UNIQUE(source_locator, content_sha256)，重复导入天然安全。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import persona  # noqa: E402
import redact  # noqa: E402
from common import sha256  # noqa: E402
from store.store import add_evidence, promote, record_tier, now  # noqa: E402

# 别家成品记忆的 confidence 上限：二手结论不许比本人原话更可信。
IMPORT_CONFIDENCE_CAP = 0.4


@dataclass
class Record:
    kind: str                      # 'message' | 'memory'
    actor: str                     # persona.USER / 'gpt' / 'claude' / 'system'
    text: str
    locator: str                   # 全局唯一，如 chatgpt:conv:<id>#msg:<id>
    occurred_at: str | None = None  # ISO8601 UTC；不知道就是 None，不许硬编
    bank: str = ""                 # memory 来源名（mem0 / md 文件名…）
    archive_name: str = ""         # 归档文件名（按会话拆分时一会话一份）
    meta: dict = field(default_factory=dict)


@dataclass
class Options:
    dry_run: bool = False
    since: str | None = None       # ISO 日期/时刻，含
    until: str | None = None       # ISO 日期/时刻，不含
    user_only: bool = False
    archive_only: bool = False     # 聊天记录以 external 入库，distill 不碰
    limit: int | None = None
    archive_dir: Path | None = None  # 缺省 ENGRAM_HOME/imports/<source>-<日期>-<hash8>


def iso_utc(value) -> str | None:
    """epoch 秒 / ISO 字符串 → ISO8601 UTC。解析不了返回 None（不知道就是不知道）。"""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat()
        text = str(value).strip().replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def default_archive_dir(source: str, src_file: Path) -> Path:
    h = hashlib.sha256()
    with src_file.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return Path(persona.HOME) / "imports" / f"{source}-{dt.date.today()}-{h.hexdigest()[:8]}"


def _archive(root: Path, name: str, entries: list[dict], created: list[Path]) -> str:
    # Only adapter-generated safe conversation names may become filenames.
    # Never interpret an external path, even on Windows.
    if not re.fullmatch(r"conv-[a-zA-Z0-9_-]{1,100}\.jsonl?", name):
        name = "records-" + sha256(name) + ".json"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = root.resolve()
    if name.endswith(".jsonl"):
        data = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries)
    else:
        data = json.dumps(entries, ensure_ascii=False) + "\n"
    # Each incremental batch gets its own file. Never overwrite or follow a link.
    path = root / name
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        path = root / ("batch-" + uuid.uuid4().hex + path.suffix)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    created.append(path)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as out:
        out.write(data)
    return str(path)


def import_records(con, records: list[Record], opts: Options,
                   adapter_stats: dict | None = None) -> dict:
    """Plan the same rows for preview and write. Roll back this import as a unit."""
    if con is None and not opts.dry_run:
        raise ValueError("写入需要数据库连接")
    if opts.dry_run:
        return _process(con, records, opts, adapter_stats, [])
    created = []
    outer = con.in_transaction
    if not outer:
        con.execute("BEGIN IMMEDIATE")
    con.execute("SAVEPOINT lumen_import")
    try:
        tally = _process(con, records, opts, adapter_stats, created)
        con.execute("RELEASE lumen_import")
        if not outer:
            con.commit()
        return tally
    except BaseException:
        if not outer:
            con.rollback()
        elif con.in_transaction:
            con.execute("ROLLBACK TO lumen_import")
            con.execute("RELEASE lumen_import")
        for path in created:
            path.unlink(missing_ok=True)
        raise


def _process(con, records, opts, adapter_stats, created):
    tally = dict.fromkeys(("new", "dup", "filtered", "skipped_actor", "redacted",
                           "memory_new", "memory_dup", "archived_files", "archive_dup"), 0)
    tally.update({f"adapter_{k}": v for k, v in (adapter_stats or {}).items()})
    seen, facts, groups, pending = set(), set(), {}, []
    processed = 0
    for rec in records:
        text = (rec.text or "").strip()
        memory = rec.kind == "memory"
        if rec.kind not in ("message", "memory"):
            raise ValueError("未知记录类型")
        if not memory and rec.actor not in persona.ACTORS:
            tally["skipped_actor"] += 1
            continue
        if (not text or (opts.limit is not None and processed >= opts.limit)
                or (opts.user_only and (memory or rec.actor != persona.USER))
                or (opts.since and (not rec.occurred_at or rec.occurred_at < opts.since))
                or (opts.until and (not rec.occurred_at or rec.occurred_at >= opts.until))):
            tally["filtered"] += 1
            continue
        processed += 1
        clean, counts = redact.redact(text)  # pure: no log file in dry-run
        tally["redacted"] += bool(counts)
        digest = sha256(clean)
        key = (rec.locator, digest)
        subject = f"import:{rec.bank or 'unknown'}"
        row = None
        if con is not None:
            row = con.execute("SELECT source_kind FROM evidence WHERE source_locator=? "
                              "AND content_sha256 IN (?,?)", (*key, sha256(text))).fetchone()
        if row or key in seen:
            if row and not memory and not opts.archive_only and row[0] == "external":
                tally["archive_dup"] += 1
            tally["memory_dup" if memory else "dup"] += 1
            continue
        if memory:
            if (subject, digest) in facts or (con is not None and con.execute(
                    "SELECT 1 FROM facts WHERE subject=? AND content_sha256=? "
                    "AND status IN ('candidate','confirmed') AND valid_to IS NULL",
                    (subject, digest)).fetchone()):
                tally["memory_dup"] += 1
                continue
            facts.add((subject, digest))
        seen.add(key)
        tally["memory_new" if memory else "new"] += 1
        if opts.dry_run:
            continue
        group = rec.archive_name or rec.locator
        if opts.archive_dir is not None:
            groups.setdefault(group, []).append(dict(
                locator=redact.redact(rec.locator)[0], actor="system" if memory else rec.actor,
                occurred_at=rec.occurred_at, content=clean))
        pending.append((rec, text, group, subject))

    if opts.dry_run:
        return tally
    paths = {name: _archive(opts.archive_dir, name, entries, created)
             for name, entries in groups.items()}
    tally["archived_files"] = len(paths)
    if tally["new"] and not opts.archive_only and opts.archive_dir is not None:
        # Set once BEFORE the first insert. Never move an existing baseline.
        con.execute("INSERT OR IGNORE INTO engram_meta(key,value,updated_at) "
                    "SELECT 'distill_baseline_id', CAST(COALESCE(MAX(id),0) AS TEXT), ? FROM evidence",
                    (now(),))
    for rec, text, group, subject in pending:
        memory = rec.kind == "memory"
        src_path = paths.get(group)
        ev_id = add_evidence(
            con, source_kind="external" if memory or opts.archive_only else "chat",
            source_actor="system" if memory else rec.actor, source_locator=rec.locator,
            source_path=src_path, content=text, occurred_at=rec.occurred_at,
            verification_status="unverified")
        if not memory:
            record_tier(con, ev_id, "primary", f"{src_path}:{rec.locator}")
            continue
        record_tier(con, ev_id, "secondary", rec.locator)
        fid = promote(con, subject=subject, fact_type="semantic", content=text,
                      evidence_ids=[ev_id], status="candidate", valid_from=rec.occurred_at,
                      confidence=IMPORT_CONFIDENCE_CAP)
        if fid is None:
            raise ValueError("待核记忆未通过入库检查，已取消本次导入")
    return tally


def open_readonly(db_path: Path) -> sqlite3.Connection | None:
    """dry-run 用：只读打开已有库做去重预检；库不存在返回 None（全部算新增）。"""
    if not db_path.exists():
        return None
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con
