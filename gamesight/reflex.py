"""Evidence-based controller. No device, database or model calls in this module."""

from collections import deque
from dataclasses import dataclass, replace
import math
import re

import cv2

from . import tracking
from .backend.vision import Decision, HOLD
from .controls import POINTER


from .replay import Replay


@dataclass(frozen=True)
class Intent:
    move: Decision
    source: str
    priority: int
    state: str
    extra: tuple = ()
    maintain: bool = False
    deadline: float = math.inf

    @property
    def label(self):
        return self.move.direction + "|" + "+".join((self.move.button, *self.extra))


@dataclass(frozen=True)
class Applied:
    step: int
    intent: Intent
    view: object
    sent: float


def aligned(a, b, direction):
    """Require displacement along the requested axis, not arbitrary knockback."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    axes = {"left": -dx, "right": dx, "up": -dy, "down": dy}
    return sum(axes.get(d, 0) for d in direction.split("_")) > 0.6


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
    if age >= 0.08 and old.active and view.active:
        # A confirmed, rising HUD signal plus an associated action is
        # required. Disappearance alone is not collection or a kill.
        cues = view.signals - old.signals
        if "objective" in cues:
            return "objective", "objective indicator"
        if (
            "kill" in cues
            and old.enemy
            and not view.enemy
            and ("attack" in move.button.split("+") or move.button == "click")
        ):
            return "kill", "defeat indicator and target loss"
        if (
            "collect" in cues
            and old.resource
            and old.player
            and math.dist(old.resource, old.player) <= 10
            and not view.resource
            and (move.direction != "still" or "interact" in move.button.split("+"))
        ):
            return "collect", "pickup indicator and resource loss"
        if "explore" in cues and move.direction != "still" and old.scene != view.scene:
            return "explore", "new area indicator"
        if (
            old.incoming
            and not view.incoming
            and old.health
            and view.health == old.health
            and action.intent.source in ("Threat", "Retreat")
            and age >= 0.16
        ):
            for t in old.tracks:
                if t.tag == "projectile" and t.incoming(old.player):
                    for u in view.tracks:
                        if (
                            u.uid == t.uid
                            and u.confirmed
                            and view.player
                            and math.dist(u.point, view.player)
                            > math.dist(t.point, old.player) + 2
                        ):
                            return "dodge", "tracked projectile cleared player"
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
        if (
            aligned(a, b, move.direction)
            and math.dist(b, goal) < math.dist(a, goal) - 0.8
        ):
            return "progress", "marker"
    if old.player and view.player and old.resource and view.resource:
        gain = math.dist(old.player, old.resource) - math.dist(
            view.player, view.resource
        )
        # A moving resource by itself cannot verify input. A scrolling scene
        # with a centered player is evaluated against the terrain below.
        if (
            gain > 1
            and aligned(old.player, view.player, move.direction)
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
        self.resource_goal = bool(
            re.search(r"\b(collect|gather|resource|reach|pick)\w*", self.goals)
        )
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
        self.evade_until = 0
        self.evade_direction = ""
        self.last_resource = None
        self.last_seen = 0
        self.recent = deque(maxlen=8)
        self.loop_until = 0
        self.loops = 0
        self.cue_times = {}
        self.last_ack = 0
        self.alive = False
        self.death_frames = 0
        self.probed = set()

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
        # On an independently verified profile, accept only a route or objective.
        # Device-level decisions remain the responsibility of the local policy.
        self.advice = replace(review, button="none") if view.active else review
        self.until = view.frame.start + (
            1 if self.r.first_person or self.r.target.browser else 3
        )
        self.consumed = False
        return True

    def applied(self, action):
        if action.step <= self.last_ack:
            return
        self.last_ack = action.step
        self.last = action
        self.scored = False
        self.bad_health = 0
        self.h.executed(action.intent.label, action.sent)
        self.attempts += 1
        move = action.intent.move
        if action.intent.source in ("Recovery", "Obstacle"):
            self.probed.add(action.intent.label)
        if action.intent.source == "Recovery":
            self.recovery += 1
            self.h.recoveries += 1
        if "jump" in (*move.button.split("+"), *action.intent.extra):
            self.next_jump = action.sent + 0.68
        if move.button == "click" or "attack" in move.button.split("+"):
            self.next_attack = action.sent + 0.25
        if "interact" in move.button.split("+"):
            self.next_interact = action.sent + 1
        if action.intent.source in ("Vision", "Learned", "GRU", "Marker"):
            self.consumed = True
        if move.direction in ("left", "right"):
            if action.intent.source not in ("Threat", "Retreat"):
                self.recent.append((action.sent, move.direction, action.view))
            self.route_lock = action.sent + 1.1

    def evaluate(self, view):
        a = self.last
        if not a or self.scored or view.frame.start <= a.sent:
            return
        if view.frame.start - self.last_measure < 0.04 and not (
            view.death or view.lost_health
        ):
            return
        self.last_measure = view.frame.start
        result = outcome(a, view)
        if (
            result
            and result[0] == "progress"
            and view.frame.start - a.sent >= 0.15
            and len(self.recent) >= 4
        ):
            recent = list(self.recent)[-4:]
            origin = recent[0][2]
            if (
                view.frame.start - recent[0][0] < 8
                and all(i[1] != j[1] for i, j in zip(recent, recent[1:]))
                and a.intent.source not in ("Threat", "Retreat")
                and origin.epoch == view.epoch
                and cv2.absdiff(origin.frame.gray, view.frame.gray).mean() < 3
                and origin.resource == view.resource
            ):
                self.loops += 1
                self.loop_until = view.frame.start + 3
                self.recent.clear()
                result = "loop", "repeated reversals to same scene"
        if not result:
            if view.health and a.view.health and view.health >= a.view.health:
                self.bad_health = 0
            return
        event, evidence = result
        if event in ("explore", "kill", "objective", "collect", "dodge"):
            if view.frame.start - self.cue_times.get(event, -100) < 1:
                return
            if event == "explore" and not self.replay.novel(view.scene):
                return
            self.cue_times[event] = view.frame.start
        if event == "blocked" and (self.recovery or self.h.failures):
            event = "stuck"
        if event == "damage":
            self.bad_health += 1
            if self.bad_health < 2 and not view.lost_health:
                return
        self.scored = True
        h = self.h
        if self.profile.rewards[event] > 0:
            if event == "objective":
                self.goal_reached = True
            h.progress(view.frame.start)
            self.blocked_reviews = self.recovery = self.attempts = 0
            self.stalled = False
            h.successes += int(a.intent.source == "Recovery")
            h.jumps += int("jump" in a.intent.label)
        else:
            h.failed(a.intent.label, view.frame.start)
        self.replay.record(a.intent.state, a.intent.label, event)
        return a, event, evidence

    def environmental_loss(self, view, credit):
        """Include verified setbacks in the episode even outside a credit window.

        An event without a contemporaneous action cannot train a skill. Require
        a prior live scene and a sustained death indicator before counting it.
        """
        assigned = credit[1] if credit else None
        if view.death:
            self.death_frames += 1
            if assigned == "death":
                self.alive = False
            if self.alive and self.death_frames >= 2:
                self.alive = False
                return "death"
        else:
            self.death_frames = 0
            if view.active and not view.unsafe:
                self.alive = True
                if view.lost_health and assigned != "damage":
                    return "damage"
        return None

    def plan(self, v):
        now = v.frame.start
        if v.unsafe or self.epoch != v.epoch:
            self.epoch = v.epoch
            self.last = None
            self.blocked_reviews = self.attempts = self.recovery = self.bad_health = 0
            self.recent.clear()
            self.last_resource = self.best = None
            self.goal_reached = False
            self.route_lock = 0
            self.evade_until = self.loop_until = 0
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
        if (
            self.last_resource
            and v.resource
            and math.dist(self.last_resource, v.resource) > 8
        ):
            self.goal_reached = self.stalled = False
            self.attempts = self.recovery = 0
            self.route_lock = 0
            self.h.progress(now)
            self.best = None
        player = v.player
        threatened = (
            v.incoming
            or v.danger
            or v.lost_health
            or self.bad_health >= 2
            or (player and v.enemy and math.dist(player, v.enemy) < 20)
        )
        if (
            review
            and review.label() == "wait"
            and review.player == "none"
            and not (v.active and threatened)
        ):
            return None
        if (
            (self.stalled or self.goal_reached)
            and not threatened
            and now >= self.evade_until
        ):
            return None
        if (
            not threatened
            and now >= self.evade_until
            and (self.attempts >= 7 or self.h.stuck(now) and self.recovery)
        ):
            self.stalled = True
            self.r.last_pause = "No confirmed progress · checking the route"
            self.r.tell(self.r.last_pause)
            return None
        if v.drop and v.drop == direction and not threatened:
            self.stalled = True
            self.r.last_pause = "Steep drop ahead · checking the route"
            self.r.tell(self.r.last_pause)
            return None
        player = v.player
        close = lambda p, d: player and p and math.dist(player, p) < d
        # Priority 100 is reserved for release above. Recompute targets every frame.
        if threatened or now < self.evade_until:
            if now >= self.evade_until and (
                v.incoming or v.lost_health or self.bad_health >= 2 or close(v.enemy, 7)
            ):
                threat = v.enemy or next(
                    (
                        t.point
                        for t in v.tracks
                        if t.tag == "projectile" and t.incoming(player)
                    ),
                    None,
                )
                if player and threat:
                    away = "left" if threat[0] > player[0] else "right"
                    if away in self.layout.moves and away not in (v.drop, v.wall):
                        self.evade_direction = away
                        self.evade_until = now + 0.38
            if now < self.evade_until:
                direction = self.evade_direction
            if v.drop == direction or self.stalled and now >= self.evade_until:
                direction = "still"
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
        if now < self.evade_until:
            return Intent(
                Decision("clear threat", direction, "none", "tap"),
                "Retreat",
                85,
                "threat",
            )
        if (
            self.stalled
            or self.goal_reached
            or (v.drop and v.drop == direction)
            or now < self.loop_until
        ):
            return None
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
        if player and v.resource and self.resource_goal:
            if self.last_resource is None:
                self.route_lock = 0
            self.last_resource = v.resource
            self.last_seen = now
            distance = math.dist(player, v.resource)
            if self.best is None or distance < self.best - 1.5:
                self.best = distance
                self.attempts = 0
            if distance < 3:
                self.goal_reached = True
                return None
            direction = "left" if v.resource[0] < player[0] else "right"
            if self.profile.navigation == "four_way":
                vertical = "up" if v.resource[1] < player[1] else "down"
                dx, dy = abs(v.resource[0] - player[0]), abs(v.resource[1] - player[1])
                # Stay on the chosen axis through image jitter. Finish the
                # smaller residual on the other axis instead of oscillating.
                last = self.last.intent.move.direction if self.last else ""
                if (
                    last == vertical
                    and dy > 1.5
                    or (last != direction or dx <= 1.5)
                    and dy > dx
                ):
                    direction = vertical
        elif self.last_resource and now - self.last_seen < 0.75:
            # Do not turn around immediately on a single occluded frame.
            return None
        neural = v.example and v.example[2] in ("GRU", "Policy")
        if (
            neural
            and v.active
            and not self.explicit_route
            and not self.r.background
            and v.confidence >= 0.85
        ):
            proposed = v.example[0].split("|")[0]
            allowed = v.example[0] in self.actions or (
                self.r.mouse
                and v.example[0] == proposed + "|aim_attack"
                and close(v.enemy, 25)
            )
            approaches = not (self.resource_goal and player and v.resource) or aligned(
                player, v.resource, proposed
            )
            if (
                allowed
                and approaches
                and proposed in self.layout.moves
                and (not v.drop or proposed != v.drop)
            ):
                direction = proposed
        if v.drop and v.drop == direction:
            return None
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
            # A past damage penalty must not make a route impassable forever.
            # Test a previously discouraged jump at most once per session and
            # direction, only with fresh collision evidence.
            probe = (
                (state == "wall" or failed)
                and not self.recovery
                and jump not in self.probed
            )
            if (
                jump in self.actions
                and now >= self.next_jump
                and (self.replay.score(state, jump) >= 0 or probe)
                and self.h.avoid.get(jump, 0) <= now
            ):
                learned = (
                    self.replay.score(state, jump) >= 0.5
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
            if (
                jump not in self.actions
                or self.replay.score(state, jump) < 0
                and not probe
            ):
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
        if v.example and not self.r.background and not self.r.first_person:
            name, duration, source = v.example
            if neural and (not v.active or v.confidence < 0.85):
                return None
            if neural and name == direction + "|aim_attack":
                if self.r.mouse and close(v.enemy, 25) and now >= self.next_attack:
                    x, y = map(round, v.enemy)
                    if 6 <= x <= 94 and 12 <= y <= 93:
                        return Intent(
                            Decision("tracked aim", direction, "click", "tap", x, y),
                            "GRU",
                            82,
                            "threat",
                        )
                return None
            if name in self.actions and duration in HOLD:
                d, b = name.split("|")
                if name == "still|none":
                    return None
                if (
                    d in (direction, "still")
                    and self.replay.score(state, name) >= 0
                    and self.h.avoid.get(name, 0) <= now
                    and ("jump" not in b.split("+") or now >= self.next_jump)
                    and (
                        "attack" not in b.split("+")
                        or close(v.enemy, 25)
                        and now >= self.next_attack
                    )
                    and (
                        "interact" not in b.split("+")
                        or close(v.interact, 8)
                        and now >= self.next_interact
                    )
                ):
                    return Intent(
                        Decision(
                            "matching demonstration",
                            d,
                            b,
                            (
                                "tap"
                                if any(k.startswith("tool") for k in b.split("+"))
                                else duration
                            ),
                        ),
                        source,
                        45,
                        state,
                    )
        if direction == "still" or self.h.avoid.get(label, 0) > now:
            return None
        return Intent(
            Decision("current route", direction, "none", "step"), "Route", 30, state
        )
