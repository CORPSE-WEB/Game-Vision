"""Local, declarative visual profiles. Rules never define keys or executable code."""

from dataclasses import dataclass, field
import json
import re

import cv2
import numpy as np

from .backend.vision import REWARDS
from .observe import Stop


@dataclass(frozen=True)
class Profile:
    kind: str = "generic"
    route: str = ""
    colors: dict = field(default_factory=dict)
    rewards: dict = field(default_factory=lambda: dict(REWARDS))
    transfer: str = ""
    strategy: bool = True

    @classmethod
    def load(cls, target):
        terraria = not target.browser and target.application.lower() in (
            "terraria.bin.x86_64",
            "terraria.exe",
            "terraria",
        )
        path = target.settings.with_suffix(".realtime.json")
        config = json.loads(path.read_text()) if path.is_file() else {}
        if not isinstance(config, dict) or set(config) - {
            "kind",
            "route",
            "colors",
            "rewards",
            "transfer",
            "strategy",
        }:
            raise Stop("Invalid realtime profile fields")
        kind = config.get("kind", "terraria" if terraria else "generic")
        route = config.get("route", "right" if kind == "terraria" else "")
        colors = config.get("colors", {})
        group = config.get("transfer", "")
        strategy = config.get("strategy", True)
        if (
            kind not in ("generic", "terraria", "platform")
            or route not in ("", "left", "right", "up", "down")
            or not isinstance(colors, dict)
            or not isinstance(group, str)
            or not re.fullmatch(r"[a-z0-9_-]{0,32}", group)
            or type(strategy) is not bool
            or (
                (target.browser or target.application.lower() in ("cs2", "cs2.exe"))
                and kind != "generic"
            )
        ):
            raise Stop("Invalid realtime profile")
        for tag, bgr in colors.items():
            if (
                tag
                not in ("player", "enemy", "resource", "obstacle", "interact", "death")
                or not isinstance(bgr, list)
                or len(bgr) != 3
                or not all(type(v) is int and 0 <= v <= 255 for v in bgr)
            ):
                raise Stop("Expected three BGR values per gameplay marker")
        if kind == "platform" and ("player" not in colors or len(colors) < 2):
            raise Stop("Calibrate player and world markers for platform profiles")
        rewards = dict(REWARDS)
        if kind == "terraria":
            rewards.update(progress=2, damage=-30, blocked=-5)
        overrides = config.get("rewards", {})
        if not isinstance(overrides, dict):
            raise Stop("Invalid reward weights")
        for event, value in overrides.items():
            if (
                type(value) is not int
                or abs(value) > 100
                or REWARDS.get(event, 0) * value <= 0
            ):
                raise Stop("Reward signs must match supported events")
            rewards[event] = value
        return cls(kind, route, colors, rewards, group, strategy)


@dataclass(frozen=True)
class View:
    frame: object
    scene: str
    active: bool = False
    unsafe: bool = False
    death: bool = False
    health: int | None = None
    player: tuple | None = None
    enemy: tuple | None = None
    resource: tuple | None = None
    interact: tuple | None = None
    wall: str = ""
    danger: bool = False
    markers: dict = field(default_factory=dict)
    epoch: int = 0
    example: tuple | None = None
    ground: object = None
    drop: str = ""


def blobs(mask, min_area, max_area):
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    for i in np.flatnonzero((stats[:, 4] >= min_area) & (stats[:, 4] <= max_area)):
        if i:
            yield stats[i], centers[i]


def locate(bgr, color):
    h, w = bgr.shape[:2]
    low, high = [tuple(max(0, min(255, v + d)) for v in color) for d in (-12, 12)]
    hits = [
        tuple(round(float(p) * 100 / s, 1) for p, s in zip(point, (w, h)))
        for _, point in blobs(
            cv2.inRange(bgr, low, high), max(6, h * w // 16000), h * w * 0.08
        )
    ]
    return hits[0] if len(hits) == 1 else None


def row_size(points):
    return max(
        (sum(abs(y - v) < max(2, size * 0.4) for v, _ in points) for y, size in points),
        default=0,
    )


def hud(bgr):
    """Look for the classic heart row and hotbar. Expanded inventory vetoes play."""
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr[: max(1, h * 2 // 5)], cv2.COLOR_BGR2HSV)
    life = hsv[: h // 12, w * 3 // 5 : int(w * 0.95)]
    red = cv2.bitwise_or(
        cv2.inRange(life, (0, 135, 135), (10, 255, 255)),
        cv2.inRange(life, (168, 135, 135), (180, 255, 255)),
    )
    # Compression and UI scaling can bridge adjacent hearts with a thin red
    # streak. Remove these bridges before counting aligned components.
    red = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((3, 2), np.uint8))
    hearts = [
        (p[1], height)
        for (_, _, width, height, area), p in blobs(
            red, max(5, w * w // 65000), w * w * 0.003
        )
        if p[1] < h * 0.055
        and 0.55 < width / height < 2
        and width <= 0.055 * w
        and area > 0.4 * width * height
    ]
    slots = cv2.inRange(hsv[:, : w * 3 // 5], (98, 55, 55), (133, 255, 240))
    items = [
        (p[1], height)
        for (_, _, width, height, _), p in blobs(slots, 15, w * w * 0.008)
        if 0.62 < width / height < 1.6 and w * 0.012 < width < w * 0.081
    ]
    top = row_size([(y, size) for y, size in items if y < h * 0.12])
    lower = [(y, size) for y, size in items if y >= h * 0.12]
    inventory = len(lower) >= 10 and row_size(lower) >= 5
    menu = cv2.inRange(
        cv2.cvtColor(
            bgr[h * 3 // 8 : h * 5 // 8, w // 3 : 2 * w // 3], cv2.COLOR_BGR2HSV
        ),
        (114, 95, 60),
        (138, 225, 165),
    )
    inventory |= cv2.countNonZero(menu) > 0.65 * menu.size
    # A sky behind translucent slots often joins them into one connected region.
    # Require the gold selection and adjacent blue strip in that case.
    gold = cv2.inRange(hsv[: h // 8, : w * 3 // 5], (18, 150, 170), (36, 255, 255))
    selected = any(
        0.68 < width / height < 1.48
        and w * 0.014 < width < w * 0.08
        and area > 0.38 * width * height
        for (_, _, width, height, area), _ in blobs(gold, 24, w * w * 0.007)
    )
    blue = cv2.inRange(hsv[: h // 8, : w * 3 // 5], (107, 75, 70), (131, 215, 202))
    strip = np.count_nonzero(blue, axis=1).max() > w * 0.12
    count = int(row_size(hearts))
    return (
        (count if 1 <= count <= 20 else None),
        bool(selected and (top >= 4 or strip)),
        bool(inventory),
    )


def near_terrain(gray):
    # Ground-connected vertical faces on either side of a centered avatar.
    edges = cv2.Canny(gray, 35, 100)
    for name, x in (("right", 59), ("left", 46)):
        if (edges[31:39, x : x + 7] > 0).sum(axis=0).max() >= 6 and gray[
            39:50, x : x + 7
        ].std() > 7:
            return name
    return ""


def surface(bgr):
    """Follow a grass/dirt boundary near the feet, abstaining in other biomes."""
    h, w = bgr.shape[:2]
    patch = bgr[h * 2 // 5 : h * 3 // 4, w * 3 // 8 : w * 5 // 8]
    b, g, r = cv2.split(patch)
    grass = (g > 70) & (cv2.subtract(g, r) > 32) & (cv2.subtract(g, b) > 15)
    soil = (r > b) & (r >= g) & (b < 95)
    margin = max(3, h // 50)
    boundary = grass[:-margin] & soil[margin:]
    mid = boundary.shape[1] // 2
    low, high = int(0.105 * h), int(0.17 * h)
    if boundary[low:high, mid - w // 32 : mid + w // 32].sum() < w // 100:
        return "", ""
    for d, field in (
        ("right", boundary[:, mid:]),
        ("left", boundary[:, :mid][:, ::-1]),
    ):
        ahead = field[:, w // 36 : w // 10]
        if ahead[: int(0.09 * h)].any(axis=0).mean() > 0.45:
            return d, ""
        # A large unsupported drop beyond a visible lip. Stop before committing.
        if (
            ahead[: int(0.24 * h)].any(axis=0).mean() < 0.15
            and ahead[int(0.24 * h) :].any(axis=0).mean() > 0.2
        ):
            return "", d
    return "", ""


def slime(bgr):
    # A green, compact sprite above a short red enemy health bar.
    h, w = bgr.shape[:2]
    y0, x0 = h // 4, w // 4
    roi = bgr[y0 : h * 3 // 4, x0 : w * 3 // 4]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (65, 100, 145), (84, 245, 255))
    for (_, y, bw, bh, area), (cx, cy) in blobs(green, 20, 0.003 * w * h):
        if not (
            0.65 < bw / bh < 2 and area > bw * bh * 0.53 and 0.009 * w < bw < 0.06 * w
        ):
            continue
        below = hsv[
            y + bh : y + bh + int(0.05 * h), max(0, int(cx - bw)) : int(cx + bw)
        ]
        if below.size:
            red = cv2.inRange(below, (0, 125, 40), (10, 255, 230))
            if np.count_nonzero(red, axis=1).max() > bw * 0.55:
                return (100 * (x0 + cx) / w, 100 * (y0 + cy) / h)
    return None


class Detector:
    def __init__(self, profile):
        self.profile = profile
        self.previous = None
        self.stable = 0
        self.epoch = 0
        self.wall = ""
        self.motion = 0
        self.life = self.candidate = None

    def reset(self):
        self.previous = None
        self.life = self.candidate = None
        self.stable = self.motion = 0
        self.wall = ""
        self.epoch += 1

    def inspect(self, bgr, cap, scene, overlay=(), markers=None, example=None):
        rules = self.profile
        gray = cap.gray
        if self.previous is not None and (
            cap.start - self.previous.start > 0.15
            or cv2.absdiff(self.previous.gray, gray).mean() > 40
        ):
            self.reset()
        points = {key: locate(bgr, color) for key, color in rules.colors.items()}
        unsafe = False
        death = points.get("death") is not None
        for tag, x, y, u, v in overlay:
            tag = tag.lower()
            if tag in ("game over", "respawn", "death"):
                death = True
            if tag in (
                "pause",
                "paused",
                "resume",
                "inventory",
                "spectating",
                "settings",
                "save and quit",
                "round over",
                "victory",
                "defeat",
                "menu",
                "chat",
            ):
                unsafe = True
            if (
                tag in ("enemy", "resource", "player", "obstacle", "interact")
                and 0 <= x < u <= 1
                and 0 <= y < v <= 1
            ):
                points[tag] = (50 * (x + u), 50 * (y + v))
        player = points.get("player")
        life = None
        world = False
        wall = drop = ""
        motion = False
        if rules.kind == "terraria":
            life, bar, inventory = hud(bgr)
            unsafe |= inventory
            if bar and life is None:
                h, w = bgr.shape[:2]
                center = cv2.cvtColor(
                    bgr[int(0.42 * h) : h // 2, w // 3 : 2 * w // 3], cv2.COLOR_BGR2HSV
                )
                pink = cv2.inRange(center, (158, 25, 205), (179, 110, 255))
                death |= (
                    cv2.countNonZero(pink) > center.shape[0] * center.shape[1] * 0.022
                )
            if not points.get("enemy"):
                points["enemy"] = slime(bgr)
            world = bool(
                life and bar and gray[25:39, 52:60].std() > 5 and gray[22:55].std() > 6
            )
            if self.candidate == life:
                self.life = life
            self.candidate = life
            life = self.life
            player = (50, 50)
            wall, drop = surface(bgr)
            wall = wall or near_terrain(gray)
            if self.previous is not None:
                diff = cv2.absdiff(gray, self.previous.gray)
                near = np.count_nonzero(diff[23:40, 38:51] > 30) + np.count_nonzero(
                    diff[23:40, 61:74] > 30
                )
                motion = 9 <= near < 100 and cap.changed < 0.035
        elif rules.kind == "platform":
            world = bool(
                player
                and any(
                    points.get(k) for k in ("obstacle", "resource", "enemy", "interact")
                )
            )
        unsafe |= death or (rules.kind != "generic" and not world)
        if unsafe:
            self.reset()
        else:
            self.stable += 1
        obstacle = points.get("obstacle")
        if (
            obstacle
            and player
            and abs(player[1] - obstacle[1]) < 12
            and abs(player[0] - obstacle[0]) < 13
        ):
            wall = "left" if obstacle[0] < player[0] else "right"
        confirmed_wall = wall if wall == self.wall or obstacle else ""
        self.wall = wall
        self.motion = self.motion + 1 if motion else 0
        self.previous = cap
        return View(
            cap,
            scene,
            world and self.stable >= 2,
            unsafe,
            death,
            life,
            player,
            points.get("enemy"),
            points.get("resource"),
            points.get("interact"),
            confirmed_wall,
            self.motion >= 2,
            markers or {},
            self.epoch,
            example,
            (
                cv2.resize(
                    cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY),
                    (320, 200),
                    interpolation=cv2.INTER_AREA,
                )[50:170]
                if world
                else None
            ),
            drop,
        )
