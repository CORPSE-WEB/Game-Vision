"""Local, declarative visual profiles. Only validated inputs, never executable code."""

from dataclasses import dataclass, field
import json
import math
from .entities import Tracks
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
    bindings: tuple = ()
    combos: tuple = ()
    navigation: str = "horizontal"
    templates: tuple = ()

    @classmethod
    def load(cls, target):
        terraria = not target.browser and target.application.lower() in (
            "terraria.bin.x86_64",
            "terraria.exe",
            "terraria",
        )
        path = target.settings.with_suffix(".realtime.json")
        try:
            if path.is_file() and path.stat().st_size > 32768:
                raise ValueError
            config = json.loads(path.read_text()) if path.is_file() else {}
        except (ValueError, OSError) as exc:
            raise Stop("Cannot read realtime profile") from exc
        if not isinstance(config, dict) or set(config) - {
            "kind",
            "route",
            "colors",
            "rewards",
            "transfer",
            "strategy",
            "bindings",
            "combos",
            "navigation",
            "templates",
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
                not in (
                    "player",
                    "enemy",
                    "resource",
                    "obstacle",
                    "interact",
                    "death",
                    "projectile",
                    "hud",
                    "menu",
                    "objective",
                    "explore",
                    "collect",
                    "kill",
                    "health",
                )
                or not isinstance(bgr, list)
                or len(bgr) != 3
                or not all(type(v) is int and 0 <= v <= 255 for v in bgr)
            ):
                raise Stop("Expected three BGR values per gameplay marker")
        if kind == "platform" and ("player" not in colors or len(colors) < 2):
            raise Stop("Calibrate player and world markers for platform profiles")
        rewards = dict(REWARDS)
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
        templates = config.get("templates", [])
        if (
            not isinstance(templates, list)
            or len(templates) > 6
            or (templates and kind == "generic")
            or any(
                not isinstance(pair, list)
                or len(pair) != 2
                or any(type(i) is not int or i <= 0 for i in pair)
                for pair in templates
            )
        ):
            raise Stop("Choose up to six reviewed template session and clip pairs")
        bindings = config.get("bindings", {})
        combos = config.get("combos", [])
        navigation = config.get("navigation", "horizontal")
        if (
            navigation not in ("horizontal", "four_way")
            or not isinstance(bindings, dict)
            or len(bindings) > 8
            or any(
                not re.fullmatch(
                    r"sprint|crouch|tool[1-9]|attack|interact|jump|dash", k
                )
                or not isinstance(v, str)
                for k, v in bindings.items()
            )
            or not isinstance(combos, list)
            or len(combos) > 8
            or any(
                not isinstance(row, list)
                or not 2 <= len(row) <= 3
                or not all(isinstance(k, str) for k in row)
                or len(set(row)) != len(row)
                for row in combos
            )
            or (
                (target.browser or target.application.lower() in ("cs2", "cs2.exe"))
                and (bindings or combos)
            )
        ):
            raise Stop("Invalid or unsupported profile controls")
        return cls(
            kind,
            route,
            colors,
            rewards,
            group,
            strategy,
            tuple(sorted(bindings.items())),
            tuple(map(tuple, combos)),
            navigation,
            tuple(map(tuple, templates)),
        )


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
    tracks: tuple = ()
    incoming: bool = False
    signals: frozenset = frozenset()
    confidence: float = 0.0
    lost_health: bool = False
    proposal_deadline: float = 0.0


def blobs(mask, min_area, max_area):
    _, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    for i in np.flatnonzero((stats[:, 4] >= min_area) & (stats[:, 4] <= max_area)):
        if i:
            yield stats[i], centers[i]


def locate(bgr, color, *, fragmented=False):
    h, w = bgr.shape[:2]
    low, high = [tuple(max(0, min(255, v + d)) for v in color) for d in (-12, 12)]
    mask = cv2.inRange(bgr, low, high)
    # Thin outlines and text can bisect a single marker. Keep distinct objects separate.
    if cv2.countNonZero(mask) < 6:
        return None
    # A player label can occlude a stripe of the target on approach. Only
    # resource tracking may bridge this gap, never clicks or safety cues.
    k = 9 if fragmented and w >= 480 else 5
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    hits = list(blobs(mask, max(6, h * w // 16000), h * w * 0.08))
    if len(hits) != 1:
        return None
    return tuple(round(float(p) * 100 / s, 1) for p, s in zip(hits[0][1], (w, h)))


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
    def __init__(self, profile, game=None):
        self.templates = None
        if profile.templates:
            from .labels import Templates

            try:
                self.templates = Templates(game, profile.templates)
            except (ValueError, OSError) as exc:
                raise Stop("Cannot load local sprite templates") from exc
        self.profile = profile
        self.tracker = Tracks()
        self.last_health = None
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
        self.tracker.active.clear()
        self.last_health = None

    def inspect(
        self,
        bgr,
        cap,
        scene,
        overlay=(),
        markers=None,
        example=None,
        *,
        stamp=None,
        confidence=0.0,
        familiar=False,
    ):
        rules = self.profile
        gray = cap.gray
        if self.previous is not None and (
            cap.start - self.previous.start > 0.15
            or cv2.absdiff(self.previous.gray, gray).mean() > 40
        ):
            self.reset()
        points = {
            key: locate(bgr, color, fragmented=key == "resource")
            for key, color in rules.colors.items()
        }
        observations = [
            (tag, p, 1.0, cap.start, "color") for tag, p in points.items() if p
        ]
        unsafe = bool(points.get("menu"))
        death = points.get("death") is not None
        for row in overlay:
            if len(row) not in (5, 6):
                continue
            tag, x, y, u, v, *prob = row
            score = prob[0] if prob else 0.75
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
                tag
                in (
                    "enemy",
                    "resource",
                    "player",
                    "obstacle",
                    "interact",
                    "projectile",
                    "health",
                )
                and 0 <= x < u <= 1
                and 0 <= y < v <= 1
            ):
                observations.append(
                    (
                        tag,
                        (50 * (x + u), 50 * (y + v)),
                        score,
                        cap.start if stamp is None else stamp,
                        "detector",
                    )
                )
        if rules.kind == "terraria" and not points.get("enemy"):
            candidate = slime(bgr)
            if candidate:
                observations.append(("enemy", candidate, 0.90, cap.start, "sprite"))
        if self.templates:
            for tag, x, y, u, v, score in self.templates(bgr):
                observations.append(
                    (tag, (50 * (x + u), 50 * (y + v)), score, cap.start, "template")
                )
        tracks = self.tracker.update(cap.start, observations)
        center = points.get("player") or (50, 50)
        has_world_marker = any(
            points.get(k)
            for k in ("obstacle", "resource", "enemy", "interact", "projectile")
        )
        for tag in ("enemy", "interact", "obstacle", "health", "resource"):
            points.pop(tag, None)
        for t in sorted(tracks, key=lambda tr: -math.dist(tr.point, center)):
            if t.confirmed:
                points[t.tag] = t.point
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
                # The death text spans the centre of the screen. Its hue
                # straddles the HSV wrap, especially with compressed frames.
                pink = cv2.bitwise_or(
                    cv2.inRange(center, (156, 25, 165), (179, 188, 255)),
                    cv2.inRange(center, (0, 25, 165), (9, 188, 255)),
                )
                death |= bool(
                    cv2.countNonZero(pink) > pink.size * 0.022
                    and (pink > 0).any(axis=0).mean() > 0.32
                )
            world = bool(
                life
                and bar
                and gray[25:39, 52:60].std() > 2
                and gray[22:55].std() > 3
                and np.ptp(gray[22:55]) >= 14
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
        elif rules.kind in ("platform", "generic"):
            world = bool(
                player
                and (
                    points.get("hud")
                    if "hud" in rules.colors
                    else has_world_marker
                    or any(
                        points.get(k)
                        for k in (
                            "obstacle",
                            "resource",
                            "enemy",
                            "interact",
                            "projectile",
                        )
                    )
                )
            )
            if points.get("health"):
                life = round(points["health"][0])
            if rules.kind == "generic":
                if "hud" in rules.colors and "player" not in rules.colors:
                    world = bool(points.get("hud") and points.get("health"))
                if not rules.colors and familiar:
                    world = True
        unsafe |= death or not world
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
        lost = bool(
            life and self.last_health and life < self.last_health and not unsafe
        )
        if not unsafe and life:
            self.last_health = life
        signals = frozenset(
            t.tag
            for t in tracks
            if t.confirmed
            and t.source == "color"
            and t.tag in ("objective", "explore", "collect", "kill")
        )
        incoming = any(t.tag == "projectile" and t.incoming(player) for t in tracks)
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
            tracks,
            incoming,
            signals,
            confidence,
            lost,
        )
