"""Exercise the production local controller inside optional, isolated offline games."""

import argparse
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
from unittest.mock import patch

import cv2
import numpy as np

from gamesight import autoplay, models, realtime, storage
from gamesight.controls import Mapping, Target
from gamesight.frames import Timeline
from gamesight.observe import Stop


class Window:
    """Publish completed RGB observations as BGR. Only the input owner steps the game."""

    request_help = False

    def __init__(self, name, seed):
        self.name = name
        self.keys = Counter()
        self.held = set()
        self.steps = 0
        self.reward = 0
        self.info = {}
        self.finished = False
        self.next_at = 0
        self.last = ()
        if name == "survival":
            import crafter

            self.env = crafter.Env(seed=seed, size=(144, 144))
            image = self.env.reset()
            self.hz = 8
        else:
            import gymnasium as gym

            if name == "room":
                import miniworld  # Registers the first-person environments.

                self.env = gym.make(
                    "MiniWorld-OneRoom-v0", obs_width=160, obs_height=120
                )
                self.hz = 10
            else:
                self.env = gym.make("CarRacing-v3")
                self.hz = 35
            image, _ = self.env.reset(seed=seed)
        self.image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)

    def frame(self):
        return self.image

    def set_keys(self, keys):
        self.held = set(keys)

    def release(self):
        self.held.clear()

    def close(self):
        if hasattr(self.env, "close"):
            self.env.close()

    def check(self):
        now = time.monotonic()
        if self.finished:
            raise Stop("Episode complete.")
        if now < self.next_at:
            return True
        keys = self.held
        if self.name == "room":
            # MiniWorld has no no-op. Do not turn when controls are released.
            if not keys:
                return True
            action = {"a": 0, "d": 1, "w": 2}[next(iter(keys))]
        elif self.name == "racing":
            action = np.array(
                [0.65 * (("d" in keys) - ("a" in keys)), 0.32 * ("w" in keys), 0],
                np.float32,
            )
        else:
            mapping = {
                "a": "move_left",
                "d": "move_right",
                "w": "move_up",
                "s": "move_down",
                "e": "do",
            }
            action = self.env.action_names.index(
                mapping.get(next(iter(keys), ""), "noop")
            )
        self.next_at = now + 1 / self.hz
        self.steps += 1
        self.keys["".join(sorted(keys))] += 1
        if self.name == "survival":
            image, reward, self.finished, self.info = self.env.step(action)
        else:
            image, reward, done, expired, self.info = self.env.step(action)
            self.finished = done or expired
        self.reward += reward
        self.image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
        return True

    def outcome(self):
        if self.name == "survival":
            wood = self.info.get("inventory", {}).get("wood", 0)
            return {"wood": wood}, wood > 0 and "e" in self.keys
        if self.name == "racing":
            tiles = self.env.unwrapped.tile_visited_count
            return {"tiles": tiles}, tiles >= 12 and self.reward > 0 and any(
                "a" in keys or "d" in keys for keys in self.keys
            )
        return {
            "finished": self.finished
        }, self.finished and self.reward > 0 and "w" in self.keys


def exercise(name, seed, seconds, transfer=False):
    target = Target(1, 1, "0", name, name, name)
    calls = []

    def offline(*args, **kwargs):
        calls.append(True)
        raise ConnectionError("Local test only")

    with ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.object(storage, "DATA", Path(tmp)))
        stack.enter_context(
            patch.dict(os.environ, GV_NO_LANGUAGE_MODELS="1", XDG_RUNTIME_DIR=tmp)
        )
        game = Window(name, seed)
        stack.callback(game.close)
        for obj, key in (
            (socket.socket, "connect"),
            (socket.socket, "connect_ex"),
            (models, "client"),
            (models, "vision_chat"),
            (realtime, "advise"),
            (autoplay, "decide"),
        ):
            stack.enter_context(patch.object(obj, key, offline))
        path = Path(__file__).parent / "examples" / (name + ".realtime.json")
        config = json.loads(path.read_text())
        if transfer:
            from verify_gameplay import SDLFixture

            # Train only in the donor. No receiver actions or game state are shared.
            donor = SDLFixture()
            donor.request_help = False
            stack.callback(donor.close)
            group = "navigation_test"
            storage.atomic(
                donor.target.settings.with_suffix(".realtime.json"),
                dict(
                    transfer=group,
                    navigation="four_way",
                    strategy=False,
                    colors=dict(player=[255, 137, 39], resource=[32, 189, 255]),
                ),
            )
            controls = Mapping(("a", "d", "w", "s", "", "", "", ""), ("",) * 4)
            run = autoplay.Run(
                donor.target,
                controls,
                "play",
                "collect",
                7,
                False,
                lambda _: None,
                threading.Event(),
                Timeline(),
            )
            run.win = donor
            run.end = time.monotonic() + 7
            try:
                run.drive(None, controls.memory(donor.target), None)
            except Stop as exc:
                if str(exc) != "Session complete.":
                    raise
            finally:
                if run.rewards:
                    run.rewards.db.close()
            assert not donor.held and donor.game.count > 0
            config.update(transfer=group, route="left")
            print("Beacon Run donor collections", donor.game.count, flush=True)
        storage.atomic(target.settings.with_suffix(".realtime.json"), config)
        layout = Mapping.preset("WASD").configured(target)
        r = autoplay.Run(
            target,
            layout,
            "play",
            "auto",
            seconds,
            False,
            lambda _: None,
            threading.Event(),
            Timeline(),
            training=True,
        )
        r.win = game
        r.end = time.monotonic() + seconds
        try:
            r.drive(None, layout.memory(target), None)
        except Stop as exc:
            if str(exc) not in ("Episode complete.", "Session complete."):
                raise
        finally:
            if r.rewards:
                r.rewards.db.close()
        result, success = game.outcome()
        if transfer:
            skills = r.pipeline.replay.skills
            result["donor_support"] = skills.sources.get(donor.target.slug, {}).get(
                "approach", 0
            )
            success = success and result["donor_support"] == 4 and "d" in game.keys
        metrics = r.timing.counters()
        result.update(
            name=name,
            seed=seed,
            steps=game.steps,
            score=round(float(game.reward), 3),
            controls=dict(game.keys),
            sent=r.sent,
            live=r.confirmed,
            decisions_hz=round(metrics["decisions_hz"], 2),
            age_p95_ms=round(metrics.get("frame_age_p95_ms", 0), 2),
            language_calls=len(calls),
            held=len(game.held),
        )
        passed = bool(success and r.sent and not game.held and not calls)
        print(json.dumps(dict(**result, passed=passed)), flush=True)
        return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--games",
        nargs="+",
        choices=("room", "racing", "survival"),
        default=["room", "racing", "survival"],
    )
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    parser.add_argument("--seconds", type=int, default=12)
    parser.add_argument(
        "--transfer",
        action="store_true",
        help="Also verify Beacon Run to Crafter transfer against an opposing default route",
    )
    args = parser.parse_args()
    results = [
        exercise(name, seed, args.seconds) for name in args.games for seed in args.seeds
    ]
    if args.transfer:
        results.append(exercise("survival", 1, args.seconds, True))
    raise SystemExit(0 if all(results) else 1)
