"""Local, declarative visual profiles. Only validated inputs, never executable code."""

from dataclasses import dataclass, field
import json
import math
import re

import cv2
import numpy as np

from .backend.vision import REWARDS
from .observe import Stop
from .entities import Tracks
from .visual_rules import Sensor, blobs, vector
from . import terraria_profile

# Only shipped calibrations may execute Python. Custom profiles are data.
BUILTINS = {m.NAME: m for m in (terraria_profile,)}
TAGS = (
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
    "field",
    "path",
)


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
    sensors: tuple = ()
    anchor: tuple = ()
    controls: tuple = ()
    experiments: tuple = ()
    tolerance: int = 8
    reach: int = 7
    threat_range: int = 20
    pickup: str = "contact"
    track_travel: bool = False
    attack_range: int = 0
    attack_interval_ms: int = 250

    @property
    def calibrated(self):
        return bool(self.colors or self.sensors or self.kind in BUILTINS)

    @classmethod
    def load(cls, target):
        path = target.settings.with_suffix(".realtime.json")
        try:
            if path.is_file() and path.stat().st_size > 32768:
                raise ValueError
            config = json.loads(path.read_text()) if path.is_file() else {}
        except (ValueError, OSError) as exc:
            raise Stop("Cannot read realtime profile") from exc
        return cls.parse(target, config)

    @classmethod
    def parse(cls, target, config):
        builtin = next(
            (
                m
                for m in BUILTINS.values()
                if not target.browser and target.application.lower() in m.APPLICATIONS
            ),
            None,
        )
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
            "controls",
            "sensors",
            "anchor",
            "experiments",
            "tolerance",
            "reach",
            "threat_range",
            "pickup",
            "track_travel",
            "attack_range",
            "attack_interval_ms",
        }:
            raise Stop("Invalid realtime profile fields")
        kind = config.get("kind", builtin.NAME if builtin else "generic")
        if not isinstance(kind, str) or kind not in ("generic", "platform", *BUILTINS):
            raise Stop("Unknown calibration")
        custom_attack = "attack_range" in config
        if kind in BUILTINS:
            config = BUILTINS[kind].DEFAULTS | config
        route = config.get("route", "")
        colors = config.get("colors", {})
        group = config.get("transfer", "")
        strategy = config.get("strategy", True)
        if (
            route not in ("", "left", "right", "up", "down")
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
            if tag not in TAGS or not vector(bgr, 3, 255):
                raise Stop("Expected three BGR values per gameplay marker")
        sensors = config.get("sensors", {})
        if (
            not isinstance(sensors, dict)
            or set(sensors) - set(TAGS)
            or set(sensors) & set(colors)
        ):
            raise Stop("Invalid or duplicate visual sensors")
        tags = set(colors) | set(sensors)
        sensors = tuple(Sensor.parse(k, v) for k, v in sorted(sensors.items()))
        anchor = config.get("anchor", [])
        if anchor != [] and (
            not vector(anchor, 2, 100)
            or "player" in tags
            or not {"hud", "field"} <= tags
        ):
            raise Stop("Fixed camera requires independent HUD and field cues")
        if kind == "platform" and ("player" not in tags or len(tags) < 2):
            raise Stop("Calibrate player and world markers for platform profiles")
        if kind in BUILTINS and (sensors or anchor):
            raise Stop("Use a generic profile for custom camera calibration")
        pickup = config.get("pickup", "contact")
        if (
            pickup not in ("contact", "interact")
            or pickup == "interact"
            and (
                "resource" not in tags
                or target.browser
                or target.application.lower() in ("cs2", "cs2.exe")
            )
        ):
            raise Stop("Invalid pickup mode")
        track = config.get("track_travel", False)
        if (
            type(track) is not bool
            or track
            and (
                "player" not in tags
                or target.browser
                or target.application.lower() in ("cs2", "cs2.exe")
            )
        ):
            raise Stop("Visual travel needs a tracked player")
        thresholds = tuple(
            config.get(k, d)
            for k, d in (("tolerance", 8), ("reach", 7), ("threat_range", 20))
        )
        if any(type(v) is not int or not 1 <= v <= 40 for v in thresholds):
            raise Stop("Invalid distance threshold")
        attack = config.get("attack_range", thresholds[2])
        if not custom_attack:
            attack = min(attack, thresholds[2])
        interval = config.get("attack_interval_ms", 250)
        if (
            type(attack) is not int
            or not 1 <= attack <= thresholds[2]
            or type(interval) is not int
            or not 150 <= interval <= 3000
        ):
            raise Stop(
                "Attack range must fit threat range and cooldown must be 150–3000 ms"
            )
        controls = config.get("controls", {})
        experiments = config.get("experiments", [])
        if (
            not isinstance(controls, dict)
            or set(controls)
            - {
                "left",
                "right",
                "up",
                "down",
                "jump",
                "attack",
                "interact",
                "dash",
                "sprint",
                "crouch",
            }
            or not all(isinstance(k, str) and k for k in controls.values())
            or len(set(controls.values())) != len(controls)
            or not isinstance(experiments, list)
            or len(experiments) > 4
            or any(d not in ("left", "right", "up", "down") for d in experiments)
            or len(set(experiments)) != len(experiments)
            or (target.browser or target.application.lower() in ("cs2", "cs2.exe"))
            and (
                controls
                or experiments
                or sensors
                or group
                or config.get("navigation", "horizontal") != "horizontal"
            )
        ):
            raise Stop("Invalid or restricted controls or exploration")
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
            or (templates and kind == "generic" and not tags)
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
            navigation not in ("horizontal", "four_way", "egocentric", "steer")
            or navigation == "steer"
            and ("path" not in tags or not anchor)
            or navigation == "egocentric"
            and ("resource" not in tags or not anchor)
            or navigation in ("steer", "egocentric")
            and (target.browser or target.application.lower() in ("cs2", "cs2.exe"))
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
            sensors,
            tuple(anchor),
            tuple(sorted(controls.items())),
            tuple(experiments),
            *thresholds,
            pickup,
            track,
            attack if "attack_range" in config else 0,
            interval,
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
    path: tuple | None = None
    size: int = 0
    track_travel: bool = False
    reach: int = 10
    navigation: str = "horizontal"
    reason: str = ""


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
        self.candidate_since = None

    def reset(self):
        self.previous = None
        self.life = self.candidate = None
        self.candidate_since = None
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
        origin = rules.anchor or points.get("player") or (50, 50)
        size = 0
        for sensor in rules.sensors:
            reading = sensor.read(bgr, origin)
            if reading:
                points[sensor.tag], area = reading
                if sensor.tag == "resource":
                    size = area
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
        plugin = BUILTINS.get(rules.kind)
        calibration = plugin.inspect(bgr, cap, self.previous) if plugin else None
        if calibration and calibration.enemy and not points.get("enemy"):
            observations.extend(
                ("enemy", point, 0.90, cap.start, "sprite")
                for point in (calibration.enemy, *calibration.enemies)
            )
        if self.templates:
            for tag, x, y, u, v, score in self.templates(bgr):
                observations.append(
                    (tag, (50 * (x + u), 50 * (y + v)), score, cap.start, "template")
                )
        tracks = self.tracker.update(cap.start, observations)
        center = rules.anchor or points.get("player") or (50, 50)
        has_world_marker = any(
            points.get(k)
            for k in ("obstacle", "resource", "enemy", "interact", "projectile")
        )
        for tag in ("enemy", "interact", "obstacle", "health", "resource"):
            points.pop(tag, None)
        for t in sorted(tracks, key=lambda tr: -math.dist(tr.point, center)):
            if t.confirmed:
                points[t.tag] = t.point
        player = rules.anchor or points.get("player")
        life = None
        world = False
        wall = drop = ""
        motion = False
        if calibration:
            world = calibration.active
            unsafe |= calibration.menu
            death |= calibration.death
            player = calibration.player
            wall, drop, motion = calibration.wall, calibration.drop, calibration.danger
            # A profile can require longer confirmation for a rising reading.
            # Keep decreases and the first reading on the two-frame path.
            reading = calibration.health
            if self.candidate_since is None or self.candidate != reading:
                self.candidate = reading
                self.candidate_since = cap.start
            elif (
                self.life is None
                or reading is None
                or reading <= self.life
                or cap.start - self.candidate_since
                >= getattr(plugin, "HEALTH_RISE_SECONDS", 0.0)
            ):
                self.life = reading
            life = self.life
        else:
            tags = rules.colors.keys() | {s.tag for s in rules.sensors}
            world = bool(
                player
                and (
                    points.get("hud")
                    if "hud" in tags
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
                if "hud" in tags and "player" not in tags and not rules.anchor:
                    world = bool(points.get("hud") and points.get("health"))
                if not rules.calibrated and familiar:
                    world = True
            if "field" in tags and not points.get("field"):
                world = False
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
            if rules.navigation == "four_way" and abs(obstacle[1] - player[1]) > abs(
                obstacle[0] - player[0]
            ):
                wall = "up" if obstacle[1] < player[1] else "down"
            else:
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
            path=points.get("path"),
            size=size,
            track_travel=rules.track_travel,
            reason=(
                calibration.reason
                if calibration and calibration.reason
                else (
                    "death indicator"
                    if death
                    else (
                        "menu or overlay"
                        if unsafe and world
                        else (
                            "missing calibrated play cues"
                            if not world
                            else "confirming scene" if self.stable < 2 else ""
                        )
                    )
                )
            ),
            navigation=rules.navigation,
            reach=rules.reach if rules.pickup == "interact" else 10,
        )
