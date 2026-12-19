"""Offline fixtures, using synthetic Codex JSONL and multi-frame DSH v4 sessions."""
from contextlib import closing
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import persona
from extract import distill_slice as ds, from_evidence as fe
from integrations import session_sync as sync
from store.store import connect

try:
    import zstandard
except ImportError:
    zstandard = None

PROMPT = "我喜欢用深色主题写代码。"
REPLY = "已切换到深色主题。"


def line(obj):
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode()


class LiveSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cwd = self.root / "演示 workspace"
        self.cwd.mkdir()
        self.db = self.root / "engram.db"
        self.sid = str(uuid.uuid4())
        self.now = time.time()
        env = patch.dict(os.environ, CODEX_HOME=str(self.root), DSH_HOME=str(self.root),
                         ENGRAM_SESSION_DISTILL="1", ENGRAM_TIMELINE="1",
                         ENGRAM_INVALIDATE_CHAIN="1", ENGRAM_VALUE_GATE="0")
        env.start()
        self.addCleanup(env.stop)

    def codex(self, sid, **changes):
        path = self.root / "sessions/2026/01/01" / f"rollout-example-{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = dict(id=sid, source="vscode", cwd=str(self.cwd))
        meta.update(changes)
        path.write_bytes(line(dict(type="session_meta", payload=meta)))
        return path

    def item(self, role, text, phase=None, age=0):
        p = dict(type="message", role=role, phase=phase, content=[
            dict(type="input_text" if role == "user" else "output_text", text=text)])
        return line(dict(type="response_item", payload=p,
                         timestamp=dt.datetime.fromtimestamp(self.now-age, sync.UTC).isoformat()))

    def read(self, client, sid):
        with sync.transcript(client, sync.locate(client, sid)) as f:
            scope, session = sync.identity(f, client, sid, self.cwd)
            return scope, session, sync.messages(f, client)

    def test_codex_source_filters_and_no_backfill(self):
        path = self.codex(self.sid)
        with path.open("ab") as f:
            f.write(self.item("user", PROMPT, age=3600))
            f.write(self.item("assistant", "旧答案", age=3599))
            f.write(self.item("user", "<environment_context>"))
            f.write(self.item("developer", "private"))
            f.write(self.item("user", PROMPT))
            f.write(self.item("assistant", "working", "commentary"))
            f.write(line(dict(type="response_item", payload=dict(type="reasoning"))))
            f.write(line(dict(type="response_item", payload=dict(type="function_call_output"))))
            f.write(self.item("assistant", REPLY, "final_answer"))
            f.write(b'{"unfinished"')
        scope, key, msgs = self.read("codex", self.sid)
        turn, done = sync.current_turn(msgs, sync.digest(PROMPT), self.now)
        self.assertTrue(done)
        self.assertEqual([m.text for m in turn], [PROMPT, REPLY])
        self.assertFalse(sync.current_turn(msgs, sync.digest("fake"), self.now)[0])
        self.assertFalse(sync.current_turn(msgs[:2], sync.digest(PROMPT), self.now)[0])
        with patch.object(ds, "_timeline_target", side_effect=AssertionError), \
                patch.object(ds, "call_model_ex", side_effect=AssertionError):
            for _ in range(2):
                sync.save_turn(self.db, "codex", scope, key, turn)
        with closing(connect(self.db)) as con:
            self.assertEqual([r[0] for r in con.execute("select source_actor from evidence order by id")],
                             [persona.USER, persona.GPT])
            facts = con.execute("select subject,content,status from facts").fetchall()
            self.assertEqual(len(facts), 1)
            self.assertEqual((facts[0][0], facts[0][2]), (persona.USER, "candidate"))
            self.assertIn(PROMPT, facts[0][1])
            self.assertEqual(fe.load_evidence(con, "2000", "2100"), [])
            self.assertEqual(ds.due_sessions(con, dt.datetime.now(sync.UTC)+dt.timedelta(days=2)), [])

    def test_scope_rejection(self):
        for kwargs in (dict(source={"subagent": {}}), dict(forked_from_id="elsewhere"),
                       dict(cwd=str(self.root)), dict(agent_role="worker")):
            self.codex(self.sid, **kwargs)
            with self.assertRaises(ValueError):
                self.read("codex", self.sid)
        with self.assertRaises(ValueError):
            sync.locate("codex", "../../*")
        outside = self.root / "other.jsonl"
        outside.touch()
        with self.assertRaises(ValueError):
            sync.locate("codex", self.sid, str(outside))

    @unittest.skipUnless(zstandard, "optional zstandard dependency")
    def test_dsh_filters(self):
        sid = "session-" + self.sid
        p = self.root / "sessions/workspace" / sid / "session.v4.jsonl.zstd"
        p.parent.mkdir(parents=True)
        meta = dict(type="session", version=4, id=sid, cwd=str(self.cwd), isSeeded=False,
                    delegationDepth=0, agentPreset="standard")
        def frame(x):
            return zstandard.ZstdCompressor().compress(line(x))
        def entry(i, role, source, text, interrupted=False, tool=False):
            parts = [dict(type="reasoning", text="private"), dict(type="text", text=text)]
            if tool:
                parts.append(dict(type="tool-call"))
            data = dict(role=role, source=dict(kind=source), content=parts)
            if role == "assistant":
                data = dict(message=data, interrupted=interrupted)
            return frame(dict(seq=i, time=self.now*1000, type=role+"/message", data=data))
        p.write_bytes(frame(meta) + entry(1,"user","plugin","bad") + entry(2,"user","user",PROMPT)
                      + entry(3,"user","time-context","bad") + entry(4,"assistant","model","bad",True)
                      + entry(5,"assistant","model","bad",tool=True) + entry(6,"assistant","model",REPLY))
        scope, session, msgs = self.read("dsh", sid)
        self.assertEqual([m.text for m in msgs], [PROMPT, REPLY])
        sync.save_turn(self.db, "dsh", scope, session, msgs)
        with closing(connect(self.db)) as con:
            self.assertEqual(con.execute("select source_actor from evidence order by id desc").fetchone()[0],
                             persona.AGENT_C)
        for changes in (dict(isSeeded=True), dict(delegationDepth=1), dict(agentPreset="other"),
                        dict(parentSession="another"), dict(id="wrong")):
            p.write_bytes(frame(dict(meta, **changes)))
            with self.assertRaises(ValueError):
                self.read("dsh", sid)

    def test_note_scope_once_ttl_and_off(self):
        scope = "lumen-session://codex/abc/"
        with patch.object(sync,"candidates",return_value=[]):
            sync.save_turn(self.db, "codex", scope, "one", [sync.Message(True, PROMPT,self.now,"1")])
        with closing(connect(self.db)) as con:
            self.assertFalse(con.execute("select * from facts").fetchall())
        self.assertFalse(sync.handoff(self.root, scope, "one"))
        self.assertFalse(sync.handoff(self.root, "lumen-session://dsh/abc/", "two"))
        self.assertFalse(sync.handoff(self.root, "lumen-session://codex/def/", "two"))
        self.assertIn(PROMPT, sync.handoff(self.root, scope, "two"))
        self.assertFalse(sync.handoff(self.root, scope, "two"))
        old = "lumen-session://codex/old/"
        sync.save_turn(self.db, "codex", old, "past", [
            sync.Message(True, PROMPT, self.now - 15 * 86400, "1")])
        self.assertFalse(sync.handoff(self.root, old, "three"))

    def test_no_worker_when_off(self):
        data = dict(session_id=self.sid, cwd=str(self.cwd), prompt=PROMPT)
        with patch.dict(os.environ, ENGRAM_CODEX_COLLECT="0", ENGRAM_SESSION_HANDOFF="0"), \
                patch.object(subprocess, "Popen", side_effect=AssertionError):
            self.assertFalse(sync.submit("codex", data, True, False))

    def test_no_secrets_no_assistant_preferences_and_no_catchup(self):
        import redact
        scope = "lumen-session://codex/private/"
        with patch.object(sync,"candidates",return_value=[]):
            sync.save_turn(self.db, "codex", scope, "s", [sync.Message(True, PROMPT, self.now, "1")])
        with patch.object(redact, "LOG_FILE", self.root / "redact.log"):
            sync.save_turn(self.db, "codex", scope, "s", [
                sync.Message(True, "我的密码是1234", self.now, "2"),
                sync.Message(True, "sk-" + "z" * 24, self.now, "3"),
                sync.Message(False, "我喜欢用助手的设定。", self.now, "4"),
                sync.Message(True, "我喜欢戴眼镜吗？", self.now, "5")])
        with closing(connect(self.db)) as con:
            self.assertEqual(con.execute("select count(*) from evidence").fetchone()[0], 3)
            self.assertFalse(con.execute("select * from facts").fetchall())

    def engine(self):
        engine = self.root / "test engine"
        for folder in ("", "store", "extract", "gate", "provenance", "integrations"):
            target = engine / folder
            target.mkdir(exist_ok=True)
            for p in (sync.ROOT / folder).iterdir():
                if p.suffix in (".py", ".sql", ".mjs") or p.name == "keys.yaml":
                    shutil.copyfile(p, target / p.name)
        state = engine / ".lumen-hooks"
        state.mkdir()
        (state / "recall.disabled").touch()
        return engine, dict(os.environ, PYTHONUTF8="1", ENGRAM_ENV_FILE="", ENGRAM_HOME=str(engine))

    def wait_complete(self, engine):
        log = engine / ".lumen-hooks/adapter.log"
        for _ in range(100):
            if log.exists() and "session complete" in log.read_text(encoding="utf-8"):
                break
            time.sleep(.1)
        self.assertIn("session complete", log.read_text(encoding="utf-8"))
        self.assertNotIn(PROMPT, log.read_text(encoding="utf-8"))

    @unittest.skipUnless(zstandard and shutil.which("node"), "DSH needs Node and zstandard")
    def test_dsh_native_plugin_worker(self):
        engine, env = self.engine()
        (engine / ".env").write_text("ENGRAM_DSH_COLLECT=1\nENGRAM_SESSION_HANDOFF=1\n")
        sid = "session-" + self.sid
        def write_session(sid, items):
            p = self.root / "sessions/workspace" / sid / "session.v4.jsonl.zstd"
            p.parent.mkdir(parents=True)
            header = dict(type="session", version=4, id=sid, cwd=str(self.cwd), isSeeded=False,
                          delegationDepth=0, agentPreset="standard")
            p.write_bytes(zstandard.ZstdCompressor().compress(b"".join(map(line, [header, *items]))))
        user = dict(role="user", source=dict(kind="user"), content=[dict(type="text", text=PROMPT)])
        reply = dict(role="assistant", source=dict(kind="model"), content=[dict(type="text", text=REPLY)])
        write_session(sid, [dict(seq=1, time=self.now*1000, type="user/message", data=user),
                            dict(seq=2, time=self.now*1000, type="assistant/message", data=dict(message=reply))])
        script = """
            const [file,python,workspace,id,prompt]=process.argv.slice(1);
            const {apply}=await import(file);
            const hooks={};
            apply({on:(k,f)=>hooks[k]=f},{python,workspace,sessionPrefix:'session-',trace:true});
            const agent={session:{header:{cwd:workspace,id}}};
            hooks['agent/created']({agent,source:'startup'});
            const msg={role:'user',source:{kind:'user'},content:[{type:'text',text:prompt}]};
            const result=await hooks['agent/pre-step']({agent},async()=>({kind:'enter',messages:[msg]}));
            console.log(JSON.stringify(result.messages.slice(1)));
        """
        def run(key, prompt):
            return subprocess.check_output(["node","--input-type=module","-e",script,
                (engine / "integrations/dsh-lumen.mjs").as_uri(),sys.executable,str(self.cwd),key,prompt],
                env=env,cwd=self.cwd,timeout=10).decode()
        self.assertEqual(json.loads(run(sid, PROMPT)), [])
        self.wait_complete(engine)
        (engine / ".env").write_text("ENGRAM_CLIENT=dsh\nENGRAM_AUTO_COLLECT=0\n")
        (engine / ".lumen-hooks/recall.disabled").unlink()
        second = "session-" + str(uuid.uuid4())
        write_session(second, [])
        self.assertIn(REPLY, run(second, "接下来呢"))
        self.assertEqual(json.loads(run(second, "再试一次")), [])

    def test_adapter_background_and_opening(self):
        # Run the real CLI from a different cwd with recall disabled and no external routes.
        engine, env = self.engine()
        config = engine / ".env"
        config.write_text("ENGRAM_CODEX_COLLECT=1\nENGRAM_SESSION_HANDOFF=1\n")
        def send(sid, prompt):
            payload = dict(hook_event_name="UserPromptSubmit", session_id=sid, cwd=str(self.cwd),prompt=prompt)
            return json.loads(subprocess.check_output(
                [sys.executable, "-B", str(engine / "integrations/lumen_hook.py"),
                 "--workspace", str(self.cwd), "--trace"], input=line(payload), cwd=self.cwd, env=env, timeout=10))
        path = self.codex(self.sid)
        self.assertEqual(send(self.sid, PROMPT), {})
        with path.open("ab") as f:
            f.write(self.item("user", PROMPT) + self.item("assistant", REPLY, "final_answer"))
        self.wait_complete(engine)
        with closing(connect(engine / "engram.db")) as con:
            self.assertEqual(con.execute("select count(*) from evidence").fetchone()[0],2)
            self.assertEqual(con.execute("select count(*) from facts").fetchone()[0],1)
        config.write_text("ENGRAM_CLIENT=codex\nENGRAM_AUTO_COLLECT=0\n")
        (engine / ".lumen-hooks/recall.disabled").unlink()
        second = str(uuid.uuid4())
        self.codex(second)
        self.assertIn(REPLY, send(second, "接着说")["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(send(second, "接着说"), {})
