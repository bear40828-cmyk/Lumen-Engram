"""Imported chat must not acquire a date, speaker or claim from the model."""
import datetime as dt
import os
import unittest
from unittest.mock import patch

import persona
from extract import distill_slice as ds
from extract import from_evidence as fe
from store.store import add_evidence, connect


class ImportedChat(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ENGRAM_VALUE_GATE="0", ENGRAM_TIMELINE="0")
        env.start()
        self.addCleanup(env.stop)
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        ds.init_baseline(self.db)
        for i, (actor, text) in enumerate([
            (persona.USER, "编辑器里有我的助手Alpha"),
            ("gpt", "不要改配置，另建一个项目。"),
            (persona.USER, "你是Alpha又不是Beta😅"),
            (persona.USER, "这段怎么没了？"),
            (persona.USER, "![图](https://example.com/private) 我没有同意改设置。"),
            (persona.USER, "这个token失效了，给我一个新的"),
            (persona.USER, "这个编辑器同步太慢，离线时根本没法干活"),
            (persona.USER, "这个编辑器目前离线"),
            (persona.USER, "GLM 处理长文很差，表格里经常漏行"),
        ]):
            add_evidence(self.db, source_kind="chat", source_actor=actor,
                         source_path="trial", source_locator=f"jsonl:conv:test#msg:{i}",
                         content=text, occurred_at=None)
        self.db.commit()
        self.chunk = ds._render_rows(self.db, ds._rows(self.db, "trial", 0))

    def fact(self, src, quote):
        return dict(src=src, subject=persona.USER, type="semantic", quote=quote,
                    content="2099年1月1日用户禁止修改配置，Alpha就是Beta")

    def test_wrong_source_and_questions(self):
        for i, q in [(1, "不要改配置，另建一个项目。"), (3, "这段怎么没了？"),
                     (4, "同意改设置"), (0, "你是Alpha又不是Beta"), (-1, "编辑器里有我的助手Alpha"),
                     (5, "这个token失效了，给我一个新的")]:
            with self.subTest(i=i):
                self.assertIsNone(fe.check(self.fact(i, q), self.chunk)[0])

    def test_assessment_is_an_event(self):
        text = self.chunk[6]["import_body"]
        fact = dict(self.fact(6, text), category="assessment", type="preference")
        self.assertIn("assessment", fe.build_prompt(fe.render(self.chunk)))
        for gate in ("0", "1"):
            with patch.dict(os.environ, ENGRAM_VALUE_GATE=gate):
                ok, why = fe.check(fact, self.chunk)
                self.assertIsNotNone(ok, why)
                self.assertEqual(ok["type"], "episodic")
                self.assertEqual(ok["quote"], text)
                self.assertIsNone(ok["occurred_at"])
        assistant = dict(self.fact(1, self.chunk[1]["import_body"]), subject="gpt", category="assessment")
        self.assertIsNone(fe.check(assistant, self.chunk)[0])
        with patch.dict(os.environ, ENGRAM_VALUE_GATE="1"):
            for index, keep in [(7, False), (8, True)]:
                fact = dict(self.fact(index, self.chunk[index]["import_body"]), category="assessment")
                ok, why = fe.check(fact, self.chunk)
                self.assertEqual(ok is not None, keep, why)

    def test_timestamp_and_link(self):
        for kind in ("chatgpt", "claude", "jsonl"):
            r = ds._render(dict(id=1, source_locator=kind + ":conv:c#msg:1",
                                source_actor=persona.USER, source_path="trial",
                                occurred_at="2021-05-01T01:00:00Z",
                                captured_at="2099-09-09T00:00:00Z", content="我的文档在这里"))
            self.assertEqual(r["occurred_at"], "2021-05-01T01:00:00Z")
            self.assertNotIn("2099", r["content"])
        self.assertNotIn("private", fe.render(self.chunk))

    def test_end_to_end(self):
        def fake(text):
            self.assertTrue(text.startswith(fe.IMPORT_MARKER))
            self.assertNotIn("宁多勿漏", fe.build_prompt(text))
            return [self.fact(0, "编辑器里有我的助手Alpha"),
                    self.fact(2, "你是Alpha又不是Beta"),
                    self.fact(3, "这段怎么没了？")], {}

        later = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
        result = ds.run(self.db, now_dt=later, caller=fake)
        self.assertEqual((result["kept"], result["dropped"]), (2, 1))
        rows = self.db.execute("SELECT content,valid_from FROM facts ORDER BY id").fetchall()
        for row, i in zip(rows, [0, 2]):
            self.assertIsNone(row["valid_from"])
            self.assertEqual(row["content"].split("原话：", 1)[1], self.chunk[i]["import_body"])
        self.assertEqual(ds.run(self.db, now_dt=later, caller=fake)["sessions"], 0)
