import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import numpy as np
from gamesight.backend import lab
from gamesight.backend.lessons import Memory
from gamesight import models


class Lab(unittest.TestCase):
    def test_no_browser_capture(self):
        run=Mock(lab_enabled=True,demo_controller=False)
        run.target.browser=True
        with patch.object(lab,"Observer") as spawn:
            self.assertIsNone(lab.open_observer(run))
            spawn.assert_not_called()

    def test_adapter(self):
        self.assertIn("OutGauge",lab.adapter("BeamNG.drive"))
        self.assertIn("Universal",lab.adapter("Unknown"))

    def test_corrupt_checkpoint_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"policies"
            path.mkdir()
            np.savez(path/"test.npz",score=.91,a=[0],b=[0],c=[0],d=[0],labels=[0])
            self.assertIsNone(Memory("test",Path(root)/"games",("right|none",)).policy)

    def test_benchmark_rejects_remote(self):
        with patch.object(models.httpx,"post") as post:
            post.return_value.json.return_value={"remote_host":"example.com"}
            self.assertFalse(models.supports(Mock(),"example","vision"))
