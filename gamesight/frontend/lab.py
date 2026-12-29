"""Desktop controls for local learning, game adapters and replay analysis."""

import os
import queue
import subprocess
import time
import threading
import tkinter as tk
from tkinter import filedialog
from tkinter.scrolledtext import ScrolledText
from ..backend.lab import ROOT, command, adapter, benchmark
from .. import storage, coach
from .widgets import BG, PANEL, TEXT, MINT, button, label


def open_lab(app):
    existing = getattr(app, "lab_window", None)
    if existing and existing.winfo_exists():
        existing.lift()
        return
    top = app.lab_window = tk.Toplevel(app.root, bg=BG, padx=18, pady=16)
    top.title("Game Vision · Learning lab")
    label(top, "Learning lab", 19, MINT, True).pack(anchor="w")
    summary = label(top, "", 11, TEXT)
    summary.pack(anchor="w", pady=8)
    tk.Checkbutton(
        top,
        text="Show local HUD detections during Play and Preview (next run)",
        variable=app.lab_enabled,
        bg=BG,
        fg=TEXT,
        selectcolor=PANEL,
    ).pack(anchor="w")
    output = ScrolledText(
        top, width=86, height=14, bg=PANEL, fg=TEXT, wrap="word", font=("Ubuntu", 10)
    )
    output.pack(fill="both", expand=True, pady=8)

    def log(text):
        output.insert("end", str(text).rstrip() + "\n")
        output.see("end")

    messages = queue.Queue()
    state = {"proc": None}

    def launch(args, cwd=ROOT):
        if state["proc"] and state["proc"].poll() is None:
            log("Stop the current lab task first.")
            return
        try:
            proc = state["proc"] = subprocess.Popen(
                args,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
        except OSError as exc:
            log(exc)
            return

        def read():
            for line in proc.stdout:
                messages.put(line[:300])
            messages.put(f"Lab task exited · {proc.wait()}")

        threading.Thread(target=read, daemon=True).start()

    cancelled = threading.Event()

    def compare():
        if app.worker or state.get("testing"):
            return log("Finish the active session before benchmarking.")
        frame = app.timeline.latest() if app.timeline.count else None
        if frame is None:
            return log("Run Preview, then stop on a gameplay frame first.")
        layout = app.mapping
        goal = app.game_name.get() + " · " + app.objective.get()
        state["testing"] = True
        cancelled.clear()

        def run():
            try:
                benchmark(frame, layout, goal, messages.put, cancelled)
            except Exception as exc:
                messages.put(str(exc)[:180])
            finally:
                state["testing"] = False

        threading.Thread(target=run, daemon=True).start()

    def stop():
        cancelled.set()
        p = state["proc"]
        if p and p.poll() is None:
            p.terminate()

            def reap():
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()

            threading.Thread(target=reap, daemon=True).start()

    def selected(action):
        if not app.selected:
            log("Select a game window on Play first.")
            return
        try:
            action(app.selected)
        except Exception as exc:
            log(f"{type(exc).__name__} · {exc}")

    def series(t, mode):
        if app.worker:
            return log("Finish gameplay first.")
        from .. import temporal

        path = app.mapping.memory(t).path.with_suffix(".series.db")
        if not path.is_file():
            return log("Use Teach to record sessions first.")
        args = [ROOT / "vision/bin/python", "-u", temporal.__file__, mode, path]
        if mode == "video":
            file = filedialog.askopenfilename(
                parent=top, title="Select permitted gameplay footage for this profile"
            )
            if not file:
                return
            args.append(file)
        launch(args)

    def stats(t):
        import sqlite3
        from contextlib import closing

        base = app.mapping.memory(t).path
        path = base.with_suffix(".series.db")
        log(
            f"Profile {base.stem} · detector {base.with_suffix('.yolox.onnx').is_file()} · GRU {base.with_suffix('.series.gru.npz').is_file()} · inverse {base.with_suffix('.series.inverse.npz').is_file()}"
        )
        if path.exists():
            with closing(sqlite3.connect(path, timeout=0.1)) as db:
                for source, count, sessions in db.execute(
                    "SELECT source,count(*),count(distinct session) FROM samples GROUP BY source"
                ):
                    log(f"{source} · {count} frames in {sessions} sessions")

    def train(t):
        if app.worker:
            return log("Finish gameplay before training.")
        memory = app.mapping.memory(t)
        if not memory.count:
            return log("Record demonstrations first.")
        if not memory.path.exists():
            memory.save()
        launch(command("learn", "train", memory.path))

    def restore(t):
        if app.worker or (state["proc"] and state["proc"].poll() is None):
            return log("Finish active tasks first.")
        path = storage.DATA / "policies" / app.mapping.memory(t).path.name
        old = path.with_suffix(".previous")
        if not old.exists():
            return log("No previous checkpoint.")
        os.replace(old, path)
        log("Previous policy restored for next run.")

    def history(t):
        memory = app.mapping.memory(t)
        log(
            f"Current profile · {memory.count} examples · trained suggestions {'enabled' if memory.policy else 'unavailable'}"
        )
        for row in coach.history(t.slug)[:10]:
            log(
                f"Session {row[0]} · {row[3]} · {row[4]} attempts · {row[5]} progress · {row[6]} setbacks · {row[8]}"
            )

    def video(t):
        path = filedialog.askopenfilename(
            parent=top,
            title="Choose a local gameplay recording with spoken commentary",
            filetypes=[("Videos", "*.mp4 *.mkv *.webm *.mov")],
        )
        if path:
            launch(command("vision", "video", path, t.slug))

    def warframe():
        from pathlib import Path
        from .. import research

        roots = [
            Path.home() / ".steam/steam/steamapps",
            *Path("/mnt").glob("*/SteamLibrary/steamapps"),
        ]
        logpath = next(
            (
                p
                for base in roots
                for p in base.glob(
                    "compatdata/230410/pfx/drive_c/users/*/AppData/Local/Warframe/EE.log"
                )
            ),
            None,
        )
        if logpath:
            launch([ROOT / "bin/wfinfo", logpath])
        else:
            log("Warframe EE.log not found.")

    def row(items):
        bar = tk.Frame(top, bg=BG)
        bar.pack(fill="x", pady=3)
        for name, fn in items:
            button(bar, name, fn).pack(side="left", padx=3)

    row(
        [
            ("Train GRU + inverse", lambda: selected(lambda t: series(t, "train"))),
            ("Estimate video actions", lambda: selected(lambda t: series(t, "video"))),
            ("Roll back GRU", lambda: selected(lambda t: series(t, "restore"))),
        ]
    )
    row(
        [
            ("Dataset", lambda: selected(stats)),
            ("Train movement", lambda: selected(train)),
            ("Restore previous", lambda: selected(restore)),
            ("Session scores", lambda: selected(history)),
            ("Stop task", stop),
        ]
    )
    row(
        [
            (
                "BeamNG dash",
                lambda: launch(
                    [ROOT / "adapters/bin/python", "main.py"],
                    ROOT / "src/BeamNGRacingDash",
                ),
            ),
            ("HKRL link", lambda: launch([ROOT / "bin/hkrl-server"])),
            ("CS2 telemetry", lambda: launch(command("adapters", "cs2"))),
            ("Warframe OCR", warframe),
            ("Index video", lambda: selected(video)),
        ]
    )
    question = tk.Entry(top, bg=PANEL, fg=TEXT, insertbackground=TEXT)
    question.pack(fill="x", pady=5, ipady=5)
    row(
        [
            (
                "Search commentary",
                lambda: selected(
                    lambda t: launch(
                        command("vision", "search", t.slug, question.get())
                    )
                ),
            ),
            ("Compare models", compare),
            ("Model timing", app.performance),
        ]
    )

    def refresh():
        if not top.winfo_exists():
            return
        for i in range(50):
            try:
                log(messages.get_nowait())
            except queue.Empty:
                break
        summary.configure(
            text=f"{app.game_name.get() or 'No named game'}   ·   {app.timeline.count} frames   ·   {app.timeline.fps:.1f} fps   ·   {app.state.get()}"
        )
        top.after(400, refresh)

    top.bind("<Destroy>", lambda e: stop() if e.widget is top else None)
    refresh()
    log(adapter(app.game_name.get()))
    log(
        "Local workers use your selected game profile. Closing this panel stops its running task."
    )
    log(
        "BeamNG uses localhost:8080 and OutGauge UDP 4444. CS2 listens on localhost:4213. Both are observation only."
    )
    log(
        "Choose your own recording to extract speech and scene boundaries. Search its commentary below."
    )
