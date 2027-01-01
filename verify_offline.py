"""Train a disposable GRU and fail if Play needs any language model or connection."""

import argparse
from collections import Counter
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from unittest.mock import patch

import cv2

from gamesight import autoplay, models, realtime, storage, temporal, tips
from gamesight.controls import Mapping
from gamesight.frames import Timeline
from gamesight.observe import Stop
from verify_gameplay import SDLFixture
from verify_temporal import collect


class Challenge(SDLFixture):
    """Original game and scoring. Add one test projectile to the camera feed."""

    request_help = False
    triggered = None

    def frame(self):
        frame = super().frame()
        now = time.monotonic()
        if 3 <= now - self.start < 3.27:
            if self.triggered is None:
                self.triggered = now
                self.side = 1 if self.game.x < 610 else -1
            # A closing projectile on the player's row. No access to the policy.
            x = round(self.game.x + self.side * (140 - 450 * (now - self.triggered)))
            y = round(self.game.y)
            cv2.rectangle(frame, (x - 7, y - 7), (x + 7, y + 7), (32, 32, 237), -1)
        return frame


def exercise(checkpoint, seconds):
    model = temporal.Policy(checkpoint)
    if not model.fixture:
        raise ValueError("The benchmark accepts only a simulator checkpoint")
    calls = []

    def disconnected(*args, **kwargs):
        calls.append(time.monotonic())
        raise ConnectionError("Language models and network disabled for this test")

    with ExitStack() as stack:
        # Trap attempts even if the caller catches or retries a connection failure.
        for obj, name in (
            (models, "client"),
            (models, "select"),
            (models, "vision_chat"),
            (autoplay, "decide"),
            (autoplay, "warm"),
            (autoplay, "confirm_demo"),
            (realtime, "advise"),
            (tips, "search"),
            (socket.socket, "connect"),
            (socket.socket, "connect_ex"),
        ):
            stack.enter_context(patch.object(obj, name, disconnected))
        stack.enter_context(patch.dict(os.environ, GV_NO_LANGUAGE_MODELS="1"))
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(storage, "DATA", Path(tmp)))
        game = stack.enter_context(closing(Challenge()))
        target = game.target
        storage.atomic(
            target.settings.with_suffix(".realtime.json"),
            dict(
                kind="generic",
                navigation="four_way",
                strategy=True,
                colors=dict(
                    player=[255, 137, 39],
                    resource=[32, 189, 255],
                    projectile=[32, 32, 237],
                ),
            ),
        )
        layout = Mapping(("a", "d", "w", "s", "", "", "", ""), ("", "", "", ""))
        run = autoplay.Run(
            target,
            layout,
            "play",
            "Collect the next resource",
            seconds,
            False,
            lambda _: None,
            threading.Event(),
            Timeline(),
        )
        # This private software adapter has no OS input connection. The live
        # loader continues to reject fixture weights on every desktop window.
        run.win = game
        run.fast = model
        run.practice = True
        events = []
        original = run.act

        def dispatch(d, source, *args, **kwargs):
            sent = original(d, source, *args, **kwargs)
            if sent is not False:
                events.append((time.monotonic(), source, d.direction, game.game.count))
            return sent

        run.act = dispatch
        game.start = time.monotonic()
        run.end = game.start + seconds
        try:
            run.drive(None, layout.memory(target), None)
        except Stop as exc:
            if str(exc) != "Session complete.":
                raise
        finally:
            if run.rewards:
                run.rewards.db.close()
        elapsed = time.monotonic() - game.start
        stats = run.timing.counters()
        gru = [e for e in events if e[1] == "GRU"]
        reactions = [
            e
            for e in events
            if e[1] == "Retreat" and game.triggered and e[0] >= game.triggered
        ]
        latency = 1000 * (reactions[0][0] - game.triggered) if reactions else None
        result = dict(
            seconds=round(elapsed, 2),
            frames=run.timeline.count,
            decisions_hz=round(stats["decisions_hz"], 2),
            gru_p95_ms=round(stats.get("gru_p95_ms", 0), 3),
            sources=dict(Counter(e[1] for e in events)),
            neural_directions=sorted({e[2] for e in gru}),
            collections=game.game.count,
            projectile_to_retreat_ms=round(latency, 2) if latency is not None else None,
            network_or_model_calls=len(calls),
            held=bool(game.held or game.game.held),
        )
        print(json.dumps(result, indent=2), flush=True)
        if (
            calls
            or result["held"]
            or not 20 <= stats["decisions_hz"] <= 61
            or not reactions
            or reactions[0][2] != ("left" if game.side == 1 else "right")
            or len(gru) < 0.5 * len(events)
            or len(result["neural_directions"]) < 3
            or game.game.count < seconds // 4
            or not gru
            or gru[0][0] >= game.triggered
            or gru[-1][0] < run.end - 2
            or not any(e[3] > reactions[0][3] and e[0] > reactions[0][0] for e in gru)
        ):
            raise AssertionError(
                "Offline navigation, reaction, neural continuity or release failed"
            )
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    if not 12 <= args.seconds <= 3600:
        parser.error("Choose 12 to 3600 seconds")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "demo.npz"
        collect(path, live_scale=True)
        exercise(path.with_suffix(".series.fixture.gru.npz"), args.seconds)
