#!/usr/bin/env python3
"""Generate project-scoped Codex hooks, DSH bridges and native DSH overlays."""
import argparse
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "integrations/lumen_hook.py"


def command(parts):
    if os.name != "nt":
        return shlex.join(parts)
    # Show the full command in the trust UI. Do not interpolate prompt text.
    if any(any(c in part for c in ('"', '%', '$', '\x60', '\n', '\r', '!')) for part in parts):
        raise ValueError("Use Windows paths without shell expansion characters")
    ps = "& " + " ".join("'" + part.replace("'", "''") + "'" for part in parts)
    return 'powershell.exe -NoProfile -NonInteractive -Command "' + ps + '"'


def build(a):
    scope = str(a.workspace)
    if a.target == "dsh":
        config = dict(python=sys.executable, workspace=scope, sessionPrefix=a.prefix,
                      timeout=a.timeout, trace=a.trace, handoff=a.handoff)
        if a.nightly_subject:
            config["nightlySubject"] = a.nightly_subject
        if a.chat_key:
            config.update(chatKey=a.chat_key, senderId=a.sender_id)
        return [{"insert": [{"id": "lumen-recall", "name": str(ROOT / "integrations/dsh-lumen.mjs"),
                             "config": config}]}]
    argv = [sys.executable, str(RUNNER), "--workspace", scope, "--timeout", str(a.timeout)]
    if a.target == "bridge":
        argv += ["--client", "bridge", "--prefix=" + a.prefix]
    if a.handoff:
        argv.append("--handoff")
    if a.nightly_subject:
        argv += ["--nightly-subject", a.nightly_subject]
    if a.trace:
        argv.append("--trace")
    hooks = {}
    for name, field in [("SessionStart", "source"), ("UserPromptSubmit", "prompt")]:
        if name == "SessionStart" and not (a.handoff or a.nightly_subject):
            continue
        if a.target == "mcp":
            args = {k: "${" + k + "}" for k in ("cwd", "session_id", field)}
            handler = dict(type="mcp_tool", server="lumen_hook", tool="lumen_hook",
                           input=dict(args, hook_event_name=name))
        else:
            handler = dict(type="command", command=command(argv))
        handler["timeout"] = a.timeout + 4
        hooks[name] = [{"hooks": [handler]}]
    return {"hooks": hooks}


def install(file, extra):
    if file.is_symlink() or file.parent.is_symlink():
        raise ValueError("Refusing a symlinked configuration")
    original = file.read_bytes() if file.exists() else None
    config = json.loads(original) if original is not None else {}
    for event, groups in extra["hooks"].items():
        current = config.setdefault("hooks", {}).setdefault(event, [])
        if groups[0] in current:
            continue
        for group in current:
            for handler in group.get("hooks", []):
                cmd = handler.get("command", "")
                if handler.get("tool") == "lumen_hook" or any(
                    name in cmd for name in ("lumen_hook.py", "codex_recall.py", "hooks_engram_recall.py",
                                             "hooks_handoff_inject.py", "nightly_memory.py")):
                    raise ValueError("Lumen hook already present with different settings. Merge manually.")
        current.extend(groups)
    if original is not None and config == json.loads(original):
        return "unchanged"
    file.parent.mkdir(exist_ok=True)
    if original is not None:
        backup = file.with_suffix(".json.lumen.bak")
        with backup.open("xb") as stream:
            stream.write(original)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as temp:
        temp.write((json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode())
    try:
        if (file.read_bytes() if file.exists() else None) != original:
            raise ValueError("Configuration changed during setup")
        os.replace(temp.name, file)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return "installed"


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("target", choices=["codex", "bridge", "dsh", "mcp"])
    p.add_argument("--workspace", required=True, type=Path)
    p.add_argument("--prefix")
    p.add_argument("--chat-key")
    p.add_argument("--sender-id")
    p.add_argument("--timeout", type=int, default=8)
    p.add_argument("--trace", action="store_true")
    p.add_argument("--handoff", action="store_true")
    p.add_argument("--nightly-subject")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    a.workspace = a.workspace.resolve(strict=True)
    if not a.workspace.is_dir() or a.workspace in {Path.home().resolve(), a.workspace.parent}:
        p.error("Expected a project directory")
    if a.target in {"bridge", "dsh"} and not a.prefix:
        p.error("DSH requires a dedicated session prefix")
    if (a.chat_key or a.sender_id) and not (a.chat_key and a.sender_id and a.target == "dsh"):
        p.error("IM requires dsh, --chat-key and --sender-id")
    if a.prefix == "im-" and not a.chat_key:
        p.error("Use the native dsh target and bind the private chat and sender")
    if not 1 <= a.timeout <= 60:
        p.error("Timeout must be 1..60 seconds")
    config = build(a)
    if a.apply:
        if a.target not in ("codex", "mcp"):
            p.error("DSH overlays are generated only")
        print(install(a.workspace / ".codex/hooks.json", config))
    else:
        print(json.dumps(config, ensure_ascii=True, indent=2))
