"""Sequential, local-only strategy, planning and programming requests."""

from contextlib import contextmanager
import fcntl
import json
import time

from .models import ROOT, client, select

SPECIALISTS = {"learning":"strategy","navigator":"vision","researcher":"coordinator","trainer":"strategy",
               "critic":"reviewer","performance":"coder"}
ROLES = {
    "navigator":"Plan movement, waypoints and escape routes based on provided game evidence.",
    "researcher":"Compare supplied guide and video evidence. Explain conflicts and missing sources.",
    "trainer":"Analyze progress and setbacks. Recommend a measurable practice drill.",
    "critic":"Review proposed tactics for mistakes and unsupported assumptions.",
    "performance":"Use measured GPU memory, latency and capture rates to identify bottlenecks.",
    "learning": "Evaluate verified outcomes and compare checkpoints offline. Do not send inputs.",
    "vision": "Explain visible gameplay, HUD, game controls and perception. Never claim to see absent images.",
    "developer": "Explain implementation, installation and integration choices.",
    "reviewer": "Identify risks and propose tests, checks and troubleshooting steps.",
    "coordinator": "Coordinate Game Vision agents and prioritize improvements.",
    "strategy": "Analyze gameplay failures. Admit uncertainty. Explain progression and tactics for local or online play.",
    "coder": "Propose Python improvements. Preserve all emergency stop and safety checks.",
}


from .performance import measured

@contextmanager
def strategy_slot():
    """Share the coordinator's capacity without queuing outdated route requests."""
    from . import storage
    folder=storage.DATA/"agents"
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (folder/"inference.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

@measured("agent")
def ask(role, prompt, *, brief=False, cancel=None):
    if role not in ROLES:
        raise ValueError("Unsupported agent role")
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (ROOT / "inference.lock").open("a") as lock:
        if cancel is None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            while not cancel.is_set():
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    cancel.wait(0.1)
            if cancel.is_set():
                return ""
        ai = client(100 if brief else 300)
        model = select(ai, SPECIALISTS.get(role,role))
        if cancel is not None and cancel.is_set():
            return ""
        from .preferences import load
        limits=load()
        response = measured(role+" model")(ai.chat)(
            model=model,
            messages=[
                {"role": "system", "content": ROLES[role]},
                {"role": "user", "content": prompt},
            ],
            think=False if brief and model.startswith(("deepseek-r1","gemma4")) else None,
            keep_alive=str(limits["warm"])+"m" if role in ("vision","strategy","learning","trainer") else 0,
            options={"num_ctx": limits["context"],
                     "num_predict": min(limits["tokens"],850) if brief else limits["tokens"], "temperature": 0.2},
        )
        if cancel is not None and cancel.is_set():
            return ""
        answer = response.message.content.strip()
        if not answer:
            raise RuntimeError(f"{model} returned no final answer.")
        record = dict(time=time.time(), role=role, model=model, task=prompt, answer=answer)
        folder = ROOT / "memory"
        folder.mkdir(exist_ok=True)
        with (folder / "history.jsonl").open("a") as out:
            out.write(json.dumps(record) + "\n")
        return answer


if __name__ == "__main__":
    while (role := input("Agent (coordinator, strategy, coder or exit): ").strip()) != "exit":
        if role in ROLES:
            print(ask(role, input("Task: ")))
