import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import flags
import llm
import settings_panel as panel


class SettingsTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / ".env"
        os.environ["ENGRAM_ENV_FILE"] = str(self.path)

    def test_catalog(self):
        example = llm.load_env(Path(panel.__file__).with_name(".env.example"))
        self.assertEqual(set(flags.DEFAULTS), set(panel.LABELS))
        self.assertEqual(sum(map(len, panel.GROUPS.values())), len(flags.DEFAULTS))
        self.assertEqual(set(flags.DEFAULTS), {k[7:] for k in example if k.startswith("ENGRAM_")})

    def test_save_and_runtime(self):
        data = b"# keep\r\nDIGEST_API_KEY=fixture\r\nENGRAM_METAMEM=off\r\nENGRAM_METAMEM=on"
        self.path.write_bytes(data)
        values, sources = panel.snapshot(data)
        self.assertEqual(values["METAMEM"], "1")
        self.assertEqual(sources["RECALL_V2"], "默认")
        panel.save(self.path, data, {"METAMEM": "0", "RECALL_V2": "hybrid"})
        saved = self.path.read_bytes()
        self.assertEqual(saved, data[:-2] + b"0\r\nENGRAM_RECALL_V2=hybrid\r\n")
        self.assertEqual(flags.raw("RECALL_V2"), "hybrid")
        self.assertFalse(flags.on("RECALL_V2"))
        self.assertFalse(flags.on("METAMEM"))
        panel.save(self.path, saved, {"RECALL_V2": "1"})
        self.assertTrue(flags.on("RECALL_V2"))

    def test_override_and_conflict(self):
        os.environ["ENGRAM_RAW_ONLY"] = "yes"
        values, sources = panel.snapshot(None)
        self.assertEqual((values["RAW_ONLY"], sources["RAW_ONLY"]), ("1", "环境变量"))
        for change in ({"RAW_ONLY": "0"}, {"DIGEST_API_KEY": "1"}, {"METAMEM": "hybrid"}):
            with self.assertRaises(ValueError):
                panel.save(self.path, None, change)
        self.assertFalse(self.path.exists())
        panel.save(self.path, None, {"VALUE_GATE": "1"})
        with self.assertRaises(ValueError):
            panel.save(self.path, None, {"VALUE_GATE": "0"})
        self.assertTrue(flags.on("VALUE_GATE"))

    def test_dependencies(self):
        values, _ = panel.snapshot(None)
        values.update(RECALL_REWRITE="1", VALUE_GATE_UNION="1", TIMELINE_CONFIRM="1")
        self.assertEqual(len(panel.warnings(values)), 3)
        values.update(RECALL_V2="hybrid", VALUE_GATE="1", TIMELINE="1")
        self.assertFalse(panel.warnings(values))
