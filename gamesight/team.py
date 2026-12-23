"""Sequential local multi-agent collaboration."""

import json
from datetime import datetime
from .coordinator import ask, ROOT

def run_team(game, objective):
    context = (
        f"Game: {game}\n"
        f"Objective: {objective}\n"
        "Support different game genres. "
        "Do not invent observations or game mechanics. "
        "Only control permitted gameplay environments."
    )

    print("\n=== COORDINATOR ===", flush=True)
    plan = ask("coordinator", context + "\nCreate a short learning plan.")
    print(plan, flush=True)

    print("\n=== DEEPSEEK STRATEGY ===", flush=True)
    strategy = ask(
        "strategy",
        context + "\nCoordinator plan:\n" + plan
        + "\nSuggest strategies and measurable success criteria."
    )
    print(strategy, flush=True)

    print("\n=== QWEN CODER ===", flush=True)
    proposal = ask(
        "coder",
        context + "\nStrategy:\n" + strategy
        + "\nPropose improvements to a general-purpose "
          "gameplay learning system. Do not edit files."
    )
    print(proposal, flush=True)

    print("\n=== FINAL COORDINATOR REVIEW ===", flush=True)
    review = ask(
        "coordinator",
        context + "\nStrategy:\n" + strategy
        + "\nCode proposal:\n" + proposal
        + "\nReview both proposals. Separate verified facts "
          "from assumptions and identify the next task."
    )
    print(review, flush=True)

    result = {
        "game": game,
        "objective": objective,
        "plan": plan,
        "strategy": strategy,
        "proposal": proposal,
        "review": review
    }

    folder = ROOT / "results"
    folder.mkdir(parents=True, exist_ok=True)

    path = folder / (
        datetime.now().strftime("%Y%m%d-%H%M%S") + ".json"
    )
    path.write_text(json.dumps(result, indent=2))
    print(f"\nTeam results saved: {path}")

if __name__ == "__main__":
    run_team(
        "Universal gaming",
        "Learn unfamiliar games through visual observations, "
        "mapped controls, action outcomes and repeated practice."
    )
