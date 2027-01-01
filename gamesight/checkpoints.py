"""Compare live GRU outcomes per objective. Roll back only between sessions."""

import hashlib
import json
import os
from pathlib import Path
import shutil
from . import storage
from .controls import identity


def version(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Trial:
    """Guard a sampled policy against sustained regression. Ignore unknown outcomes."""

    def __init__(self, path, goal):
        self.path = Path(path)
        self.previous = self.path.with_suffix(".previous.npz")
        self.history = self.path.with_suffix(
            "." + identity(goal.strip().casefold()) + ".live.json"
        )
        self.version = version(self.path)
        self.ratings = []

    def result(self, action, reward):
        if action.intent.source == "GRU" and reward:
            self.ratings.append(1 if reward > 0 else 0)
            self.ratings = self.ratings[-40:]

    def finish(self):
        if not self.ratings or version(self.path) != self.version:
            return False
        from .temporal import Policy

        data = {}
        if self.history.exists():
            loaded = json.loads(self.history.read_text())
            if isinstance(loaded, dict):
                data = {
                    k: v[-40:]
                    for k, v in loaded.items()
                    if isinstance(v, list) and all(x in (0, 1) for x in v)
                }
        scores = (data.get(self.version, []) + self.ratings)[-40:]
        data[self.version] = scores
        old = version(self.previous) if self.previous.is_file() else None
        storage.atomic(
            self.history, {k: v for k, v in data.items() if k in (old, self.version)}
        )
        if old == self.version or len(scores) < 12:
            return False
        baseline = data.get(old, [])
        # A high sustained failure rate is sufficient even without a live baseline.
        limit = max(
            0.2, sum(baseline) / len(baseline) - 0.25 if len(baseline) >= 12 else 0.0
        )
        if sum(scores[-12:]) / 12 > limit:
            return False
        if not old:
            os.replace(self.path, self.path.with_suffix(".quarantined.npz"))
            return True
        if Policy(self.previous).fixture:
            raise ValueError("Cannot restore a fixture checkpoint")
        with (
            storage.atomic_file(self.path.with_suffix(".quarantined.npz"), "wb") as out,
            self.path.open("rb") as src,
        ):
            shutil.copyfileobj(src, out)
        os.replace(self.previous, self.path)
        return True
