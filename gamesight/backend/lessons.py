"""Per-game visual examples associated with mapped game actions."""

from ..storage import atomic_file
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
        self.policy = None
        checkpoint = self.path.parent.parent / "policies" / self.path.name
        if checkpoint.is_file():
            try:
                with np.load(checkpoint, allow_pickle=False) as saved:
                    if float(saved["score"]) >= 0.6:
                        self.policy = tuple(
                            saved[k] for k in ("a", "b", "c", "d", "labels")
                        )
                if self.policy is not None:
                    a, b, c, d, labels = self.policy
                    if (
                        a.shape != (SIZE, 48)
                        or b.shape != (48,)
                        or c.shape != (48, len(d))
                        or len(d) != (1 if len(labels) == 2 else len(labels))
                        or not len(d)
                        or not all(np.isfinite(v).all() for v in self.policy)
                    ):
                        raise ValueError("Invalid policy shape")
            except (ValueError, OSError, KeyError, TypeError) as exc:
                self.policy = None
                import logging

                logging.getLogger(__name__).warning(
                    "Skipping unusable movement model: %s", type(exc).__name__
                )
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
        with atomic_file(self.path, "wb") as f:
            np.savez_compressed(
                f,
                features=self.x[: self.count],
                actions=self.y[: self.count],
                holds=self.holds[: self.count],
                version=1,
                seen=self.seen,
            )

    def suggest(self, bgr):
        prediction = self.predict(bgr)
        return prediction[0] if prediction else None

    def recognizes(self, bgr):
        """Require a textured view near five examples from this exact layout."""
        if self.count < 5:
            return False
        sample = features(bgr)
        if sample.reshape(-1, 4)[:, 2].std() < 4 and sample[::4].mean() < 8:
            return False
        # Avoid promoting a lone ambiguous action vote to a scene match.
        distances, _ = cv2.batchDistance(
            sample[None, :], self.x[: self.count], cv2.CV_32S, normType=cv2.NORM_L1, K=5
        )
        return bool(distances[0, -1] <= 4 * SIZE)

    def nearby(self, bgr):
        """Require repeated close examples before proposing a recovery chord."""
        if self.count < 5:
            return []
        dist = np.abs(self.x[: self.count].astype(np.int16) - features(bgr)).mean(
            axis=1
        )
        idx = np.argsort(dist)[:32]
        idx = idx[dist[idx] <= 16]
        result = []
        for label in dict.fromkeys(self.y[idx]):
            rows = idx[self.y[idx] == label]
            if len(rows) >= 2:
                result.append(
                    (
                        self.moves[label],
                        ("tap", "step", "hold")[int(np.median(self.holds[rows]))],
                    )
                )
        return result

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
            # Ambiguous jump timing is an abstention, never a stripped chord.
            choices = {self.moves[i] for i in self.y[idx]}
            for direction in ("left", "right", "up", "down"):
                if choices == {direction + "|none", direction + "|jump"}:
                    return None
            if self.policy is not None:
                a, b, c, d, labels = self.policy
                scores = (
                    np.maximum(0, (sample.astype(np.float32) / 255) @ a + b) @ c + d
                )
                prob = (
                    1 / (1 + np.exp(-np.clip(scores, -60, 60)))
                    if len(scores) == 1
                    else np.exp(scores - scores.max())
                )
                if len(prob) == 1:
                    prob = np.array([1 - prob[0], prob[0]])
                move = int(labels[prob.argmax()])
                if (
                    0 <= move < len(self.moves)
                    and prob.max() / prob.sum() >= 0.85
                    and np.count_nonzero(self.y[idx] == move) >= 2
                    and self.moves[move]
                    in ("left|none", "right|none", "up|none", "down|none")
                ):
                    return self.moves[move], "step"
            return None
        ticks = int(np.median(self.holds[idx][self.y[idx] == best]))
        return self.moves[best], ("tap", "step", "hold")[ticks]
