"""Evidence-based controller. No device, database or model calls in this module."""

from collections import deque
from dataclasses import dataclass, replace
import json
import math
import re

import cv2

from . import storage, tracking
from .backend.vision import Decision, HOLD
from .controls import POINTER, identity


class Replay:
    """Rebuild action values from bounded, recent, attributed transitions."""

    def __init__(self, memory, game, goal, profile):
        self.profile = profile
        self.game = game
        self.path = memory.path.with_suffix(
            "."
            + identity(
                goal.casefold().strip(), profile.kind, profile.colors, profile.rewards
            )
            + ".replay.json"
        )
        self.shared = memory.path.parent / ("transfer-" + profile.transfer + ".json")
        self.samples = deque(maxlen=512)
        self.transfers = {}
        self.dirty = False
        self.values = {}
        for row in self.read(self.path, list)[-512:]:
            if (
                isinstance(row, list)
                and len(row) == 3
                and all(isinstance(v, str) for v in row)
                and row[2] in profile.rewards
                and profile.rewards[row[2]] != 0
            ):
                self.samples.append(row)
        if profile.transfer:
            self.transfers = {
                k: v
                for k, v in self.read(self.shared, dict).items()
                if isinstance(v, list) and all(a in ("left", "right") for a in v)
            }
        self.replay()

    @staticmethod
    def read(path, kind):
        try:
            if path.stat().st_size < 256000:
                data = json.loads(path.read_text())
                if isinstance(data, kind):
                    return data
        except (OSError, ValueError):
            pass
        return kind()

    def replay(self):
        # Replay chronologically. Decay old evidence and never count a replay as a visit.
        table = {}
        for state, label, event in self.samples:
            value, weight, visits = table.get((state, label), (0, 0, 0))
            reward = self.profile.rewards[event]
            table[state, label] = (0.8 * value + reward, 0.8 * weight + 1, visits + 1)
        self.values = {k: (v / w, n) for k, (v, w, n) in table.items()}

    def record(self, state, label, event):
        if not self.profile.rewards.get(event):
            return
        self.samples.append([state, label, event])
        self.replay()
        self.dirty = True

    def score(self, state, label):
        value, visits = self.values.get((state, label), (0, 0))
        return value if visits >= 2 else 0

    def jump_skill(self, direction):
        return any(k != self.game and direction in v for k, v in self.transfers.items())

    def save(self):
        if not self.dirty:
            return
        storage.atomic(self.path, list(self.samples))
        if self.profile.transfer:
            good = []
            for d in ("left", "right"):
                key = ("wall", d + "|jump")
                value, visits = self.values.get(key, (0, 0))
                events = [e for s, a, e in self.samples if (s, a) == key]
                if visits >= 4 and value > 0 and events[-4:] == ["progress"] * 4:
                    good.append(d)
            self.transfers[self.game] = good
            storage.atomic(self.shared, self.transfers)
        self.dirty = False


@dataclass(frozen=True)
class Intent:
    move: Decision
    source: str
    priority: int
    state: str
    extra: tuple = ()
    maintain: bool = False

    @property
    def label(self):
        return self.move.direction + "|" + "+".join((self.move.button, *self.extra))


@dataclass(frozen=True)
class Applied:
    step: int
    intent: Intent
    view: object
    sent: float


def outcome(action, view):
    """Return (event, evidence) once, or abstain. A changed frame is insufficient."""
    old, move = action.view, action.intent.move
    age = view.frame.start - action.sent
    if age <= 0 or age > 0.65:
        return None
    if view.death:
        return "death", "death indicator"
    if view.unsafe or view.epoch != old.epoch:
        return None
    if old.health and view.health and view.health < old.health:
        return "damage", "health decreased"
    if age < min(0.2, HOLD[move.duration] * 0.8):
        return None
    if move.direction == "still":
        return None
    if move.player != "none":
        a, b = old.markers.get(move.player), view.markers.get(move.player)
        goal = old.markers.get(move.target)
        target = view.markers.get(move.target)
        if not (a and b and goal and target) or math.dist(target, goal) > 2:
            return None
        if math.dist(b, goal) < math.dist(a, goal) - 0.8:
            return "progress", "marker"
    if old.player and view.player and old.resource and view.resource:
        gain = math.dist(old.player, old.resource) - math.dist(
            view.player, view.resource
        )
        # A moving resource by itself cannot verify input. A scrolling scene
        # with a centered player is evaluated against the terrain below.
        if (
            gain > 1
            and math.dist(old.player, old.resource)
            - math.dist(view.player, old.resource)
            > 1
        ):
            return "progress", "distance"
    if old.active and view.active:
        if old.ground is not None and view.ground is not None:
            ground = tracking.scroll(old.ground, view.ground, move.direction)
            if ground == "terrain":
                return "progress", "terrain"
            if ground == "stationary" and age >= 0.24:
                return "blocked", "stationary"
        response = tracking.response(
            old.frame, view.frame, move.direction, scrolling=True
        )
        if response == "terrain":
            return "progress", "terrain"
    if cv2.absdiff(old.frame.gray[14:59], view.frame.gray[14:59]).mean() < 0.45:
        return "blocked", "stationary"
    if (
        old.wall
        and old.wall == view.wall == move.direction
        and old.player == view.player
    ):
        return "blocked", "collision"
    return None


class Controller:
    def __init__(self, r, profile, replay):
        self.r, self.profile, self.replay = r, profile, replay
        self.layout = r.allowed
        self.h = r.history
        self.actions = self.layout.actions
        self.goals = r.goal.casefold()
        directions = re.findall(r"\b(?:left|right|up|down)\b", self.goals)
        self.explicit_route = directions[0] if len(directions) == 1 else ""
        self.route = self.explicit_route or profile.route
        self.blocked_reviews = 0
        self.hold_position = bool(
            re.search(r"\b(?:wait|stay still|stand still|hold position)\b", self.goals)
        )
        self.advice = self.anchor = self.last = None
        self.epoch = None
        self.next_jump = self.next_attack = self.next_interact = 0
        self.recovery = self.attempts = 0
        self.stalled = False
        self.best = None
        self.goal_reached = self.replan = False
        self.until = self.route_lock = 0
        self.consumed = False
        self.bad_health = 0
        self.scored = False
        self.last_measure = 0

    def accept(self, review, before, view):
        """A plan can describe a route. It cannot validate a future scene."""
        if (
            before.epoch != view.epoch
            or view.unsafe
            or view.frame.start - before.frame.start > 3
        ):
            return False
        if cv2.absdiff(before.frame.gray, view.frame.gray).mean() > 20:
            return False
        if review.button in POINTER:
            from .autoplay import fresh

            if not fresh(
                before.frame,
                view.frame,
                True,
                (review.x, review.y) if review.button == "click" else None,
            ):
                return False
        if self.stalled:
            blocked = self.last.intent.move.direction if self.last else self.route
            if (
                review.direction in ("still", blocked)
                or review.direction not in self.layout.moves
                or (self.explicit_route, review.direction)
                in (
                    ("left", "right"),
                    ("right", "left"),
                    ("up", "down"),
                    ("down", "up"),
                )
                or self.recovery >= 2
            ):
                return False
            self.stalled = False
            self.attempts = 0
            self.h.progress(view.frame.start)
            self.recovery += 1
        self.plan_frame = before
        self.anchor = view
        self.advice = review
        self.until = view.frame.start + (
            1 if self.r.first_person or self.r.target.browser else 3
        )
        self.consumed = False
        return True

    def applied(self, action):
        self.last = action
        self.scored = False
        self.bad_health = 0
        self.h.executed(action.intent.label, action.sent)
        self.attempts += 1
        move = action.intent.move
        if action.intent.source == "Recovery":
            self.recovery += 1
            self.h.recoveries += 1
        if "jump" in (move.button, *action.intent.extra):
            self.next_jump = action.sent + 0.68
        if move.button in ("attack", "click"):
            self.next_attack = action.sent + 0.25
        if move.button == "interact":
            self.next_interact = action.sent + 1
        if action.intent.source in ("Vision", "Learned", "GRU", "Marker"):
            self.consumed = True
        if move.direction in ("left", "right"):
            self.route_lock = action.sent + 1.1

    def evaluate(self, view):
        a = self.last
        if not a or self.scored or view.frame.start <= a.sent:
            return
        if view.frame.start - self.last_measure < 0.04 and not view.death:
            return
        self.last_measure = view.frame.start
        result = outcome(a, view)
        if not result:
            if view.health and a.view.health and view.health >= a.view.health:
                self.bad_health = 0
            return
        event, evidence = result
        if event == "damage":
            self.bad_health += 1
            if self.bad_health < 2:
                return
        self.scored = True
        h = self.h
        if event == "progress":
            h.progress(view.frame.start)
            self.blocked_reviews = self.recovery = self.attempts = 0
            self.stalled = False
            h.successes += int(a.intent.source == "Recovery")
            h.jumps += int("jump" in a.intent.label)
        else:
            h.failed(a.intent.label, view.frame.start)
        self.replay.record(a.intent.state, a.intent.label, event)
        return a, event, evidence

    def plan(self, v):
        now = v.frame.start
        if v.unsafe or self.epoch != v.epoch:
            self.epoch = v.epoch
            self.last = None
            self.blocked_reviews = self.attempts = self.recovery = self.bad_health = 0
            self.stalled = False
            self.h.progress(now)
            if v.unsafe or (self.anchor and self.anchor.epoch != v.epoch):
                self.advice = None
        if self.advice and (
            now >= self.until
            or cv2.absdiff(self.anchor.frame.gray, v.frame.gray).mean() > 28
        ):
            self.advice = None
        review = self.advice
        if v.unsafe or (not v.active and not review) or self.hold_position:
            return None
        if review and review.label() == "wait" and review.player == "none":
            return None
        self.r.confirmed += 1
        direction = self.route if v.active else ""
        if (
            review
            and review.direction != "still"
            and (not v.active or not self.route or self.recovery)
        ):
            direction = review.direction
        if direction not in self.layout.moves:
            direction = "still"
        if self.stalled or self.goal_reached:
            return None
        if self.attempts >= 7 or self.h.stuck(now) and self.recovery:
            self.stalled = True
            self.r.last_pause = "No confirmed progress · checking the route"
            self.r.tell(self.r.last_pause)
            return None
        if v.drop and v.drop == direction:
            self.stalled = True
            self.r.last_pause = "Steep drop ahead · checking the route"
            self.r.tell(self.r.last_pause)
            return None
        player = v.player
        close = lambda p, d: player and p and math.dist(player, p) < d
        # Priority 100 is reserved for release above. Recompute targets every frame.
        if close(v.enemy, 20) or v.danger or self.bad_health >= 2:
            extras = (
                ("jump",)
                if "jump" in self.layout.buttons and now >= self.next_jump
                else ()
            )
            if close(v.enemy, 20) and now >= self.next_attack:
                x, y = map(round, v.enemy)
                if self.r.mouse and 6 <= x <= 94 and 12 <= y <= 93:
                    return Intent(
                        Decision("near enemy", direction, "click", "tap", x, y),
                        "Threat",
                        95,
                        "threat",
                        extras,
                    )
                if "attack" in self.layout.buttons:
                    return Intent(
                        Decision("near enemy", direction, "attack", "tap"),
                        "Threat",
                        95,
                        "threat",
                        extras,
                    )
            if extras:
                return Intent(
                    Decision("evade", direction, "jump", "step"), "Threat", 90, "threat"
                )
        if (
            self.last
            and self.last.intent.priority >= 75
            and now - self.last.sent < HOLD[self.last.intent.move.duration] - 0.02
        ):
            move = self.last.intent.move
            if move.button == "click" and (
                not close(v.enemy, 20) or math.dist(v.enemy, (move.x, move.y)) > 3
            ):
                return None
            if move.button == "interact" and not close(v.interact, 7):
                return None
            if move.button == "attack" and not close(v.enemy, 20):
                return None
            return replace(self.last.intent, maintain=True)
        if (
            close(v.interact, 7)
            and "interact" in self.layout.buttons
            and now >= self.next_interact
        ):
            return Intent(
                Decision("near interaction", "still", "interact", "tap"),
                "Interact",
                80,
                "interact",
            )
        if review and review.player != "none" and review.target != "none":
            previous = self.anchor.markers.get(review.target)
            point = v.markers.get(review.target)
            if previous and point and math.dist(previous, point) > 7:
                self.advice = None
                self.replan = True
                return None
            route = tracking.direction(v.markers, review.player, review.target)
            if route not in self.layout.moves or route == "still":
                return None
            if (
                self.consumed
                and not self.r.reflex
                and self.last
                and self.last.intent.move.direction != route
            ):
                self.advice = None
                self.replan = True
                return None
            return Intent(
                Decision(
                    "tracked objective",
                    route,
                    "none",
                    "step",
                    player=review.player,
                    target=review.target,
                ),
                "Reflex" if self.r.reflex else "Marker",
                60,
                "marker",
            )
        if (
            player
            and v.resource
            and re.search(r"\b(collect|gather|resource|reach|pick)\w*", self.goals)
        ):
            distance = math.dist(player, v.resource)
            self.best = min(distance, self.best if self.best is not None else distance)
            if distance < 3:
                self.goal_reached = True
                return None
            direction = "left" if v.resource[0] < player[0] else "right"
        if direction not in self.layout.moves:
            return None
        if self.last:
            last = self.last.intent.move.direction
            if (last, direction) in (
                ("left", "right"),
                ("right", "left"),
            ) and now < self.route_lock:
                return None
        label = direction + "|none"
        state = "wall" if v.wall == direction else "open"
        failed = (
            self.h.avoid.get(label, 0) > now or self.h.stuck(now) or self.attempts >= 4
        )
        jump = direction + "|jump"
        # A negative prior can promote an alternative once. It cannot permanently
        # suppress a safe route if every alternative has also failed.
        blocked = (
            self.last is None
            and self.replay.score(state, label) < 0
            and jump in self.actions
            and self.replay.score(state, jump) >= 0
        )
        if (state == "wall" or failed or blocked) and direction != "still":
            if self.recovery >= 1 and failed:
                if self.last and now - self.last.sent >= 0.32:
                    self.stalled = True
                    self.r.last_pause = (
                        "Recovery inconclusive · waiting for a new route"
                    )
                return None
            if (
                jump in self.actions
                and now >= self.next_jump
                and self.replay.score(state, jump) >= 0
                and self.h.avoid.get(jump, 0) <= now
            ):
                learned = (
                    self.replay.score(state, jump) > 0
                    or state == "wall"
                    and self.replay.jump_skill(direction)
                )
                return Intent(
                    Decision(
                        "blocked path", direction, "jump", "hold" if learned else "step"
                    ),
                    "Recovery" if failed or blocked else "Obstacle",
                    75,
                    state,
                )
            if jump not in self.actions or self.replay.score(state, jump) < 0:
                self.stalled = self.replan = True
                self.r.last_pause = "Path blocked · no reliable jump available"
                self.r.tell(self.r.last_pause)
            return None
        if (
            review
            and not self.consumed
            and review.button != "none"
            and review.direction in ("still", direction)
        ):
            if review.button in POINTER:
                # Only a freshly localized target may authorize a delayed click.
                if not self.r.mouse or (
                    review.button == "click"
                    and (
                        now - self.plan_frame.frame.start > 0.1
                        or not 5 <= review.x <= 95
                        or not 7 <= review.y <= 95
                    )
                ):
                    return None
            elif review.button not in self.layout.buttons:
                return None
            return Intent(review, "Vision", 55, state)
        if v.example and not self.r.background:
            name, duration, source = v.example
            if name in self.actions and duration in HOLD:
                d, b = name.split("|")
                if name == "still|none":
                    return None
                if (
                    d in (direction, "still")
                    and self.replay.score(state, name) >= 0
                    and self.h.avoid.get(name, 0) <= now
                    and (b != "jump" or now >= self.next_jump)
                ):
                    return Intent(
                        Decision("matching demonstration", d, b, duration),
                        source,
                        45,
                        state,
                    )
        if direction == "still" or self.h.avoid.get(label, 0) > now:
            return None
        return Intent(
            Decision("current route", direction, "none", "step"), "Route", 30, state
        )
