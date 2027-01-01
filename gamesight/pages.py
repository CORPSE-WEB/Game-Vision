"""Page composition. Slow reads and writes run on managed workers."""

import time
import tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
from PIL import Image, ImageTk

from . import insights, storage, models, coordinator
from .frontend.widgets import (
    BG,
    WELL,
    PANEL,
    CARD,
    MUTED,
    MINT,
    TEXT,
    label,
    button,
    group,
    clock_text,
)
from .configuration import Configuration


def heading(p, title, detail=""):
    label(p, title, 14, TEXT, True).pack(anchor="w", pady=(4, 6))
    if detail:
        label(p, detail, 10, MUTED, wraplength=700).pack(anchor="w", pady=(0, 9))


def bar(p):
    row = group(p)
    row.pack(fill="x", pady=5)
    return row


def option(p, var, values, width=18):
    x = ttk.Combobox(p, textvariable=var, values=values, state="readonly", width=width)
    x.pack(side="left", padx=(0, 7))
    return x


def action(p, name, fn, primary=False):
    x = button(p, name, fn, MINT if primary else CARD, BG if primary else TEXT)
    x.pack(side="left", padx=(0, 6))
    return x


def entry(p, var, width=16):
    x = tk.Entry(
        p,
        width=width,
        textvariable=var,
        bg=WELL,
        fg=TEXT,
        insertbackground=MINT,
        relief="flat",
        bd=7,
        font=("Ubuntu", 10),
    )
    x.pack(side="left", padx=(0, 6))
    return x


def check(p, name, variable, cmd=None):
    tk.Checkbutton(
        p,
        text=name,
        variable=variable,
        command=cmd,
        bg=PANEL,
        fg=TEXT,
        selectcolor=WELL,
        activebackground=PANEL,
        activeforeground=MINT,
    ).pack(anchor="w", pady=3)


def plot(c, values, names):
    c.delete("all")
    w, h = max(c.winfo_width(), 290), max(c.winfo_height(), 100)
    data = [(i, float(v)) for i, v in enumerate(values) if v is not None]
    if not data:
        c.create_text(w / 2, h / 2, text="No recorded measurements", fill=MUTED)
        c.unbind("<Motion>")
        return
    lo, hi = min(v for i, v in data), max(v for i, v in data)
    coords = []
    for j in range(4):
        y = 20 + j * (h - 44) / 3
        c.create_line(55, y, w - 20, y, fill=CARD)
        c.create_text(7, y, text=f"{hi-(hi-lo)*j/3:.1f}", fill=MUTED, anchor="w")
    for i, v in data:
        x = 58 + (w - 80) * i / max(1, len(values) - 1)
        y = h - 24 - (h - 44) * (v - lo) / max(0.001, hi - lo)
        coords.extend((x, y))
        if len(data) < 90:
            c.create_oval(x - 3, y - 3, x + 3, y + 3, fill=MINT, outline="")
    if len(coords) > 2:
        c.create_line(*coords, fill=MINT, width=2)

    def hover(e):
        n = min(range(len(data)), key=lambda k: abs(coords[k * 2] - e.x))
        i, v = data[n]
        c.delete("marker")
        c.create_text(
            min(w - 105, max(135, e.x)),
            11,
            text=f"{names[i]}   ·   {v:.2f}",
            fill=TEXT,
            tags="marker",
        )

    c.bind("<Motion>", hover)


class Pages(Configuration):
    def extra_page(self, page, p):
        if not self.render_count:
            self.root.after_idle(self.detect)
        self.render_count += 1
        fn = {
            "Overview": self.dashboard,
            "Team": self.team_page,
            "Library": self.library_page,
            "Profiles": self.profile_page,
            "Outcomes": self.learning_page,
            "Replay": self.replay_page,
            "Practice": self.practice_page,
            "Policies": self.policies,
            "Monitor": self.performance_page,
            "Hardware": self.hardware_page,
            "Tools": self.advanced,
            "Preferences": self.settings_page,
            "Logs": self.logs_page,
        }.get(page)
        if fn:
            fn(p)
            return True
        return False

    def table(self, p, titles, widths, height=8):
        row = group(p)
        row.pack(fill="both", expand=True, pady=8)
        tree = ttk.Treeview(
            row, columns=titles, show="headings", height=height, selectmode="browse"
        )
        for title, width in zip(titles, widths):
            tree.heading(title, text=title, anchor="w")
            tree.column(title, width=width, minwidth=44, anchor="w")
        scroll = ttk.Scrollbar(row, command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        return tree

    def dashboard(self, p):
        label(p, "SESSION", 9, MINT, True).pack(anchor="w")
        label(
            p, size=16, bold=True, textvariable=self.profile_title, wraplength=300
        ).pack(anchor="w", pady=6)
        label(p, size=10, color=MUTED, textvariable=self.controller).pack(anchor="w")
        row = bar(p)
        action(row, "Select game", lambda: self.show("Play"))
        action(row, "Library", lambda: self.show("Game Library"))
        heading(p, "Operating mode")
        self.mode_help = tk.StringVar()
        modes = {
            "Observe": ("portal", "Share a window for observation. No input."),
            "Assist": ("preview", "Review suggested actions without sending input."),
            "Teach": ("learn", "Record your mapped controls in the focused window."),
            "Autonomous": (
                "autoplay",
                "Control the selected game. Offline or permitted environments only.",
            ),
            "Experiment": (
                "autoplay",
                "Try only approved movement probes from the selected profile.",
            ),
            "Training": (None, "Open training to choose a dataset and policy."),
            "Benchmark": (
                None,
                "Open the local model benchmark tools. Requires a captured frame.",
            ),
        }
        row = bar(p)
        choice = option(row, self.active_mode, list(modes), 18)

        def changed(*_):
            self.mode_help.set(modes[self.active_mode.get()][1])

        changed()
        choice.bind("<<ComboboxSelected>>", changed)
        label(
            p, size=10, color=MUTED, wraplength=307, textvariable=self.mode_help
        ).pack(anchor="w")

        def launch():
            mode = self.active_mode.get()
            if mode == "Training":
                self.show("Training", "Policies")
            elif mode == "Benchmark":
                self.lab()
            elif mode == "Experiment" and not self.experiment_available():
                self.tell(
                    "Experiment requires a selected, calibrated offline profile with approved movement probes."
                )
            elif not self.selected and mode != "Observe":
                self.show("Play")
                self.tell("Select a window first.")
            else:
                self.start(modes[mode][0])

        row = bar(p)
        self.start_button = action(row, "Start AI", launch, True)
        self.pause_button = action(row, "Pause AI", self.pause_game)
        self.stop_button = action(row, "Stop AI", self.stop_run)
        for title, var in (
            ("Objective", self.objective),
            ("Current action", self.action_text),
            ("Background tasks", self.tasks_text),
            ("Inference", self.agent_note),
        ):
            label(p, title, 10, TEXT, True).pack(anchor="w", pady=(13, 3))
            label(p, size=10, color=MUTED, textvariable=var, wraplength=307).pack(
                anchor="w"
            )
        label(
            p, size=10, color=MINT, textvariable=self.resource_note, wraplength=310
        ).pack(anchor="w", pady=12)

    def experiment_available(self):
        from .profiles import Profile

        try:
            if self.selected:
                p = Profile.load(self.selected)
                return bool(p.experiments and p.calibrated and not p.route)
        except Exception as exc:
            self.tell(exc)
        return False

    def sample(self):
        if "metrics" in self.jobs.running or self.closing:
            return
        timeline, state, running = self.timeline, self.state.get(), bool(self.worker)

        def ready(job, result):
            if not result or self.timeline is not timeline:
                return
            report, stats = result
            self.readings = stats
            self.measurements.append((time.strftime("%H:%M:%S"), stats))
            self.telemetry.set(report)
            fields = (
                ("Capture", "capture_fps", " fps"),
                ("Checks/s", "decisions_hz", ""),
                ("Selected/s", "selected_hz", ""),
                ("Inputs/s", "device_hz", ""),
                ("Rejected", "rejected_actions", ""),
                ("Rated +", "successes", ""),
                ("Reaction", "reaction_ms", " ms"),
                ("Confidence", "controller_confidence", "%"),
                ("Reward", "reward", ""),
                ("CPU", "CPU", "%"),
                ("GPU", "GPU", "%"),
                ("RAM", "RAM", " GiB"),
            )
            for title, key, unit in fields:
                value = stats.get(key)
                if key == "controller_confidence" and value is not None:
                    value *= 100
                if timeline.count and title == "Capture":
                    value = timeline.fps
                if not timeline.count and title in ("Capture", "Checks/s", "Reward"):
                    value = None
                absent = "—"
                if running and hasattr(timeline, "timing"):
                    if title == "Reaction":
                        absent = "No input"
                    if title == "Confidence":
                        absent = (
                            "Rules" if timeline.timing.policy != "GRU" else "Warming"
                        )
                self.metrics_vars[title].set(
                    f"{value:.1f}{unit}" if value is not None else absent
                )
            self.resource_note.set(
                f"{stats['VRAM']:.1f} GiB VRAM in use"
                if "VRAM" in stats
                else "VRAM reading unavailable"
            )

        if not self.jobs.conflict("metrics", set()):
            self.jobs.start(
                "metrics",
                "Monitor",
                set(),
                lambda j: insights.measure(self.metrics, timeline, state, running),
                ready,
            )

    def detect(self):
        if "devices" not in self.jobs.running and not self.closing:
            self.submit(
                "devices",
                "Detect devices and models",
                set(),
                lambda j: insights.hardware(),
                self.machine_ready,
            )

    def machine_ready(self, job, result):
        if result:
            self.machine = result
            self.agent_note.set(self.model_summary())
            if self.page.get() == "Hardware":
                self.populate()

    def model_summary(self):
        m = self.machine
        if not m:
            return "Checking local model availability…"
        if not m.get("available"):
            return m["status"]
        return f"{m['status']}   ·   {len(m['available'])} installed   ·   {len(m['loaded'])} loaded"

    def remember(self, t, public, mode, job, timeline):
        if not timeline.count or t.browser and not public:
            return
        fields = dict(
            slug=t.slug, last=int(time.time()), keys=self.mapping.summary, observed=True
        )
        if mode == "learn":
            fields["teach"] = job.elapsed
        elif (
            mode == "autoplay"
            and getattr(timeline, "timing", None)
            and timeline.timing.rows
        ):
            fields.update(play=job.elapsed, input=True, experimental=True)
        elif (
            mode == "step"
            and getattr(timeline, "timing", None)
            and timeline.timing.rows
        ):
            fields.update(input=True)

        def save(_):
            insights.session_sample(job, getattr(timeline, "timing", None))
            return insights.save_game(public or t.application, fields)

        self.submit("history", "Save session summary", {"catalog", "data"}, save)

    def profile_page(self, p):
        from .profiles import Profile
        from tkinter import messagebox

        target = self.selected
        mapping = self.mapping
        heading(
            p,
            "Visual profile",
            "Choose a window on Play. Profiles define motion, colors, camera geometry, rewards, skills and allowed keys. Only import data that you have reviewed.",
        )
        if not target:
            action(bar(p), "Select game", lambda: self.show("Play"), True)
            return
        label(p, target.application, 12, MINT, True).pack(anchor="w")
        path = target.settings.with_suffix(".realtime.json")
        label(p, path.name, 10, MUTED).pack(anchor="w")
        try:
            rules = Profile.load(target)
            controls = mapping.with_rules(rules)
            label(
                p,
                f"Recognition   {rules.kind}   ·   Movement   {rules.navigation}   ·   Shared skills   {rules.transfer or 'off'}",
                10,
                TEXT,
            ).pack(anchor="w", pady=7)
            label(
                p,
                "Controls   "
                + "   ".join(
                    f"{k} → {v}"
                    for k, v in zip(
                        controls.keys, ("left", "right", "up", "down", *controls.labels)
                    )
                    if k
                )
                + "   "
                + "   ".join(f"{v} → {k}" for k, v in controls.bindings),
                10,
                TEXT,
                wraplength=650,
            ).pack(anchor="w")
            label(
                p,
                "Visual cues   "
                + (
                    ", ".join([*rules.colors, *(s.tag for s in rules.sensors)])
                    or "Built-in or Teach examples"
                ),
                10,
                MUTED,
            ).pack(anchor="w")
            label(
                p,
                "Rewards   "
                + "    ".join(f"{k} {v:+d}" for k, v in rules.rewards.items() if v),
                10,
                MUTED,
                wraplength=650,
            ).pack(anchor="w", pady=7)
        except Exception as exc:
            self.tell(exc)

        def load():
            name = filedialog.askopenfilename(
                parent=self.root, filetypes=[("Local profile", "*.json")]
            )
            if name and messagebox.askyesno(
                "Add profile",
                "Apply these reviewed controls and visual rules to the selected window on its next session?",
                default="no",
            ):

                def done(job, result):
                    if result and self.page.get() == "Profiles":
                        self.populate()
                        self.tell("Profile added. Verify controls before Play.")

                self.submit(
                    "profile",
                    "Import game profile",
                    {"train"},
                    lambda j: insights.import_profile(Path(name), target, mapping),
                    done,
                )

        if not path.exists():
            action(bar(p), "Import reviewed JSON", load)
        else:
            label(
                p,
                "Existing calibration retained. Edit its local file while the game is stopped.",
                10,
                MUTED,
            ).pack(anchor="w")
        action(bar(p), "Review controls", lambda: self.show("Play"))

    def library_page(self, p):
        heading(
            p,
            "Installed and custom games",
            "Steam discovery is local. Adding a profile never grants access to a window.",
        )
        row = bar(p)
        search = tk.StringVar()
        entry(row, search, 23)
        choice = tk.StringVar(value="All games")
        option(row, choice, ("All games", "Favorites", "Recently played", "Custom"), 16)

        def update(title, changes):
            self.submit(
                "catalog",
                "Save game profile",
                {"catalog"},
                lambda j: insights.save_game(title, changes),
                display,
            )

        def add():
            title = search.get().strip()
            if title:
                fields = dict(custom=True)
                if self.selected and title == self.game_name.get():
                    fields.update(slug=self.selected.slug, keys=self.mapping.summary)
                update(title, fields)
            else:
                self.tell("Type a title to add a manual game.")

        action(row, "Add name", add)
        action(row, "Refresh", lambda: self.populate())
        tree = self.table(
            p,
            ("Game", "Source", "Compatibility", "Last played"),
            (235, 86, 212, 120),
            7,
        )
        profile = bar(p)
        art = label(profile)
        art.pack(side="left", padx=(0, 12))
        details = label(
            profile, "Select a game for profile details.", 10, MUTED, wraplength=570
        )
        details.pack(side="left")

        def state(d):
            if d.get("validated"):
                return "Validated autonomous gameplay"
            if d.get("experimental"):
                return "Experimental autonomous gameplay"
            if d.get("teach"):
                return "Training available"
            if d.get("input"):
                return "Input supported"
            return "Observation supported" if d.get("observed") else "Untested"

        def render(*_):
            if not tree.winfo_exists():
                return
            tree.delete(*tree.get_children())
            for name, d in sorted(
                self.library.items(), key=lambda x: (-x[1].get("last", 0), x[0].lower())
            ):
                if search.get().lower() not in name.lower():
                    continue
                if choice.get() != "All games" and not d.get(
                    {
                        "Favorites": "favorite",
                        "Recently played": "last",
                        "Custom": "custom",
                    }[choice.get()]
                ):
                    continue
                last = (
                    time.strftime("%Y-%m-%d", time.localtime(d["last"]))
                    if d.get("last")
                    else "—"
                )
                tree.insert(
                    "",
                    "end",
                    iid=name,
                    values=(
                        ("★  " if d.get("favorite") else "") + name,
                        "Steam" if d.get("steam") else "Manual",
                        state(d),
                        last,
                    ),
                )

        def display(job, result):
            if result is not None:
                self.library = result
                render()

        def selected():
            return next(iter(tree.selection()), "")

        def inspect(*_):
            name = selected()
            if not name:
                return
            d = self.library[name]
            self.selected_title = name
            details.configure(
                text=f"{name}   ·   {d.get('keys','No saved mapping')}\nTraining {clock_text(d.get('teach',0))}   ·   Autonomous {clock_text(d.get('play',0))}\n"
                + (
                    "Installed via Steam"
                    if d.get("steam")
                    else "Installation unverified"
                )
            )
            art.configure(image="")
            if d.get("art"):

                def ready(job, result):
                    if result and art.winfo_exists() and name == selected():
                        art.image = ImageTk.PhotoImage(result)
                        art.configure(image=art.image)

                def load(job):
                    with Image.open(d["art"]) as im:
                        im.thumbnail((150, 72))
                        return im.copy()

                self.submit("art-" + d["steam"], "Library artwork", set(), load, ready)

        def guide():
            if selected():
                self.game_name.set(selected())
                self.show("Game Library", "Guide")

        def favorite():
            name = selected()
            if name:
                update(name, {"favorite": not self.library[name].get("favorite")})

        tree.bind("<<TreeviewSelect>>", inspect)
        search.trace_add("write", render)
        choice.trace_add("write", render)
        row = bar(p)
        action(row, "Toggle favorite", favorite)
        action(row, "Research & guides", guide)
        action(row, "Learning history", lambda: self.show("Learning"))
        action(row, "Configure window", lambda: self.show("Play"))
        self.submit(
            "catalog",
            "Discover installed games",
            {"catalog"},
            lambda _: insights.library(),
            display,
        )
        render()

    def learning_page(self, p):
        heading(
            p,
            "Recorded outcomes",
            "Only attributed visual outcomes count as rated. Earlier sessions can lack timing, confidence and checkpoint records.",
        )
        row = bar(p)
        current = self.selected.slug if self.selected else ""
        games = {"All games": "", "Current window": current} | {
            n: d["slug"] for n, d in self.library.items() if d.get("slug")
        }
        default = (
            self.selected_title
            if self.selected_title in games
            else "Current window" if current else "All games"
        )
        title = tk.StringVar(value=default)
        option(row, title, tuple(games), 18)
        fields = []
        for key, width in (("Controller", 12), ("Session", 6), ("Checkpoint", 10)):
            label(row, key, 9, MUTED).pack(side="left")
            v = tk.StringVar()
            fields.append(v)
            entry(row, v, width)
        dates = bar(p)
        for k in ("From", "To"):
            label(dates, k + "  YYYY-MM-DD ", 9, MUTED).pack(side="left")
            v = tk.StringVar()
            fields.append(v)
            entry(dates, v, 11)
        summary = label(p, "Loading recorded outcomes…", 10, TEXT, wraplength=810)
        summary.pack(anchor="w", pady=6)
        graph = bar(p)
        metric = tk.StringVar(value="Reward")
        graphs = {
            "Reward": "reward",
            "Success %": "success",
            "Failure %": "failure",
            "Survival to first death": "survival",
            "Objectives": "objectives",
            "Repetitive loops": "loops",
            "Controller confidence": "confidence",
            "Duration": "seconds",
        }
        option(graph, metric, tuple(graphs), 25)
        chart = tk.Canvas(p, bg=WELL, highlightthickness=0, height=145, width=320)
        chart.pack(fill="x")
        tree = self.table(
            p,
            (
                "Session",
                "Date",
                "Rated +",
                "Rated −",
                "Unrated",
                "Reward",
                "Controllers",
            ),
            (66, 110, 65, 65, 65, 62, 190),
            5,
        )
        extra = label(p, "", 10, MUTED, wraplength=775)
        extra.pack(anchor="w")

        def draw(*_):
            if chart.winfo_exists():
                rows = list(reversed(self.records))
                plot(
                    chart,
                    [d[graphs[metric.get()]] for d in rows],
                    [f"Session {d['session']}" for d in rows],
                )

        def ready(job, result):
            if not tree.winfo_exists():
                return
            if result is None:
                summary.configure(text=job.message or job.state)
                return
            self.records, lessons = result
            tree.delete(*tree.get_children())
            total = lambda k: sum(x[k] or 0 for x in self.records)
            rated = total("successes") + total("failures")
            recovery = total("recoveries")
            summary.configure(
                text=f"{len(self.records)} sessions   ·   {rated} rated actions   ·   {total('unknown')} unverified   ·   {clock_text(total('seconds'))} timed play   ·   Recovery {total('recovered')}/{recovery}"
                + "\n"
                + "   ·   ".join(lessons[:7])
            )
            for d in self.records:
                tree.insert(
                    "",
                    "end",
                    iid=str(d["session"]),
                    values=(
                        d["session"],
                        time.strftime("%Y-%m-%d", time.localtime(d["stamp"])),
                        d["successes"],
                        d["failures"],
                        d["unknown"],
                        d["reward"],
                        ", ".join(d["controllers"]),
                    ),
                )
            draw()

        def inspect(*_):
            if tree.selection():
                d = next(
                    d for d in self.records if str(d["session"]) == tree.selection()[0]
                )
                extra.configure(
                    text=f"{d['goal'][:160]}   ·   Checkpoint {d['checkpoint'][:10] or 'unrecorded'}\nFrequent setbacks   "
                    + (", ".join(f"{k} ×{n}" for k, n in d["mistakes"]) or "None rated")
                )

        tree.bind("<<TreeviewSelect>>", inspect)
        metric.trace_add("write", draw)
        chart.bind("<Configure>", draw)

        def refresh():
            slug = games[title.get()]
            origin, sid, ck, lo, hi = [v.get().strip() for v in fields]
            mapping, target = self.mapping, self.selected
            self.submit(
                "outcomes",
                "Read learning journal",
                set(),
                lambda j: (
                    insights.outcomes(slug, origin, lo, hi, sid, ck),
                    insights.summary(
                        slug, mapping if slug == current else None, target
                    ),
                ),
                ready,
            )

        action(dates, "Apply filters", refresh, True)
        action(dates, "Checkpoints", self.lab)
        refresh()

    def replay_page(self, p):
        from . import studio

        heading(
            p,
            "Replay and local history",
            "Open a recorded session to review individual actions, clips, mistakes and notes. Replay recording is opt-in.",
        )
        action(bar(p), "Open replay inspector", lambda: studio.studio(self), True)
        check(p, "Record replay clips for the next session", self.record)

    def practice_page(self, p):
        heading(
            p,
            "Practice and feedback",
            "Practice uses visual outcomes and prioritized replay. Full neural training runs separately. Changes apply to the next session.",
        )
        check(p, "Practice within the Play timer", self.practice)
        check(
            p,
            "Learn from manual takeovers and review gameplay memory",
            self.auto_learning,
        )
        check(p, "Record local replay clips", self.record)
        check(p, "Track named color markers", self.reflex)
        self.operation(bar(p), "Analyze gameplay memory", "experience")
        heading(
            p,
            "Continuous training",
            "Requires Steam Offline Mode and authorized games. Enter a private world manually. F8 stops rotation and leaves games open.",
        )
        self.operation(bar(p), "Start continuous training", "continuous")
        action(bar(p), "View active tasks", self.task_manager)

    def policies(self, p):
        heading(
            p,
            "Local policy training",
            "Use labeled demonstrations to train movement or a temporal GRU. Inspect your dataset, estimate actions from permitted video and compare or restore checkpoints.",
        )
        action(bar(p), "Training & datasets", self.lab, True)
        action(bar(p), "Show session outcomes", lambda: self.show("Learning"))
        heading(
            p,
            "Object detection",
            "Reviewed sprite examples and existing local detectors are supported. End-to-end detector training is unavailable in the desktop trainer.",
        )
        label(p, size=10, color=MINT, textvariable=self.tasks_text).pack(anchor="w")

    def operation(self, p, text, mode):
        b = action(p, text, lambda: self.start(mode))
        b.operation = mode
        self.control.append(b)
        return b

    def team_page(self, p):
        heading(
            p,
            "Local specialists",
            "Select a role to start a conversation. Gameplay runs independently of the model queue.",
        )
        self.agent_table = self.table(
            p, ("Agent", "Assignment", "Model", "State"), (112, 353, 154, 110), 10
        )
        self.agent_table.insert(
            "",
            "end",
            iid="gameplay",
            values=(
                "Gameplay",
                "Reactions, control and safety",
                "Local policy",
                "Ready",
            ),
        )
        for role, brief in coordinator.ROLES.items():
            self.agent_table.insert(
                "", "end", iid=role, values=(role.title(), brief[:62], "", "Ready")
            )

        def talk():
            selection = self.agent_table.selection()
            if selection and selection[0] == "gameplay":
                self.tell(
                    "The gameplay policy has no chat model. Use Vision or Navigator for advice."
                )
                return
            self.route.set(selection[0] if selection else "All agents")
            self.show("AI Team", "Chat")

        row = bar(p)
        action(row, "Start conversation", talk, True)
        self.operation(row, "Run AI team", "team")
        self.operation(row, "Analyze memory", "experience")
        action(row, "View tasks", self.task_manager)
        label(p, textvariable=self.tasks_text, size=10, color=MUTED).pack(anchor="w")
        self.agent_detail = label(
            p, "Select an agent to inspect its last reply.", 10, MUTED, wraplength=780
        )
        self.agent_detail.pack(anchor="w")

        def inspect(*_):
            selection = self.agent_table.selection()
            if not selection:
                return
            role = selection[0]
            key = (*self.chat_key()[:2], role)
            state = next(
                (
                    j
                    for j in [*self.jobs.running.values(), *self.jobs.recent]
                    if j.worker == role
                ),
                None,
            )
            info = (
                (state.state + "   ·   " + clock_text(state.elapsed) + "   ·   ")
                if state
                else ""
            )
            self.agent_detail.configure(
                text=info
                + self.last_answers.get(
                    key, "No individual response recorded for this game."
                )[:380]
            )

        self.agent_table.bind("<<TreeviewSelect>>", inspect)
        self.refresh_agents()

    def refresh_agents(self):
        tree = self.agent_table
        for role in tree.get_children():
            if role == "gameplay":
                tree.set(role, "State", self.state.get())
                continue
            assignment = coordinator.SPECIALISTS.get(role, role)
            model = self.machine.get("models", {}).get(
                assignment, models.DEFAULTS.get(assignment)
            )
            tree.set(role, "Model", model or "Unassigned")
            job = next(
                (
                    j
                    for j in self.jobs.running.values()
                    if j.worker == role or j.message.startswith("Consulting " + role)
                ),
                None,
            )
            tree.set(
                role,
                "State",
                (
                    job.state
                    if job
                    else (
                        "Ready"
                        if model in self.machine.get("available", [])
                        else "Unavailable"
                    )
                ),
            )

    def markdown(self, widget, text):
        widget.tag_configure(
            "title", foreground=MINT, font=("Ubuntu", 12, "bold"), spacing1=6
        )
        widget.tag_configure(
            "code", background=CARD, font=("Ubuntu Mono", 10), lmargin1=10, lmargin2=10
        )
        widget.tag_configure("strong", font=("Ubuntu", 10, "bold"))
        code = False
        for line in text.splitlines():
            if line.startswith("```"):
                code = not code
            elif code:
                widget.insert("end", line + "\n", "code")
            elif line.startswith(("#", "You ·")):
                widget.insert("end", line.lstrip("# ") + "\n", "title")
            else:
                for i, s in enumerate(line.split("**")):
                    widget.insert("end", s, "strong" if i % 2 else "")
                widget.insert("end", "\n")

    def performance_page(self, p):
        heading(
            p,
            "Session telemetry",
            "Reaction measures capture start through software dispatch. Game FPS and impact require a game-rate source.",
        )
        row = bar(p)
        self.history_metric = tk.StringVar(value="CPU")
        option(
            row,
            self.history_metric,
            (
                "CPU",
                "GPU",
                "RAM",
                "VRAM",
                "gpu_c",
                "Game",
                "capture_fps",
                "decisions_hz",
                "perception_hz",
                "reaction_ms",
                "dispatch_ms",
                "reward",
                "frame_age_p95_ms",
                "discarded_frames",
            ),
            22,
        )
        action(row, "Export diagnostics", self.export)
        action(row, "Pop out", self.performance)
        self.chart = tk.Canvas(p, bg=WELL, width=300, height=145, highlightthickness=0)
        self.chart.pack(fill="x", pady=8)
        label(p, textvariable=self.telemetry, size=10, color=TEXT, wraplength=750).pack(
            anchor="w"
        )
        heading(
            p,
            "Recent sessions",
            "Software timing in milliseconds. A dash indicates no decision samples.",
        )
        table = self.table(
            p,
            (
                "Date",
                "Duration",
                "Decisions/s",
                "Reaction p95",
                "Dispatch p95",
                "Dropped",
                "Expired",
            ),
            (134, 81, 104, 116, 112, 82, 76),
            4,
        )

        def ready(job, rows):
            if rows and table.winfo_exists():
                for r in reversed(rows):
                    table.insert(
                        "",
                        "end",
                        values=(
                            time.strftime("%b %d  %H:%M", time.localtime(r["stamp"])),
                            clock_text(r["duration"]),
                            r["rate"] or "—",
                            r["reaction"],
                            r["dispatch"],
                            r["dropped"],
                            r["expired"],
                        ),
                    )

        self.submit(
            "performance-log",
            "Read recent timings",
            set(),
            lambda _: insights.read(storage.DATA / "session-performance.json", []),
            ready,
        )
        self.monitor_chart()

    def monitor_chart(self):
        key = self.history_metric.get()
        plot(
            self.chart,
            [d.get(key) for _, d in self.measurements],
            [t for t, _ in self.measurements],
        )

    def export(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json")
        if path:
            data = [
                {k: v for k, v in d.items() if type(v) in (int, float)}
                for _, d in self.measurements
            ]
            self.submit(
                "export",
                "Export numeric diagnostics",
                set(),
                lambda j: storage.atomic(Path(path), data),
            )

    def hardware_page(self, p):
        heading(p, "Local hardware", self.model_summary())
        row = bar(p)
        action(row, "Detect again", self.detect)
        action(row, "Compare models", self.lab)
        label(
            p, "\n".join(self.machine.get("lines", [])), 10, TEXT, wraplength=770
        ).pack(anchor="w")
        heading(
            p,
            "Ollama assignments",
            "Only installed local models are eligible. Devices are managed by the local runtime. Changes apply on the next request.",
        )
        row = bar(p)
        role = tk.StringVar(value="strategy")
        option(row, role, tuple(models.DEFAULTS), 14)
        model = tk.StringVar()
        option(row, model, self.machine.get("available", []), 26)

        def assign():
            k, v = role.get(), model.get()
            self.submit(
                "assign",
                "Validate local model",
                {"model"},
                lambda j: insights.configure_model(k, v),
                self.machine_ready,
            )

        action(row, "Apply", assign, True)
        active = self.machine.get("loaded", {})
        for name, (ram, vram) in active.items():
            row = bar(p)
            label(
                row,
                f"{name}   ·   {ram/2**30:.2f} GiB total   ·   {vram/2**30:.2f} GiB VRAM",
                10,
                MUTED,
            ).pack(side="left")
            action(
                row,
                "Unload",
                lambda n=name: self.submit(
                    "unload",
                    "Unload local model",
                    {"model"},
                    lambda j: insights.unload(n),
                    self.machine_ready,
                ),
            )
        heading(
            p,
            "Standalone",
            "Dedicated server connections are unavailable. Authenticated local-network transport, remote policy and remote hardware monitoring remain disabled.",
        )

    def lab(self):
        from .frontend.lab import open_lab

        open_lab(self)

    def advanced(self, p):
        heading(
            p,
            "Tools",
            "Local diagnostics contain numeric measurements only. No frames, paths, prompts, chat or credentials are exported.",
        )
        row = bar(p)
        action(row, "Learning lab", self.lab)
        action(row, "Export diagnostics", self.export)
        from . import voice

        action(row, "Voice", lambda: voice.microphone(self))
        heading(p, "Developer tools")

        def change():
            self.prefs["developer"] = flag.get()
            self.populate()

        flag = tk.BooleanVar(value=self.prefs["developer"])
        check(p, "Show development controls", flag, change)
        if flag.get():
            self.operation(bar(p), "Development review", "development")
            action(bar(p), "Session inspector", lambda: self.show("Learning", "Replay"))
            action(
                bar(p), "Review model settings", lambda: self.show("Hardware & Models")
            )

    def logs_page(self, p):
        from tkinter.scrolledtext import ScrolledText

        heading(p, "Local activity", "Session and worker messages stay on this device.")
        self.viewer_log = ScrolledText(
            p,
            bg=WELL,
            fg=TEXT,
            height=23,
            width=50,
            wrap="word",
            font=("Ubuntu Mono", 10),
        )
        self.viewer_log.pack(fill="both", expand=True)
        self.refresh_logs()

    def refresh_logs(self):
        value = self.log.get("1.0", "end-1c")
        if value != self.viewer_log.get("1.0", "end-1c"):
            self.viewer_log.configure(state="normal")
            self.viewer_log.delete("1.0", "end")
            self.viewer_log.insert("end", value)
            self.viewer_log.configure(state="disabled")
            self.viewer_log.see("end")
