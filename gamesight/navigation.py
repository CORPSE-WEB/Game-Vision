"""Navigation in screen space or relative to an anchored camera."""

from dataclasses import dataclass
import math

import cv2


@dataclass(frozen=True)
class Route:
    direction: str
    state: str
    evidence: str


def approach(player, target, axes, last):
    dx, dy = (t - p for p, t in zip(player, target))
    horizontal = "left" if dx < 0 else "right"
    vertical = "up" if dy < 0 else "down"
    # Preserve a committed axis across small detector fluctuations.
    if axes == "four_way" and (
        last == vertical
        and abs(dy) > 1.5
        or (last != horizontal or abs(dx) <= 1.5)
        and abs(dy) > abs(dx)
    ):
        return vertical
    return horizontal


def away(player, target, axes):
    if axes == "egocentric":
        return "down"
    if axes == "steer":
        return "left" if target[0] > player[0] else "right"
    return approach(target, player, axes, "")


def pickup_ready(view, profile):
    return (
        profile.pickup == "interact"
        and view.player
        and view.resource
        and math.dist(view.player, view.resource) <= profile.reach
    )


class Navigation:
    """Per-session limits count dispatched probes only. Scene cuts cannot refill them."""

    def __init__(self, profile):
        self.profile = profile
        self.used = set()
        self.scan_started = None
        self.moving_since = None
        self.reference = None

    def applied(self, action):
        if action.intent.source == "Experiment":
            self.used.add(action.intent.move.direction)
        if action.intent.state == "scan" and self.scan_started is None:
            self.scan_started = action.sent

    def experiment(self, view, moves, replay, history):
        # Explore only user-selected locomotion actions, never speculative clicks.
        safe = []
        for d in self.profile.experiments:
            label = d + "|none"
            if (
                d in moves
                and d not in self.used
                and d not in (view.wall, view.drop)
                and history.avoid.get(label, 0) <= view.frame.start
                and replay.score("probe", label) >= 0
            ):
                safe.append(d)
        return max(safe, key=lambda d: replay.score("probe", d + "|none"), default=None)

    def camera(self, v):
        p = self.profile
        if not v.player:
            return None
        x = v.player[0]
        if p.navigation == "steer":
            if not v.path:
                return None
            # A stationary strip cannot justify continuous acceleration. This
            # liveness check provides no positive training evidence.
            if (
                self.reference is None
                or cv2.absdiff(self.reference, v.frame.gray).mean() > 2
            ):
                self.reference = v.frame.gray
                self.moving_since = v.frame.start
            if v.frame.start - self.moving_since > 1.2:
                return None
            dx = v.path[0] - x
            side = "right" if dx > 0 else "left"
            direction = "up" if abs(dx) <= p.tolerance else "up_" + side
            if abs(dx) > 3 * p.tolerance:
                direction = side
            return Route(direction, "steer", "visible corridor")
        if v.resource:
            dx = v.resource[0] - x
            d = "up" if abs(dx) <= p.tolerance else "left" if dx < 0 else "right"
            return Route(d, "align", "visible target")
        if (
            self.scan_started is None or v.frame.start - self.scan_started < 3.2
        ) and p.route in ("left", "right"):
            return Route(p.route, "scan", "bounded visual search")
        return None
