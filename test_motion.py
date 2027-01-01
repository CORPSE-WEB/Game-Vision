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


class Runtime(unittest.TestCase):
    def test_bound_latest(self):
        from gamesight.motion import Lane
        import threading

        event = threading.Event()
        ready = threading.Event()

        def compute(a, i):
            ready.set()
            event.wait(1)
            return i

        lane = Lane(compute)
        lane.submit((0, 1))
        self.assertTrue(ready.wait(1))
        for i in range(2, 10):
            lane.submit((0, i))
        event.set()
        out = lane.results.get(timeout=1)
        if out[0] != 9:
            out = lane.results.get(timeout=1)
        lane.close()
        self.assertEqual(out[0], 9)
        self.assertEqual(lane.dropped, 7)

    def test_late_review_scores_original_once(self):
        from gamesight.motion import assess, History
        from gamesight.autoplay import Decision
        from unittest.mock import Mock
        from types import SimpleNamespace as NS

        run = Mock(sent=15, reward_total=0)
        run.rewards.record.return_value = -20
        t = dict(
            scored=False,
            step=2,
            sent=1,
            scene="start",
            label="right|jump",
            source="GRU",
        )
        review = Decision(
            "damage", "left", "none", "tap", outcome="progress", reward_event="damage"
        )
        for i in range(2):
            assess(run, History(), t, review, NS(index=7, start=2), "after")
        run.coach.result.assert_called_once_with(2, "blocked", "damage", -20)
        self.assertEqual(run.reward_total, -20)

    def test_controller(self):
        import numpy as np
        import tempfile, threading
        from pathlib import Path
        from unittest.mock import Mock
        from gamesight import autoplay, storage
        from gamesight.controls import Target
        from gamesight.frames import Timeline
        from gamesight.observe import Stop

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(storage, "DATA", Path(tmp)),
        ):
            target = Target(1, 2, "3", "game", "game", "game")
            layout = Mapping.preset("WASD")
            stop = threading.Event()
            run = autoplay.Run(
                target,
                layout,
                "play",
                "move",
                4,
                False,
                lambda _: None,
                stop,
                Timeline(),
            )
            run.end = time.monotonic() + 3
            frame = np.random.default_rng(3).integers(
                0, 255, (200, 380, 3), dtype=np.uint8
            )
            memory = layout.memory(target)
            from gamesight.backend.lessons import features

            for _ in range(6):
                memory.add(features(frame), "right|jump", 1)
            win = run.win = Mock(held=set(), pressed=False, request_help=False)
            win.frame.return_value = frame
            win.set_keys.side_effect = lambda keys: setattr(win, "held", set(keys))
            win.release.side_effect = lambda: win.held.clear()
            seen = []

            def review(*args):
                seen.append(run.timeline.count)
                stop.wait(2)
                return "gather"

            run.goal="auto"
            run.practice=True
            run.end=time.monotonic()+0.7
            with patch("gamesight.realtime.advise", review):
                try:
                    with self.assertRaises(Stop):
                        run.drive(None, memory)
                finally:
                    stop.set()
                    run.rewards.db.close()
            self.assertEqual(len(seen),1)
            self.assertGreater(run.timeline.count - seen[0],5)
            self.assertGreater(len(run.timing.predictions), 10)
            win.set_keys.assert_any_call({"d", "space"})
            self.assertFalse(win.held)


class Safety(unittest.TestCase):
    def test_stalled_owner(self):
        from gamesight.watch import Watch, X
        import threading
        from unittest.mock import Mock

        d = Mock()
        stop = threading.Event()
        with patch("gamesight.watch.xtest.fake_input") as send:
            watch = Watch(stop, lambda: d)
            watch.arm(time.monotonic(), [11, 12], True)
            self.assertTrue(stop.wait(0.5))
            watch.close()
            self.assertEqual(
                [c.args[1:] for c in send.call_args_list],
                [(X.KeyRelease, 11), (X.KeyRelease, 12), (X.ButtonRelease, 1)],
            )

    def test_cancelled_lease(self):
        from gamesight.watch import Watch
        import threading
        from unittest.mock import Mock

        stop = threading.Event()
        with patch("gamesight.watch.xtest.fake_input") as send:
            watch = Watch(stop, Mock)
            watch.arm(time.monotonic() + 0.5, [11], False)
            watch.cancel()
            stop.set()
            watch.close()
            send.assert_not_called()
