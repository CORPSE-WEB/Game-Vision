"""Short-lived object tracks in normalized screen coordinates. No input or inference."""

from dataclasses import dataclass
from math import dist, isfinite


@dataclass(frozen=True)
class Track:
    tag: str
    uid: int
    point: tuple
    velocity: tuple
    score: float
    stamp: float
    observations: int
    source: str

    @property
    def confirmed(self):
        return self.observations >= 2 and self.score >= 0.8

    def incoming(self, player):
        if not self.confirmed or not player:
            return False
        x, y = (p - q for p, q in zip(self.point, player))
        u, v = self.velocity
        speed2 = u * u + v * v
        if speed2 < 16:
            return False
        dt = -(x * u + y * v) / speed2
        return 0 < dt <= 0.45 and (x + dt * u) ** 2 + (y + dt * v) ** 2 <= 6**2


class Tracks:
    """One-to-one nearest predicted position association. Never act on a lost box."""

    def __init__(self):
        self.active = {}
        self.serial = 0

    def update(self, now, observations):
        # A repeated overlay from a slow detector is a single measurement.
        recent = {k: t for k, t in self.active.items() if 0 <= now - t.stamp <= 0.22}
        current = []
        used = set()
        for tag, point, score, stamp, source in sorted(
            observations, key=lambda d: -d[2]
        )[:32]:
            if not (
                0 <= now - stamp < 0.1
                and 0.5 <= score <= 1
                and all(isfinite(c) and 0 <= c <= 100 for c in point)
            ):
                continue
            best = 8.0
            match = None
            for k, t in recent.items():
                if k in used or t.tag != tag or t.source != source:
                    continue
                dt = stamp - t.stamp
                if dt < 0:
                    continue
                prediction = tuple(p + v * dt for p, v in zip(t.point, t.velocity))
                error = dist(point, prediction)
                if error < best:
                    best, match = error, t
            if match is None:
                self.serial += 1
                t = Track(tag, self.serial, point, (0, 0), score, stamp, 1, source)
            elif stamp == match.stamp:
                t = match
            else:
                dt = stamp - match.stamp
                alpha = 1 if match.observations == 1 else 0.6
                velocity = tuple(
                    alpha * (p - q) / max(0.008, dt) + (1 - alpha) * v
                    for p, q, v in zip(point, match.point, match.velocity)
                )
                t = Track(
                    tag,
                    match.uid,
                    point,
                    velocity,
                    score,
                    stamp,
                    (
                        match.observations + 1
                        if match.score >= 0.80 and score >= 0.80
                        else 1
                    ),
                    source,
                )
            used.add(t.uid)
            current.append(t)
        recent.update((t.uid, t) for t in current)
        self.active = dict(sorted(recent.items(), key=lambda kv: -kv[1].stamp)[:64])
        return tuple(current)
