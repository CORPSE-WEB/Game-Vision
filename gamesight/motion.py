"""Foreground controller. One X11 owner, independent scene and policy workers."""

import queue
import threading
import time
from collections import deque


from .backend.vision import Decision, HOLD, REWARDS, GameplayUncertain


class History:
    def __init__(self):
        self.moves = deque(maxlen=24)
        self.failures = deque(maxlen=8)
        self.avoid = {}
        self.reversals = 0
        self.since = None
        self.cooldown = 0
        self.recoveries = self.successes = self.jumps = 0

    def progress(self, t):
        self.moves.clear()
        self.failures.clear()
        self.avoid.clear()
        self.since = t
        self.cooldown = 0

    def executed(self, label, t):
        if self.since is None:
            self.since = t
        direction = label.split("|")[0].split("_")[-1]
        if direction not in ("left", "right"):
            return
        if self.moves and self.moves[-1][1] != direction:
            self.reversals += 1
        self.moves.append((t, direction))

    def failed(self, label, t):
        self.failures.append(t)
        self.avoid[label] = t + 3

    def stuck(self, t):
        recent = [d for stamp, d in self.moves if t - stamp <= 9]
        return (
            sum(t - stamp <= 7 for stamp in self.failures) >= 2
            or sum(a != b for a, b in zip(recent, recent[1:])) >= 3
        )

    def alternative(self, choices, t):
        if t < self.cooldown:
            return None
        return next((item for item in choices if self.avoid.get(item[0], 0) <= t), None)


class Lane:
    """Only one pending image and one result. Reset by retiring the lane."""

    def __init__(self, fn):
        self.fn = fn
        self.jobs = queue.Queue(1)
        self.results = queue.Queue(1)
        self.dropped = 0
        self.done = False
        self.thread=threading.Thread(target=self.loop, daemon=True, name="movement")
        self.thread.start()

    def submit(self, item):
        if self.replace(self.jobs, item):
            self.dropped += 1

    @staticmethod
    def replace(q, item):
        try:
            q.get_nowait()
            replaced = True
        except queue.Empty:
            replaced = False
        q.put_nowait(item)
        return replaced

    def loop(self):
        while True:
            item = self.jobs.get()
            if item is None or self.done:
                return
            start = time.monotonic()
            try:
                output = self.fn(*item)
            except Exception as exc:
                output = exc
            if self.done:
                return
            self.replace(self.results, (item[1], output, time.monotonic() - start))

    def close(self):
        self.done = True
        self.submit(None)


def validated(layout, label, duration, evidence):
    if label not in layout.actions or duration not in HOLD:
        raise GameplayUncertain("Unmapped demonstration")
    return Decision(evidence, *label.split("|"), duration)


def assess(r, h, ticket, review, after, next_key):
    """The paired images describe a specific earlier command, even after replacement."""
    if ticket is None or ticket["scored"] or after.start <= ticket["sent"]:
        return
    ticket["scored"] = True
    step, label, scene = ticket["step"], ticket["label"], ticket["scene"]
    event = review.reward_event
    outcome = review.outcome
    if REWARDS.get(event, 0) < 0:
        outcome = "blocked"
    elif outcome == "blocked":
        event = "blocked"
    elif (
        event in ("collect", "craft", "kill", "dodge", "progress")
        or outcome == "progress"
    ):
        if after.start - ticket["sent"] < 0.07 or ticket["same"]:
            return
        outcome = "progress"
        if event == "unclear":
            event = "progress"
    else:
        return
    now = time.monotonic()
    if outcome == "blocked":
        h.failed(label, now)
    else:
        h.progress(now)
        if ticket["source"] == "Recovery":
            h.successes += 1
        if label.endswith("|jump"):
            h.jumps += 1
    if r.coach:
        r.coach.result(step, outcome, event, REWARDS.get(event, 0))
        r.coach.observed(step, after.index, "visual assessment")
        r.coach.feedback(scene, label, outcome, event, next_key)
    r.outcomes.record(scene, label, outcome)
    r.reward_total += r.rewards.record(
        r.reward_key or r.game or r.target.title, scene, label, event
    )
