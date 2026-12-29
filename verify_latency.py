"""Simulated decision timing with static pixels and no game or device input."""

import time
import threading
import numpy as np
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from gamesight import autoplay as a, storage
from gamesight.frames import Timeline
from gamesight.controls import Target, Mapping


class Win:
    request_help = False

    def __init__(self):
        self.held = set()
        self.frame = lambda: frame
        self.check = lambda: True

    def set_keys(self, keys):
        self.held = keys

    def release(self):
        self.held = set()


target = Target(1, 1, "1", "game", "test", "test")
layout = Mapping.preset("WASD")
frame = np.random.default_rng(7).integers(0, 255, (400, 640, 3), np.uint8)
for duration in ["wait", "tap", "step", "hold"]:
    with TemporaryDirectory() as tmp, patch.object(storage, "DATA", Path(tmp)):
        r = a.Run(
            target,
            layout,
            "play",
            "reach",
            20,
            False,
            lambda x: None,
            threading.Event(),
            Timeline(),
        )
        seen = []
        r.win = Win()
        r.end = time.monotonic() + 20

        def decide(*args):
            seen.append(time.monotonic())
            if len(seen) == 10:
                r.stop.set()
            return a.Decision(
                "fixture",
                "still" if duration == "wait" else "right",
                "none",
                "tap" if duration == "wait" else duration,
            )

        with patch.object(a, "decide", decide):
            try:
                r.drive(None, layout.memory(target))
            except a.Stop:
                pass
            finally:
                r.rewards.db.close()
        print(duration, len(seen), round(1000 * np.diff(seen).mean(), 2), "ms")
