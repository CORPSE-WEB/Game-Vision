"""Offline checks for asynchronous capture, frame order and interruption."""

import os
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import cv2
import numpy as np

import agent
from gamesight import storage
from gamesight.frames import Stream, Timeline


def scene(index=0):
    # Abstract calibration image with reference bars and a moving textured patch.
    image = np.full((720, 1280, 3), 38, np.uint8)
    for x in range(20, 510, 48):
        image[16:58, x : x + 40] = (200, 80, 60)
    image[24:48, 980:1100] = (10, 10, 220)
    patch = np.random.default_rng(90).integers(24, 220, (360, 640, 3), np.uint8)
    image[240:600, 320:960] = np.roll(patch, -index * 4, axis=1)
    return image


class Checks(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(patch.multiple(storage, DATA=self.tmp))
        self.stack.enter_context(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.tmp)))
        self.log = []
        self.stop = threading.Event()

    def test_bounded_ordered_analysis(self):
        t = Timeline(6)
        for i in range(10):
            t.push(i * 0.1, b"jpg", np.full((63, 112), i * 15, np.uint8))
        self.assertEqual([i.index for i in t.snapshot()], list(range(5, 11)))
        self.assertEqual(t.latest().changed, 1)
        self.assertAlmostEqual(t.fps, 10)
        self.assertEqual([f.index for f in t.pair(0.35)], [6, 10])

    def test_capture_continues_while_model_is_busy(self):
        t = Timeline()
        image = scene()
        jpg = cv2.imencode(".jpg", image)[1].tobytes()
        gray = cv2.resize(image[:, :, 0], (112, 63))

        def model(*args):
            before = t.count
            time.sleep(0.27)
            self.assertGreater(t.count - before, 5)
            self.stop.set()
            return "description"

        with (
            patch.object(agent, "connect_obs", return_value=Mock()),
            patch.object(agent, "connect_ai", return_value=Mock()),
            patch.object(agent, "capture", return_value=(jpg, gray)),
            patch.object(agent, "watch_pair", side_effect=model) as watch,
            patch.object(agent, "Run") as send,
        ):
            agent.session("watch", "", self.log.append, self.stop, t)
        watch.assert_called_once()
        self.assertTrue(self.stop.is_set(), self.log)
        send.assert_not_called()
        self.assertGreater(t.count, 25)
        after = t.count
        time.sleep(0.08)
        self.assertEqual(after, t.count)

    def test_error_while_capturing(self):
        t = Timeline()

        def read():
            raise agent.Halt("lost")

        with Stream(t, read, 60, self.stop) as s:
            with self.assertRaisesRegex(agent.Halt, "lost"):
                s.next(0, lambda: None)
