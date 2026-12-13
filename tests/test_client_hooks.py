"""Integration fixtures use an isolated checkout, real SQLite and no model/network."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from integrations import lumen_hook as hook
from integrations import setup_hooks
from store.store import connect, add_evidence, promote

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "你还记得我之前在星光湖约定的测试暗号是什么吗？"
SECRET = "紫色的海棠花"
SUBMIT = "UserPromptSubmit"


class ClientTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.workspace = self.home / "demo project"
        self.workspace.mkdir()
        self.root = self.home / "test engine"
        self.runner = self.root / "integrations/lumen_hook.py"
        for folder in ("", "store", "extract", "gate", "provenance", "integrations"):
            target = self.root / folder
            target.mkdir(exist_ok=True)
            for p in (ROOT / folder).iterdir():
                if p.suffix in (".py", ".sql", ".mjs") or p.name == "keys.yaml":
                    shutil.copyfile(p, target / p.name)
        self.env = {**os.environ, "PYTHONUTF8": "1", "ENGRAM_HOME": str(self.root), "ENGRAM_ENTITY_TERMS": "星光湖,测试暗号",
                    "ENGRAM_DOMAIN_TERMS": "星光湖,测试暗号", "ENGRAM_RECALL_V2": "0",
                    "CC_SESSION_KEY": "", "CLAUDE_WAKE_GATE": "", "CODEX_HOME": str(self.home)}
        self.con = connect(self.root / "engram.db")
        self.addCleanup(self.con.close)
        self.data = dict(hook_event_name=SUBMIT, prompt=QUESTION, cwd=str(self.workspace),
                         session_id="fixture-1", turn_id="turn-1")
        self.args = ["--workspace", str(self.workspace)]

    def cli(self, *args, data=None, env=None):
        p = subprocess.run([sys.executable, str(self.runner), *self.args, *args], cwd=self.workspace,
                           input=json.dumps(data or self.data), env=env or self.env, capture_output=True,
                           text=True, check=True, timeout=10)
        self.assertEqual(p.stderr, "")
        return json.loads(p.stdout)

    def seed(self):
        text = "小测在星光湖约定的测试暗号是" + SECRET + "。"
        ev = add_evidence(self.con, source_actor="tester", source_kind="chat", source_locator="L1",
                          content=text, verification_status="verified")
        promote(self.con, subject="tester", content=text, status="confirmed",
                fact_type="episodic", evidence_ids=[ev])
        bot = add_evidence(self.con, source_actor="claude", source_kind="chat", source_locator="L2",
                           content="小测在星光湖约定的测试暗号是错误回声。")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(promote(self.con, subject="tester", fact_type="episodic",
                                      content="星光湖测试暗号是错误回声", evidence_ids=[bot]))
        self.con.commit()

    def test_recall_switch(self):
        self.seed()
        def switch(action):
            return subprocess.check_output(
                [sys.executable, str(self.root / "recall_switch.py"), action],
                env=self.env, cwd=self.workspace, text=True, timeout=10).strip()

        self.assertEqual(switch("status"), "on")
        for action in ("off", "off", "status"):
            self.assertEqual(switch(action), "off")
        self.assertEqual(self.cli("--trace"), {})
        self.assertEqual(subprocess.check_output(
            [sys.executable, str(self.root / "hooks_engram_recall.py")],
            env=self.env, cwd=self.root, input=json.dumps(self.data), text=True, timeout=10), "")
        self.assertFalse((self.root / "hook.log").exists())
        folder = self.root / "handoff-ro"
        folder.mkdir()
        (folder / "handoff.txt").write_text("## 话题\n- 独立交接测试\n", encoding="utf-8")
        result = self.cli("--client", "dsh", "--prefix", "fixture-", "--handoff",
                          data=dict(self.data, startup=True),
                          env=dict(self.env, ENGRAM_HANDOFF_INJECT="1"))
        text = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("独立交接测试", text)
        self.assertNotIn(SECRET, text)
        for action in ("on", "on", "status"):
            self.assertEqual(switch(action), "on")
        self.assertIn(SECRET, self.cli()["hookSpecificOutput"]["additionalContext"])

    def test_original_injection_matches_codex_dsh_and_mcp(self):
        self.seed()
        db = self.root / "engram.db"
        self.con.close()
        backup = self.home / "baseline"
        shutil.copyfile(db, backup)
        original = subprocess.check_output([sys.executable, str(self.root / "hooks_engram_recall.py")],
                                           input=json.dumps(self.data), encoding="utf-8", cwd=self.root,
                                           env=self.env, timeout=10).removesuffix("\n")
        self.assertIn(SECRET, original)
        self.assertIn("tester·确认", original)
        self.assertNotIn("错误回声", original)
        for flags in [[], ["--client", "bridge", "--prefix", "fixture-"],
                      ["--client", "dsh", "--prefix", "fixture-"]]:
            shutil.copyfile(backup, db)
            self.assertEqual(self.cli(*flags)["hookSpecificOutput"]["additionalContext"], original)
        shutil.copyfile(backup, db)
        requests = [{"method": "initialize", "params": {}}, {"method": "tools/list"},
                    {"method": "tools/call", "params": {"name": "lumen_hook", "arguments":
                     {k: v for k, v in self.data.items() if k != "turn_id"}}}]
        p = subprocess.run([sys.executable, str(self.runner), *self.args, "--client", "mcp"],
                           input="".join(json.dumps(dict(x, jsonrpc="2.0", id=i))+"\n"
                                         for i, x in enumerate(requests)), text=True,
                           check=True, env=self.env, capture_output=True, timeout=10)
        results = [json.loads(x)["result"] for x in p.stdout.splitlines()]
        self.assertEqual(len(results[1]["tools"]), 1)
        self.assertEqual(results[2]["structuredContent"]["hookSpecificOutput"]["additionalContext"], original)

    def test_scope_skip_timeout_and_miss(self):
        for change in [dict(prompt="嗯"), dict(session_id="other#cron:3"), dict(agent_id="sub"),
                       dict(cwd=str(self.home)), dict(hook_event_name="Stop")]:
            self.assertEqual(self.cli(data={**self.data, **change}), {})
        self.assertEqual(self.cli("--client", "dsh", "--prefix", "other-"), {})
        self.assertIn("没有可靠记录", self.cli()["hookSpecificOutput"]["additionalContext"])
        (self.root / "hooks_engram_recall.py").write_text("import time; print('partial'); time.sleep(15)")
        self.assertEqual(self.cli("--timeout", "0.15", "--trace"), {})
        log = (self.root / ".lumen-hooks/adapter.log").read_text()
        self.assertIn("timeout", log)
        self.assertNotIn(QUESTION, log)

    def test_windows_command_is_reviewable_and_quoted(self):
        with patch.object(setup_hooks.os, "name", "nt"):
            cmd = setup_hooks.command(["C:/Program Files/Python/python.exe", "D:/熊窝/a'b.py"])
            self.assertIn("'C:/Program Files/Python/python.exe'", cmd)
            self.assertIn("'D:/熊窝/a''b.py'", cmd)
            with self.assertRaises(ValueError):
                setup_hooks.command(["C:/%TEMP%/hook.py"])

    def test_echo_label_and_miss_pass_through_verbatim(self):
        sample = ("【记忆库·召回v2】线索，非结论；当规则执行前先核对来源与适用范围。\n"
                  "· [tester·待核·可能已过时 12345678]〔转述·来自助手〕 线索\n"
                  "  ⤷ 更新（2026-12-12，ababcdef）：更新内容——以这条为准\n"
                  "（库内记录；冲突时核对原文。）")
        (self.root / "hooks_engram_recall.py").write_text("print(" + repr(sample) + ")", encoding="utf-8")
        self.assertEqual(self.cli()["hookSpecificOutput"]["additionalContext"], sample)

    def test_rollout_filter_and_reject_other_session(self):
        path = self.home / "sessions/rollout-test.jsonl"
        path.parent.mkdir()
        entries = [("session_meta", dict(id="fixture-1")), ("event_msg", dict(type="user_message", message="测试信箱")),
                   ("response_item", dict(type="message", role="developer", content=[dict(type="input_text", text="bad")])),
                   ("event_msg", dict(type="agent_message", message="已修好")),
                   ("event_msg", dict(type="agent_message", phase="commentary", message="bad")),
                   ("event_msg", dict(type="user_message", message=QUESTION))]
        path.write_bytes(b"".join((json.dumps(dict(type=t, payload=p))+"\n").encode() for t,p in entries))
        data = dict(self.data, transcript_path=str(path))
        with patch.dict(os.environ, self.env):
            self.assertEqual(hook.codex_history(data), (["测试信箱", "已修好", QUESTION], False))
            self.assertEqual(hook.codex_history(dict(data, session_id="wrong")), ([], False))
            self.assertEqual(hook.codex_history(dict(data, transcript_path=str(ROOT / "README.md"))), ([], False))
        (self.root / "hooks_engram_recall.py").write_text(
            "import sys,json; print(json.dumps(json.load(sys.stdin)['_dialogue']))")
        self.assertEqual(json.loads(self.cli(data=data)["hookSpecificOutput"]["additionalContext"]),
                         ["测试信箱", "已修好", QUESTION])

    def test_start_retry_at_most_once(self):
        env = dict(self.env, ENGRAM_HANDOFF_INJECT="1")
        start = dict(self.data, hook_event_name="SessionStart", source="startup")
        self.assertEqual(self.cli("--handoff", data=start, env=env), {})
        folder = self.root / "handoff-ro"
        folder.mkdir()
        (folder / "handoff.txt").write_text("## 话题\n- 测试窗口暗号\n", encoding="utf-8")
        reply = self.cli("--handoff", data=dict(self.data, prompt="嗯"), env=env)
        self.assertIn("测试窗口暗号", reply["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.cli("--handoff", data=start, env=env), {})
        two = dict(start, session_id="two")
        self.assertIn("测试窗口暗号", self.cli("--handoff", data=two, env=env)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.cli("--handoff", data=dict(two, hook_event_name=SUBMIT, prompt="嗯"), env=env), {})
        self.assertEqual(self.cli("--handoff", data=dict(start, source="resume", session_id="old"), env=env), {})

    def test_nightly_reaches_dsh_first_human_message_only(self):
        from tests.test_nightly_memory import NightlyMemoryTests
        from datetime import datetime, timezone, timedelta
        self.subject = "tester"
        self.since = datetime.now(timezone.utc) - timedelta(minutes=2)
        NightlyMemoryTests.entry(self, "opening", summary="晨间测试线索")
        subprocess.run([sys.executable, str(self.runner.with_name("nightly_memory.py")),
                        "--db", str(self.root / "engram.db"), "--subject", "tester",
                        "--snapshot", str(self.root / "nightly-context.json"), "publish",
                        "--since", self.since.isoformat(), "--apply"],
                       check=True, capture_output=True, env=self.env, timeout=5)
        args = ["--client", "dsh", "--prefix", "fixture-", "--nightly-subject", "tester"]
        payload = dict(self.data, startup=True, prompt="嗯")
        self.assertIn("晨间测试线索", self.cli(*args, data=payload)["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.cli(*args, data=payload), {})
        self.assertEqual(self.cli(*args, data=dict(payload, startup=False, session_id="fixture-resumed")), {})

    def test_inline_context_is_a_search_hint_only(self):
        import hooks_engram_recall as original
        with patch.dict(os.environ, {"LUMEN_INLINE_HISTORY": "1"}):
            sample = {"_dialogue": ["<system-reminder>bad", "上次那个测试信箱", "已修好", "后来呢"]}
            self.assertEqual(original.recent_dialogue_context(sample, "后来呢"), ["上次那个测试信箱", "已修好"])

    def test_installer_keeps_other_hooks_and_is_idempotent(self):
        file = self.workspace / ".codex/hooks.json"
        file.parent.mkdir()
        file.write_text('{"hooks":{"Stop":[]}}')
        spec = argparse.Namespace(target="codex", workspace=self.workspace, prefix=None, trace=False,
                                  timeout=8, handoff=True, nightly_subject=None)
        self.assertEqual(setup_hooks.install(file, setup_hooks.build(spec)), "installed")
        self.assertEqual(setup_hooks.install(file, setup_hooks.build(spec)), "unchanged")
        self.assertEqual(set(json.loads(file.read_text())["hooks"]), {"SessionStart", "UserPromptSubmit", "Stop"})
        spec.timeout = 10
        with self.assertRaises(ValueError):
            setup_hooks.install(file, setup_hooks.build(spec))

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_dsh_live_python_and_plugin(self):
        self.seed()
        subprocess.run(["node", str(ROOT / "tests/lumen_adapter.mjs"), sys.executable,
                        str(self.runner.with_name("dsh-lumen.mjs")), str(self.workspace), QUESTION, SECRET],
                       cwd=self.workspace, env=self.env, check=True, timeout=15)
