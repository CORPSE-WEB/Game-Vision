import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from gamesight import storage
from gamesight.backend import metrics


class Metrics(unittest.TestCase):
    def test_export_is_opt_in_and_numeric(self):
        run = SimpleNamespace(timeline=SimpleNamespace(count=99), sent=3, confirmed=4,
                              marker_moves=1, terrain_shifts=0, goal="private")
        with tempfile.TemporaryDirectory() as folder, patch.object(storage, "DATA", Path(folder)):
            with patch.dict(os.environ, GV_METRICS="0"):
                metrics.report(run)
                self.assertFalse(list(Path(folder).iterdir()))
            with patch.dict(os.environ, GV_METRICS="1"):
                metrics.report(run)
                values = json.loads((Path(folder)/"last-session.json").read_text())
                self.assertEqual(values["input_attempts"], 3)
                self.assertTrue(all(isinstance(v,int) for v in values.values()))
                self.assertIn("gamevision_last_frames 99", (Path(folder)/"last-session.prom").read_text())
