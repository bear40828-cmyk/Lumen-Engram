import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import flags
import llm
import recall_switch
import settings_panel as panel


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / ".env"
        os.environ["ENGRAM_ENV_FILE"] = str(self.path)

    def save(self, edits, **kwargs):
        panel.save(self.path,panel.read(self.path),edits,root=self.root,**kwargs)

    def test_catalog(self):
        self.assertEqual(set(panel.LABELS),{"AUTO_RECALL","AUTO_COLLECT","DREAMING","SELF_REMEMBER"})
        example = llm.load_env(Path(panel.__file__).with_name(".env.example"))
        self.assertEqual(set(flags.DEFAULTS)|{"CLIENT"},{k[7:] for k in example if k.startswith("ENGRAM_")})
        self.assertTrue(all(not flags.on(k) for k in flags.DEFAULTS))

    def test_migration(self):
        kept = b"# keep\r\nDIGEST_API_KEY=fixture\r\nOTHER=foo\r\n"
        self.path.write_bytes(kept+b"ENGRAM_CODEX_COLLECT=1\r\nENGRAM_SELF_REMEMBER=1\r\nENGRAM_METAMEM=1\r\n")
        self.assertTrue(flags.collecting("codex"))
        recall_switch.set_enabled(False,self.root)
        self.save({},migrate=True)
        data = self.path.read_bytes()
        self.assertTrue(data.startswith(kept))
        self.assertNotIn(b"METAMEM",data)
        self.assertNotIn(b"CODEX_COLLECT",data)
        self.assertTrue(flags.on("SELF_REMEMBER"))
        self.assertTrue(flags.collecting("codex"))
        self.assertFalse(flags.collecting("dsh"))
        self.assertFalse(flags.on("DREAMING"))
        self.assertFalse(recall_switch.enabled(self.root))
        self.save({},migrate=True)
        self.assertEqual(data,self.path.read_bytes())

    def test_collection_only_one_client(self):
        with self.assertRaises(ValueError):
            self.save({"AUTO_COLLECT":"1"})
        self.save({"CLIENT":"dsh","AUTO_COLLECT":"1"})
        self.assertTrue(flags.collecting("dsh"))
        self.assertFalse(flags.collecting("codex"))
        self.save({"AUTO_COLLECT":"0"})
        self.assertFalse(flags.collecting("dsh"))
        self.assertEqual(flags.settings()[0]["CLIENT"],"dsh")

    def test_recall_marker_and_rollback(self):
        self.save({"AUTO_RECALL":"0"})
        self.assertFalse(recall_switch.enabled(self.root))
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            self.save({"AUTO_RECALL":"1"},expected_recall="1")
        with patch.object(os,"replace",side_effect=OSError),self.assertRaises(OSError):
            self.save({"AUTO_RECALL":"1","DREAMING":"1"})
        self.assertFalse(recall_switch.enabled(self.root))
        self.assertFalse(self.path.exists())

    def test_override_and_conflict(self):
        os.environ["ENGRAM_SELF_REMEMBER"]="yes"
        for change in ({"SELF_REMEMBER":"0"},{"METAMEM":"0"},{"DIGEST_API_KEY":"1"},{"CLIENT":"all"}):
            with self.assertRaises(ValueError):
                self.save(change)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"DIGEST_API_KEY=fixture")
        with self.assertRaises(ValueError):
            panel.save(self.path,None,{"DREAMING":"1"},root=self.root)
        self.assertFalse(flags.on("DREAMING"))
