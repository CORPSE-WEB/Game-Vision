"""Local-only time series. The training interpreter never receives an input device."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid
import zlib

import cv2
import numpy as np

STEPS = 5


def features(frame, rich=False):
    image = cv2.resize(frame, (96, 54), interpolation=cv2.INTER_AREA)
    grid = cv2.resize(image, (12, 8), interpolation=cv2.INTER_AREA).reshape(-1)
    # Generic hue distribution and spatial moments, without class labels.
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    y, x = np.nonzero((hsv[:, :, 1] > 115) & (hsv[:, :, 2] > 140))
    bins = hsv[y, x, 0] // 15
    counts = np.bincount(bins, minlength=12)
    moments = [
        np.bincount(bins, weights=coord, minlength=12) * 255 / n / np.maximum(1, counts)
        for coord, n in ((x, 96), (y, 54))
    ]
    parts = [grid, *moments, counts.clip(0, 255)]
    if rich:
        # A second set of spatial moments preserves small, saturated objects.
        # Isolate solid regions from outlines, text and translucent HUDs.
        hsv = cv2.cvtColor(
            cv2.resize(frame, (240, 135), interpolation=cv2.INTER_AREA),
            cv2.COLOR_BGR2HSV,
        )
        solid = cv2.inRange(hsv, (0, 173, 180), (179, 255, 255))
        solid[:16] = 0
        solid[-11:] = 0
        y, x = np.nonzero(cv2.erode(solid, np.ones((3, 3), np.uint8)))
        ids = hsv[y, x, 0] // 15
        totals = np.bincount(ids, minlength=12)
        for coords, n in ((x, 240), (y, 135)):
            parts.append(
                np.bincount(ids, weights=coords, minlength=12)
                * 255
                / n
                / np.maximum(1, totals)
            )
        parts.append(totals.clip(0, 255))
    return np.concatenate(parts).astype(np.uint8)


class Dataset:
    def __init__(self, path, goal, source="teach"):
        self.path = Path(path).with_suffix(".series.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=0.1)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS samples(
            id INTEGER PRIMARY KEY, session TEXT, source TEXT, goal TEXT,
            t REAL, state BLOB, action TEXT, pointer TEXT, result TEXT)""")
        self.session = uuid.uuid4().hex
        self.goal = goal
        self.source = source
        self.limit = max(100, int(os.getenv("GV_SERIES_LIMIT", "100000")))
        self.pending = 0
        self.last_input = None

    def add(self, frame, action, t, pointer=None, result=None):
        self.append(features(frame, True), action, t, pointer, result)

    def append(self, vector, action, t, pointer=None, result=None):
        self.db.execute(
            "INSERT INTO samples VALUES(NULL,?,?,?,?,?,?,?,?)",
            (
                self.session,
                self.source,
                self.goal,
                t,
                zlib.compress(vector.tobytes(), 1),
                action,
                json.dumps(pointer),
                json.dumps(result),
            ),
        )
        self.pending += 1
        if self.pending >= 60:
            self.flush()

    def flush(self):
        # Avoid repeatedly scanning the full retention window on every flush.
        last = self.db.execute("SELECT MAX(id) FROM samples").fetchone()[0]
        if last and last > self.limit:
            self.db.execute("DELETE FROM samples WHERE id<=?", (last - self.limit,))
        self.db.commit()
        self.pending = 0

    def close(self):
        try:
            self.flush()
        finally:
            self.db.close()


def durations(path, exclude):
    """Typical continuous time for a demonstrated chord, using training sessions only."""
    from collections import defaultdict

    spans = defaultdict(list)
    last = None
    with closing(sqlite3.connect(path)) as db:
        for session, t, action in db.execute(
            "SELECT session,t,action FROM samples WHERE source IN ('teach','verified') ORDER BY id"
        ):
            if session in exclude:
                last = None
                continue
            if last and last[0] == session and 0 < t - last[1] < 0.16:
                if action == last[2]:
                    last = (session, t, action, last[3])
                    continue
                spans[last[2]].append(t - last[3])
            last = (session, t, action, t)
    return {
        label: (
            "hold"
            if np.median(vals) >= 0.45
            else "step" if np.median(vals) >= 0.2 else "tap"
        )
        for label, vals in spans.items()
        if len(vals) >= 3
    }


class Policy:
    """Exported PyTorch GRU gates in reset, update, new order."""

    def __init__(self, path):
        with np.load(path, allow_pickle=False) as f:
            self.weights = [f[str(i)] for i in range(6)]
            if self.weights[0].ndim != 2 or self.weights[0].shape[1] not in (324, 360):
                raise ValueError("Unknown GRU feature format")
            self.width = self.weights[0].shape[1]
            self.center = f["center"] if "center" in f else None
            self.scale = f["scale"] if "scale" in f else None
            if self.center is not None and (
                self.center.shape != (self.width,)
                or self.scale is None
                or self.scale.shape != (self.width,)
                or not np.isfinite(self.center).all()
                or not np.isfinite(self.scale).all()
                or np.min(self.scale) <= 0
            ):
                raise ValueError("Invalid GRU normalization")
            self.fixture = bool(f["fixture"]) if "fixture" in f else False
            self.labels = f["labels"]
            n = len(self.labels)
            if (
                not 2 <= n <= 128
                or self.labels.ndim != 1
                or self.labels.dtype.kind != "U"
                or len(set(self.labels)) != n
            ):
                raise ValueError("Invalid GRU labels")
            wh = self.weights[1]
            hidden = wh.shape[1] if wh.ndim == 2 else 0
            shapes = [
                (hidden * 3, self.width),
                (hidden * 3, hidden),
                (hidden * 3,),
                (hidden * 3,),
                (n, hidden),
                (n,),
            ]
            if not 1 <= hidden <= 128 or any(
                w.shape != shape for w, shape in zip(self.weights, shapes)
            ):
                raise ValueError("Invalid GRU dimensions")
            self.threshold = float(f["threshold"]) if "threshold" in f else 0.85
            if not 0.70 <= self.threshold <= 1:
                raise ValueError("Invalid confidence gate")
            self.timing = dict(zip(self.labels, f["timing"])) if "timing" in f else {}
            if not all(np.isfinite(w).all() for w in self.weights):
                raise ValueError("Nonfinite GRU weights")
            if any(v not in ("tap", "step", "hold") for v in self.timing.values()):
                raise ValueError("Invalid GRU duration")
        self.reset()

    def invalidate(self):
        self.invalid = True

    def reset(self):
        self.confidence = 0.0
        self.margin = 0.0
        self.invalid = False
        self.history = []
        self.last = 0

    def probabilities(self, x):
        x = x[:, :, : self.width]
        if self.center is not None:
            x = np.clip((x - self.center) / self.scale, -5, 5)
        wi, wh, bi, bh, wo, bo = self.weights
        h = np.zeros((len(x), wh.shape[1]), np.float32)
        for frame in x.transpose(1, 0, 2):
            ir, iz, inn = np.split(frame @ wi.T + bi, 3, axis=1)
            hr, hz, hn = np.split(h @ wh.T + bh, 3, axis=1)
            r = 1 / (1 + np.exp(-np.clip(ir + hr, -30, 30)))
            z = 1 / (1 + np.exp(-np.clip(iz + hz, -30, 30)))
            h = z * h + (1 - z) * np.tanh(inn + r * hn)
        logits = h @ wo.T + bo
        probs = np.exp(logits - logits.max(1, keepdims=True))
        return probs / probs.sum(1, keepdims=True)

    def predict(self, frame, t):
        if self.invalid:
            self.reset()
        if not 0 < t - self.last < 0.16:
            self.history = []
        self.last = t
        self.history = (self.history + [features(frame, self.width == 360)])[-STEPS:]
        self.confidence = self.margin = 0.0
        if len(self.history) < STEPS:
            return None
        p = self.probabilities(np.array([self.history], np.float32) / 255)[0]
        i = int(p.argmax())
        if len(p) > 1 and np.isfinite(p).all():
            self.confidence = float(p[i])
            self.margin = self.confidence - float(np.partition(p, -2)[-2])
        if self.confidence >= self.threshold and self.margin >= 0.3:
            return str(self.labels[i]), float(p[i])
        return None


def sequences(path, inverse, *, fixture=False):
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute(
            """SELECT session,t,state,action,pointer FROM samples
          WHERE source IN (?,?) ORDER BY id""",
            ("fixture", "fixture") if fixture else ("teach", "verified"),
        )
        buf = []
        previous = None
        for session, t, state, action, raw in rows:
            pointer = json.loads(raw)
            if buf and (session != buf[-1][0] or not 0 < t - buf[-1][1] < 0.16):
                buf = []
                previous = None
            if inverse and pointer:
                if pointer[4]:
                    action += f"+buttons{pointer[4]}"
                if previous and pointer[2:4] == previous[2:4]:
                    dx, dy = pointer[0] - previous[0], pointer[1] - previous[1]
                    if max(abs(dx), abs(dy)) >= 5:
                        action += (
                            "+"
                            + (
                                ("left" if dx < 0 else "right")
                                if abs(dx) > abs(dy)
                                else ("up" if dy < 0 else "down")
                            )
                            + "_pointer"
                        )
            previous = pointer
            buf = (
                buf
                + [
                    (
                        session,
                        t,
                        np.frombuffer(zlib.decompress(state), np.uint8),
                        action,
                    )
                ]
            )[-STEPS:]
            if len(buf) == STEPS:
                yield session, [i[2] for i in buf], buf[1 if inverse else -1][3]


def train(path, inverse=False, *, fixture=False):
    import torch
    from torch import nn

    torch.set_num_threads(2)
    torch.manual_seed(13)
    started = time.monotonic()
    data = list(sequences(path, inverse, fixture=fixture))
    sessions = list(dict.fromkeys(r[0] for r in data))
    if len(sessions) < 3:
        print("Record at least three separate sessions for held-out evaluation.")
        return
    split = sessions[max(1, int(0.8 * len(sessions))) :]
    val = np.array([r[0] in split for r in data])
    calibration = (
        np.array(
            [
                r[0]
                in sessions[-len(split) - max(1, len(sessions) // 10) : -len(split)]
                for r in data
            ]
        )
        if len(sessions) >= 5
        else np.zeros(len(data), bool)
    )
    labels, y = np.unique([r[2] for r in data], return_inverse=True)
    if len(labels) < 2 or len(labels) > 128 or val.sum() < 30 or (~val).sum() < 100:
        print("Need more varied demonstrations and validation samples.")
        return
    width = min(len(feature) for _, seq, _ in data for feature in seq)
    if width not in (324, 360):
        raise ValueError("Unknown feature format")
    x = np.asarray([[f[:width] for f in seq] for _, seq, _ in data], np.float32) / 255
    training = ~(val | calibration)
    # Standardize using training sessions only. Keep noisy grid pixels from
    # dominating the much smaller set of spatial coordinates.
    center = x[training].mean((0, 1))
    scale = x[training].std((0, 1))
    scale[:288] = np.maximum(1.0, scale[:288])
    scale[288:324] = np.maximum(0.6, scale[288:324])
    scale[324:] = np.maximum(0.18, scale[324:])
    xt, yt = (
        torch.from_numpy(np.clip((x[training] - center) / scale, -5, 5)),
        torch.from_numpy(y[training]).long(),
    )
    gru = nn.GRU(x.shape[-1], 32, batch_first=True)
    head = nn.Linear(32, len(labels))
    params = list(gru.parameters()) + list(head.parameters())
    opt = torch.optim.AdamW(params, lr=0.004)
    for epoch in range(18):
        for idx in torch.randperm(len(xt)).split(128):
            loss = nn.functional.cross_entropy(head(gru(xt[idx])[0][:, -1]), yt[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
    suffix = ".inverse.npz" if inverse else ".gru.npz"
    dst = Path(path).with_suffix((".fixture" if fixture else "") + suffix)
    candidate = dst.with_suffix(".candidate.npz")
    timing = (
        {}
        if inverse
        else durations(
            path, set(split) | {r[0] for i, r in enumerate(data) if calibration[i]}
        )
    )
    threshold = 0.85
    if calibration.sum() >= 40:
        with torch.no_grad():
            probs = (
                head(
                    gru(
                        torch.from_numpy(
                            np.clip((x[calibration] - center) / scale, -5, 5)
                        )
                    )[0][:, -1]
                )
                .softmax(1)
                .numpy()
            )
        # Choose coverage at a target precision on a disjoint calibration session.
        for cutoff in (0.85, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999, 0.9995, 0.9999):
            keep = probs.max(1) >= cutoff
            if (
                keep.sum() >= 30
                and np.mean(probs[keep].argmax(1) == y[calibration][keep]) >= 0.95
                and np.mean(keep & (probs.argmax(1) != y[calibration])) <= 0.04
            ):
                threshold = cutoff
                break
        else:
            threshold = 1.0
    np.savez_compressed(
        candidate,
        threshold=threshold,
        timing=np.asarray([timing.get(label, "tap") for label in labels]),
        labels=labels,
        center=center,
        scale=scale,
        fixture=np.asarray(fixture),
        **{str(i): p.detach().numpy() for i, p in enumerate(params)},
    )

    def score(file):
        model = Policy(file)
        p = np.concatenate(
            [
                model.probabilities(batch)
                for batch in np.array_split(x[val], 1 + val.sum() // 256)
            ]
        )
        pred = model.labels[p.argmax(1)]
        correct = pred == labels[y[val]]
        confident = p.max(1) >= model.threshold
        return (
            correct.mean(),
            (correct & confident).mean(),
            ((~correct) & confident).mean(),
        )

    acc, hits, errors = score(candidate)
    if dst.exists() and Policy(dst).width > width:
        # Legacy demonstrations do not have the extra moments. Do not compare
        # a new-format checkpoint with missing channels on the validation set.
        print("Existing checkpoint needs richer observations. Kept unchanged.")
        return
    old = score(dst) if dst.exists() else (0.0, 0.0, 1.0)
    baseline = np.mean(y[val] == np.bincount(y[training]).argmax())
    print(
        f"{dst.name} · {len(data)} samples · held-out {val.sum()} · accuracy {acc:.3f} · confident correct {hits:.3f} · confident wrong {errors:.3f} · previous {old[0]:.3f} · majority {baseline:.3f} · {time.monotonic()-started:.2f}s"
    )
    if (
        acc >= 0.7
        and acc > max(old[0], baseline) + 0.005
        and hits >= max(0.25, old[1])
        and errors <= min(0.05, old[2] + 0.005)
    ):
        if fixture:
            print("Simulation-only checkpoint")
        if dst.exists():
            import shutil

            shutil.copy2(dst, dst.with_suffix(".previous.npz"))
        os.replace(candidate, dst)
        print("Promoted for opt-in evaluation")
    else:
        print("Rejected, retained existing policy")


def analyze(path, video, *, fixture=False):
    model = Policy(
        Path(path).with_suffix(".fixture.inverse.npz" if fixture else ".inverse.npz")
    )
    cap = cv2.VideoCapture(str(video))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or not 1 <= fps <= 240:
        cap.release()
        raise ValueError("Choose a readable local recording")
    accepted = 0
    n = 0
    out = Path(path).with_name("inferred-" + uuid.uuid4().hex + ".jsonl")
    try:
        with out.open("x") as stream:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                prediction = model.predict(frame, n / fps)
                if prediction and prediction[1] >= 0.97:
                    print(
                        json.dumps(
                            dict(
                                seconds=(n - STEPS + 2) / fps,
                                estimate=prediction[0],
                                confidence=prediction[1],
                                source="inferred",
                                confirmed=False,
                            )
                        ),
                        file=stream,
                    )
                    accepted += 1
                n += 1
                if n % 900 == 0:
                    print(n, "frames", accepted, "estimates")
    finally:
        cap.release()
    print(n, "frames", accepted, "unverified estimates in", out)


if __name__ == "__main__":
    import sys

    mode, path, *extra = sys.argv[1:]
    if __package__:
        from .runtime_lock import activity_lock
    else:
        from runtime_lock import activity_lock
    with activity_lock():
        if mode in ("train", "fixture-train"):
            train(path, fixture=mode == "fixture-train")
            train(path, True, fixture=mode == "fixture-train")
        elif mode == "video" and Path(extra[0]).is_file():
            analyze(path, extra[0])
        elif mode == "restore":
            dst = Path(path).with_suffix(".gru.npz")
            prev = dst.with_suffix(".previous.npz")
            Policy(prev)
            os.replace(prev, dst)
            print("Restored previous temporal controller")
        else:
            raise ValueError("Expected train, restore, or a readable local video")
