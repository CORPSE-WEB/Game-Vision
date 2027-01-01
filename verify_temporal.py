"""Use a fresh disposable dataset. Teacher generates training labels only."""

from contextlib import closing
from pathlib import Path
import subprocess
import tempfile
import time
import numpy as np
from verify_gameplay import SDLFixture
from gamesight.temporal import Dataset, Policy
from gamesight.backend.lab import ROOT
from gamesight import temporal
from gamesight.backend.vision import beacon_move
from gamesight.controls import Mapping


def collect(path, *, live_scale=False):
    import cv2

    rng = np.random.default_rng(11)
    with closing(SDLFixture()) as game:
        for i in range(90):
            with closing(Dataset(path, "collect", "fixture")) as db:
                for n in range(220):
                    if n % 11 == 0:
                        angle = rng.uniform(0, 6.283)
                        if live_scale:
                            # Balance nearby targets and axis-aligned motion. Never
                            # reuse the test game's target list or validation labels.
                            distance = rng.uniform(42, 185 if n % 2 else 420)
                            if rng.random() < 0.50:
                                angle = np.pi / 2 * rng.integers(0, 4) + rng.uniform(
                                    -0.42, 0.42
                                )
                        else:
                            distance = rng.uniform(45, 400)
                        goal = rng.uniform([90, 140], [760, 380])
                        game.game.targets = [goal]
                        x, y = goal + [
                            np.cos(angle) * distance,
                            np.sin(angle) * distance,
                        ]
                        x, y = np.clip([x, y], [60, 125], [795, 410])
                        if np.linalg.norm(goal - [x, y]) < (78 if live_scale else 45):
                            x = 700 if goal[0] < 400 else 120
                    game.game.x, game.game.y = x, y
                    frame = game.frame()
                    move, _ = beacon_move(frame, None)
                    if live_scale:
                        frame = cv2.resize(
                            frame, (640, 374), interpolation=cv2.INTER_AREA
                        )
                    db.add(frame, move.direction + "|none", (n + n // 11 * 8) / 30)
                    if live_scale:
                        x += (goal[0] - x) / distance * 2.7
                        y += (goal[1] - y) / distance * 2.7
                    else:
                        x += np.sign(goal[0] - x) * 1.4
                        y += np.sign(goal[1] - y) * 1.4
    subprocess.run(
        [
            ROOT / "vision/bin/python",
            temporal.__file__,
            "fixture-train",
            path.with_suffix(".series.db"),
        ],
        check=True,
    )


def trial(policy, seconds=12, unrestricted=False):
    with closing(SDLFixture()) as game:
        layout = Mapping.preset("WASD")
        start = time.monotonic()
        latencies = []
        sent = 0
        try:
            while time.monotonic() - start < seconds:
                t = time.monotonic()
                frame = game.frame()
                if policy:
                    result = policy.predict(frame, t)
                    if unrestricted and not result and len(policy.history) == 5:
                        # Closed offline fixture only. Also measure an unconstrained policy.
                        probs = policy.probabilities(
                            np.asarray([policy.history], np.float32) / 255
                        )[0]
                        result = policy.labels[probs.argmax()], probs.max()
                    label = result[0] if result else "still|none"
                else:
                    label = beacon_move(frame, None)[0].direction + "|none"
                keys = set(layout.actions[label])
                game.set_keys(keys)
                sent += int(bool(keys))
                latencies.append(1000 * (time.monotonic() - t))
                time.sleep(max(0, t + 1 / 60 - time.monotonic()))
        finally:
            game.release()
        print(
            (
                ("GRU unrestricted" if unrestricted else "GRU gated")
                if policy
                else "tracker"
            ),
            len(latencies) / seconds,
            "cycles/s",
            sent,
            "active",
            game.game.count,
            "collections",
            np.percentile(latencies, [50, 95]),
            "ms p50/p95",
        )
        assert not game.held


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.npz"
        collect(path)
        trial(None)
        model = path.with_suffix(".series.fixture.gru.npz")
        if model.exists():
            trial(Policy(model))
            trial(Policy(model), unrestricted=True)
        if path.with_suffix(".series.fixture.inverse.npz").exists():
            import cv2

            video = str(Path(tmp) / "offline.avi")
            with closing(SDLFixture()) as game:
                writer = cv2.VideoWriter(
                    video, cv2.VideoWriter_fourcc(*"MJPG"), 30, (856, 500)
                )
                try:
                    for n in range(90):
                        game.game.x = 140 + 4 * n
                        writer.write(game.frame())
                finally:
                    writer.release()
            temporal.analyze(path.with_suffix(".series.db"), video, fixture=True)
