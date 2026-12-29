"""One cancellable cycle across the authorized local Steam installations."""

import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import models, research
from .autoplay import Run, pop, task
from .controls import Mapping
from .emergency import monitor
from .frames import Timeline
from .launcher import CONFIG, GAMES, OfflineRequired, configuration, find, launch, require_offline
from .observe import Stop
from .storage import atomic, exclusive

PRESETS = {
    "284160": "Racing", "367520": "Arrows",
    "264710": "WASD", "1332010": "WASD", "208650": "WASD",
    "8870": "WASD", "629820": "WASD", "204360": "Arrows",
}


def tell(message):
    print(message, flush=True)


def analyze(path, stop):
    if stop.is_set():
        return False
    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "gamesight.experience", str(path)],
        cwd=Path(__file__).resolve().parent.parent,
    )
    try:
        while process.poll() is None:
            if stop.wait(0.1):
                return False
        return process.returncode == 0
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def replacement(appid, old, stop, deadline):
    """Only reacquire a stable surface from the same game process and profile."""
    last = None
    while time.monotonic() < deadline and not stop.wait(0.5):
        require_offline()
        candidate = find(appid)
        if candidate and candidate.same(last) and (
            candidate.pid, candidate.birth, candidate.slug
        ) == (old.pid, old.birth, old.slug):
            return candidate
        last = candidate
    return None


def train(appid, cfg, stop):
    target = launch(appid, stop)
    if stop.is_set():
        return
    name = GAMES[appid]
    guide=research.load(name)
    layout,selected_goal,origin=research.plan(target,name,guide)
    if origin=="Unverified WASD preset":
        layout=Mapping.preset(PRESETS.get(appid,"WASD"))
    goal = (f"Learn {name} through offline gameplay. Explore, navigate, avoid obstacles "
            "and learn from observed action outcomes.")
    if research.objective(guide):
        goal=selected_goal
    remaining = cfg["session_seconds"]
    deadline = time.monotonic() + remaining
    changed = None
    for attempt in range(4):
        if stop.is_set():
            return
        session = Run(
            target, layout, "play", goal, remaining, False, tell, stop, Timeline(),
            game=name, background=False, training=True, check_environment=require_offline,
        )
        session.guide_notes=" ".join([guide.get("progression",""),guide.get("tactics",""),*guide.get("skills",[])[:2]])
        session.run(already_locked=True)
        if stop.is_set():
            return
        if session.outcomes and session.outcomes.changes:
            changed = session.outcomes.path
        if not session.lost_window or attempt == 3:
            break
        tell("Waiting for the same game process to restore its window.")
        target = replacement(appid, target, stop, min(deadline, time.monotonic() + 30))
        remaining = int(deadline - time.monotonic())
        if target is None or remaining < 1:
            break
    if session.finish_reason != "Session complete." or not session.sent:
        tell(f"{name} ended without a full active run · {session.finish_reason}")
    if cfg.get("automatic_learning") and changed and not stop.is_set():
        if not analyze(changed, stop) and not stop.is_set():
            tell("DeepSeek analysis failed. Saved observations remain available.")


def rotate(stop):
    # Reload the authorization list before each launch. Preserve external
    # setting changes and never advance the persisted cursor on emergency stop.
    while not stop.is_set():
        cfg = configuration()
        games = cfg["authorized_games"]
        index = cfg.get("next_game", 0) % len(games)
        appid = games[index]
        require_offline()
        tell(f"Training {index + 1}/{len(games)} · {GAMES[appid]}")
        try:
            train(appid, cfg, stop)
        except OfflineRequired:
            raise
        except Exception as exc:
            if not stop.is_set():
                tell(f"Skipping {GAMES[appid]} · {type(exc).__name__} · {exc}")
        if stop.is_set():
            break
        latest = configuration()
        if latest["authorized_games"] != games:
            raise Stop("Authorization changed. Restart to use the new rotation.")
        latest["next_game"] = (index + 1) % len(games)
        atomic(CONFIG, latest)
        if not latest.get("repeat") or stop.wait(10):
            break
        # Never force-close a game with unsaved progress. A later visit
        # reuses its validated window without issuing a duplicate launch.


def main():
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    try:
        with exclusive(), monitor(stop, tell):
            configuration()
            require_offline()
            ready = task(models.select, models.client(10), "vision")
            while ready.empty():
                if stop.wait(0.05):
                    return 0
            model = pop(ready)
            tell(f"Local vision model ready · {model}")
            tell("Training starts in offline single-player worlds only. F8 stops the cycle.")
            rotate(stop)
    except (Stop, OSError, ValueError, RuntimeError) as exc:
        tell(f"Training stopped · {exc}")
        return 1
    finally:
        stop.set()
        tell("Continuous training stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
