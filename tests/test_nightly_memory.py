from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from store.store import add_evidence, connect, promote, record_tier, relate

SCRIPT = Path(__file__).resolve().parents[1] / "integrations" / "nightly_memory.py"


class NightlyMemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.workspace = self.dir / "client"
        self.workspace.mkdir()
        self.db = self.dir / "engram.db"
        self.snapshot = self.dir / "nightly.json"
        self.con = connect(self.db)
        self.addCleanup(self.con.close)
        self.since = datetime.now(timezone.utc) - timedelta(minutes=5)
        self.subject = "tester"

    def entry(self, tag, *, summary=None, subject=None, verified=True, same_root=False, old=False):
        subject = subject or self.subject
        fid = promote(self.con, subject=subject, fact_type="semantic",
                      content="〔归纳〕" + (summary or f"合成样例 {tag}"))
        parents = []
        for i in range(2):
            eid = add_evidence(
                self.con, source_kind="chat", source_actor=subject,
                source_locator=f"L{i + 1}", source_path=f"/fixture/{tag}.jsonl",
                verification_status="verified" if verified else "uncertain",
                content=f"原话样例 {tag}-{i}")
            record_tier(self.con, eid, "primary", f"{tag}:{0 if same_root else i}")
            child = promote(self.con, subject=subject, fact_type="episodic",
                            content=f"事件样例 {tag}-{i}", evidence_ids=[eid])
            relate(self.con, fid, child, "derived_from")
            parents.append(child)
        stamp = self.since - timedelta(minutes=1) if old else datetime.now(timezone.utc)
        self.con.execute(
            "INSERT INTO cluster_summary_log (members_hash,size,own_count,outcome,summary_fact_id,created_at) "
            "VALUES (?,2,2,'summary',?,?)", (tag, fid, stamp.isoformat()))
        self.con.commit()
        return fid, parents

    def cli(self, *rest, payload=None, env=None):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", str(self.db), "--snapshot", str(self.snapshot),
             "--subject", self.subject, *rest],
            input=json.dumps(payload), capture_output=True, text=True, check=True, timeout=8,
            env={**os.environ, "CC_SESSION_KEY": "", **(env or {})},
        )
        self.assertEqual(proc.stderr, "")
        return json.loads(proc.stdout)

    def publish(self, apply=True):
        return self.cli("publish", "--since", self.since.isoformat(), *(["--apply"] if apply else []))

    def startup(self, *, env=None, **payload):
        return self.cli("session-start", "--workspace", str(self.workspace), env=env, payload={
            "hook_event_name": "SessionStart", "source": "startup", "cwd": str(self.workspace),
            "session_id": "fake", "transcript_path": "/do-not-read-this", **payload,
        })

    def test_nightly_to_startup_via_cli(self):
        self.entry("this-run", summary="偏好有上下文的短交接。")
        self.entry("earlier-run", summary="上个批次", old=True)
        self.entry("someone-else", summary="不属于此用户", subject="someone")
        self.entry("one-source", summary="同源复述", same_root=True)
        self.entry("unverified", summary="核验没通过", verified=False)
        self.assertEqual(self.publish(apply=False), {"selected": 1, "published": False})
        self.assertFalse(self.snapshot.exists())
        self.assertEqual(self.publish(), {"selected": 1, "published": True})
        self.assertNotIn("偏好", self.snapshot.read_text())
        packet = self.startup()["hookSpecificOutput"]
        self.assertEqual(packet["hookEventName"], "SessionStart")
        s = packet["additionalContext"]
        self.assertIn("偏好有上下文的短交接", s)
        self.assertIn("待核归纳", s)
        self.assertEqual(s.count("ev_"), 2)
        self.assertNotIn("/fixture/", s)
        self.assertNotIn("不属于此用户", s)

    def test_scope_resume_compact_cron_and_stale_snapshot(self):
        self.entry("a")
        self.publish()
        for data in [{"source": "resume"}, {"source": "compact"}, {"source": "clear"},
                     {"cwd": str(self.dir)}, {"hook_event_name": "UserPromptSubmit"}]:
            self.assertEqual(self.startup(**data), {})
        self.assertEqual(self.startup(env={"CC_SESSION_KEY": "foo#cron:bar"}), {})
        snapshot = json.loads(self.snapshot.read_text())
        snapshot["end"] = (self.since - timedelta(days=2)).isoformat()
        self.snapshot.write_text(json.dumps(snapshot))
        self.assertEqual(self.startup(), {})

    def test_correction_and_disputed_support_invalidate_published_snapshot(self):
        first, _ = self.entry("summary-disowned")
        _, parents = self.entry("support-corrected")
        self.publish()
        self.con.execute("INSERT INTO stances (fact_id,actor,stance,created_at) VALUES (?,?,?,?)",
                         (first, self.subject, "disown", self.since.isoformat()))
        self.con.execute("UPDATE facts SET status='invalid' WHERE id=?", (parents[0],))
        self.con.commit()
        self.assertEqual(self.startup(), {})

    def test_mixed_speaker_support_after_publish_is_blocked(self):
        _, parents = self.entry("mixed")
        self.assertEqual(self.publish()["selected"], 1)
        ev = add_evidence(self.con, source_kind="chat", source_actor="claude",
                          source_locator="foreign", content="助手转述", verification_status="verified")
        self.con.execute("INSERT INTO fact_evidence(fact_id,evidence_id,role) VALUES (?,?,'support')",
                         (parents[0], ev))
        self.con.commit()
        self.assertEqual(self.startup(), {})

    def test_soft_stale_mark_rerendered_against_current_db(self):
        _, parents = self.entry("old")
        self.publish()
        new = promote(self.con, subject=self.subject, fact_type="episodic", content="更新的记录")
        self.con.execute("INSERT INTO fact_stale_marks (old_fact_id,new_fact_id,judged_by,created_at) "
                         "VALUES (?,?,?,?)", (parents[0], new, "manual", self.since.isoformat()))
        self.con.commit()
        self.assertEqual(self.startup(), {})

    def test_short_entries_can_exceed_three_and_empty_replaces_previous(self):
        for i in range(6):
            self.entry(str(i))
        self.assertEqual(self.publish()["selected"], 6)
        self.assertEqual(self.startup()["hookSpecificOutput"]["additionalContext"].count("待核归纳"), 6)
        self.since = datetime.now(timezone.utc)
        self.assertEqual(self.publish()["selected"], 0)
        self.assertEqual(self.startup(), {})
        self.snapshot.write_text("{not json")
        self.assertEqual(self.startup(), {})

    def test_total_budget_includes_evidence_and_skips_long_entries_without_truncation(self):
        self.entry("short", summary="剩余预算可以装短条。")
        messages = [f"第 {i} 条完整信息。" + "甲" * 295 + "结束。" for i in range(5)]
        for i, msg in enumerate(messages):
            self.entry(f"long{i}", summary=msg)
        self.entry("too-long", summary="超" * 790)
        self.assertEqual(self.publish()["selected"], 2)
        ctx = self.startup()["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(ctx), 800)
        self.assertIn("剩余预算可以装短条。", ctx)
        self.assertIn(messages[-1], ctx)
        self.assertNotIn(messages[-2], ctx)
        self.assertNotIn("超" * 20, ctx)

    def test_same_topic_shared_source_and_unlabelled_distinct_text(self):
        _, keys1 = self.entry("duplicate-topic-first")
        _, keys2 = self.entry("duplicate-topic-new")
        self.entry("different-unlabelled")
        _, parents1 = self.entry("shared-root-first")
        _, parents2 = self.entry("shared-root-new")
        for fid in keys1 + keys2:
            self.con.execute(
                "INSERT INTO fact_key_map (fact_id,fact_key,built_at) VALUES (?,?,?)",
                (fid, "topic.example", self.since.isoformat()),
            )
        for i, fid in enumerate([parents1[0], parents2[0]]):
            self.con.execute(
                "UPDATE evidence_tier SET origin_root='same-record' WHERE evidence_id IN "
                "(SELECT evidence_id FROM fact_evidence WHERE fact_id=?)", (fid,),
            )
        self.con.commit()
        self.assertEqual(self.publish()["selected"], 3)
        ctx = self.startup()["hookSpecificOutput"]["additionalContext"]
        for kept in ["duplicate-topic-new", "shared-root-new", "different-unlabelled"]:
            self.assertIn(kept, ctx)
        for skipped in ["duplicate-topic-first", "shared-root-first"]:
            self.assertNotIn(skipped, ctx)


if __name__ == "__main__":
    unittest.main()
