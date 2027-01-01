"""Bounded lessons and feedback for game-independent controls."""

import json
from collections import deque

import cv2

from .backend.lessons import features
from .storage import atomic


class Lessons:
    """Convert sampled action chords into visual examples with short/medium/long timing."""

    def __init__(self, memory):
        self.memory = memory
        self.move = None
        self.start = 0.0
        self.samples = []

    def sample(self, frame, action, now):
        if action != self.move:
            self.finish(now)
            self.start = now
            self.move = action
        if action and (
            not self.samples
            or (action != "still|none" and now - self.samples[-1][0] >= 0.095)
        ):
            self.samples.append((now, features(frame)))
        if len(self.samples) > 12:
            # Keep memory bounded even during a very long key hold.
            _, sample = self.samples.pop(0)
            self.memory.add(sample, action, 2)

    def finish(self, now):
        elapsed = now - self.start
        level = 0 if elapsed < 0.18 else 1 if elapsed < 0.43 else 2
        for _, sample in self.samples:
            self.memory.add(sample, self.move, level)
        self.samples.clear()
        self.move = None


class Outcomes:
    """Store bounded estimates by objective, layout and visual scene."""

    def __init__(self, memory, goal_id):
        self.path = memory.path.with_suffix(".outcomes.json")
        self.goal_id = goal_id
        self.moves = set(memory.moves)
        self.rows = {}
        self.changes = 0
        if self.path.is_file():
            values = json.loads(self.path.read_text())
            if not isinstance(values, dict):
                raise ValueError("Invalid progress file")
            # Ignore malformed values from older sessions and keep the table bounded
            # even when an older installation saved more than the current limit.
            self.rows = {
                key: {
                    move: max(-6, min(6, value))
                    for move, value in row.items()
                    if isinstance(move, str) and type(value) is int
                }
                for key, row in list(values.items())[-4096:]
                if isinstance(row, dict)
            }

    def context(self, frame):
        # Quantized visual layout, separate from the higher-resolution lesson vectors.
        x = features(frame).reshape(5, 8, 4)
        small = cv2.resize(x, (3, 2), interpolation=cv2.INTER_AREA)
        return self.goal_id + "-" + (small // 48).tobytes().hex()

    def record(self, key, move, outcome):
        if (
            outcome not in ("progress", "blocked")
            or move not in self.moves
            or move == "still|none"
        ):
            return
        row = self.rows.setdefault(key, {})
        row[move] = max(
            -6, min(6, int(row.get(move, 0)) + (1 if outcome == "progress" else -1))
        )
        self.changes += 1
        while len(self.rows) > 4096:
            self.rows.pop(next(iter(self.rows)))

    def blocked(self, key, action):
        return self.rows.get(key, {}).get(action, 0) <= -2

    def hint(self, key):
        row = {
            k: v
            for k, v in self.rows.get(key, {}).items()
            if k in self.moves and isinstance(v, int)
        }
        if not row:
            return ""
        best = max(row, key=row.get)
        worst = min(row, key=row.get)
        return " ".join(
            filter(
                None,
                (
                    "Previously useful here: " + best + "." if row[best] >= 2 else "",
                    (
                        "Previously blocked here: " + worst + ". Try another approach."
                        if row[worst] <= -2
                        else ""
                    ),
                ),
            )
        )

    def save(self):
        if self.changes:
            atomic(self.path, self.rows)
            self.changes = 0


class Stuck:
    def __init__(self):
        self.history = deque(maxlen=4)

    def check(self, move, gray):
        self.history.append((move.label(), gray, move.outcome))
        if move.help_topic != "none":
            return move.help_topic
        if len(self.history) < 2:
            return ""
        if all(t[2] == "blocked" for t in list(self.history)[-2:]):
            return "strategy"
        if len(self.history) < 3:
            return ""
        recent = list(self.history)[-3:]
        if all(item[0] == "wait" for item in recent):
            return "controls"
        if all(cv2.absdiff(old, gray).mean() < 2.5 for _, old, _ in recent[:-1]):
            return "movement"
        if (
            len(self.history) == 4
            and len(set(item[0] for item in self.history)) <= 2
            and all(t[2] != "progress" for t in self.history)
            and cv2.absdiff(self.history[1][1], gray).mean() < 6
        ):
            return "strategy"
        return ""


class Demonstration:
    """Stage coarse movement examples until live gameplay has been confirmed."""

    def __init__(self):
        self.rows = deque(maxlen=600)
        self.lesson = Lessons(self)
        self.first = self.latest = None

    def add(self, descriptor, action, duration):
        self.rows.append((descriptor, action, duration))

    def observe(self, frame, action, now, jpg):
        if self.first is None:
            self.first = jpg
        self.latest = jpg
        self.lesson.sample(frame, action, now)

    def commit(self, memory, now):
        self.lesson.finish(now)
        for row in self.rows:
            memory.add(*row)
        if self.rows:
            memory.save()
        return len(self.rows)
