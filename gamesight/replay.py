"""Per-game prioritized replay. Replaying a transition never adds a visit."""

from collections import deque
import json
import random
import math
from . import storage
from .controls import identity
from .skills import Skills


class Replay:
    """Rebuild action values from bounded, recent, attributed transitions."""

    def __init__(self, memory, game, goal, profile):
        self.profile = profile
        self.game = game
        # Keep legacy paths intact. New camera calibrations never reuse outcomes
        # from a different sensor layout, experiment set or control vocabulary.
        context = ()
        if (
            profile.sensors
            or profile.controls
            or profile.experiments
            or profile.navigation in ("steer", "egocentric")
            or profile.track_travel
            or profile.anchor
            or profile.pickup != "contact"
            or (profile.tolerance, profile.reach, profile.threat_range) != (8, 7, 20)
        ):
            context = (
                profile.navigation,
                profile.anchor,
                [vars(s) for s in profile.sensors],
                profile.experiments,
                profile.tolerance,
                profile.reach,
                profile.threat_range,
                profile.pickup,
                profile.track_travel,
            )
        if (
            profile.attack_range not in (0, profile.threat_range)
            or profile.attack_interval_ms != 250
        ):
            context += (profile.attack_range, profile.attack_interval_ms)
        self.path = memory.path.with_suffix(
            "."
            + identity(
                goal.casefold().strip(),
                profile.kind,
                profile.colors,
                profile.rewards,
                *context,
            )
            + ".replay.json"
        )
        self.shared = memory.path.parent / ("transfer-" + profile.transfer + ".json")
        self.samples = deque(maxlen=512)
        self.transfers = {}
        self.dirty = False
        self.values = {}
        self.estimates = {}
        self.seen = set()
        self.areas = self.path.with_suffix(".areas.json")
        self.seen.update(
            v
            for v in self.read(self.areas, list)
            if isinstance(v, str) and len(v) <= 96
        )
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
        self.skills = Skills(self)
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

        # A second, priority-sampled pass biases choices toward surprising
        # consequences. Visits and export eligibility use the raw evidence only.
        self.estimates = {key: v for key, (v, n) in self.values.items()}
        for state, label, event in self.sample(16):
            key = state, label
            self.estimates[key] += 0.08 * (
                self.profile.rewards[event] - self.estimates[key]
            )

    def sample(self, n, seed=None):
        if not self.samples or n <= 0:
            return []
        rows = list(self.samples)
        weights = []
        for state, label, event in rows:
            mean, _ = self.values.get((state, label), (0, 0))
            weights.append(math.sqrt(1 + abs(self.profile.rewards[event] - mean)))
        rng = random.Random(len(rows) if seed is None else seed)
        return rng.choices(rows, weights=weights, k=min(n, len(rows)))

    def novel(self, scene):
        if scene in self.seen or len(self.seen) >= 1024:
            return False
        self.seen.add(scene)
        self.dirty = True
        return True

    def record(self, state, label, event):
        if not self.profile.rewards.get(event):
            return
        self.samples.append([state, label, event])
        self.replay()
        self.dirty = True

    def score(self, state, label):
        value, visits = self.values.get((state, label), (0, 0))
        # Sampling refines confidence but cannot reverse the sign of a
        # well-supported preference solely through resampling a rare event.
        estimate = self.estimates.get((state, label), value)
        return (
            (0.75 * value + 0.25 * estimate if value * estimate > 0 else value)
            if visits >= 2
            else 0
        )

    def jump_skill(self, direction):
        return any(k != self.game and direction in v for k, v in self.transfers.items())

    def save(self):
        if not self.dirty:
            return
        storage.atomic(self.path, list(self.samples))
        if self.seen:
            storage.atomic(self.areas, sorted(self.seen))
        if self.profile.transfer:
            self.skills.save()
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
