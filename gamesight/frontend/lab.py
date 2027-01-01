"""Desktop controls for local learning, game adapters and replay analysis."""

import os
import queue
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

    from ..jobs import child

    messages = queue.Queue(maxsize=100)

    def put(text):
        try:
            messages.put_nowait(str(text)[:500])
        except queue.Full:
            pass

    def finish(job, result):
        put(job.state + " · " + (job.message or job.name))
        app.tell("Lab · " + job.name + " · " + job.state)

    def launch(args, cwd=ROOT):
        args = tuple(args)
        mode = next(
            (
                str(arg)
                for arg in args
                if str(arg) in ("restore", "train", "video", "search", "cs2")
            ),
            "adapter",
        )

        def work(job):
            child(job, args, cwd, put)

        if not app.submit(
            "lab",
            "Lab · " + mode,
            {"process", "train", "model"},
            work,
            finish,
            "Local process",
            mode in ("train", "video"),
        ):
            log("Finish the conflicting task first. See Tasks.")

    def compare():
        frame = app.timeline.latest()
        if not frame:
            return log("Capture a frame first.")
        layout = app.mapping
        goal = app.game_name.get() + " · " + app.objective.get()

        def work(job):
            benchmark(frame, layout, goal, put, job.stop)

        app.submit("lab", "Model benchmark", {"model", "train"}, work, finish)

    def stop():
        job = app.jobs.running.get("lab")
        if job:
            job.cancel()

    def selected(action):
        if not app.selected:
            log("Select a game window on Play first.")
            return
        try:
            if action in (stats, history):
                t, mapping = app.selected, app.mapping
                app.submit(
                    "lab-" + action.__name__,
                    "Inspect " + action.__name__,
                    set(),
                    lambda j: action(t, mapping),
                    finish,
                )
            else:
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

    def stats(t, mapping):
        import sqlite3
        from contextlib import closing

        base = mapping.memory(t).path
        path = base.with_suffix(".series.db")
        put(
            f"Profile {base.stem} · detector {base.with_suffix('.yolox.onnx').is_file()} · GRU {base.with_suffix('.series.gru.npz').is_file()} · inverse {base.with_suffix('.series.inverse.npz').is_file()}"
        )
        if path.exists():
            with closing(sqlite3.connect(path, timeout=0.1)) as db:
                for source, count, sessions in db.execute(
                    "SELECT source,count(*),count(distinct session) FROM samples GROUP BY source"
                ):
                    put(f"{source} · {count} frames in {sessions} sessions")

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
        if app.worker or "lab" in app.jobs.running:
            return log("Finish active tasks first.")
        path = storage.DATA / "policies" / app.mapping.memory(t).path.name
        old = path.with_suffix(".previous")
        if not old.exists():
            return log("No previous checkpoint.")
        os.replace(old, path)
        log("Previous policy restored for next run.")

    def history(t, mapping):
        memory = mapping.memory(t)
        put(
            f"Current profile · {memory.count} examples · trained suggestions {'enabled' if memory.policy else 'unavailable'}"
        )
        for row in coach.history(t.slug)[:10]:
            put(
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

    refresh()
    log(adapter(app.game_name.get()))
    log(
        "Local workers use your selected game profile. Jobs continue when this panel closes. Use Tasks to manage them."
    )
    log(
        "BeamNG uses localhost:8080 and OutGauge UDP 4444. CS2 listens on localhost:4213. Both are observation only."
    )
    log(
        "Choose your own recording to extract speech and scene boundaries. Search its commentary below."
    )
