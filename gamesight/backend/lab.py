"""Optional, isolated Game Vision workers. No input delivery here."""

import base64
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

ROOT = Path.home() / ".local/share/game-vision-lab"
WORKER = Path(__file__).with_name("lab_worker.py")


def command(env, *args):
    return [str(ROOT / env / "bin/python"), "-u", str(WORKER), *map(str, args)]


class Observer:
    def __init__(self, game, timeline, tell):
        self.timeline = timeline
        self.tell = tell
        self.next_at = 0.0
        self.interval = 0.10 if game.startswith("yolox:") else 1.5
        self.jobs = queue.Queue(1)
        self.stopped = threading.Event()
        self.process = subprocess.Popen(
            command("vision", "observe", game),
            cwd=ROOT,
            env=dict(
                os.environ,
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
                OPENCV_FOR_THREADS_NUM="1",
            ),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        p = self.process
        try:
            while not self.stopped.is_set():
                try:
                    stamp, jpg = self.jobs.get(timeout=0.25)
                except queue.Empty:
                    continue
                if self.stopped.is_set() or time.monotonic() - stamp > self.interval:
                    continue
                p.stdin.write(base64.b64encode(jpg) + b"\n")
                p.stdin.flush()
                for line in p.stdout:
                    if line.startswith(b"ERROR "):
                        self.tell(line.decode(errors="replace")[:120])
                        break
                    if line.startswith(b"GV "):
                        boxes = json.loads(line[3:])
                        if (
                            time.monotonic() - stamp < min(3, 2 * self.interval)
                            and not self.stopped.is_set()
                        ):
                            self.timeline.lab_overlay = (stamp, boxes)
                        break
                else:
                    if not self.stopped.is_set():
                        self.tell("Lab observer exited. Check vision dependencies.")
                    return
        except (OSError, ValueError) as exc:
            if not self.stopped.is_set():
                self.tell(f"Lab observer · {type(exc).__name__}")
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()

    def hints(self, frame):
        now = time.monotonic()
        if now >= self.next_at and self.thread.is_alive():
            self.next_at = now + self.interval
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                pass
            self.jobs.put_nowait((frame.start, frame.jpg))
        stamp, boxes = getattr(self.timeline, "lab_overlay", (0, []))
        if now - stamp > 2.5 or not boxes:
            return ""
        return " Recent local HUD detections, verify in current frame: " + ", ".join(
            f"{name} near {round(50*(x+u))}%,{round(50*(y+v))}%"
            for name, x, y, u, v, *_ in boxes[:8]
        )

    def close(self):
        self.stopped.set()
        if self.process.poll() is None:
            self.process.kill()
        self.thread.join(timeout=2)
        self.timeline.lab_overlay = (0, [])


def open_observer(run):
    if run.demo_controller or run.target.browser:
        return None
    game = (
        "hollow"
        if "hollow" in run.target.application.lower()
        or run.prompt_goal.lower().startswith("hollow knight")
        else "general"
    )
    model = run.manual_memory.path.with_suffix(".yolox.onnx")
    if model.is_file() and model.with_suffix(".json").is_file():
        game = "yolox:" + str(model)
        run.tell("Lab · Testing profile YOLOX detector")
    elif not getattr(run, "lab_enabled", False):
        return None
    try:
        worker = Observer(game, run.timeline, run.tell)
        run.tell(
            "Lab · Local HUD reader"
            + (" + Hollow Knight detector" if game == "hollow" else "")
        )
        return worker
    except OSError as exc:
        run.tell(f"Lab unavailable · {exc}")
        return None


def adapter(name):
    return {
        "terraria": "TerraBlind · launch the separate tModLoader shortcut",
        "hollow knight": "Hollow Knight · local detector and separate HKRL practice copy",
        "beamng.drive": "BeamNG · enable OutGauge on port 4444 and start BeamNG dash",
        "counter-strike 2": "CS2 · local player telemetry on port 4213",
        "warframe": "Warframe · launch reward OCR with the game open",
    }.get(
        name.strip().lower(),
        "Universal vision · OCR, movement examples and local commentary",
    )


def benchmark(frame, layout, goal, publish, cancel):
    """Compare the same in-memory image locally. Never create a control window."""
    from .. import models, storage
    from .vision import decide

    with storage.exclusive():
        ai = models.client(50)
        names = {item.model for item in ai.list().models}
        choices = [
            models.select(ai, "vision"),
            *models.CANDIDATES["vision"],
            models.DEFAULTS["vision"],
        ]
        for name in dict.fromkeys(choices):
            if cancel.is_set():
                break
            if name not in names:
                continue
            if not models.supports(ai, name, "vision"):
                continue
            try:
                publish(f"Testing {name} · warming the model")
                ai.generate(model=name, keep_alive="5m", options={"num_ctx": 4096})
                start = time.monotonic()
                decision = decide(
                    ai, frame.jpg, layout, goal, False, "none", None, model=name
                )
                publish(
                    f"{name} · {time.monotonic()-start:.2f}s · {decision.label()} · {decision.evidence}"
                )
            except Exception as exc:
                publish(f"{name} · {type(exc).__name__} · {str(exc)[:110]}")
            finally:
                ai.generate(model=name, keep_alive=0)
