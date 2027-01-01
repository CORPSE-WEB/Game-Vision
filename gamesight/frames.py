"""Bounded, in-memory timelines. Capture runs independently of inference."""

import threading
import time
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class Frame:
    index: int
    start: float
    jpg: bytes
    gray: np.ndarray
    changed: float
    keys: tuple = ()
    detail: str = ""


class Timeline:
    """A single producer. Readers never hold the lock during image/model work."""

    def __init__(self, capacity=180):
        self.frames = deque(maxlen=capacity)
        self.lock = threading.Lock()
        self.count = 0
        self.first = None
        self.deadline = None
        self.error = None
        self.live_rgb = (None,None)
        self.detail = ""

    def push(self, started, jpg, gray, keys=(), rgb=None):
        with self.lock:
            prev = self.frames[-1] if self.frames else None
        change = 0.0
        if prev is not None:
            change = float(np.mean(cv2.absdiff(gray, prev.gray) > 12))
        with self.lock:
            if self.first is None:
                self.first = started
            self.count += 1
            item = Frame(
                self.count, started, jpg, gray, change, tuple(keys), self.detail
            )
            self.frames.append(item)
            self.live_rgb = (item,rgb)
        return item

    def image(self, bgr, detail="", keys=(), started=None):
        """Publish a game-window preview without retaining full size images."""
        start = started if started is not None else time.monotonic()
        h, w = bgr.shape[:2]
        width = min(w, 640)
        small = bgr if width == w else cv2.resize(
            bgr, (width, round(width * h / w)), interpolation=cv2.INTER_AREA
        )
        ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 78])
        if not ok:
            raise RuntimeError("Could not encode preview.")
        gray = cv2.resize(
            cv2.cvtColor(small, cv2.COLOR_BGR2GRAY),
            (112, 63),
            interpolation=cv2.INTER_AREA,
        )
        if detail is not None:
            self.detail = detail
        # Keep one decoded preview. Replay frames stay compressed.
        self.push(start, jpg.tobytes(), gray, keys,cv2.cvtColor(small,cv2.COLOR_BGR2RGB))

    def snapshot(self):
        with self.lock:
            return list(self.frames)

    def latest(self):
        with self.lock:
            return self.frames[-1] if self.frames else None

    @property
    def fps(self):
        with self.lock:
            if len(self.frames) < 2:
                return 0.0
            return (len(self.frames) - 1) / max(
                0.001, self.frames[-1].start - self.frames[0].start
            )

    def pair(self, seconds=0.45):
        frames = self.snapshot()
        new = frames[-1]
        old = next(
            (i for i in reversed(frames) if i.start <= new.start - seconds), frames[0]
        )
        return old, new

    def check(self):
        if self.error:
            raise self.error


class Stream:
    """Only the producer touches OBS once started. Never queue model requests."""

    def __init__(self, timeline, read, fps, stop, once=False):
        self.timeline = timeline
        self.read = read
        self.period = 1 / fps
        self.done = threading.Event()
        self.stop = stop
        self.once = once
        self.thread = threading.Thread(target=self.run, name="OBS capture", daemon=True)

    def run(self):
        try:
            due = time.monotonic()
            while not self.done.is_set() and not self.stop.is_set():
                started = time.monotonic()
                jpg, gray = self.read()
                if self.done.is_set() or self.stop.is_set():
                    break
                self.timeline.push(started, jpg, gray)
                if self.once:
                    break
                due = max(due + self.period, time.monotonic())
                self.done.wait(max(0, due - time.monotonic()))
        except Exception as e:
            self.timeline.error = e

    def next(self, since, check):
        while True:
            check()
            self.timeline.check()
            item = self.timeline.latest()
            if item and item.start >= since:
                return item
            if self.done.is_set() or self.stop.is_set():
                raise RuntimeError("Capture stopped while awaiting a frame")
            self.done.wait(0.005)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.done.set()
        self.thread.join(timeout=0.3)


def preview(jpg, width=448):
    color = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    h, w = color.shape[:2]
    small = cv2.resize(
        color, (width, round(width * h / w)), interpolation=cv2.INTER_AREA
    )
    ok, data = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 79])
    if not ok:
        raise RuntimeError("Could not encode earlier frame.")
    return data.tobytes()
