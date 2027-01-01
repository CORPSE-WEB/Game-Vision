import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
import numpy as np
from gamesight.autoplay import Run, Decision


class Feedback(unittest.TestCase):
    def check_event(self, outcome, event, expected, result):
        r = Mock(
            last_move="right|click",
            last_scene="a",
            track=None,
            sent=1,
            demo_controller=False,
            unresponsive=0,
            practice=False,
            reward_total=0,
        )
        r.rewards.record.return_value = 1
        r.outcomes.changes = 0
        r.stuck.check.return_value = False
        frame = NS(gray=np.zeros((8, 8), np.uint8))
        later = NS(gray=frame.gray + 10)
        move = Decision("", "still", "none", "tap", outcome=outcome, reward_event=event)
        with patch("gamesight.autoplay.tracking.response", return_value=None):
            for _ in range(2):
                Run._record_progress(r, move, frame, later, "b", None, None)
        r.outcomes.record.assert_called_once_with("a", "right|click", result)
        r.rewards.record.assert_called_once()
        self.assertEqual(r.rewards.record.call_args.args[-1], expected)
        r.coach.feedback.assert_called_once_with(
            "a", "right|click", result, expected, "b"
        )

    def test_damage(self):
        self.check_event("progress", "damage", "damage", "blocked")

    def test_block(self):
        self.check_event("blocked", "collect", "blocked", "blocked")

    def test_duplicate(self):
        self.check_event("progress", "collect", "collect", "progress")


class Control(unittest.TestCase):
    def setUp(self):
        import threading, time
        from gamesight.controls import Mapping, Target
        from gamesight.frames import Timeline

        target = Target(1, 1, "1", "game", "game", "game")
        self.r = Run(
            target,
            Mapping.preset("WASD"),
            "play",
            "test",
            30,
            True,
            lambda _: None,
            threading.Event(),
            Timeline(),
        )
        self.r.end = time.monotonic() + 20
        self.r.win = Mock(held=set(), pressed=False, request_help=False)
        self.r.win.focused.return_value = (True, 1)
        self.r.outcomes = Mock(moves=set())
        self.r.outcomes.blocked.return_value = False
        self.r.fast = Mock()
        self.r.window_until = self.r.end
        self.r.reference = NS(gray=np.zeros((20, 20), np.uint8), start=time.monotonic())

    def test_wait_beats_demonstration(self):
        r = self.r
        r.fast = None
        r.live = False
        r.mode = "preview"
        r.capture = Mock(return_value=(None, self.r.reference))
        r._review_frame = Mock(
            return_value=(
                Decision("waiting", "still", "none", "tap"),
                self.r.reference,
                ("right|jump", "hold"),
                False,
            )
        )
        r.tick = Mock(side_effect=InterruptedError)
        with self.assertRaises(InterruptedError):
            r._play_steps(None, None, None)
        self.assertEqual(r.sent, 0)
        r.win.set_keys.assert_not_called()

    def test_combo_and_correction(self):
        r = self.r
        r.fast.predict.return_value = ("right|jump", 0.95)
        move = r.temporal_step(None, self.r.reference, "a")
        r.act(move, "GRU")
        r.win.set_keys.assert_called_once_with({"d", "space"})
        r.win.held = {"d", "space"}
        r.act(Decision("reverse", "left", "none", "tap"), "GRU")
        r.win.set_keys.assert_called_with({"a"})

    def test_expired_model(self):
        import time

        r = self.r
        r.win.held = {"d"}
        r.held_until = time.monotonic() + 0.5
        r.fast.predict.side_effect = lambda *args: time.sleep(0.2)
        move = r.temporal_step(None, r.reference, "a")
        self.assertIsNone(move)
        r.win.release.assert_called()
        self.assertIsNotNone(r.fast)
        self.assertEqual(r.last_pause,"Expired prediction")

    def test_mouse_feedback_and_expiry(self):
        r = self.r
        r.act(Decision("click", "right", "click", "hold", 50, 60), "Vision")
        r.win.pointer.assert_called_once_with("click", 50, 60, hold=True)
        self.assertIn(r.last_move, r.outcomes.moves)
        r.win.pressed = True
        r.held_until = 0
        r.guard()
        r.win.release.assert_called_once()

    def test_sequences(self):
        from gamesight.temporal import Dataset, sequences
        from tempfile import TemporaryDirectory
        from pathlib import Path

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "profile.npz"
            for k in range(2):
                ds = Dataset(path, "test")
                ds.limit = 9
                for j in range(6):
                    ds.add(
                        np.zeros((100, 100, 3), np.uint8),
                        "right|jump",
                        j / 30,
                        (j * 10, 0, 100, 100, 1),
                    )
                ds.close()
            rows = list(sequences(ds.path, True))
            self.assertEqual(len(rows), 2)
            self.assertIn("buttons1+right_pointer", rows[0][2])
            self.assertEqual(list(sequences(ds.path, False))[0][2], "right|jump")


class Detection(unittest.TestCase):
    def test_padding_duplicates_and_confidence(self):
        from gamesight.backend.yolox import decode

        row = [208, 104, 208, 104, 0.9, 0.9]
        output = decode(
            np.array(
                [[row, row, [20, 380, 10, 10, 0.95, 0.95], [50, 50, 10, 10, 0.3, 0.9]]]
            ),
            ["item"],
            (208, 416, 3),
        )
        self.assertEqual(output, [["item", 0.25, 0.25, 0.75, 0.75]])

    def test_wrong_export(self):
        from gamesight.backend.yolox import decode

        with self.assertRaises(ValueError):
            decode(np.zeros((1, 5, 8)), ["item"], (200, 300))


class Training(unittest.TestCase):
    def test_combination_timing_without_validation_leak(self):
        from gamesight.temporal import Dataset, durations
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from contextlib import closing

        with TemporaryDirectory() as root:
            path = Path(root) / "demo.npz"
            with closing(Dataset(path, "test")) as ds:
                for i in range(24):
                    ds.append(
                        np.zeros(324, np.uint8),
                        "right|jump" if i % 8 < 6 else "still|none",
                        i / 10,
                    )
            self.assertEqual(durations(ds.path, set())["right|jump"], "hold")
            self.assertEqual(durations(ds.path, {ds.session}), {})
