"""Portable preferences derived from verified effects, never recorded inputs."""

from . import storage

# Related games opt into a common namespace. Only these semantic effects can cross.
SKILLS = frozenset(
    ("approach", "vault", "sidestep", "aim", "strike", "harvest", "evade")
)


class Skills:
    def __init__(self, replay):
        self.game = replay.game
        self.group = replay.profile.transfer
        self.path = replay.path.parent / ("skills-" + self.group + ".json")
        self.sources = {}
        if self.group:
            for game, evidence in replay.read(self.path, dict).items():
                if isinstance(evidence, dict) and len(game) <= 64:
                    self.sources[game] = {
                        name: n
                        for name, n in evidence.items()
                        if name in SKILLS and type(n) is int and -1 <= n <= 4
                    }
        self.local = self.sources.setdefault(self.game, {})

    def prefers(self, skill):
        # A local setback vetoes every donor. Re-establish applicability locally.
        local = self.local.get(skill, 0)
        return local >= 2 or (
            local == 0
            and any(
                values.get(skill) == 4
                for game, values in self.sources.items()
                if game != self.game
            )
        )

    def observe(self, action, event, evidence):
        if not self.group:
            return
        move = action.intent.move
        before = action.view
        buttons = move.button.split("+")
        effects = {}
        if before.resource and move.direction != "still":
            effects["approach"] = event == "progress" and evidence in (
                "distance",
                "approach",
            )
        if action.intent.state == "wall" and before.wall:
            if "jump" in buttons:
                effects["vault"] = event == "progress"
            elif action.intent.source == "Detour":
                effects["sidestep"] = event == "progress"
        if before.enemy and (move.button == "click" or "attack" in buttons):
            effects["aim" if move.button == "click" else "strike"] = event == "kill"
        if before.resource and "interact" in buttons:
            effects["harvest"] = event == "collect"
        if before.incoming and action.intent.source in ("Threat", "Retreat"):
            effects["evade"] = event == "dodge"
        for skill, success in effects.items():
            if event in ("death", "damage", "blocked", "stuck", "loop"):
                self.local[skill] = -1
            elif success:
                n = self.local.get(skill, 0)
                # One subsequent win is insufficient to clear a local veto.
                self.local[skill] = min(4, n + 1) if n >= 0 else 1

    def save(self):
        if self.group:
            storage.atomic(self.path, self.sources)
