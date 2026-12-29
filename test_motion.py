import time
import unittest
from unittest.mock import patch
from gamesight.autoplay import verified_step
from gamesight.controls import Mapping


class Motion(unittest.TestCase):
    def test_full_chord(self):
        layout = Mapping.preset("WASD")
        with patch("gamesight.autoplay.confirm_demo", return_value=True):
            for label in ("right|jump", "still|jump", "left|attack", "right|interact"):
                move = verified_step(None, "test", b"", b"", label, "hold", layout)
                self.assertEqual(
                    (move.direction + "|" + move.button, move.duration), (label, "hold")
                )

    def test_reversals(self):
        from gamesight.motion import History

        h = History()
        for i, act in enumerate(["left", "right", "left", "right"]):
            h.executed(act + "|none", i)
        self.assertTrue(h.stuck(4))
        self.assertFalse(h.stuck(20))
        h.progress(4)
        self.assertFalse(h.stuck(4))

    def test_recovery_needs_demonstrations(self):
        from gamesight.motion import History

        h = History()
        for i in range(2):
            h.executed("right|none", i)
            h.failed("right|none", i)
        self.assertTrue(h.stuck(2))
        self.assertIsNone(h.alternative([], 2))
        self.assertEqual(
            h.alternative([("right|jump", "step")], 2), ("right|jump", "step")
        )
        h.failed("right|jump", 2)
        self.assertIsNone(h.alternative([("right|jump", "step")], 3))
