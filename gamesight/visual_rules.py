"""Bounded declarative sensors. Coordinates and areas are percentages of the image."""

from dataclasses import dataclass
import math

import cv2
import numpy as np

from .observe import Stop


@dataclass(frozen=True)
class Scene:
    active: bool
    player: tuple | None = None
    health: int | None = None
    menu: bool = False
    death: bool = False
    wall: str = ""
    drop: str = ""
    danger: bool = False
    enemy: tuple | None = None
    reason: str = ""
    enemies: tuple = ()


def blobs(mask, min_area, max_area):
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    for i in np.flatnonzero((stats[:, 4] >= min_area) & (stats[:, 4] <= max_area)):
        if i:
            yield stats[i], centers[i]


def vector(seq, n, limit):
    return (
        isinstance(seq, list)
        and len(seq) == n
        and all(type(x) is int and 0 <= x <= limit for x in seq)
    )


@dataclass(frozen=True)
class Sensor:
    tag: str
    box: tuple
    low: tuple
    high: tuple
    pixels: int
    mode: str

    @classmethod
    def parse(cls, tag, spec):
        if not isinstance(spec, dict) or spec.keys() - {
            "box",
            "low",
            "high",
            "pixels",
            "mode",
        }:
            raise Stop("Unknown sensor settings")
        box = spec.get("box", [0, 0, 100, 100])
        lo, hi = spec.get("low"), spec.get("high")
        n = spec.get("pixels", 6)
        mode = spec.get("mode", "unique")
        if (
            not vector(box, 4, 100)
            or box[0] >= box[2]
            or box[1] >= box[3]
            or not vector(lo, 3, 255)
            or not vector(hi, 3, 255)
            or any(a > b for a, b in zip(lo, hi))
            or type(n) is not int
            or not 1 <= n <= 500000
            or mode not in ("unique", "nearest", "presence", "center")
            or mode == "nearest"
            and tag not in ("resource", "obstacle", "enemy", "projectile")
            or mode == "presence"
            and tag
            not in (
                "hud",
                "field",
                "menu",
                "death",
                "collect",
                "kill",
                "explore",
                "objective",
            )
            or mode == "center"
            and tag != "path"
        ):
            raise Stop("Invalid visual sensor")
        return cls(tag, tuple(box), tuple(lo), tuple(hi), n, mode)

    def read(self, bgr, origin):
        h, w = bgr.shape[:2]
        x, y, u, v = (round(n * s / 100) for n, s in zip(self.box, (w, h, w, h)))
        if u <= x or v <= y:
            return None
        mask = cv2.inRange(bgr[y:v, x:u], self.low, self.high)
        count = cv2.countNonZero(mask)
        if count < self.pixels:
            return None

        def pos(cx, cy):
            return (100 * (x + cx) / w, 100 * (y + cy) / h)

        if self.mode == "presence":
            return pos((u - x) / 2, (v - y) / 2), count
        if self.mode == "center":
            # Follow the closest contiguous corridor, never average across a fork.
            cols = np.count_nonzero(mask, axis=0) >= (v - y) / 2
            spans = np.flatnonzero(np.diff(np.r_[False, cols, False])).reshape(-1, 2)
            candidates = [
                (pos((a + b) / 2, (v - y) / 2), b - a) for a, b in spans if b - a >= 2
            ]
        else:
            candidates = []
            for (_, _, _, _, area), p in blobs(mask, self.pixels, mask.size):
                candidates.append((pos(*p), int(area)))
                if (
                    len(candidates) > 32
                    or self.mode == "unique"
                    and len(candidates) > 1
                ):
                    return None
        return min(candidates, key=lambda t: math.dist(t[0], origin), default=None)
