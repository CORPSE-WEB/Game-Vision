"""Per-game visual examples associated with mapped game actions."""

import os
import tempfile
from pathlib import Path

import cv2
import numpy as np

LIMIT = 6000
SIZE = 160


def features(bgr):
    """Keep coarse per-region edge and color statistics, never the pixels."""
    h, w = bgr.shape[:2]
    crop = bgr[h // 6 : h - h // 12, w // 6 : w - w // 6]
    view = cv2.resize(crop, (160, 100), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    dx = cv2.convertScaleAbs(cv2.Sobel(gray, cv2.CV_16S, 1, 0))
    dy = cv2.convertScaleAbs(cv2.Sobel(gray, cv2.CV_16S, 0, 1))
    color = cv2.cvtColor(view, cv2.COLOR_BGR2YCrCb)
    layers = cv2.merge([dx, dy, gray, color[:, :, 2]])
    return cv2.resize(layers, (8, 5), interpolation=cv2.INTER_AREA).reshape(-1)


class Memory:
    """Bounded nearest-neighbor classifier with distance and vote rejection."""

    def __init__(self, game, directory, moves):
        base = Path(directory)
        self.moves = moves
        ident = game
        if not ident.isalnum() or len(moves) > 255:
            raise ValueError("Invalid profile")
        self.path = base / (ident + ".npz")
        self.x = np.empty((LIMIT, SIZE), np.uint8)
        self.y = np.empty(LIMIT, np.uint8)
        self.holds = np.zeros(LIMIT, np.uint8)
        self.count = self.seen = 0
        if self.path.exists():
            with np.load(self.path, allow_pickle=False) as db:
                x, y, seen = db["features"], db["actions"], int(db["seen"].item())
                if (
                    int(db["version"].item()) != 1
                    or x.dtype != np.uint8
                    or y.dtype != np.uint8
                    or seen < 0
                    or x.shape != (min(seen, LIMIT), SIZE)
                    or y.shape != (len(x),)
                    or np.any(y >= len(self.moves))
                ):
                    raise ValueError("Bad movement model. Kept the original file.")
                self.count, self.seen = len(x), seen
                self.x[: self.count], self.y[: self.count] = x, y
                if "holds" in db:
                    hold = db["holds"]
                    if (
                        hold.shape != y.shape
                        or hold.dtype != np.uint8
                        or np.any(hold > 2)
                    ):
                        raise ValueError("Bad hold samples.")
                    self.holds[: self.count] = hold

    def add(self, descriptor, move, duration=0):
        slot = self.seen % LIMIT
        self.x[slot] = descriptor
        self.y[slot] = self.moves.index(move)
        self.holds[slot] = duration
        self.seen += 1
        self.count = min(self.seen, LIMIT)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
            np.savez_compressed(
                f,
                features=self.x[: self.count],
                actions=self.y[: self.count],
                holds=self.holds[: self.count],
                version=1,
                seen=self.seen,
            )
        os.replace(f.name, self.path)

    def suggest(self, bgr):
        prediction = self.predict(bgr)
        return prediction[0] if prediction else None

    def predict(self, bgr):
        if self.count < 5:
            return None
        sample = features(bgr)
        dist = np.abs(self.x[: self.count].astype(np.int16) - sample).mean(axis=1)
        idx = np.argpartition(dist, 4)[:5]
        if dist[idx].min() > 16:
            return None
        votes = np.bincount(
            self.y[idx], weights=1 / (1 + dist[idx]) ** 2, minlength=len(self.moves)
        )
        best = int(votes.argmax())
        if votes[best] / votes.sum() < 0.6:
            # Preserve unanimous movement when only the jump timing differs.
            choices = {self.moves[i] for i in self.y[idx]}
            for direction in ("left", "right", "up", "down"):
                if choices == {direction + "|none", direction + "|jump"}:
                    return direction + "|none", "step"
            return None
        ticks = int(np.median(self.holds[idx][self.y[idx] == best]))
        return self.moves[best], ("tap", "step", "hold")[ticks]
