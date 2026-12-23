"""Game-independent control checks that never access a display or an input driver."""

import json
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

from gamesight import storage, tracking
from gamesight.autoplay import Decision, Run, fresh, parse, schema
from gamesight.controls import KEYS, PRESETS, Mapping, Target
from gamesight.frames import Timeline
from gamesight.lessons import features
from gamesight.observe import Stop


class GeneralTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = patch.object(storage, "DATA", Path(tmp.name))
        p.start()
        self.addCleanup(p.stop)
        self.target = Target(
            10, 123, "33", "/opt/game", "GameClass", "A different game"
        )
        self.layout = Mapping.preset("WASD")
        self.response = {
            "evidence": "Character jumping",
            "state": "playing",
            "direction": "up_right",
            "button": "jump",
            "duration": "tap",
        }

    def test_window_lock(self):
        self.assertTrue(self.target.same(replace(self.target, title="Score 2")))
        for k, v in (
            ("xid", 9),
            ("pid", 5),
            ("birth", "55"),
            ("exe", "new"),
            ("kind", "other"),
        ):
            self.assertFalse(self.target.same(replace(self.target, **{k: v})))

    def test_bindings(self):
        for preset in PRESETS:
            layout = Mapping.preset(preset)
            for n, keys in layout.actions.items():
                self.assertEqual(layout.decode(keys), n)
                self.assertTrue(set(keys) <= set(KEYS))
                self.assertLessEqual(len(keys), 3)
        self.assertIsNone(self.layout.decode(["a", "d"]))
        self.assertEqual(self.layout.decode(["w", "d", "space"]), "up_right|jump")

    def test_disallow_shortcuts(self):
        for key in ("Return", "F8", "Alt_L", "Control_L", "Escape", "Tab", "d"):
            with self.assertRaises(ValueError):
                replace(self.layout, keys=(key, *self.layout.keys[1:]))

    def test_profiles(self):
        layout = replace(self.layout, profile="training")
        self.target.save(layout)
        self.assertEqual(layout, self.target.load())
        model = layout.memory(self.target)
        image = np.full((350, 550, 3), 72, np.uint8)
        for i in range(6):
            model.add(features(image), "down_left|special")
        model.save()
        self.assertEqual(layout.memory(self.target).suggest(image), "down_left|special")
        self.assertEqual(self.layout.memory(self.target).count, 0)
        self.assertEqual(layout.memory(replace(self.target, kind="another")).count, 0)
        self.assertEqual(Mapping.preset("Arrows").memory(self.target).count, 0)

    def test_bad_decision(self):
        for change in (
            {"button": "click"},
            {"duration": "forever"},
            {"direction": "shell"},
            {"state": "menu"},
            {"state": "other"},
            {"state": "uncertain"},
            {"evidence": "login screen"},
            {"extra": True},
        ):
            with self.assertRaises(Stop):
                parse(json.dumps(self.response | change), self.layout, False)
        with self.assertRaises(Stop):
            parse(json.dumps(self.response), Mapping.preset("Platform"), False)

    def test_controlled_mouse(self):
        self.assertNotIn(
            "click", schema(self.layout, False)["properties"]["button"]["enum"]
        )
        data = self.response | {"button": "click", "x": 43, "y": 82}
        self.assertEqual(parse(json.dumps(data), self.layout, True).x, 43)
        for x in (True, -1, 101, "0"):
            with self.assertRaises(Stop):
                parse(json.dumps(data | {"x": x}), self.layout, True)

    def test_readonly_modes(self):
        for mode in ("preview", "predict", "teach"):
            r = Run(
                self.target,
                self.layout,
                mode,
                "goal",
                5,
                True,
                Mock(),
                threading.Event(),
                Timeline(),
            )
            r.win = Mock(held=set())
            r.act(Decision("image", "up_right", "jump", "step"), "Qwen")
            r.act(Decision("image", "still", "click", "tap"), "Qwen")
            self.assertEqual(r.sent, 0)
            r.win.set_keys.assert_not_called()
            r.win.pointer.assert_not_called()

    def test_short_press_release(self):
        r = Run(
            self.target,
            self.layout,
            "play",
            "goal",
            5,
            False,
            Mock(),
            threading.Event(),
            Timeline(),
        )
        r.win = Mock(held=set())
        r.act(Decision("image", "up_right", "jump", "step"), "Qwen")
        r.win.set_keys.assert_called_once_with({"w", "d", "space"})
        r.win.held = {"w", "d", "space"}
        r.held_until = time.monotonic() - 1
        r.guard()
        r.win.release.assert_called_once()
        with self.assertRaises(Stop):
            r.act(Decision("image", "still", "click", "step"), "Qwen")

    def test_click_motion_check(self):
        t = Timeline()
        a = np.zeros((63, 112), np.uint8)
        b = a.copy()
        b[28:36, 53:60] = 240
        before = t.push(time.monotonic(), b"", a)
        after = t.push(time.monotonic(), b"", b)
        self.assertTrue(fresh(before, after))
        self.assertFalse(fresh(before, after, True, (50, 50)))
        self.assertFalse(fresh(replace(before, start=before.start - 6), after))

    def test_object_directions(self):
        img = np.zeros((360, 640, 3), np.uint8)
        cv2.circle(img, (320, 180), 16, (255, 50, 0), -1)
        cv2.circle(img, (351, 180), 16, (0, 215, 255), -1)
        objects = tracking.objects(img)
        self.assertEqual(tracking.direction(objects, "blue", "yellow"), "right")
        self.assertEqual(tracking.direction(objects, "yellow", "blue"), "left")
        self.assertIsNone(tracking.direction(objects, "green", "yellow"))
        self.assertEqual(tracking.objects(np.zeros_like(img)), {})


if __name__ == "__main__":
    unittest.main()
