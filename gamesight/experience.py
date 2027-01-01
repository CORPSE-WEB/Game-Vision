"""Local game-specific experience analysis."""

import json
import sys
from .storage import atomic
import hashlib
from pathlib import Path
from datetime import datetime
from .coordinator import ask, ROOT

GAMES = Path.home() / ".local/share/game-vision/games"

def discover():
    return sorted(GAMES.rglob("*.outcomes.json"))

def analyze(path):
    path = Path(path)
    data = json.loads(path.read_text())
    game_id = str(path.relative_to(GAMES))

    positive = []
    negative = []

    for scene, actions in data.items():
        if not isinstance(actions, dict):
            continue
        for action, score in actions.items():
            if not isinstance(score, int):
                continue
            row = {
                "scene": scene,
                "action": action,
                "score": score
            }
            if score >= 2:
                positive.append(row)
            elif score <= -2:
                negative.append(row)

    evidence = {
        "game_memory": game_id,
        "successful_actions": sorted(
            positive, key=lambda x: -x["score"]
        )[:30],
        "blocked_actions": sorted(
            negative, key=lambda x: x["score"]
        )[:30]
    }

    if not positive and not negative:
        print(f"Not enough evidence: {game_id}")
        return

    print(f"\nAnalyzing: {game_id}", flush=True)

    strategy = ask(
        "strategy",
        "Analyze these recorded gameplay scores. "
        "These are local gameplay estimates including older sessions. "
        "Do not infer an achievement or invent observations. "
        "Use only local evidence. Do not suggest online "
        "research. Recommend measurable experiments "
        "and avoid repeatedly blocked actions.\n"
        + json.dumps(evidence)
    )

    folder = ROOT / "memory" / "games"
    folder.mkdir(parents=True, exist_ok=True)

    key = hashlib.sha256(
        game_id.encode()
    ).hexdigest()[:20]

    result = {
        "game": game_id,
        "updated": datetime.now().isoformat(),
        "evidence": evidence,
        "strategy": strategy
    }

    target = folder / (key + ".json")
    atomic(target, result)

    print(strategy)
    print(f"\nGame knowledge saved: {target}")

def main():
    files = [Path(x) for x in sys.argv[1:]] or discover()
    failed = False
    print(f"Found {len(files)} gameplay outcome files.")

    for path in files:
        try:
            if path.resolve().parent != GAMES.resolve() or not path.name.endswith(".outcomes.json"):
                raise ValueError("Expected an outcomes file in the Game Vision data folder.")
            analyze(path)
        except Exception as exc:
            print(f"Analysis failed: {exc}")
            failed = True
    return int(failed)

if __name__ == "__main__":
    sys.exit(main())
