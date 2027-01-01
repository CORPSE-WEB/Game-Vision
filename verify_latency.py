"""Exercise the production worker pipeline with synthetic pixels and simulated input."""

import argparse
import json
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

import cv2
import numpy as np

from gamesight import autoplay, realtime, storage
from gamesight.controls import Mapping, Target
from gamesight.frames import Timeline
from gamesight.observe import Stop

COLORS = dict(
    player=[230, 30, 25],
    resource=[10, 190, 242],
    obstacle=[160, 36, 166],
    enemy=[24, 12, 214],
    interact=[30, 224, 15],
)


class World:
    """Scroll a textured platform only when movement succeeds. One blocking wall."""

    request_help = False

    def __init__(self):
        self.held = set()
        self.pressed = False
        self.t0 = self.prev = time.monotonic()
        self.distance = 0
        self.jumped = False
        self.hits = []
        self.commands = []
        self.attacks = []
        self.trigger = None
        self.floor = np.random.default_rng(4).integers(30, 140, (155, 640, 3), np.uint8)
        self.lock = threading.Lock()

    def frame(self):
        with self.lock:
            now = time.monotonic()
            if "d" in self.held:
                if self.distance >= 32 and not self.jumped:
                    if "space" in self.held:
                        self.jumped = True
                else:
                    self.distance += min(0.05, now - self.prev) * 150
            self.prev = now
            image = np.full((400, 640, 3), 170, np.uint8)
            image[245:] = np.roll(self.floor, -round(self.distance), axis=1)

            def draw(x, y, tag):
                cv2.rectangle(image, (x - 8, y - 8), (x + 8, y + 8), COLORS[tag], -1)

            draw(320, 225, "player")
            draw(591, 225, "resource")
            if self.distance >= 32 and not self.jumped:
                draw(375, 225, "obstacle")
            if now - self.t0 > 1.15 and self.trigger is None:
                self.trigger = now
            if self.trigger and now - self.trigger < 0.25:
                draw(380, 220, "enemy")
            return image

    def check(self):
        return True

    def set_keys(self, keys):
        with self.lock:
            self.held = set(keys)
            self.commands.append((time.monotonic(), tuple(sorted(keys))))

    def pointer(self, button, x, y, hold=False):
        self.pressed = hold
        self.attacks.append((time.monotonic(), button, x, y, tuple(self.held)))

    def release(self):
        with self.lock:
            self.pressed = False
            self.held = set()


def exercise(seconds, delay):
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(storage, "DATA", Path(temp)),
    ):
        target = Target(1, 1, "1", "fixture", "fixture", "Private fixture")
        layout = Mapping.preset("WASD")
        storage.atomic(
            target.settings.with_suffix(".realtime.json"),
            dict(kind="platform", route="right", colors=COLORS),
        )
        stop = threading.Event()
        r = autoplay.Run(
            target,
            layout,
            "play",
            "Explore right",
            seconds,
            True,
            lambda _: None,
            stop,
            Timeline(),
        )
        r.practice = True
        started = threading.Event()
        finished = threading.Event()
        calls = []

        def strategy(*args):
            calls.append(time.monotonic())
            started.set()
            stop.wait(delay)
            finished.set()
            return autoplay.Decision("delayed route", "left", "none", "step")

        r.win = w = World()
        r.end = w.t0 + seconds
        with patch.object(realtime, "advise", strategy):
            try:
                r.drive(None, layout.memory(target))
            except Stop as exc:
                if str(exc) != "Session complete.":
                    raise
            finally:
                stop.set()
                r.rewards.db.close()
                if started.is_set():
                    finished.wait(1)
        samples = [row[4] * 1000 for row in r.timing.rows]
        return dict(
            capture_fps=round(r.timeline.fps, 2),
            frames=r.timeline.count,
            perception_hz=round(r.timing.rate(r.timing.views), 2),
            decisions_hz=round(r.timing.counters()["decisions_hz"], 2),
            expired=r.timing.expired,
            overwritten=r.timing.dropped,
            input_dispatch_ms=(
                np.round(
                    np.percentile(
                        [row[3] * 1000 for row in r.timing.rows], [50, 95, 99]
                    ),
                    2,
                ).tolist()
                if samples
                else []
            ),
            sent=r.sent,
            requests=len(calls),
            terrain=r.terrain_shifts,
            obstacle_cleared=w.jumped,
            held=bool(w.held or w.pressed),
            left=sum("a" in keys for _, keys in w.commands),
            during_delay=(
                sum(calls[0] <= t < calls[0] + delay for t, _ in w.commands)
                if calls
                else 0
            ),
            first_attack_ms=(
                round(1000 * (w.attacks[0][0] - w.trigger), 2) if w.attacks else None
            ),
            simultaneous=any(
                "space" in keys and "d" in keys and b == "click"
                for _, b, x, y, keys in w.attacks
            ),
            capture_to_input_ms=(
                np.round(np.percentile(samples, [50, 95, 99]), 2).tolist()
                if samples
                else []
            ),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=4)
    parser.add_argument("--delay", type=float, default=25)
    args = parser.parse_args()
    print(json.dumps(exercise(args.seconds, args.delay), indent=2))
