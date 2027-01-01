"""Transport identity, independent capture, bounded device state and rejection counters."""

import os
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from gamesight import devices, isolated
from gamesight.controls import Target
from gamesight.demo import BeaconRun
from gamesight.observe import Stop
from gamesight.performance import Timing
from gamesight.terraria_profile import hud, slope


class DeliveryTests(unittest.TestCase):
    target = Target(42, 33, "7", "game", "game", "game")

    def test_only_verified_background(self):
        self.assertEqual(devices.resolve("Automatic", self.target), "Foreground")
        self.assertEqual(devices.resolve("Automatic", self.target, True), "Background")
        for mode in ("Background", "Isolated Session", "typo"):
            with self.assertRaises(Stop):
                devices.resolve(mode, self.target)
        with self.assertRaises(Stop):
            devices.resolve("Automatic", SimpleNamespace(browser=True))
        self.assertEqual(
            devices.resolve("Background", self.target, observe=True), "Observe Only"
        )

    def test_private_identity(self):
        server = Mock()
        guest = isolated.Guest(":99", server)
        guest.game = Mock(pid=81)
        guest.game.poll.return_value = server.poll.return_value = None
        with (
            patch.dict(os.environ, DISPLAY=":99"),
            patch.object(isolated, "active", guest),
            patch("os.getpgid", return_value=81) as group,
        ):
            self.assertEqual(
                devices.resolve("Automatic", self.target), "Isolated Session"
            )
            group.return_value = 82
            with self.assertRaises(Stop):
                guest.check(self.target)
            group.return_value = 81
            server.poll.return_value = 0
            with self.assertRaises(Stop):
                guest.check(self.target)

    def test_unsupported_cannot_fall_back(self):
        w = Mock(background=True, demo_pipe=None, read_only=False)
        with self.assertRaises(Stop):
            devices.send(w, devices.Action(keys=("d",)))
        w.background = False
        with self.assertRaises(Stop):
            devices.send(w, devices.Action(triggers=(1, 0)))
        w.read_only = True
        with self.assertRaises(Stop):
            devices.send(w, devices.Action(pointer="click"))
        w.set_keys.assert_not_called()
        w.pointer.assert_not_called()

    def test_invalid_ranges(self):
        for kw in (
            dict(sticks=(0, 0, 1, -2)),
            dict(triggers=(float("nan"), 1)),
            dict(buttons=("arbitrary",)),
            dict(pointer="launch"),
            dict(x=101),
        ):
            with self.assertRaises(Stop):
                devices.Action(**kw)

    def test_combined_input_and_deadman(self):
        r, w = os.pipe()
        game = BeaconRun.__new__(BeaconRun)
        game.screen = Mock()
        game.held = set()
        game.remote = {}
        game.buffer = b""
        game.x, game.y = 120, 240
        game.aim = [0, 0]
        game.radius = 9
        game.count = game.phase = 0
        game.targets = [(440, 410)]
        game.last = time.monotonic() - 0.05
        with os.fdopen(r, "rb", 0) as stream, os.fdopen(w, "wb", 0) as pipe:
            win = Mock(background=True, held=set(), demo_direct=True, demo_pipe=pipe)
            win.layout.bound = {"d", "w"}
            win.permitted = {frozenset(["d"])}
            a = devices.Action(
                ("d",), "aim", 40, 50, ("up",), (0.2, -0.4, 0.4, 0), (0, 0.7)
            )
            devices.send(win, a)
            game.receive(stream, None)
            game.draw()
            self.assertGreater(game.x, 120)
            self.assertLess(game.y, 240)
            self.assertGreater(game.aim[0], 342)
            win.pointer.assert_not_called()
            win.set_keys.assert_not_called()
            devices.release_auxiliary(win)
            game.receive(stream, None)
            self.assertIsNone(game.pad)
            devices.send(win, a)
            game.receive(stream, None)
            with patch("time.monotonic", return_value=time.monotonic() + 0.4):
                game.draw()
            self.assertIsNone(game.pad)
            with patch("os.write", return_value=0), self.assertRaises(Stop):
                devices.send(win, a)

    def test_counts_and_diagnostics(self):
        t = Timing()
        t.selection(time.monotonic(), False)
        t.note("obscured HUD")
        t.selection(time.monotonic(), True)
        t.note("expired", rejected=True)
        self.assertEqual(t.counts(), ({"expired": 1}, {"obscured HUD": 1}))
        counts = t.counters()
        self.assertEqual(
            [
                counts[x]
                for x in [
                    "policy_checks",
                    "selected_actions",
                    "dispatched_inputs",
                    "rejected_actions",
                    "successes",
                ]
            ],
            [2, 1, 0, 1, 0],
        )
        self.assertNotIn("controller_confidence", counts)
        t.add("route", time.monotonic() - 0.02, 0.001, time.monotonic() - 0.001, True)
        self.assertEqual(t.counters()["dispatched_inputs"], 1)
        self.assertEqual(t.good, 0)
        t.outcome(5, 0)
        self.assertEqual(t.good, 1)

    def test_compact_map_requires_independent_health(self):
        a = np.zeros((497, 640, 3), np.uint8)
        cv2.rectangle(a, (568, 21), (627, 80), (38, 135, 210), 1)
        self.assertIsNone(hud(a)[0])
        a[4:10, 568:598] = (25, 28, 231)
        self.assertEqual(hud(a), (5, True, False))
        a[190:310, 220:421] = (100, 40, 50)
        self.assertTrue(hud(a)[2])

    def test_steep_drop(self):
        a = np.zeros((500, 640, 3), np.uint8)
        a[:260] = 28
        self.assertFalse(slope(a))
        a[260:280, 340:370] = 28
        a[260:316, 370:] = 28
        self.assertEqual(slope(a), "right")
        self.assertEqual(slope(cv2.flip(a, 1)), "left")

    def test_night_candidate_excludes_center_and_ground(self):
        from gamesight.terraria_profile import night_flier, slime

        frame = np.full((497, 640, 3), (12, 8, 6), np.uint8)
        frame[238:245, 314:326] = (5, 5, 15)
        frame[270:279, 326:342] = (5, 5, 15)
        frame[218:224, 373:381] = (25, 57, 16)
        self.assertIsNone(night_flier(frame))
        self.assertIsNone(slime(frame))
        frame[237:245, 376:392] = (5, 5, 15)
        self.assertAlmostEqual(night_flier(frame)[0], 60, delta=1)
        frame[210:219, 220:233] = (34, 63, 23)
        self.assertIsNotNone(slime(frame))

    def test_minimized_capture_is_refused(self):
        from gamesight.controls import GameWindow
        from gamesight.observe import TransientView

        w = GameWindow.__new__(GameWindow)
        w.client = Mock()
        w.d = Mock()
        w.d.intern_atom.return_value = 31
        w.client.get_full_property.return_value = SimpleNamespace(value=[31])
        with self.assertRaisesRegex(TransientView, "minimized"):
            w.check_visibility()

    def test_profile_rejects_target_on_trunk(self):
        from gamesight.terraria_profile import trunk

        frame = np.full((497, 640, 3), (12, 8, 6), np.uint8)
        frame[190:201, 254:270] = (5, 5, 15)
        self.assertFalse(trunk(frame, (41, 39)))
        frame[135:255, 258:266] = (6, 9, 15)
        self.assertTrue(trunk(frame, (41, 39)))
