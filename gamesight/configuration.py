"""Settings and version operations. The worker only receives validated values."""

import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

from . import preferences, storage, updates
from .frontend.widgets import TEXT, MUTED, MINT, label

CATEGORIES = {
    "General": ("preset",),
    "Appearance": ("scale",),
    "Gameplay": ("temporal", "practice", "reflex"),
    "Capture": ("fps", "preview_fps", "quality", "width", "opacity"),
    "Keyboard and mouse": ("key", "input_mode"),
    "Learning": ("record", "auto_learning"),
    "AI models": ("auto_tips", "context", "tokens", "warm"),
    "Hardware": ("refresh",),
    "Background tasks": ("priority", "workers", "reserve_mb"),
    "Storage": (),
    "Privacy": (),
    "Updates": ("channel",),
    "Advanced": ("developer",),
}
LABELS = dict(
    input_mode="Input mode · next session",
    preset="Initial control preset",
    context="Agent context limit",
    tokens="Agent reply token limit",
    warm="Keep coaching models loaded (minutes)",
    scale="UI scale % · restart required",
    temporal="Enable local GRU",
    practice="Practice during Play",
    reflex="Recognize named markers",
    fps="Capture target FPS",
    width="Maximum perception width",
    preview_fps="Viewer refresh limit",
    quality="Maximum preview width",
    opacity="Overlay opacity %",
    key="Additional emergency key",
    record="Save local replay clips",
    auto_learning="Learn from manual control",
    auto_tips="Local gameplay advice",
    refresh="Monitor interval in seconds",
    priority="Reserve resources during gameplay",
    workers="Background worker limit",
    reserve_mb="Minimum free RAM for training and models (MiB)",
    channel="Update channel",
    developer="Developer mode",
)


class Configuration:
    def pref(self, key, value):
        from .controls import Mapping

        values = preferences.validate(self.prefs | {key: value})
        self.prefs = values
        if key == "input_mode":
            self.input_mode.set(value)
        if key in (
            "record",
            "temporal",
            "practice",
            "reflex",
            "fps",
            "auto_learning",
            "auto_tips",
        ):
            getattr(self, key).set(value)
        if key == "preset" and not self.selected:
            self.mapping = Mapping.preset(value)
        if key == "channel":
            self.latest_version = None
            self.update_note.set("Check the selected channel before installing.")
        self.jobs.capacity = values["workers"]
        self.jobs.priority = values["priority"]
        self.jobs.reserve_mb = values["reserve_mb"]
        self.save_layout()

    def settings_page(self, p):
        from .pages import heading, bar, option, action, check

        heading(
            p,
            "Application preferences",
            "Gameplay, model, learning and control changes apply next session. Use Emergency stop or F8 in the game.",
        )
        top = bar(p)
        option(top, self.settings_tab, list(CATEGORIES), 24).bind(
            "<<ComboboxSelected>>", lambda e: self.populate()
        )
        tab = self.settings_tab.get()

        def reset():
            for key in CATEGORIES[tab]:
                self.pref(key, preferences.DEFAULTS[key])
            self.populate()

        if CATEGORIES[tab]:
            action(top, "Reset category", reset)
        heading(p, tab)
        for key in CATEGORIES[tab]:
            value = self.prefs[key]
            if type(value) is bool:
                var = tk.BooleanVar(value=value)
                check(p, LABELS[key], var, lambda k=key, v=var: self.pref(k, v.get()))
            else:
                row = bar(p)
                label(row, LABELS[key], 10, TEXT, width=49).pack(side="left")
                var = tk.StringVar(value=str(value))
                box = option(row, var, preferences.CHOICES[key], 17)
                box.bind(
                    "<<ComboboxSelected>>",
                    lambda e, k=key, v=var, t=type(value): self.pref(k, t(v.get())),
                )
        if tab == "Storage":
            heading(
                p,
                "Local data",
                "Backups include the installed source, launcher and learning data. They remain private on this computer. Restore copies saved data over matching files after preserving a new backup.",
            )
            row = bar(p)
            action(row, "Back up now", self.backup_data)
            action(row, "Restore local data", self.restore_data)
            action(row, "Export preferences", self.export_prefs)
            action(row, "Import preferences", self.import_prefs)
        elif tab == "Updates":
            label(p, "Installed   " + updates.installed(), 10, MINT).pack(
                anchor="w", pady=6
            )
            row = bar(p)
            action(row, "Check GitHub", self.check_updates, True)
            action(row, "Install verified version", self.install_update)
            label(
                p, textvariable=self.update_note, size=10, color=MUTED, wraplength=720
            ).pack(anchor="w", pady=10)
        elif tab == "Privacy":
            heading(
                p,
                "Local by default",
                "Live inference and learning stay on the device. Optional public research sends the supplied game name or video ID. Claude chat requires separate confirmation. Screenshots and clips stay local. Diagnostic exports contain numeric samples only.",
            )
            check(
                p, "Allow automatic web research on game selection", self.research_auto
            )
        elif tab == "Keyboard and mouse":
            heading(
                p,
                "Window permissions",
                "Mouse input must be enabled for each selection. Game controls are edited in Play. A second emergency key applies to window sessions. Continuous training always uses F8.",
            )
            action(bar(p), "Edit game controls", lambda: self.show("Play"))
        elif tab in ("AI models", "Hardware"):
            action(
                bar(p), "Manage local models", lambda: self.show("Hardware & Models")
            )
        elif tab == "Capture":
            action(bar(p), "Overlay categories", self.overlays)
        elif tab == "Background tasks":
            action(bar(p), "Task manager", self.task_manager)

    def backup_data(self):
        self.submit(
            "backup",
            "Local backup",
            {"install"},
            updates.local_backup,
            lambda j, r: self.tell("Backup verified · " + r.name) if r else None,
        )

    def restore_data(self):
        name = filedialog.askdirectory(parent=self.root, initialdir=updates.BACKUPS)
        if name and messagebox.askyesno(
            "Restore data",
            "Back up current data and replace matching files with this local backup?",
            default="no",
        ):
            self.submit(
                "restore",
                "Restore local data",
                {"install"},
                lambda j: updates.recover(j, Path(name)),
                lambda j, r: (
                    self.tell("Data restored. Reopen the app to refresh settings.")
                    if r
                    else None
                ),
            )

    def export_prefs(self):
        name = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json")
        values = self.prefs.copy()
        if name:
            self.submit(
                "config-export",
                "Save preferences",
                set(),
                lambda j: storage.atomic(Path(name), values),
            )

    def import_prefs(self):
        path = filedialog.askopenfilename(
            parent=self.root, filetypes=[("Preferences", "*.json")]
        )
        if path:

            def read(job):
                if Path(path).stat().st_size > 32000:
                    raise ValueError("Preferences file too large")
                return preferences.validate(json.loads(Path(path).read_text()))

            def apply(job, values):
                if values:
                    self.prefs = values
                    self.input_mode.set(values["input_mode"])
                    for key in (
                        "fps",
                        "temporal",
                        "practice",
                        "reflex",
                        "auto_learning",
                        "auto_tips",
                        "record",
                    ):
                        getattr(self, key).set(values[key])
                    self.pref("workers", values["workers"])
                    self.populate()
                    self.tell(
                        "Preferences imported. Restart to apply layout and scaling."
                    )

            self.submit("config-import", "Read preferences", set(), read, apply)

    def check_updates(self):
        channel = self.prefs["channel"]
        self.latest_version = None
        self.update_note.set("Checking official " + channel + " channel…")

        def ready(job, result):
            if channel != self.prefs["channel"]:
                return
            if not result:
                self.update_note.set(job.message or job.state)
                return
            self.latest_version = result
            state = "Installed" if result["sha"] == updates.installed() else "Available"
            signature = (
                "Verified signature"
                if result["verified"]
                else "No verified signature · installation disabled"
            )
            self.update_note.set(
                f"{state}   {result['version']}   {result['sha'][:12]}\n{signature}\n\n"
                + result["notes"][:1400]
            )

        self.submit(
            "updates",
            "Check GitHub",
            {"network"},
            lambda _: updates.check(channel),
            ready,
        )

    def install_update(self):
        candidate = self.latest_version
        if (
            not candidate
            or not candidate["verified"]
            or candidate["sha"] == updates.installed()
        ):
            self.tell("Check GitHub for a different signed version first.")
            return
        if messagebox.askyesno(
            "Install update",
            f"Back up and install {candidate['sha']} from the official repository? Restart after installation.",
            default="no",
        ):
            self.submit(
                "install",
                "Install verified update",
                {"install"},
                lambda j: updates.install(j, candidate),
                lambda j, r: self.update_note.set(
                    "Verified. Restart Game Vision." if r else j.message
                ),
            )
