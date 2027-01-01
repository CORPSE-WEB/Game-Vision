"""Headless application soak on the shipped game, using its SDL/software test adapter."""

import argparse
import os
from pathlib import Path
import tempfile
import threading
import time
from contextlib import closing
from unittest.mock import patch

from gamesight import storage
from gamesight.autoplay import Run
from gamesight.controls import Mapping
from gamesight.frames import Timeline
from gamesight.observe import Stop
from verify_gameplay import SDLFixture


def run(seconds):
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(storage, "DATA", Path(tmp)),
        patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp}),
        closing(SDLFixture()) as game,
    ):
        target = game.target
        storage.atomic(
            target.settings.with_suffix(".realtime.json"),
            dict(
                kind="platform",
                strategy=False,
                navigation="four_way",
                colors={"player": [255, 137, 39], "resource": [32, 189, 255]},
            ),
        )
        timeline = Timeline()
        start = time.monotonic()
        stop = threading.Event()
        next_at = 0.0

        def tell(message):
            if "progress" in message or "Recovery" in message or "blocked" in message:
                print(message, flush=True)

        layout = Mapping(("a", "d", "w", "s", "", "", "", ""), ("", "", "", ""))
        r = Run(
            target,
            layout,
            "play",
            "Collect the next resource",
            seconds,
            False,
            tell,
            stop,
            timeline,
        )
        r.win = game
        game.request_help = False
        r.end = start + seconds

        def stats():
            nonlocal next_at
            now = time.monotonic() - start
            rss = int(
                Path("/proc/self/status").read_text().split("VmRSS:")[1].split()[0]
            )
            print(
                f"{now:.1f}s frames={timeline.count} fps={timeline.fps:.2f} actions={r.sent} score={game.game.count} rss_kib={rss} held={bool(game.held)}",
                flush=True,
            )
            next_at = now + 30

        stalled = threading.Event()

        def poll():
            observed = 0
            progress = start
            while not stop.wait(0.5):
                if observed != game.game.count:
                    observed = game.game.count
                    progress = time.monotonic()
                if time.monotonic() - progress > 15:
                    stalled.set()
                    print(
                        "No collection for 15 seconds",
                        game.game.x,
                        game.game.y,
                        game.game.targets[observed % len(game.game.targets)],
                    )
                    engine = r.pipeline
                    view = engine.latest
                    c = engine.controller
                    print(
                        view.active,
                        view.unsafe,
                        view.player,
                        view.resource,
                        c.goal_reached,
                        c.stalled,
                        c.attempts,
                        c.recovery,
                        r.last_pause,
                    )
                    stop.set()
                    return
                if time.monotonic() - start >= next_at:
                    stats()

        watcher = threading.Thread(target=poll, daemon=True)
        watcher.start()
        try:
            r.drive(None, layout.memory(target), None)
        except Stop as exc:
            if not stalled.is_set() and str(exc) != "Session complete.":
                raise
        finally:
            stop.set()
            watcher.join(1)
            if r.rewards:
                r.rewards.db.close()
        stats()
        if stalled.is_set() or game.held or game.game.count < max(1, seconds // 10):
            raise RuntimeError("Insufficient collection or keys left held")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seconds", type=int, default=3600)
    run(p.parse_args().seconds)
