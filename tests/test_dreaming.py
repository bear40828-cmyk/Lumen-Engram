"""No production database, network or model calls."""
from contextlib import redirect_stdout
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch, Mock

import hooks_engram_recall as hook
from integrations import dreaming as d
import persona
from store.store import connect, add_evidence, promote


class DreamTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scope = "lumen-session://codex/"+"a"*64+"/"
        self.other = self.scope.replace("a"*64, "b"*64)
        self.now = time.time()
        self.db = connect(self.root/"engram.db")
        self.addCleanup(self.db.close)
        self.enterContext(patch.dict(os.environ, ENGRAM_DREAMING="1", ENGRAM_CLIENT="codex", ENGRAM_AUTO_COLLECT="1", ENGRAM_ENV_FILE="nonexistent"))
        self.enterContext(patch("llm._urlopen", side_effect=AssertionError("network")))
        self.enterContext(patch.object(hook, "log"))
        self.enterContext(patch.object(hook, "recently_injected", return_value=set()))

    def add(self, body, scope=None, actor=None, age=1):
        eid = add_evidence(self.db, source_kind="chat", source_path=(scope or self.scope)+d.digest(body),
            source_actor=actor or persona.USER, source_locator=d.digest(body), content=body,
            occurred_at=datetime.fromtimestamp(self.now-age,timezone.utc).isoformat())
        self.db.commit()
        return eid

    def run_day(self, n, model):
        return d.update(self.root,self.scope,generate=model,now=self.now+n*d.DAY)

    def test_incremental_source_scope_and_budget(self):
        first = self.add("我昨晚在做星光湖页面")
        self.add("我是另一个用户", self.other)
        self.add("助手编的", actor=persona.GPT)
        self.add("密码是12345678")
        self.add("旧消息", age=16*d.DAY)
        result = {"items":[dict(id=first, kind="近况", text="在做星光湖页面")]}
        model = Mock(return_value=result)
        self.assertEqual(self.run_day(0,model),"updated")
        self.assertEqual([m["id"] for m in model.call_args.args[0]["messages"]],[first])
        self.assertEqual(self.run_day(0,model),"limit")
        self.assertEqual(self.run_day(1,model),"empty")
        model.assert_called_once()
        second = self.add("今天改页面颜色")
        self.assertEqual(self.run_day(1,model),"updated")
        self.assertEqual([m["id"] for m in model.call_args.args[0]["messages"]],[second])
        self.assertEqual(model.call_args.args[0]["previous"][0]["id"],first)
        self.assertIn("星光湖",d.context(self.root,self.scope,"你好",True)[0])
        self.assertFalse(d.context(self.root,self.other,"你好",True)[0])
        self.assertFalse(d.context(self.root,self.scope,"你好",False)[0])
        with patch.object(d.time,"time",return_value=self.now+15*d.DAY):
            self.assertFalse(d.context(self.root,self.scope,"你好",True)[0])

    def test_failed_generation_keeps_old_and_retries(self):
        eid = self.add("我在学画画")
        model = Mock(return_value={"items":[dict(id=eid,kind="近况",text="学画画")]})
        self.run_day(0,model)
        second = self.add("我在学游泳")
        with self.assertRaises(ValueError):
            self.run_day(1,Mock(return_value={"items":[dict(id=12345,kind="变化",text="假的")]}))
        self.assertIn("画画",d.context(self.root,self.scope,"你好",True)[0])
        self.assertEqual(self.run_day(1,model),"limit")
        self.run_day(2,model)
        self.assertEqual(model.call_args.args[0]["messages"][0]["id"],second)
        with patch.dict(os.environ,ENGRAM_DREAMING="0"):
            self.assertEqual(self.run_day(3,model),"off")
            self.assertFalse(d.context(self.root,self.scope,"你好",True)[0])

    def test_new_window_move(self):
        eid = self.add("我住在学校宿舍",age=50)
        self.run_day(0,Mock(return_value={"items":[dict(id=eid,kind="近况",text="住在学校宿舍")]}))
        self.add("我现在不住在学校了，在出租屋住")
        self.add("纠正一下，我的猫叫花花",age=.5)
        text, housing = d.context(self.root,self.scope,"我回来啦",True)
        self.assertTrue(housing)
        self.assertNotIn("宿舍",text)
        self.assertIn("出租屋",text)
        self.assertIn("花花",text)
        self.assertIn("出租屋",d.context(self.root,self.scope,"我现在住哪",False)[0])
        self.assertFalse(d.correction("如果我搬到学校宿舍呢"))
        with patch("recall_flow.build_pool") as pool:
            hook.adaptive_recall(self.db,"我现在住哪",[],False,housing,Mock())
            pool.assert_not_called()

    def test_worker_coalesces_and_checks_switch_again(self):
        self.add("我开始写日记了")
        with patch.object(d.time,"sleep") as sleep, patch.object(d,"model",return_value={"items":[]}) as m:
            self.assertEqual(d.after_turn(self.root,self.scope),"updated")
            self.assertEqual(d.after_turn(self.root,self.scope),"deferred")
            sleep.assert_called_once_with(300)
            m.assert_called_once()

    def test_offline_request_and_opt_out(self):
        import json
        from unittest.mock import patch
        eid = self.add("我正在做网页")
        with patch("llm.load_env",return_value={"DIGEST_API_KEY":"fixture"}), \
                patch("llm._usage"), patch("llm._post") as post:
            post.return_value = (json.dumps({"items":[dict(id=eid,kind="近况",text="正在做网页")]}),{})
            self.assertEqual(d.update(self.root,self.scope),"updated")
            route, messages = post.call_args.args
            self.assertEqual(route.model,"deepseek-flash")
            self.assertEqual(json.loads(messages[1]["content"])["messages"][0]["id"],eid)
            with patch.dict(os.environ,ENGRAM_DREAMING="0"):
                self.assertEqual(d.after_turn(self.root,self.scope),"off")
            post.assert_called_once()

    def test_hook_new_window(self):
        from integrations import lumen_hook as adapter
        import json, uuid
        from types import SimpleNamespace
        sid = str(uuid.uuid4())
        directory = self.root/"sessions/2026/01/01"
        directory.mkdir(parents=True)
        path = directory/f"rollout-test-{sid}.jsonl"
        path.write_text(json.dumps(dict(type="session_meta",payload=dict(
            id=sid,cwd=str(self.root),source="vscode")))+"\n",encoding="utf8")
        from integrations.session_sync import identity
        with path.open("rb") as stream:
            self.scope,_ = identity(stream,"codex",sid,str(self.root))
        eid = self.add("我最近在写诗")
        self.run_day(0,Mock(return_value={"items":[dict(id=eid,kind="近况",text="在写诗")]}))
        prompt = dict(session_id=sid,cwd=str(self.root),hook_event_name=adapter.SUBMIT,prompt="早安")
        args = SimpleNamespace(client="codex",workspace=str(self.root),trace=False,timeout=5,
                               handoff=False,nightly_subject=None)
        with patch.dict(os.environ,CODEX_HOME=str(self.root),ENGRAM_AUTO_COLLECT="0",
                        ENGRAM_CLIENT="codex"), \
                patch.object(adapter,"ROOT",self.root),patch.object(adapter,"run_child",return_value=("","empty")) as child:
            out = adapter.dispatch(args,prompt)
            self.assertIn("写诗",out["hookSpecificOutput"]["additionalContext"])
            child.assert_not_called()
            prompt["prompt"] = "我之前喜欢哪个颜色"
            adapter.dispatch(args,prompt)
            self.assertNotIn("_adaptive",child.call_args.args[1])
            (self.root/".lumen-hooks/recall.disabled").touch()
            self.assertEqual(adapter.dispatch(args,prompt),{})
            child.assert_called_once()

    def test_tiers(self):
        content = "我在星光湖约定的测试暗号是紫色海棠"
        eid = self.add(content)
        promote(self.db,subject=persona.USER,content=content,status="confirmed",fact_type="episodic",evidence_ids=[eid])
        self.db.commit()
        with patch("vectors.search_many",return_value=[]) as vec, patch("newer.superseded_by") as newer, \
                patch("rerank.judge",return_value={"need":True,"scores":[9]}) as judge, \
                patch("query_rewrite.rewrite") as rewrite, redirect_stdout(io.StringIO()) as out:
            for text in ["我回来啦","星光湖约定的测试暗号"]:
                hook.adaptive_recall(self.db,text,[],False,False,Mock())
            self.assertIn("紫色海棠",out.getvalue())
            vec.assert_not_called()
            hook.adaptive_recall(self.db,"我之前喜欢什么水果",[],True,False,Mock())
            vec.assert_called_once()
            judge.assert_not_called()
            newer.assert_not_called()
            rewrite.assert_not_called()
            hook.adaptive_recall(self.db,"去年在星光湖约定的测试暗号是什么",[],True,False,Mock())
            judge.assert_called_once()
