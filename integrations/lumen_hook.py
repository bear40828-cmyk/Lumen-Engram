#!/usr/bin/env python3
"""Local command adapter for Codex and DSH. One isolated Lumen checkout per identity."""
from __future__ import annotations

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import recall_switch
SUBMIT = "UserPromptSubmit"
START = "SessionStart"
LIMIT = 1_048_576
HISTORY_LIMIT = 8 * LIMIT


def codex_history(data):
    """Read only this rollout's bounded tail. Never use tool outputs or developer messages."""
    try:
        from integrations.session_sync import clean, locate
        path = (Path(data["transcript_path"]).resolve(strict=True) if data.get("transcript_path")
                else locate("codex", data["session_id"]))
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        if not path.is_relative_to((home / "sessions").resolve()) or path.suffix != ".jsonl" or not path.is_file():
            return [], False
        with path.open("rb") as f:
            meta = json.loads(f.readline(LIMIT))
            info = meta["payload"]
            if meta["type"] != "session_meta" or info["id"] != data["session_id"]:
                return [], False
            if info.get("cwd") and Path(info["cwd"]).resolve() != Path(data["cwd"]).resolve():
                return [], False
            src = info.get("source")
            if info.get("forked_from_id") or isinstance(src, dict) and "subagent" in src:
                return [], False
            start = max(0, f.seek(0, 2) - HISTORY_LIMIT)
            f.seek(start)
            if start:
                f.readline()
            lines = f.read(HISTORY_LIMIT).splitlines()
        events, items = [], []
        for raw in lines:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            p = entry.get("payload") or {}
            if entry.get("type") == "event_msg":
                if p.get("type") == "thread_rolled_back":
                    return [], False
                if p.get("type") in ("user_message", "agent_message") and p.get("phase") != "commentary":
                    if isinstance(p.get("message"), str) and p["message"].strip():
                        events.append(p["message"])
            elif entry.get("type") == "response_item" and p.get("type") == "message":
                role = p.get("role")
                if role not in ("user", "assistant") or p.get("phase") == "commentary":
                    continue
                kind = "input_text" if role == "user" else "output_text"
                text = "\n".join(b["text"] for b in p["content"] if b.get("type") == kind).strip()
                text = clean(text)
                if text:
                    items.append(text)
        history = events or items
        # The shared hook removes a current-message duplicate exactly once.
        first = not start and (not history or len(history) == 1 and history[0].strip() == clean(data["prompt"]))
        return history[-12:], first
    except (ValueError, OSError, AttributeError, KeyError, TypeError, RuntimeError):
        return [], False


def run_child(script, payload, seconds, session_scope=None):
    # Do not let hook input select files, python modules or another identity.
    env = dict(os.environ, ENGRAM_HOME=str(ROOT), PYTHONIOENCODING="utf-8",
               LUMEN_INLINE_HISTORY="1")
    env.pop("LUMEN_CODEX_SCOPE", None)
    if session_scope:
        env["LUMEN_CODEX_SCOPE"] = session_scope
    try:
        r = subprocess.run([sys.executable, str(ROOT / script)], cwd=ROOT, env=env,
                           input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=seconds, check=False)
        if r.returncode or len(r.stdout) > 65536:
            return "", "error"
        result = r.stdout.decode("utf-8").removesuffix("\n").removesuffix("\r").replace("\r\n", "\n")
        return result, "output" if result else "empty"
    except subprocess.TimeoutExpired:
        return "", "timeout"
    except (OSError, UnicodeError):
        return "", "error"


def opening(args, data, first):
    """Only store a hash and delivery flags. Retry missing parts at first submit."""
    if not (args.handoff or args.nightly_subject):
        return []
    sid = data.get("session_id")
    if not isinstance(sid, str) or not sid:
        return []
    key = sha256(json.dumps([args.client, args.workspace, sid]).encode()).hexdigest()
    state = ROOT / ".lumen-hooks"
    state.mkdir(mode=0o700, exist_ok=True)
    event = data["hook_event_name"]
    with closing(sqlite3.connect(state / "sessions.sqlite", timeout=0.25)) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS opened (id TEXT PRIMARY KEY, flags INTEGER, seen INTEGER)")
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT flags FROM opened WHERE id=?", (key,)).fetchone()
        flags = row[0] if row else (int(not args.handoff) + 2 * int(not args.nightly_subject))
        if flags == 3:
            return []
        section = []
        if event == START and data.get("source") != "startup":
            flags = 3
        elif event == SUBMIT and not row and not first:
            flags = 3
        else:
            request = dict(hook_event_name=START, source="startup", session_id=sid, cwd=str(ROOT))
            if args.handoff and not flags & 1:
                text, _ = run_child("hooks_handoff_inject.py", request, 1.5)
                if text:
                    section.append(text)
                    flags |= 1
            if args.nightly_subject and not flags & 2:
                try:
                    from integrations import nightly_memory
                    packet = nightly_memory.hook(ROOT / "engram.db", ROOT / "nightly-context.json",
                                                 ROOT, args.nightly_subject, request)
                    text = packet.get("hookSpecificOutput", {}).get("additionalContext")
                    if text:
                        section.append(text)
                        flags |= 2
                except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, ImportError):
                    pass
            if event == SUBMIT:
                flags = 3
        now = int(time.time())
        con.execute("DELETE FROM opened WHERE seen < ?", (now - 90 * 86400,))
        con.execute("INSERT OR REPLACE INTO opened VALUES (?,?,?)", (key, flags, now))
        return section


def dispatch(args, data):
    if not isinstance(data, dict) or "#cron:" in os.getenv("CC_SESSION_KEY", "") or os.getenv("CLAUDE_WAKE_GATE"):
        return {}
    event = data.get("hook_event_name")
    if event not in (START, SUBMIT) or data.get("agent_id") or data.get("agent_type"):
        return {}
    if not isinstance(data.get("cwd"), str) or not data["cwd"]:
        return {}
    if args.client == "mcp":
        # Exact remote workspace label only; never dereference a client-supplied path.
        if data["cwd"] != args.workspace:
            return {}
    else:
        scope, cwd = Path(args.workspace), Path(data["cwd"])
        if not (scope.is_absolute() and cwd.is_absolute() and scope.is_dir() and cwd.is_dir()):
            return {}
        scope = scope.resolve()
        if scope in (Path.home().resolve(), scope.parent) or not cwd.resolve().is_relative_to(scope):
            return {}
    sid = data.get("session_id")
    if not isinstance(sid, str) or not sid or len(sid) > 512 or "#cron:" in sid:
        return {}
    if args.client == "bridge" and sid.startswith("im-"):
        return {}
    if args.client in ("dsh", "bridge") and (not args.prefix or not sid.startswith(args.prefix)):
        return {}
    history, first = [], False
    recall = event == SUBMIT and recall_switch.enabled(ROOT)
    if event == SUBMIT:
        needs_history = recall or args.handoff or args.nightly_subject
        if not needs_history:
            if args.client not in ("codex", "dsh"):
                return {}
            import flags
            if not flags.collecting(args.client):
                return {}
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 65536:
            return {}
        if needs_history and args.client == "codex":
            history, first = codex_history(data)
            if data.get("transcript_path") and not history and not first:
                history, first = codex_history(dict(data, transcript_path=None))
        elif needs_history and args.client == "dsh":
            history = [x for x in data.get("dialogue", [])[-12:] if isinstance(x, str)]
            first = data.get("startup") is True
    sections = []
    try:
        sections = opening(args, data, first)
    except Exception:
        # A malformed/locked snapshot must not turn off per-prompt recall.
        pass
    housing = False
    note = ""
    if event == SUBMIT and args.client in ("codex", "dsh"):
        try:
            from integrations import session_sync
            note = session_sync.submit(args.client, data, first and recall, args.trace)
            import flags
            if recall and flags.settings()[0]["CLIENT"] == args.client:
                from integrations import dreaming
                path = session_sync.locate(args.client, sid)
                with session_sync.transcript(args.client, path) as stream:
                    scope, _ = session_sync.identity(stream, args.client, sid, data["cwd"])
                summary, housing = dreaming.context(ROOT, scope, prompt, first)
                if summary:
                    sections.append(summary)
                    note = ""
        except Exception:
            pass  # Session I/O must never prevent recall.
        if note:
            sections.append(note)
    status = "startup" if event == START else "disabled"
    if recall:
        from integrations.dreaming import GREETING
    if recall and GREETING.fullmatch(prompt.strip()):
        status = "greeting"
    elif recall:
        key = sha256(json.dumps([args.client, args.workspace, sid]).encode()).hexdigest()
        text, status = run_child("hooks_engram_recall.py",
                                 {"prompt": prompt, "_dialogue": history,
                                  "_housing": housing}, args.timeout,
                                 key if args.client == "codex" else None)
        if text:
            sections.append(text)
    if args.trace:
        # Counts and statuses only. The host still has to accept the output.
        try:
            folder = ROOT / ".lumen-hooks"
            folder.mkdir(mode=0o700, exist_ok=True)
            with (folder / "adapter.log").open("a", encoding="utf-8") as log:
                print(int(time.time()), args.client, event, status, "history", len(history),
                      "emitted", len(sections), file=log)
        except OSError:
            pass
    if not sections:
        return {}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n\n".join(sections)}}


def safe_dispatch(args, data):
    try:
        return dispatch(args, data)
    except Exception:
        return {}


def main():
    # DSH starts the adapter in the project, which need not be the Lumen install.
    os.chdir(ROOT)
    os.environ["ENGRAM_HOME"] = str(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=["codex", "dsh", "bridge", "mcp"], default="codex")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--prefix")
    parser.add_argument("--handoff", action="store_true")
    parser.add_argument("--nightly-subject")
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--timeout", type=float, default=8)
    args = parser.parse_args()
    if not 0 < args.timeout <= 60:
        return
    if args.client == "mcp":
        from integrations.hook_mcp import serve
        serve(lambda data: safe_dispatch(args, data))
        return
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        result = safe_dispatch(args, json.loads(raw)) if len(raw) <= LIMIT else {}
    except (ValueError, OSError, RecursionError):
        result = {}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
