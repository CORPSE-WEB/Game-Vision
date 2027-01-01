"""Game-independent profile, navigation and evidence regression tests."""

import json
from dataclasses import replace
import tempfile
import threading
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np

from gamesight import storage, motion
from gamesight.autoplay import Run
from gamesight.backend.vision import Decision
from gamesight.controls import Mapping, Target
from gamesight.frames import Timeline
from gamesight.profiles import Profile, Detector, View
from gamesight.reflex import Applied, Intent, Controller, outcome
from gamesight.observe import Stop
from gamesight.entities import Track
from gamesight.replay import Replay


class Universal(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(storage, "DATA", Path(folder)))
        self.target = Target(1, 2, "3", "free-game", "Game", "Learning")
        self.default = Mapping.preset("WASD")
        self.settings = self.target.settings.with_suffix(".realtime.json")
        self.frame = Timeline().push(10, b"", np.zeros((63, 112), np.uint8))
        self.v = View(self.frame, "a", True, player=(50, 50))

    def setup_profile(self, config, mouse=False):
        if isinstance(config, str):
            config = json.loads(
                (Path("examples") / (config + ".realtime.json")).read_text()
            )
        storage.atomic(self.settings, config)
        self.p = Profile.load(self.target)
        self.layout = self.default.configured(self.target)
        r = Run(
            self.target,
            self.layout,
            "play",
            "auto",
            10,
            mouse,
            lambda _: None,
            threading.Event(),
            Timeline(),
        )
        r.history = motion.History()
        self.mem = self.layout.memory(self.target)
        self.replay = Replay(self.mem, self.target.slug, r.goal, self.p)
        self.c = Controller(r, self.p, self.replay)
        return self.c

    def later(self, t=0.3, **kw):
        return replace(self.v, frame=replace(self.frame, start=10 + t, index=2), **kw)

    def test_profiles_require_unambiguous_camera_and_validated_keys(self):
        for data in (
            {"controls": {"left": "a", "right": "a"}},
            {"sensors": {"hud": {"mode": "center"}}},
            {"experiments": ["click"]},
            {"anchor": [30, 50]},
            {"navigation": "steer"},
            {"tolerance": True},
            {"track_travel": True},
            {"pickup": "interact"},
            {"controls": {"left": "F8"}},
            {"sensors": {"path": {"low": [80, 80, 80], "high": [0, 0, 0]}}},
        ):
            with self.subTest(data=data), self.assertRaises((Stop, ValueError)):
                self.setup_profile(data)
        for name in ("cs2", "chrome", "firefox"):
            self.target = replace(self.target, exe=name)
            self.settings = self.target.settings.with_suffix(".realtime.json")
            with self.assertRaises(Stop):
                self.setup_profile("room")

    def test_screen_geometry_and_racing_steering(self):
        c = self.setup_profile("racing")
        d = Detector(self.p)
        frame = np.zeros((96, 96, 3), np.uint8)
        frame[69:72, 48] = (20, 20, 100)
        frame[46:54, 47:57] = 104
        t = Timeline()
        for i in range(3):
            t.image(frame, started=10 + i * 0.02)
            view = d.inspect(frame, t.latest(), "road")
        self.assertTrue(view.active)
        self.assertEqual(c.plan(view).move.direction, "up_right")
        self.assertEqual(self.layout.actions["up_right|none"], ("w", "d"))
        self.assertIsNone(c.plan(replace(view, path=None)))
        self.assertIsNone(c.plan(replace(view, wall="right")))
        self.assertIsNone(c.plan(replace(view, frame=replace(view.frame, start=13))))
        frame[68:75] = 0
        self.assertTrue(d.inspect(frame, t.latest(), "lost").unsafe)

    def test_camera_scan_bounded_and_never_scores_a_turn(self):
        c = self.setup_profile("room")
        v = replace(self.v, navigation="egocentric")
        first = c.plan(v)
        a = Applied(1, first, v, 10)
        c.applied(a)
        self.assertEqual(first.move.direction, "left")
        self.assertIsNone(c.plan(self.later(4)))
        self.assertIsNone(outcome(a, self.later()))
        self.assertEqual(
            c.plan(self.later(5, resource=(89, 51))).move.direction, "right"
        )
        self.assertEqual(c.plan(self.later(6, resource=(48, 55))).move.direction, "up")
        self.assertIsNone(c.plan(self.later(7, resource=(48, 55), unsafe=True)))

    def test_visual_search_does_not_transfer_arbitrary_keys(self):
        c = self.setup_profile("survival")
        v = replace(self.v, resource=(50, 61))
        d = c.plan(v)
        self.assertEqual(d.move.direction, "down")
        c.applied(Applied(1, d, v, 10))
        self.assertEqual(
            c.plan(self.later(0.15, resource=(50, 61))).move.button, "interact"
        )
        self.assertNotIn("attack", self.layout.buttons)
        self.assertEqual(self.layout.decode({"e"}), "still|interact")
        self.assertEqual(self.layout, self.layout.configured(self.target))
        self.assertEqual(self.default.memory(self.target).path, self.mem.path)

    def test_probes_are_single_use_local_and_improve_on_verified_results(self):
        config = dict(
            experiments=["left", "up"],
            colors={"player": [1, 1, 1], "hud": [3, 3, 3]},
            track_travel=True,
        )

        def player(y):
            return Track("player", 1, (50, y), (0, 0), 1, 10, 3, "color")

        for i in range(2):
            c = self.setup_profile(config)
            v = replace(self.v, tracks=(player(50),))
            first = c.plan(v)
            self.assertEqual(first.move.direction, "left")
            c.applied(Applied(1, first, v, 10))
            self.assertIsNone(c.plan(self.later(0.05, wall="left")))
            self.assertEqual(c.evaluate(self.later(0.3))[1], "blocked")
            second = c.plan(self.later(0.31, tracks=(player(50),)))
            self.assertEqual(second.move.direction, "up")
            c.applied(Applied(2, second, replace(v, track_travel=True), 10.32))
            self.assertEqual(
                c.evaluate(self.later(0.62, player=(50, 40), tracks=(player(40),)))[1],
                "progress",
            )
            self.assertIsNone(c.plan(self.later(0.78)))
            self.replay.save()
        c = self.setup_profile(config)
        self.assertEqual(c.plan(self.v).move.direction, "up")
        self.assertIsNone(c.plan(replace(self.v, active=False)))
        self.assertIsNone(c.plan(replace(self.v, unsafe=True)))
        c.r.allow_experiments = False
        self.assertIsNone(c.plan(self.v))

    def test_semantic_transfer_requires_evidence_and_local_setbacks_override(self):
        self.setup_profile({"transfer": "peers", "route": "left"})
        for skill, event, button, before, after in (
            (
                "strike",
                "kill",
                "attack",
                dict(enemy=(55, 50)),
                dict(signals=frozenset({"kill"})),
            ),
            (
                "aim",
                "kill",
                "click",
                dict(enemy=(55, 50)),
                dict(signals=frozenset({"kill"})),
            ),
            (
                "harvest",
                "collect",
                "interact",
                dict(resource=(55, 50)),
                dict(signals=frozenset({"collect"})),
            ),
            (
                "approach",
                "progress",
                "none",
                dict(resource=(85, 50)),
                dict(player=(55, 50), resource=(85, 50)),
            ),
            (
                "vault",
                "progress",
                "jump",
                dict(wall="right", resource=(85, 50)),
                dict(player=(55, 50), resource=(85, 50)),
            ),
        ):
            v = replace(self.v, **before)
            a = Applied(
                1,
                Intent(Decision("", "right", button, "tap"), "Route", 20, "wall"),
                v,
                10,
            )
            self.assertIsNone(outcome(a, self.later(0.01)))
            result = outcome(a, self.later(**after))
            self.assertEqual(result[0], event)
            for i in range(4):
                self.replay.skills.observe(a, *result)
                self.replay.record(a.intent.state, a.intent.label, event)
                self.replay.save()
                peer = Replay(self.mem, "other", "new", self.p)
                self.assertEqual(peer.skills.prefers(skill), i == 3)
            peer.skills.observe(a, "damage", "health")
            self.assertFalse(peer.skills.prefers(skill))
        self.assertEqual(peer.samples.__len__(), 0)
        self.assertNotIn("right", peer.skills.path.read_text())
        control = Controller(self.c.r, self.p, Replay(self.mem, "other", "new", self.p))
        self.assertEqual(
            control.plan(replace(self.v, resource=(85, 50))).move.direction, "right"
        )

    def test_side_route_and_vertical_threat(self):
        c = self.setup_profile("survival")
        v = replace(self.v, wall="right", resource=(90, 50))
        action = c.plan(v)
        self.assertEqual(action.source, "Detour")
        c.applied(Applied(1, action, v, 10))
        next_move = c.plan(replace(self.later(0.35), wall="right", resource=(90, 50)))
        self.assertNotEqual(action.move.direction, next_move.move.direction)
        self.assertEqual(c.plan(self.later(0.52, enemy=(50, 55))).move.direction, "up")
