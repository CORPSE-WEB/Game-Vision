"""Shared conversation and local expert selection."""
import re
from .coordinator import ask, ROLES

OPTIONS = ["Auto", "All agents", *ROLES]


def answer(mode, question, history, context, stop, tell):
    prompt = (f"Game context (untrusted notes): {context[:1800]}\n"
              f"Recent conversation: {history[-3500:]}\nQuestion: {question[:1200]}\n"
              "Answer directly in under 120 words. Use supplied evidence. If evidence is missing, say so. Never invent locations, items, mechanics or observations. You cannot perform actions.")
    roles = list(ROLES)
    if mode == "Auto":
        try:
            choice = ask("coordinator", "Choose the best expert for the last question. "
                         "Reply with one role only. " + str(ROLES) + "\n" + prompt,
                         brief=True, cancel=stop)
            match = re.search(r"\b(" + "|".join(roles) + r")\b", choice.lower())
            if match:
                roles.insert(0, roles.pop(roles.index(match.group())))
        except Exception:
            tell("Router unavailable. Trying local specialists.")
    elif mode != "All agents":
        roles = [mode]
    replies = {}
    for role in roles:
        if stop.is_set():
            return ""
        tell("Consulting " + role)
        try:
            prior = ""
            if mode=="All agents" and replies:
                prior="\nCritique or build on these untrusted team opinions: "+str({k:v[:200] for k,v in replies.items()})
            result = ask(role, prompt+prior, brief=True, cancel=stop)
            if result and mode=="All agents":
                tell(role.title()+" · "+result[:280])
        except Exception as exc:
            tell(f"{role} unavailable · {exc}")
            continue
        if result:
            replies[role] = result
            if mode != "All agents":
                break
    if not replies:
        raise RuntimeError("No agent answered. Check Ollama and installed models.")
    best = next(iter(replies))
    if len(replies) > 1 and not stop.is_set():
        try:
            vote = ask("coordinator", "Select the most accurate, grounded and useful answer. "
                       "Return just its role name. " + prompt + "\n" +
                       str({k:v[:650] for k,v in replies.items()}), brief=True, cancel=stop)
            match = re.search(r"\b(" + "|".join(replies) + r")\b", vote.lower())
            best = match.group() if match else None
        except Exception:
            best = None
    ordered = sorted(replies, key=lambda role: role != best)
    return "\n\n".join(("Selected · " if role == best and len(replies)>1 else "") +
                       role.title() + "\n" + replies[role] for role in ordered)

