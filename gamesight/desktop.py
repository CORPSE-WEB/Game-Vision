"""Tk navigation and live viewer. The scheduler and gameplay modules have no Tk dependency."""

from collections import deque
import io
import time
import tkinter as tk
from tkinter import ttk, filedialog

from PIL import Image, ImageDraw
from . import __version__, preferences, jobs
from .frontend.widgets import (
    BG,
    PANEL,
    WELL,
    CARD,
    MUTED,
    MINT,
    TEXT,
    group,
    label,
    button,
    clock_text,
)
from .pages import Pages

PAGES = {
    "Dashboard": ("Overview",),
    "Play": ("Play", "Screen", "Tips"),
    "Game Library": ("Library", "Guide", "Profiles"),
    "Learning": ("Outcomes", "Replay"),
    "Training": ("Teach", "Practice", "Policies"),
    "AI Team": ("Team", "Chat", "Tips"),
    "Performance": ("Monitor",),
    "Hardware & Models": ("Hardware",),
    "Advanced": ("Tools", "Logs"),
    "Settings": ("Preferences",),
}
ICONS = ("▦", "▷", "▤", "◇", "◎", "◉", "↗", "▣", "⌘", "⚙")
NAMES = {
    "Screen": "Capture",
    "Guide": "Research",
    "Tips": "Advice",
    "Teach": "Demonstrations",
    "Practice": "Practice",
    "Policies": "Models & data",
    "Team": "Agents",
    "Chat": "Conversation",
}


def tip(widget, text):
    def hide(*_):
        if getattr(widget, "tooltip", None):
            widget.tooltip.destroy()
            widget.tooltip = None

    def reveal(e):
        hide()
        top = widget.tooltip = tk.Toplevel(widget)
        top.overrideredirect(True)
        top.geometry(f"+{e.x_root+14}+{e.y_root+16}")
        tk.Label(
            top, bg=CARD, fg=TEXT, text=text, padx=10, pady=7, wraplength=300
        ).pack()

    widget.bind("<Enter>", reveal, add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<Button>", hide, add="+")
    widget.bind("<Unmap>", hide, add="+")


def rounded(parent, color=PANEL, pad=16):
    canvas = tk.Canvas(
        parent, bg=parent["bg"], highlightthickness=0, width=10, height=10
    )
    inside = group(canvas, color)
    window = canvas.create_window(pad, pad, anchor="nw", window=inside)

    def fit(e):
        w, h = e.width, e.height
        canvas.delete("corner")
        canvas.create_polygon(
            14,
            0,
            w - 14,
            0,
            w,
            0,
            w,
            14,
            w,
            h - 14,
            w,
            h,
            w - 14,
            h,
            14,
            h,
            0,
            h,
            0,
            h - 14,
            0,
            14,
            0,
            0,
            fill=color,
            smooth=True,
            tags="corner",
        )
        canvas.tag_lower("corner")
        canvas.itemconfig(window, width=max(1, w - 2 * pad), height=max(1, h - 2 * pad))

    canvas.bind("<Configure>", fit)
    return canvas, inside


def select(parent, var, values, width=15):
    box = ttk.Combobox(
        parent, values=values, textvariable=var, width=width, state="readonly"
    )
    box.pack(side="left", padx=3)
    return box


class Desktop(Pages):
    def initialize(self):
        root = self.root
        self.prefs = preferences.load()
        self.jobs = jobs.Manager()
        self.jobs.capacity = self.prefs["workers"]
        self.jobs.reserve_mb = self.prefs["reserve_mb"]
        self.jobs.priority = self.prefs["priority"]
        self.closing = False
        self.current_job = self.game = None
        self.sampling = False
        self.sample_due = self.tick_due = 0
        self.measurements = deque(maxlen=360)
        self.readings = {}
        self.machine = {}
        self.full = None
        self.section = ""
        self.last_mode = ""
        self.library = {}
        self.settings_tab = tk.StringVar(value="General")
        self.telemetry = tk.StringVar(value="Collecting local measurements…")
        self.notice = tk.StringVar()
        self.advice = tk.StringVar()
        self.controller = tk.StringVar()
        self.agent_note = tk.StringVar()
        self.hardware_note = tk.StringVar()
        self.resource_note = tk.StringVar()
        self.tasks_text = tk.StringVar()
        self.profile_title = tk.StringVar()
        self.action_text = tk.StringVar()
        self.duration = tk.StringVar()
        self.task_panel = None
        self.metrics_vars = {
            k: tk.StringVar(value="—")
            for k in (
                "Capture",
                "Checks/s",
                "Reaction",
                "Confidence",
                "Reward",
                "CPU",
                "GPU",
                "RAM",
                "Selected/s",
                "Inputs/s",
                "Rejected",
                "Rated +",
            )
        }
        self.active_mode = tk.StringVar(value="Autonomous")
        self.latest_version = None
        self.update_note = tk.StringVar(
            value="Manual checks only. Connects to the official GitHub repository."
        )
        self.activity_label = tk.StringVar(value="Tasks")
        self.new_game = tk.StringVar()
        self.history_filter = {}
        self.selected_title = ""
        self.agent_focus = tk.StringVar(value="coordinator")
        self.session_started = None
        self.pending_chart = None
        self.last_job_count = 0
        self.logs_visible = False
        self.records = []
        self.nav_buttons = {}
        self.icons = []
        self.tool_windows = []
        self.render_count = 0
        self.model_settings = {}
        root.title(f"Game Vision {__version__}")
        root.configure(bg=BG)
        root.minsize(800, 560)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        import re

        size = self.prefs["geometry"]
        if size:
            w, h, x, y = map(int, re.findall(r"[+-]?\d+", size))
            if w > sw or h > sh or x < 0 or y < 0 or x + w > sw + 20 or y + h > sh + 40:
                size = ""
        root.geometry(size or f"{min(1320,sw-30)}x{min(870,sh-46)}")
        if self.prefs["scale"] != 100:
            root.tk.call(
                "tk",
                "scaling",
                float(root.tk.call("tk", "scaling")) * self.prefs["scale"] / 100,
            )
        style = ttk.Style(root)
        style.configure(
            "Treeview",
            background=WELL,
            fieldbackground=WELL,
            foreground=TEXT,
            borderwidth=0,
            rowheight=31,
            font=("Ubuntu", 10),
        )
        style.configure(
            "Treeview.Heading",
            background=CARD,
            foreground=MUTED,
            padding=6,
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", "#174d51")],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "Vertical.TScrollbar",
            background=CARD,
            troughcolor=PANEL,
            bordercolor=PANEL,
            arrowcolor=MUTED,
        )

    def shell(self):
        for key in (
            "record",
            "practice",
            "auto_learning",
            "auto_tips",
            "temporal",
            "reflex",
            "fps",
        ):
            getattr(self, key).set(self.prefs[key])
        self.sidebar = group(self.root, WELL, width=216)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        brand = group(self.sidebar)
        brand.pack(fill="x", padx=12, pady=(19, 21))
        mark = tk.Canvas(brand, bg=WELL, width=33, height=33, highlightthickness=0)
        mark.pack(side="left")
        for i in (-1, 1):
            for j in (-1, 1):
                x, y = 16 + 13 * i, 16 + 13 * j
                mark.create_line(x - i * 7, y, x, y, x, y - j * 7, width=3, fill=MINT)
        mark.create_oval(10, 10, 22, 22, outline=MINT, width=2)
        mark.create_oval(14, 14, 18, 18, fill=MINT, outline="")
        self.brand = label(brand, "Game Vision", 16, TEXT, True)
        self.brand.pack(side="left", padx=9)
        self.tabs = []
        for name, icon in zip(PAGES, ICONS):
            b = button(self.sidebar, name, lambda n=name: self.show(n), WELL, MUTED)
            b.configure(anchor="w", padx=12, pady=11, font=("Ubuntu", 11))
            b.pack(fill="x", padx=8, pady=2)
            tip(b, name)
            self.nav_buttons[name] = b
            self.tabs.append(b)
        self.local = label(
            self.sidebar,
            f"●   Local controller\n     Game Vision  {__version__}",
            10,
            MINT,
            True,
        )
        self.local.pack(side="bottom", pady=18)
        main = group(self.root, padx=18, pady=14)
        main.pack(fill="both", expand=True)
        head = group(main)
        head.pack(fill="x", pady=(0, 13))
        toggle = button(head, "☰", self.collapse, PANEL)
        toggle.pack(side="left")
        tip(toggle, "Collapse or expand navigation")
        self.caption = label(head, "", 19, TEXT, True)
        self.caption.pack(side="left", padx=14)
        self.cancel = button(
            head, "■  Emergency stop   F8", self.emergency, "#502533", "#ffb9c4"
        )
        self.cancel.pack(side="right")
        self.jobs_button = button(
            head, "", self.task_manager, PANEL, textvariable=self.activity_label
        )
        self.jobs_button.pack(side="right", padx=9)
        self.status = label(
            head, size=10, color=MINT, bold=True, textvariable=self.state
        )
        self.status.pack(side="right", padx=7)
        footer = group(main)
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        label(footer, size=9, color=MUTED, textvariable=self.notice).pack(fill="x")
        self.subnav = group(main, height=1)
        self.subnav.pack(fill="x")
        self.panes = tk.PanedWindow(
            main,
            bg=BG,
            orient="horizontal",
            sashwidth=13,
            bd=0,
            sashrelief="flat",
            showhandle=False,
            opaqueresize=False,
        )
        self.panes.pack(fill="both", expand=True)
        self.panes.bind("<ButtonRelease-1>", self.remember_split)
        self.preview, self.left = rounded(self.panes, pad=14)
        self.side, self.right = rounded(self.panes, pad=16)
        self.panes.add(self.side, minsize=315)
        self.scroller = tk.Canvas(
            self.right, bg=PANEL, highlightthickness=0, width=40, height=40
        )
        self.scroll = ttk.Scrollbar(
            self.right, orient="vertical", command=self.scroller.yview
        )
        self.scroller.configure(yscrollcommand=self.scroll.set)
        self.scroller.pack(side="left", fill="both", expand=True)
        self.body = group(self.scroller, PANEL)
        self.content = self.scroller.create_window(0, 0, window=self.body, anchor="nw")
        self.scroller.bind("<Configure>", self.layout_scroll)
        self.body.bind("<Configure>", self.layout_scroll)
        self.root.bind_all("<Button-4>", lambda e: self.wheel(e, -1), add="+")
        self.root.bind_all("<Button-5>", lambda e: self.wheel(e, 1), add="+")
        self.logs = group(self.left, WELL)
        self.collapse(initial=True)

        def responsive(e):
            if e.widget is self.root:
                compact = e.width < 1040
                if compact != getattr(self, "compact", False):
                    self.compact = compact
                    self.collapse(initial=True)

        self.root.bind("<Configure>", responsive, add="+")
        row = group(self.left)
        row.pack(fill="x", pady=(0, 11))
        label(row, "Live view", 13, TEXT, True).pack(side="left")
        button(row, "Fullscreen", self.fullscreen).pack(side="right")
        button(row, "Overlays", self.overlays).pack(side="right", padx=6)
        label(row, size=10, color=MINT, textvariable=self.duration).pack(
            side="right", padx=10
        )
        self.stats = group(self.left)
        self.stats.pack(side="bottom", fill="x")
        for i, (k, v) in enumerate(self.metrics_vars.items()):
            box = group(self.stats, WELL, padx=11, pady=9)
            box.grid(row=i // 4, column=i % 4, sticky="nsew", padx=3, pady=3)
            self.stats.grid_columnconfigure(i % 4, weight=1, uniform="tiles")
            label(box, k, 9, MUTED).pack(anchor="w")
            label(box, size=14, color=TEXT, bold=True, textvariable=v).pack(anchor="w")
        monitor = group(self.left, WELL)
        monitor.pack(fill="both", expand=True)
        return self.left, monitor

    def layout_scroll(self, *_):
        c = self.scroller
        w, h = c.winfo_width(), c.winfo_height()
        if min(w, h) < 3:
            return
        height = max(h, self.body.winfo_reqheight())
        c.itemconfigure(self.content, width=w, height=height)
        c.configure(scrollregion=(0, 0, w, height))
        if height > h + 1:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right", fill="y")
        else:
            self.scroll.pack_forget()

    def wheel(self, event, direction):
        if str(event.widget).startswith(str(self.body)) and not isinstance(
            event.widget, (tk.Text, tk.Listbox, ttk.Treeview)
        ):
            self.scroller.yview_scroll(direction, "units")

    def viewer_tools(self, left):
        row = group(left)
        row.pack(fill="x", pady=(0, 9))
        self.try_demo = button(row, "Open demo game", self.open_demo)
        self.try_demo.pack(side="left")
        button(row, "Save frame", self.screenshot).pack(side="left", padx=6)
        button(row, "Capture", lambda: self.show("Play", "Screen")).pack(side="right")
        self.info.configure(width=24, anchor="e")

    def collapse(self, initial=False):
        if not initial:
            self.prefs["collapsed"] = not self.prefs["collapsed"]
        small = self.prefs["collapsed"] or getattr(self, "compact", False)
        self.sidebar.configure(width=62 if small else 212)
        self.brand.configure(text="" if small else "Game Vision")
        self.local.configure(
            text=(
                "●"
                if small
                else f"●   Local controller\n     Game Vision  {__version__}"
            )
        )
        for (k, b), icon in zip(self.nav_buttons.items(), ICONS):
            b.configure(
                text=icon if small else icon + "    " + k,
                anchor="center" if small else "w",
            )

    def remember_split(self, *_):
        if len(self.panes.panes()) == 2:
            self.prefs["split"] = max(
                0.2,
                min(
                    0.8, self.panes.sash_coord(0)[0] / max(1, self.panes.winfo_width())
                ),
            )

    def save_layout(self):
        self.prefs["geometry"] = self.root.geometry()
        for k in (
            "record",
            "temporal",
            "auto_learning",
            "auto_tips",
            "practice",
            "reflex",
            "fps",
        ):
            self.prefs[k] = (
                getattr(self, k).get() if k != "fps" else int(self.fps.get())
            )
        preferences.save(self.prefs)

    def show(self, name, page=None):
        self.section = name
        self.caption.configure(text=name)
        page = page or PAGES[name][0]
        for k, b in self.nav_buttons.items():
            b.configure(
                bg="#173e41" if name == k else WELL, fg=MINT if name == k else MUTED
            )
        for w in self.subnav.winfo_children():
            w.destroy()
        if len(PAGES[name]) > 1:
            for section in PAGES[name]:
                b = button(
                    self.subnav,
                    NAMES.get(section, section),
                    lambda s=section: self.show(name, s),
                    CARD if section == page else BG,
                    MINT if section == page else MUTED,
                )
                b.pack(side="left", padx=(0, 6), pady=(0, 11))
        split = page in ("Overview", "Play", "Screen", "Teach")
        if split and len(self.panes.panes()) == 1:
            self.panes.add(self.preview, before=self.side, minsize=310)

            def fit():
                if len(self.panes.panes()) == 2:
                    self.panes.sash_place(
                        0, round(self.panes.winfo_width() * self.prefs["split"]), 0
                    )

            self.root.after(35, fit)
        if not split and len(self.panes.panes()) == 2:
            self.panes.forget(self.preview)
        self.subnav.configure(height=1)
        self.scroller.yview_moveto(0)
        self.page.set(page)
        self.layout_scroll()
        self.tick_due = 0
        self.sync()

    def submit(
        self, key, name, resources, work, done=None, worker="Local", pausable=False
    ):
        try:
            job = self.jobs.start(key, name, resources, work, done, worker, pausable)
            self.tick_due = 0
            return job
        except jobs.Busy as exc:
            self.tell(str(exc))
            return None

    def sync(self):
        if self.closing:
            return
        for b in self.control:
            if not b.winfo_exists():
                continue
            mode = getattr(b, "operation", None)
            if mode:
                blocked = self.jobs.conflict(mode, self.workload(mode)[1])
                b.configure(state="disabled" if blocked else "normal")
            elif (
                self.page.get() in ("Play", "Teach")
                and self.worker
                and b in (self.preset, self.configure_keys, self.control[0])
            ):
                b.configure(state="disabled")
        if self.page.get() in ("Play", "Teach") and not self.worker:
            self.control[0].configure(state="normal")
            self.preset.configure(state="readonly" if self.selected else "disabled")
            self.configure_keys.configure(
                state="normal" if self.selected else "disabled"
            )
        if self.page.get() == "Overview":
            self.start_button.configure(state="disabled" if self.worker else "normal")
            self.stop_button.configure(state="normal" if self.worker else "disabled")
            can = self.worker and self.current_job.pausable
            self.pause_button.configure(
                text=(
                    "Resume AI"
                    if can and self.current_job.paused.is_set()
                    else "Pause AI"
                ),
                state="normal" if can else "disabled",
            )

    def pause_game(self):
        if self.worker:
            self.current_job.pause()
            self.state.set(
                "Paused" if self.current_job.paused.is_set() else self.current_job.name
            )
            self.sync()

    def task_manager(self):
        if self.task_panel and self.task_panel.winfo_exists():
            self.task_panel.lift()
            return
        t = self.task_panel = tk.Toplevel(self.root, bg=PANEL, padx=16, pady=16)
        t.title("Background tasks")
        t.geometry("860x490")
        label(t, "Background tasks", 17, TEXT, True).pack(anchor="w")
        self.task_table = self.table(
            t,
            ("Task", "State", "Progress", "Time", "Worker", "Resources"),
            (190, 102, 80, 88, 135, 165),
        )
        self.task_info = label(
            t, "Select a task to inspect its latest message.", 10, MUTED, wraplength=780
        )
        self.task_info.pack(fill="x", pady=9)
        self.task_table.bind("<<TreeviewSelect>>", lambda e: self.task_details())
        row = group(t)
        row.pack(fill="x")
        self.task_cancel = button(
            row, "Cancel selected", lambda: self.task_action(False)
        )
        self.task_cancel.pack(side="left")
        self.task_pause = button(row, "Pause / resume", lambda: self.task_action(True))
        self.task_pause.pack(side="left", padx=6)
        button(row, "Emergency stop", self.emergency, "#612638").pack(side="right")
        self.update_tasks()

    def task_details(self):
        selected = self.task_table.selection()
        job = self.job_rows.get(selected[0]) if selected else None
        self.task_cancel.configure(
            state=(
                "normal"
                if job and not job.finished and "install" not in job.resources
                else "disabled"
            )
        )
        self.task_pause.configure(
            state="normal" if job and job.pausable and not job.finished else "disabled"
        )
        if job:
            self.task_info.configure(text=job.message or job.name + " · " + job.state)
        return job

    def task_action(self, pause):
        job = self.task_details()
        if job:
            if pause and job is self.current_job:
                self.pause_game()
            elif pause:
                job.pause()
            else:
                job.cancel()
        self.update_tasks()

    def update_tasks(self):
        t = self.task_table
        self.job_rows = {
            str(id(j)): j for j in [*self.jobs.running.values(), *self.jobs.recent]
        }
        for row in t.get_children():
            if row not in self.job_rows:
                t.delete(row)
        for i, (k, j) in enumerate(self.job_rows.items()):
            amount = f"{j.progress:.0%}" if j.progress is not None else "—"
            row = (
                j.name,
                j.state,
                amount,
                clock_text(j.elapsed),
                j.worker,
                ", ".join(sorted(j.resources)) or "CPU",
            )
            if t.exists(k):
                t.item(k, values=row)
                t.move(k, "", i)
            else:
                t.insert("", i, iid=k, values=row)
        self.task_details()

    def pulse(self):
        now = time.monotonic()
        if now < self.tick_due:
            return
        self.tick_due = now + 0.35
        self.sync()
        jobs = list(self.jobs.running.values())
        self.activity_label.set(f"Tasks   {len(jobs)}")
        self.tasks_text.set(
            "\n".join(
                f"{j.name}   ·   {j.state}   ·   {clock_text(j.elapsed)}" for j in jobs
            )
            or "No tasks running"
        )
        if self.task_panel and self.task_panel.winfo_exists():
            self.update_tasks()
        self.duration.set(clock_text(self.current_job.elapsed) if self.worker else "")
        self.profile_title.set(
            (
                self.game_name.get()
                or (self.selected.title if self.selected else "No game selected")
            )[:36]
        )
        item = self.timeline.latest()
        self.action_text.set(
            (self.timeline.detail or "Observing")[:92]
            if self.worker and item
            else "No active input"
        )
        self.controller.set(
            (self.current_job.state + "  ·  " + self.current_job.name)
            if self.worker
            else (
                "Ready  ·  " + self.mapping.summary
                if self.selected
                else "Ready for a local session"
            )
        )
        if self.game and self.worker:
            self.metrics_vars["Reward"].set(str(self.game.reward_total))
            timing = self.game.timing
            if timing.backend:
                self.controller.set(
                    self.current_job.state
                    + " · "
                    + timing.backend
                    + (" · mouse off" if self.game.live and not self.game.mouse else "")
                )
        self.agent_note.set(self.model_summary())
        if now >= self.sample_due:
            self.sample_due = now + self.prefs["refresh"]
            self.sample()
        if self.page.get() == "Monitor":
            self.monitor_chart()
        if self.page.get() == "Logs":
            self.refresh_logs()
        if self.page.get() == "Team":
            self.refresh_agents()

    def overlays(self):
        t = tk.Toplevel(self.root, bg=PANEL, padx=18, pady=16)
        t.title("Live overlays")
        label(t, "Live overlays", 16, TEXT, True).pack(anchor="w")
        label(
            t,
            "Solid marks show confirmed tracks. Amber marks are tentative.\nOnly supported measurements are drawn.",
            10,
            MUTED,
        ).pack(anchor="w", pady=7)
        flags = {}

        def apply(*_):
            self.prefs["overlays"] = [k for k, v in flags.items() if v.get()]
            self.prefs["opacity"] = int(opacity.get())

        for k in preferences.CATEGORIES:
            flags[k] = tk.BooleanVar(value=k in self.prefs["overlays"])
            tk.Checkbutton(
                t,
                text=k,
                variable=flags[k],
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
                activebackground=PANEL,
                activeforeground=MINT,
                command=apply,
            ).pack(anchor="w")
        opacity = tk.StringVar(value=str(self.prefs["opacity"]))
        row = group(t)
        row.pack(fill="x")
        label(row, "Opacity %", 10, MUTED).pack(side="left")
        select(row, opacity, preferences.CHOICES["opacity"]).bind(
            "<<ComboboxSelected>>", apply
        )

    def overlay(self, im, item):
        game = self.game
        pipeline = getattr(game, "pipeline", None)
        view = getattr(pipeline, "latest", None)
        marks = self.prefs["overlays"]
        if not marks or not game:
            return
        pen = ImageDraw.Draw(im, "RGBA")
        alpha = round(255 * self.prefs["opacity"] / 100)
        green = (102, 241, 194, alpha)
        amber = (255, 193, 99, alpha)
        w, h = im.size

        def xy(p):
            return (round(p[0] * w / 100), round(p[1] * h / 100))

        def dot(p, c, tag):
            x, y = xy(p)
            pen.ellipse((x - 6, y - 6, x + 6, y + 6), outline=c, width=2)
            pen.text(
                (max(0, min(w - 90, x + 7)), max(0, y - 13)),
                tag,
                fill=c,
                stroke_width=1,
                stroke_fill="black",
            )

        text = []
        if view and not view.unsafe and abs(view.frame.start - item.start) < 0.1:
            for tr in view.tracks:
                if tr.tag.title() not in marks:
                    continue
                suffix = (
                    f" {tr.score:.0%}"
                    if "Confidence" in marks and tr.source != "color"
                    else ""
                )
                dot(tr.point, green if tr.confirmed else amber, tr.tag + suffix)
            if (
                view.player
                and "Player" in marks
                and not any(t.tag == "player" for t in view.tracks)
            ):
                dot(view.player, green, "anchor")
            if view.wall and "Obstacle" in marks:
                text.append("Obstacle " + view.wall)
            current = pipeline.current
            if current:
                move = current.intent.move
                if "Motion" in marks:
                    text.append(move.direction)
                if move.button == "click" and "Aim" in marks:
                    dot((move.x, move.y), green, "aim")
                goal = (
                    view.enemy
                    if current.intent.state == "threat"
                    else view.resource or view.path
                )
                if goal and "Target" in marks:
                    dot(goal, green, "target")
                if view.path and view.player and "Path" in marks:
                    pen.line((xy(view.player), xy(view.path)), fill=amber, width=2)
        else:
            stamp, boxes = getattr(self.timeline, "lab_overlay", (0, ()))
            if 0 <= item.start - stamp < 0.15:
                for tag, x, y, u, v, *score in boxes:
                    if tag.title() in marks:
                        pen.rectangle(
                            (x * w, y * h, u * w, v * h), outline=amber, width=2
                        )
                        pen.text((x * w, y * h), tag + " ?", fill=amber)
        if "Changes" in marks:
            text.append(f"{item.changed:.0%} pixels changed")
        if "Inputs" in marks and hasattr(game, "win"):
            held = list(getattr(game.win, "held", ()) or item.keys)
            if getattr(game.win, "pressed", False):
                held.append("LMB")
            if held:
                text.append(" + ".join(sorted(held)))
        if "Objective" in marks:
            pen.text(
                (8, 6),
                game.goal[: max(10, w // 7)],
                fill=green,
                stroke_width=1,
                stroke_fill="black",
            )
        pen.text(
            (8, h - 19),
            "   ".join(text),
            fill=green,
            stroke_width=1,
            stroke_fill="black",
        )

    def fullscreen(self):
        if self.full and self.full.winfo_exists():
            self.full.lift()
            return
        top = self.full = tk.Toplevel(self.root, bg=WELL)
        top.attributes("-fullscreen", True)
        top.bind("<Escape>", lambda _: top.destroy())
        button(top, "Exit fullscreen   Esc", top.destroy).pack(side="bottom")
        self.full_image = tk.Label(top, bg=WELL, fg=MUTED, text="Waiting for a frame")
        self.full_image.pack(fill="both", expand=True)
        if self.timeline.latest():
            self.draw(self.timeline.latest(), bool(self.worker))

    def screenshot(self):
        item = (
            self.review[int(self.slider.get())]
            if self.review
            else self.timeline.latest()
        )
        if not item:
            self.tell("Capture or review a frame first.")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".png", filetypes=[("PNG", "*.png")]
        )
        if path:
            self.submit(
                "save-frame",
                "Save frame",
                set(),
                lambda _: Image.open(io.BytesIO(item.jpg)).save(path, "PNG"),
            )
