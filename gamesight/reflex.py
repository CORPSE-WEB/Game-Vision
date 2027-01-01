"""Evidence-based controller. No device, database or model calls in this module."""

from collections import deque
from dataclasses import dataclass, field, replace
from threading import Event
import math
import re

import cv2

from . import tracking
from .navigation import Navigation, RouteMemory, approach, away, pickup_ready
from .backend.vision import Decision, HOLD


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
    # Only the input owner sets this signal, before a shortened key release.
    interrupted: Event = field(default_factory=Event, compare=False, repr=False)


def aligned(a, b, direction):
    """Require displacement along the requested axis, not arbitrary knockback."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    axes = {"left": -dx, "right": dx, "up": -dy, "down": dy}
    return sum(axes.get(d, 0) for d in direction.split("_")) > 0.6


def outcome(action, view):
    """Return (event, evidence) once, or abstain. A changed frame is insufficient."""
    old, move = action.view, action.intent.move
    age = view.frame.start - action.sent
    if action.interrupted.is_set() or age <= 0 or age > 0.65:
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
            and math.dist(old.resource, old.player) <= old.reach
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
    # Terrain scroll while evading or attacking cannot establish a hit,
    # a dodge or a failed route. Only explicit combat evidence above counts.
    if (
        action.intent.source in ("Threat", "Retreat")
        or move.button == "click"
        or "attack" in move.button.split("+")
    ):
        return None
    if move.direction == "still":
        return None
    if old.navigation in ("egocentric", "steer"):
        # Turning the camera can resemble scrolling terrain. Only a growing
        # centered target while advancing is evidence of approach.
        if (
            old.navigation == "egocentric"
            and move.direction == "up"
            and age >= 0.04
            and old.active
            and view.active
            and old.size >= 8
            and view.size >= old.size * 1.1
            and old.resource
            and view.resource
            and abs(view.resource[0] - old.resource[0]) < 8
            and any(
                a.uid == b.uid and a.confirmed and b.confirmed and a.tag == "resource"
                for a in old.tracks
                for b in view.tracks
            )
        ):
            return "progress", "approach"
        return None
    # A renewed 105 ms tap can be superseded in ~65 ms. Score a visible,
    # aligned approach before the next acknowledgement replaces its origin.
    if age >= 0.04 and old.player and view.player and old.resource and view.resource:
        gain = math.dist(old.player, old.resource) - math.dist(
            view.player, view.resource
        )
        if (
            gain > 1
            and aligned(old.player, view.player, move.direction)
            and math.dist(old.player, old.resource)
            - math.dist(view.player, old.resource)
            > 1
        ):
            return "progress", "distance"
    if age < min(0.2, HOLD[move.duration] * 0.8):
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
    if (
        old.track_travel
        and old.active
        and view.active
        and old.player
        and view.player
        and not old.resource
        and action.intent.source
        in ("Route", "Experiment", "Learned", "Recovery", "Obstacle", "Detour", "GRU")
        and 1.5 <= math.dist(old.player, view.player) <= 25
        and aligned(old.player, view.player, move.direction)
        and any(
            a.tag == "player"
            and a.point == old.player
            and a.confirmed
            and a.uid == b.uid
            and b.point == view.player
            and b.confirmed
            for a in old.tracks
            for b in view.tracks
        )
    ):
        return "progress", "avatar"
    if old.player and view.player and math.dist(old.player, view.player) > 0.6:
        # A fixed background cannot prove a collision when the avatar moved.
        return None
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
        self.navigation = Navigation(profile)
        self.skills = replay.skills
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
        self.flexible = self.goals.strip() in ("", "auto", "play", "free play")
        self.marker_goal = (
            re.findall(
                r"\b(?:red|orange|yellow|green|cyan|blue|purple|pink)\b",
                self.goals.replace("gold", "yellow"),
            )
            if r.reflex
            else []
        )
        self.hold_position = bool(
            re.search(r"\b(?:wait|stay still|stand still|hold position)\b", self.goals)
        )
        self.objective = ""
        self.last = None
        self.epoch = None
        self.next_jump = self.next_attack = self.next_interact = 0
        self.recovery = self.attempts = 0
        self.stalled = False
        self.best = None
        self.goal_reached = False
        self.route_lock = 0
        self.bad_health = 0
        self.scored = False
        self.last_measure = 0
        self.evade_until = 0
        self.evade_direction = ""
        self.last_escape = None
        self.last_resource = None
        self.last_seen = 0
        self.recent = deque(maxlen=8)
        self.loop_until = 0
        self.loops = 0
        self.cue_times = {}
        self.last_ack = 0
        self.retry_interruptions = 0
        self.alive = False
        self.death_frames = 0
        self.probed = set()
        self.routes = RouteMemory()
        self.reach = profile.attack_range or profile.threat_range
        self.aim_range = profile.attack_range or 25
        self.pause_since = None
        self.blocked_edge = None

    def accept(self, objective, before, view):
        """Only a high-level preference for an open-ended session. Never an input."""
        if (
            not self.flexible
            or not isinstance(objective, str)
            or objective not in ("explore", "gather")
            or before.epoch != view.epoch
            or not before.active
            or not view.active
            or view.unsafe
            or not 0 <= view.frame.start - before.frame.start <= 3
        ):
            return False
        self.objective = objective
        return True

    def applied(self, action):
        if action.step <= self.last_ack:
            return
        self.last_ack = action.step
        self.navigation.applied(action)
        self.last = action
        self.scored = False
        self.bad_health = 0
        move = action.intent.move
        if action.intent.source in ("Threat", "Retreat") and move.direction in (
            "left",
            "right",
        ):
            self.last_escape = (move.direction, action.sent)
        if action.intent.source == "Detour" and self.profile.navigation == "horizontal":
            self.routes.turned(action)
            self.blocked_edge = None
            self.stalled = False
            self.pause_since = None
            self.attempts = self.recovery = 0
            self.route = move.direction
            self.r.last_pause = ""
            self.r.tell("Changing route after confirmed obstruction · " + self.route)
        if (
            action.intent.source not in ("Threat", "Retreat")
            and move.direction != "still"
        ):
            self.h.executed(action.intent.label, action.sent)
            self.attempts += 1
        if (
            self.stalled
            and action.intent.source == "Retreat"
            and self.profile.navigation == "horizontal"
            and not self.routes.escape
        ):
            self.routes.escape = action
        if action.intent.source in ("Recovery", "Obstacle", "Detour"):
            self.probed.add(action.intent.label)
        if action.intent.source == "Recovery":
            self.recovery += 1
            self.h.recoveries += 1
        if "jump" in (*move.button.split("+"), *action.intent.extra):
            self.next_jump = action.sent + 0.68
        if move.button == "click" or "attack" in move.button.split("+"):
            self.next_attack = action.sent + self.profile.attack_interval_ms / 1000
        if "interact" in move.button.split("+"):
            self.next_interact = action.sent + 1
        if move.direction in ("left", "right") and action.intent.source not in (
            "Threat",
            "Retreat",
        ):
            self.recent.append((action.sent, move.direction, action.view))
            self.route_lock = action.sent + 1.1

    def evaluate(self, view):
        a = self.last
        if a and a.interrupted.is_set():
            # A short, superseded step isn't evidence of collision or travel.
            # Permit a limited retry, with normal hazard/cooldown checks.
            if (
                not self.scored
                and self.retry_interruptions < 2
                and a.intent.source in ("Recovery", "Obstacle")
            ):
                self.retry_interruptions += 1
                self.attempts = max(0, self.attempts - 1)
                if a.intent.source == "Recovery":
                    self.recovery = max(0, self.recovery - 1)
            self.last = None
            self.scored = True
            return
        if not a or self.scored or view.frame.start <= a.sent:
            return
        if (
            view.frame.start - self.last_measure < 0.04
            and a.intent.move.duration != "tap"
            and not (view.death or view.lost_health)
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
        if a.interrupted.is_set():
            return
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
            self.recovery = self.attempts = 0
            if not self.blocked_edge:
                self.stalled = False
            h.successes += int(a.intent.source == "Recovery")
            h.jumps += int("jump" in a.intent.label)
        elif event in ("blocked", "stuck", "loop"):
            # Damage is a real setback, but doesn't prove the route was blocked.
            h.failed(a.intent.label, view.frame.start)
        self.routes.progress(a, event, evidence)
        self.skills.observe(a, event, evidence)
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
            self.routes.escape = None
            self.last = None
            self.attempts = self.recovery = self.bad_health = 0
            self.recent.clear()
            self.last_resource = self.best = None
            self.goal_reached = False
            self.route_lock = 0
            self.evade_until = self.loop_until = 0
            self.last_escape = None
            self.stalled = False
            self.h.progress(now)
            self.objective = ""
            self.blocked_edge = None
            self.pause_since = None
        if v.unsafe or not v.active or self.hold_position:
            return None
        self.r.confirmed += 1
        # An open-ended run already has a complete local objective. Strategy
        # can prefer a visible resource over travel, never supply permission.
        axes = self.profile.navigation
        camera = axes in ("egocentric", "steer")
        gather = self.resource_goal or (
            self.flexible
            and v.resource
            and (
                not self.route
                or self.objective == "gather"
                or self.skills.prefers("approach")
            )
        )
        direction = self.route
        # A locally recognized demonstration can supply an initial route.
        # Without a visual match, use only the configured goal or trained policy.
        if not direction and v.example and v.example[2] == "Learned":
            direction = v.example[0].split("|")[0]
        if direction not in self.layout.moves:
            direction = "still"
        if (
            self.last_resource
            and v.resource
            and not self.profile.anchor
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
            or (
                player
                and v.enemy
                and math.dist(player, v.enemy) < self.profile.threat_range
            )
        )
        # Change an open route only with hazard or failed-travel evidence.
        # Respect fixed directions, menus, completed goals and remote policies.
        if (
            self.stalled
            and not threatened
            and not self.goal_reached
            and now >= self.evade_until
            and not gather
            and direction not in ("still", v.drop, v.wall)
            and self.routes.displaced(v)
        ):
            self.stalled = False
            self.blocked_edge = None
            self.recovery = self.attempts = 0
            self.h.progress(now)
            self.r.last_pause = ""
            self.r.tell("Terrain shifted during escape · checking route again")
        if self.stalled and self.pause_since is None:
            self.pause_since = now
        if not self.stalled:
            self.pause_since = None
        if (
            self.stalled
            and not threatened
            and not self.goal_reached
            and self.pause_since is not None
            and now - self.pause_since > 0.8
            and not self.explicit_route
            and not getattr(self.r, "policy_link", None)
            and axes == "horizontal"
            and direction in ("right", "left")
            and not gather
            and (
                v.drop == direction
                or self.blocked_edge == direction
                or v.wall == direction
                or self.h.failures
            )
            and self.routes.permits(v, direction)
        ):
            alt = "left" if direction == "right" else "right"
            if (
                alt in self.layout.moves
                and alt not in (v.drop, v.wall)
                and self.h.avoid.get(alt + "|none", 0) <= now
                and self.replay.score("open", alt + "|none") >= 0
            ):
                return Intent(
                    Decision("safe alternate route", alt, "none", "step"),
                    "Detour",
                    75,
                    "wall",
                )
        # A route veto must not truncate a safe defensive jump after one
        # frame. A newly observed hazard still interrupts it immediately.
        if (
            not threatened
            and self.last
            and self.last.intent.source in ("Threat", "Recovery", "Obstacle")
            and self.last.intent.move.button == "jump"
            and now - self.last.sent < HOLD[self.last.intent.move.duration] - 0.02
            and self.last.intent.move.direction not in (v.drop, self.blocked_edge)
            and (
                self.last.intent.source != "Threat"
                or self.last.intent.move.direction != v.wall
            )
            and not (self.scored and self.h.failures)
        ):
            return replace(self.last.intent, maintain=True)
        if (
            (self.stalled or self.goal_reached)
            and not threatened
            and now >= self.evade_until
        ):
            return None
        if (
            not threatened
            and now >= self.evade_until
            and not camera
            and (self.attempts >= 7 or self.h.stuck(now) and self.recovery)
        ):
            self.stalled = True
            self.r.last_pause = "No confirmed progress · take over or change the route"
            self.r.tell(self.r.last_pause)
            return None
        if (
            v.drop
            and v.drop == direction
            and not threatened
            and now >= self.evade_until
        ):
            self.blocked_edge = direction
            self.stalled = True
            self.r.last_pause = "Steep drop ahead · travel paused"
            self.r.tell(self.r.last_pause)
            return None
        player = v.player
        close = lambda p, d: player and p and math.dist(player, p) < d
        # Priority 100 is reserved for release above. Recompute targets every frame.
        if threatened or now < self.evade_until:
            if (now >= self.evade_until or v.incoming or v.lost_health) and (
                v.incoming
                or v.lost_health
                or self.bad_health >= 2
                or close(
                    v.enemy,
                    (
                        max(7, self.profile.threat_range * 0.65)
                        if self.reach < self.profile.threat_range
                        else (
                            7 if self.r.mouse or "attack" in self.layout.buttons else 13
                        )
                    ),
                )
            ):
                threat = next(
                    (
                        t.point
                        for t in v.tracks
                        if t.tag == "projectile" and t.incoming(player)
                    ),
                    v.enemy,
                )
                if player and threat:
                    escape = away(player, threat, axes)
                    # A flier crossing overhead can alternate sides every few
                    # frames. Let it pass before committing to a reversal.
                    # A new contact, damage or projectile can always interrupt.
                    crossing = (
                        axes == "horizontal"
                        and self.last_escape
                        and self.last_escape[0] != escape
                        and now - self.last_escape[1] < 1.0
                        and not (v.incoming or v.lost_health)
                        and abs(threat[1] - player[1]) > 3
                    )
                    if (
                        not crossing
                        and escape in self.layout.moves
                        and escape not in (v.drop, v.wall, self.blocked_edge)
                    ):
                        self.evade_direction = escape
                        self.evade_until = now + (
                            0.50 if self.skills.prefers("evade") else 0.38
                        )
                    else:
                        self.evade_direction = direction = "still"
                        self.evade_until = now
            if now < self.evade_until:
                direction = self.evade_direction
            if (
                direction in (v.drop, v.wall, self.blocked_edge)
                or self.stalled
                and now >= self.evade_until
            ):
                direction = "still"
            extras = (
                ("jump",)
                if axes == "horizontal"
                and "jump" in self.layout.buttons
                and now >= self.next_jump
                else ()
            )
            if close(v.enemy, self.reach) and now >= self.next_attack:
                x, y = map(round, v.enemy)
                click = self.r.mouse and 6 <= x <= 94 and 12 <= y <= 93
                strike = "attack" in self.layout.buttons
                if click and (
                    not strike
                    or self.skills.prefers("aim")
                    or not self.skills.prefers("strike")
                ):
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
            if extras and (
                self.reach == self.profile.threat_range
                or v.incoming
                or v.lost_health
                or v.danger
                or close(v.enemy, 10)
            ):
                return Intent(
                    Decision("evade", direction, "jump", "step"), "Threat", 90, "threat"
                )
        if (
            self.last
            and self.last.intent.priority >= 75
            and now - self.last.sent < HOLD[self.last.intent.move.duration] - 0.02
            and not (
                (v.incoming or v.lost_health)
                and direction != self.last.intent.move.direction
            )
        ):
            move = self.last.intent.move
            if self.last.intent.source == "Retreat" and (
                now >= self.evade_until or direction != move.direction
            ):
                return None
            if threatened and self.last.intent.source not in ("Threat", "Retreat"):
                return None
            if move.button == "click" and (
                not close(v.enemy, self.reach)
                or math.dist(v.enemy, (move.x, move.y)) > 3
            ):
                return None
            if move.button == "interact" and not (
                close(v.interact, self.profile.reach) or pickup_ready(v, self.profile)
            ):
                return None
            if move.button == "attack" and not close(v.enemy, self.reach):
                return None
            if (
                v.drop
                and v.drop == move.direction
                or v.wall
                and v.wall == move.direction
                and move.button != "jump"
            ):
                return None
            return replace(self.last.intent, maintain=True)
        if now < self.evade_until:
            if direction == "still":
                return None
            return Intent(
                Decision(
                    "clear threat",
                    direction,
                    "none",
                    (
                        "step"
                        if axes == "horizontal" and self.evade_until - now > 0.20
                        else "tap"
                    ),
                ),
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
        if threatened:
            # A hazard with no safe response vetoes ordinary travel.
            return None
        if (
            close(v.interact, self.profile.reach)
            and "interact" in self.layout.buttons
            and now >= self.next_interact
        ):
            return Intent(
                Decision("near interaction", "still", "interact", "tap"),
                "Interact",
                80,
                "interact",
            )
        if len(self.marker_goal) == 2 and not self.explicit_route:
            avatar, target = self.marker_goal
            route = tracking.direction(v.markers, avatar, target)
            if route not in self.layout.moves or route == "still":
                return None
            return Intent(
                Decision(
                    "local markers", route, "none", "step", player=avatar, target=target
                ),
                "Reflex",
                60,
                "marker",
            )
        if camera:
            path = self.navigation.camera(v)
            if not path or path.direction not in self.layout.moves:
                return None
            if any(d in (v.wall, v.drop) for d in path.direction.split("_")):
                return None
            if path.state == "align" and self.attempts >= 60:
                return None
            if v.example and not self.r.background:
                name, _, source = v.example
                d = name.split("|")[0]
                compatible = (
                    d == path.direction
                    or path.state == "steer"
                    and path.direction == "up_" + d
                )
                if (
                    compatible
                    and name == d + "|none"
                    and name in self.actions
                    and (source == "Learned" or v.confidence >= 0.85)
                    and self.replay.score(path.state, name) >= 0
                ):
                    return Intent(
                        Decision("aligned camera lesson", d, "none", "tap"),
                        source,
                        60,
                        path.state,
                    )
            return Intent(
                Decision(path.evidence, path.direction, "none", "tap"),
                "Camera",
                60,
                path.state,
            )
        if player and v.resource and gather:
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
            last = self.last.intent.move.direction if self.last else ""
            direction = approach(player, v.resource, axes, last)
            if pickup_ready(v, self.profile) and "interact" in self.layout.buttons:
                # Face the object once before using a tool. No speculative use
                # when a target is missing or the player is out of reach.
                if last == direction or self.skills.prefers("harvest"):
                    if now < self.next_interact:
                        return None
                    return Intent(
                        Decision("near resource", "still", "interact", "tap"),
                        "Harvest",
                        80,
                        "resource",
                    )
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
                and close(v.enemy, self.aim_range)
            )
            approaches = not (gather and player and v.resource) or aligned(
                player, v.resource, proposed
            )
            if (
                allowed
                and approaches
                and proposed in self.layout.moves
                and (not v.drop or proposed != v.drop)
            ):
                direction = proposed
        if (
            direction == "still"
            and not self.route
            and not v.example
            and not gather
            and (self.flexible or "explore" in self.goals)
            and not self.r.background
            and not self.r.first_person
            and self.profile.experiments
            and getattr(self.r, "allow_experiments", True)
        ):
            if (
                self.last
                and self.last.intent.source == "Experiment"
                and now - self.last.sent < 0.29
            ):
                if self.last.intent.move.direction in (v.drop, v.wall):
                    return None
                return replace(self.last.intent, maintain=True)
            probe = self.navigation.experiment(
                v, self.layout.moves, self.replay, self.h
            )
            if probe:
                return Intent(
                    Decision("calibrated exploration", probe, "none", "step"),
                    "Experiment",
                    35,
                    "probe",
                )
            return None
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
                        "Recovery inconclusive · take over or change the route"
                    )
                return None
            # A past damage penalty must not make a route impassable forever.
            # Test a previously discouraged jump at most once per session and
            # direction, only with fresh collision evidence.
            if axes == "four_way" and (
                jump not in self.actions or self.skills.prefers("sidestep")
            ):
                options = (
                    ("up", "down")
                    if direction in ("left", "right")
                    else ("left", "right")
                )
                for step in options:
                    key = step + "|none"
                    if (
                        step in self.layout.moves
                        and step not in (v.wall, v.drop)
                        and key not in self.probed
                        and self.replay.score("wall", key) >= 0
                        and self.h.avoid.get(key, 0) <= now
                    ):
                        return Intent(
                            Decision("side route", step, "none", "step"),
                            "Detour",
                            75,
                            "wall",
                        )
                self.stalled = True
                return None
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
                    and (
                        self.skills.prefers("vault")
                        or self.replay.jump_skill(direction)
                    )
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
                self.stalled = True
                self.r.last_pause = "Path blocked · no reliable jump available"
                self.r.tell(self.r.last_pause)
            return None
        if v.example and not self.r.background and not self.r.first_person:
            name, duration, source = v.example
            if neural and (not v.active or v.confidence < 0.85):
                return None
            if neural and name == direction + "|aim_attack":
                if (
                    self.r.mouse
                    and close(v.enemy, self.aim_range)
                    and now >= self.next_attack
                ):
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
                        or close(v.enemy, self.aim_range)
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
