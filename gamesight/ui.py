"""Tk front end. All display work happens on the main thread."""

import io
import os

import time

import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageTk

from . import tips, discussion, research, voice, coach, devices, isolated
from .autoplay import Run, DEMO_GOAL
from .emergency import monitor
from .controls import PRESETS, SLOTS, Mapping, windows
from .frames import Timeline
from .observe import Stop
from .frontend.options import edit
from .frontend.picker import pick_window

from .frontend.widgets import (
    BG,
    PANEL,
    CARD,
    WELL,
    TEXT,
    MUTED,
    MINT,
    play_seconds,
    clock_text,
    label,
    button,
    group,
    segmented,
)


from .desktop import Desktop


class Dashboard(Desktop):
    def __init__(self, root, session):
        self.root, self.session = root, session
        style = ttk.Style(root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(
            "TCombobox",
            background=CARD,
            fieldbackground=WELL,
            foreground=TEXT,
            arrowcolor=MINT,
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            padding=4,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", WELL)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", CARD)],
            selectforeground=[("readonly", TEXT)],
        )
        root.option_add("*TCombobox*Listbox.background", PANEL)
        root.option_add("*TCombobox*Listbox.foreground", TEXT)
        root.option_add("*TCombobox*Listbox.selectBackground", CARD)
        root.title("Game Vision  •  Game controller")
        self.initialize()
        from .performance import Monitor

        self.metrics = Monitor()
        self.performance_window = None
        self.worker = None
        self.messages = queue.Queue(512)
        self.chat_log = {}
        self.last_answers = {}
        self.record = tk.BooleanVar()
        self.temporal = tk.BooleanVar()
        self.practice = tk.BooleanVar()
        self.reflex = tk.BooleanVar()
        self.read_aloud = tk.BooleanVar()

        self.route = tk.StringVar(value="Auto")
        self.question = tk.StringVar()
        self.video = tk.StringVar()
        self.research_auto = tk.BooleanVar(value=False)
        self.control_origin = "Select a game"
        self.pending_guide = None
        self.plan_name = ""
        self.prefer_saved = tk.BooleanVar(value=True)
        self.stop = threading.Event()
        self.timeline = Timeline()
        self.review = []
        self.page = tk.StringVar(value="Play")
        self.objective = tk.StringVar(value="Select a window to choose an objective.")
        self.allow_mouse = tk.BooleanVar()
        self.input_mode=tk.StringVar(value="Isolated Session" if isolated.active else self.prefs["input_mode"])
        self.selected = None
        self.demo = None
        self.mapping = Mapping.preset(self.prefs["preset"])
        self.length = tk.StringVar(value="30 sec")
        self.clock = tk.StringVar(value="00:00:30")
        self.length.trace_add("write", self.update_clock)
        self.auto_tips = tk.BooleanVar(value=True)
        self.auto_learning = tk.BooleanVar(value=True)
        self.game_name = tk.StringVar()
        self.tip_topic = tk.StringVar(value="auto")
        self.caps = {}
        self.guide_names = {}
        self.tip_note = tk.StringVar(
            value="Choose a game, or enter its name in AI Team."
        )
        self.last_drawn = None
        self.fps = tk.StringVar(value="60")
        self.observe_goal = tk.StringVar()
        self.state = tk.StringVar(value="Ready")
        self.control = []

        self.lab_enabled = tk.BooleanVar(value=False)
        left, monitor = self.shell()
        self.view = tk.Label(
            monitor,
            bg=WELL,
            fg=MUTED,
            text="Select a game or browser window, then choose Preview or Play.\n\nYou can also try the built-in demo.",
            font=("Ubuntu", 12),
            bd=0,
        )
        self.view.pack(fill="both", expand=True)
        bar = group(left, PANEL, padx=12, pady=8)
        bar.pack(fill="x")
        self.metric = label(bar, "0 frames", 10, MINT, True)
        self.metric.pack(side="left")
        self.info = label(bar, "In memory only", 10, MUTED)
        self.info.pack(side="right")
        seek = group(left)
        seek.pack(fill="x", pady=(7, 9))
        self.prev = button(seek, "‹", lambda: self.step(-1), width=2)
        self.prev.pack(side="left")
        self.next = button(seek, "›", lambda: self.step(1), width=2)
        self.next.pack(side="right")
        self.clear = button(seek, "Clear", self.discard)
        self.clear.pack(side="right", padx=5)
        self.slider = tk.Scale(
            seek,
            orient="horizontal",
            from_=0,
            to=1,
            showvalue=False,
            command=self.scrub,
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
            bg=CARD,
            troughcolor=WELL,
            activebackground=MINT,
            sliderlength=18,
        )
        self.slider.pack(fill="x", expand=True, padx=7, pady=7)
        self.enable_review(False)
        self.viewer_tools(left)
        self.log = ScrolledText(
            self.logs,
            bg=WELL,
            fg="#c5d8ed",
            bd=0,
            padx=12,
            pady=9,
            relief="flat",
            font=("Ubuntu Mono", 11),
            spacing3=4,
            state="disabled",
            height=5,
            wrap="word",
        )
        self.log.pack(fill="both", expand=True)
        self.page.trace_add("write", lambda *_: self.populate())
        self.show("Dashboard")
        self.tell("Select a game in Play or open the demo. Use Emergency stop or F8 in the game.")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F8>", lambda e: self.emergency())
        root.bind(
            "<Left>",
            lambda e: (
                self.step(-1)
                if e.widget is not self.slider
                and not isinstance(e.widget, (tk.Entry, ttk.Entry))
                else None
            ),
        )
        root.bind(
            "<Right>",
            lambda e: (
                self.step(1)
                if e.widget is not self.slider
                and not isinstance(e.widget, (tk.Entry, ttk.Entry))
                else None
            ),
        )
        self.update()

    def performance(self):
        if self.performance_window and self.performance_window.winfo_exists():
            self.performance_window.lift()
            return
        top = self.performance_window = tk.Toplevel(
            self.root, bg=PANEL, padx=22, pady=18
        )
        top.title("Game Vision · Performance")
        label(top, "Performance", 18, MINT, True).pack(anchor="w")
        label(top, textvariable=self.telemetry, size=11, width=68).pack(
            fill="both", expand=True
        )
        self.sample_due = 0

    def update_clock(self, *_):
        deadline = self.timeline.deadline
        if deadline is not None:
            value = clock_text(deadline - time.monotonic())
        else:
            try:
                value = clock_text(play_seconds(self.length.get()))
            except ValueError:
                value = "––:––:––"
        if self.clock.get() != value:
            self.clock.set(value)

    def refresh_windows(self, preferred=None, announce=True):
        if self.page.get() not in ("Play", "Teach"):
            return
        old = self.selected
        if not old and not preferred:
            self.describe()
            return
        try:
            targets = windows()
        except Exception as exc:
            self.tell(f"Cannot list X11 windows · {exc}")
            targets = []
        if preferred:
            target = next((t for t in targets if t.pid == preferred), None)
            if target:
                self.choose_window(target)
                return
        else:
            target = next((t for t in targets if t.same_selection(old)), None)
        if old and not target:
            self.guide_names[old.slug] = self.game_name.get()
            self.game_name.set("")
            self.video.set("")
            self.allow_mouse.set(False)
            if not preferred and (announce or old.browser):
                self.tell("Window or tab changed. Select the game window again.")
        self.selected = target
        if not target:
            self.resolve_plan()
        self.describe()

    def choose_window(self, target):
        previous = self.selected
        if previous:
            self.guide_names[previous.slug] = self.game_name.get()
        self.selected = target
        if not target.same_selection(previous):
            self.video.set("")
            self.question.set("")
            self.prefer_saved.set(True)
            self.game_name.set(
                self.guide_names.get(target.slug, tips.game_name(target))
            )
            self.tip_topic.set("auto")
            if target.browser:
                self.tell(
                    "Browser selected. Use Observe Only. A title change stops capture."
                )
        self.allow_mouse.set(False)
        self.resolve_plan(search=True)
        self.describe()
        if self.page.get() == "Play":
            self.populate()

    def is_demo(self):
        return bool(
            self.selected
            and self.demo is not None
            and self.demo.poll() is None
            and self.selected.pid == self.demo.pid
            and self.selected.title == "Beacon Run"
        )

    def resolve_plan(self, search=False):
        target = self.selected
        if not target:
            self.objective.set("Select a window to choose an objective.")
            self.plan_name = ""
            self.control_origin = "Select a game"
            return
        public = self.game_name.get().strip()
        self.plan_name = public
        guide = research.load(public)
        try:
            if self.is_demo():
                self.mapping = target.load()
                self.objective.set(DEMO_GOAL)
                self.control_origin = "Beacon Run"
                return
            self.mapping, goal, self.control_origin = research.plan(
                target, public, guide, self.prefer_saved.get()
            )
            self.objective.set(goal)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            self.mapping = Mapping.preset("WASD")
            self.control_origin = "Unverified WASD preset"
            self.objective.set(
                research.objective(guide) or "Follow the visible objective."
            )
            self.tell(f"Could not read controls · {exc}")
        if not public:
            self.tell(
                "Enter the public game name in Game Library for game-specific research."
            )
        elif search and self.research_auto.get() and research.needs_lookup(guide):
            self.root.after_idle(
                lambda: (
                    self.start("research")
                    if self.selected == target
                    and self.game_name.get().strip() == public
                    and not self.worker
                    else None
                )
            )

    def describe(self):
        caption = "Game or browser"
        if self.selected:
            caption = self.selected.title
            if len(caption) > 26:
                caption = caption[:25] + "…"
        if (
            self.page.get() not in ("Play", "Teach")
            or not self.window_caption.winfo_exists()
        ):
            return
        self.window_caption.configure(text=caption)
        self.preset.set(self.mapping.summary)
        if self.page.get() in ("Teach", "Play"):
            self.preset.configure(state="readonly" if self.selected else "disabled")
            self.configure_keys.configure(
                state="normal" if self.selected else "disabled"
            )
        shown = self.mapping
        if self.selected and self.page.get() == "Play":
            shown = self.mapping.playable(self.selected)
        origin = self.control_origin
        if self.selected:
            try:
                configured = shown.configured(self.selected)
                if configured != shown:
                    origin = "Realtime profile"
                shown = configured
            except (Stop, ValueError) as exc:
                self.tell(str(exc))
        items = [
            f"{k.upper()} {label}"
            for k, label in zip(shown.keys, (*SLOTS, *shown.labels))
            if k
        ]
        items.extend(f"{k.upper()} {name}" for name, k in shown.bindings)
        note = "   ".join(items) or "Mouse only · enable mouse input below"
        self.summary.configure(text=origin + " · " + note)
        if self.page.get() == "Play":
            self.tip_note.set(
                ("Tips · " + self.game_name.get())
                if self.game_name.get().strip()
                else "Set a game name in AI Team."
            )
        if self.page.get() == "Teach":
            self.build_keys(self.key_panel)
            target, mapping, panel = self.selected, self.mapping, self.samples
            if target:

                def done(job, count):
                    if panel.winfo_exists() and target == self.selected:
                        panel.configure(
                            text=(
                                f"{count:,} saved examples"
                                if count is not None
                                else job.message
                            )
                        )

                self.submit(
                    "lesson-count",
                    "Read demonstration count",
                    set(),
                    lambda j: mapping.memory(target).count,
                    done,
                )

    def change_mapping(self, layout):
        if self.selected:
            self.selected.save(layout)
        else:
            self.tell("Pick the game window before editing its controls.")
            self.describe()
            return
        self.mapping = layout
        self.control_origin = "Saved controls"
        self.prefer_saved.set(True)
        if self.page.get() == "Teach" and not self.worker:
            self.discard()
        self.describe()

    def open_demo(self):
        if self.worker:
            return
        self.show("Play")
        if self.demo is None or self.demo.poll() is not None:
            self.demo = subprocess.Popen(
                [
                    sys.executable,
                    "-m","gamesight.demo",
                    "--control-pipe",
                ],
                stdin=subprocess.PIPE,
                cwd=Path(__file__).resolve().parents[1],
                bufsize=0,
                start_new_session=True,
            )
        self.objective.set(DEMO_GOAL)
        self.tell(
            "Beacon Run · Select Play. Background keyboard is enabled by default. The demo accepts WASD or arrow keys."
        )

        def find(attempt=0):
            if self.worker or self.page.get() != "Play":
                return
            self.refresh_windows(self.demo.pid, False)
            if not self.selected and attempt < 12:
                self.root.after(200, lambda: find(attempt + 1))

        self.root.after(300, find)

    def choose_input(self):
        mode=self.input_mode.get()
        if not isolated.active:
            self.pref("input_mode",mode)
        self.populate()

    def launch_private(self):
        from tkinter import filedialog,messagebox
        if not isolated.supported():
            self.tell("Isolated Session needs GNOME Wayland, Xwayland and xauth.")
            return
        path=filedialog.askopenfilename(parent=self.root,title="Choose an authorized offline game executable")
        if not path or not os.access(path,os.X_OK):
            return
        if messagebox.askyesno("Launch private display",f"Run this trusted executable on a separate Xwayland display? Only for authorized offline games. This isolates input, not files.\n{path}",default="no"):
            subprocess.Popen([sys.executable,"-B","-m","gamesight.isolated",path],cwd=Path(__file__).resolve().parents[1],start_new_session=True)

    def game_page(self, p, page, field, helptext):
        def row():
            bar = group(p)
            bar.pack(fill="x", pady=(2, 5))
            return bar

        def heading(text):
            label(p, text, 10, TEXT, True).pack(fill="x", pady=(6, 2))

        def action(bar, text, mode, main=False):
            b = button(
                bar,
                text,
                lambda: self.start(mode),
                MINT if main else CARD,
                BG if main else TEXT,
            )
            b.pack(side="left", expand=True, fill="x", padx=(5 if main else 0, 0))
            self.control.append(b)
            b.operation = mode

        bar = row()
        select = button(
            bar,
            "Select window",
            lambda: pick_window(self.root, self.selected, self.choose_window),
        )
        select.pack(side="right", padx=(6, 0))
        self.window_caption = label(bar, "Game or browser", 10, TEXT, True)
        self.window_caption.pack(side="left", fill="x", expand=True)
        heading("Controls")
        bar = row()
        configure = button(
            bar,
            "Edit keys",
            lambda: edit(self.root, self.selected, self.mapping, self.change_mapping),
        )
        self.configure_keys = configure
        configure.pack(side="right", padx=(6, 0))
        self.preset = ttk.Combobox(
            bar, state="readonly", values=list(PRESETS), width=16
        )
        self.preset.pack(side="left", expand=True, fill="x", ipady=4)
        self.preset.bind(
            "<<ComboboxSelected>>",
            lambda _: self.change_mapping(Mapping.preset(self.preset.get())),
        )
        self.control.extend([select, configure, self.preset])
        self.summary = label(p, "", 9, MUTED, wraplength=330)
        self.summary.pack(fill="x", pady=(0, 2))
        if page == "Play":
            heading("AI objective")
            tk.Entry(
                p,
                textvariable=self.objective,
                bg=WELL,
                fg=TEXT,
                insertbackground=MINT,
                relief="flat",
                bd=8,
            ).pack(fill="x", pady=(0, 4))
            heading("Play timer · enter 1–240 minutes")
            timer_row = row()
            self.timer_entry = ttk.Combobox(
                timer_row,
                textvariable=self.length,
                width=12,
                values=(
                    "30 sec",
                    "1 min",
                    "2 min",
                    "5 min",
                    "15 min",
                    "30 min",
                    "1 hour",
                    "2 hours",
                    "4 hours",
                    "90 min",
                    "180 min",
                ),
            )
            self.timer_entry.pack(side="left", expand=True, fill="x", ipady=3)
            self.control.append(self.timer_entry)
            label(
                timer_row, size=13, color=MINT, bold=True, textvariable=self.clock
            ).pack(side="right", padx=(14, 0))
            self.update_clock()
            mouse = tk.Checkbutton(
                p,
                text="Allow mouse movement and left clicks",
                variable=self.allow_mouse,
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
                activebackground=PANEL,
                activeforeground=MINT,
                font=("Ubuntu", 10),
            )
            mouse.pack(anchor="w", pady=(0, 7))
            self.control.append(mouse)
            chooser=row()
            label(chooser,"Input",10,TEXT,True).pack(side="left")
            modes=ttk.Combobox(chooser,state="readonly",textvariable=self.input_mode,values=devices.MODES,width=16)
            modes.pack(side="left",padx=6)
            modes.bind("<<ComboboxSelected>>",lambda e:self.choose_input())
            if not isolated.active:
                button(chooser,"Launch isolated",self.launch_private).pack(side="right")
            label(p,devices.describe(self.input_mode.get())+" · next run",9,MUTED,wraplength=360).pack(anchor="w")
            temporal = tk.Checkbutton(
                p,
                text="Temporal GRU · experimental",
                variable=self.temporal,
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
                activebackground=PANEL,
                activeforeground=MINT,
            )
            temporal.pack(anchor="w")
            self.control.append(temporal)
            self.tip_checkbox(p)
            label(
                p, size=9, color=MUTED, textvariable=self.tip_note, wraplength=330
            ).pack(fill="x", pady=(0, 4))
            bar = row()
            action(bar, "Preview", "preview")
            action(bar, "Test step", "step")
            action(bar, "Play", "autoplay", True)
            helptext(
                "Test step sends one right step after focus. Use in gameplay only. F8 stops."
            )
        else:
            heading("Live game keys")
            self.key_panel = group(p)
            self.key_panel.pack(fill="x", pady=(4, 1))
            self.samples = label(p, "", 11, MINT, True, wraplength=330)
            self.samples.pack(fill="x", pady=(14, 4))
            helptext(
                "Teach for up to two minutes in the focused game. The mapped keys light up as you play. Stop to review them frame by frame."
            )
            bar = row()
            action(bar, "Predict", "predict")
            action(bar, "Teach", "learn", True)
            helptext(
                "Teach and Predict send no controls. F8 or switching away saves the lesson. Use the same keys in Play."
            )
        self.describe()

    def populate(self):
        p = self.body
        for w in p.winfo_children():
            w.destroy()
        self.control = []
        self.root.after_idle(self.sync)

        def title(text):
            label(p, text, 15, TEXT, True).pack(fill="x", pady=(10, 4))

        def helptext(text):
            label(p, text, 10, MUTED, wraplength=314).pack(fill="x", pady=(4, 8))

        def field(text, var):
            label(p, text, 10, TEXT, True).pack(fill="x", pady=(8, 2))
            entry = tk.Entry(
                p,
                textvariable=var,
                bg=WELL,
                fg=TEXT,
                insertbackground=MINT,
                relief="flat",
                font=("Ubuntu", 10),
                bd=9,
            )
            entry.pack(fill="x", pady=(3, 8))
            self.control.append(entry)

        def command(name, mode, primary=False):
            b = button(
                p,
                name,
                lambda: self.start(mode),
                MINT if primary else CARD,
                BG if primary else TEXT,
            )
            b.pack(fill="x", pady=4)
            self.control.append(b)
            b.operation = mode

        page = self.page.get()
        if (
            page in ("Play", "Teach")
            and not self.worker
            and self.selected
            and self.plan_name != self.game_name.get().strip()
        ):
            self.resolve_plan(search=True)
        if self.extra_page(page, p):
            return
        if page == "Guide":
            title("Game research")
            field("Public game name", self.game_name)
            field("Expert YouTube video ID · optional", self.video)
            auto = tk.Checkbutton(
                p,
                text="Research on selection (uses internet)",
                variable=self.research_auto,
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
            )
            auto.pack(anchor="w")
            self.control.append(auto)
            command("Research controls, objectives and expert play", "research", True)
            guide = research.load(self.game_name.get())
            notes = ScrolledText(
                p, height=12, width=38, bg=WELL, fg=TEXT, wrap="word", padx=8, pady=6
            )
            notes.pack(fill="both", expand=True)
            for key in (
                "goal",
                "progression",
                "controls",
                "tactics",
                "comparison",
                "skills",
                "frames",
                "videos",
                "sources",
            ):
                if key in guide:
                    value = guide[key]
                    notes.insert(
                        "end",
                        key.title()
                        + " · "
                        + ("\n".join(value) if isinstance(value, list) else str(value))
                        + "\n\n",
                    )
            if not guide:
                notes.insert(
                    "end",
                    "Choose a game on Play. Steam names are detected locally. Enter a public name for other windows.",
                )
            notes.configure(state="disabled")
            displayed_name = self.game_name.get()

            def review_keys():
                if displayed_name != self.game_name.get():
                    self.tell(
                        "Name changed. Research the new title before applying suggestions."
                    )
                    return
                current = research.load(self.game_name.get())
                if not self.selected or not current:
                    self.tell("Select a window and research its game first.")
                    return
                if current.get("keys"):
                    layout = Mapping(
                        tuple(current["keys"]),
                        tuple(current["labels"]),
                        self.mapping.profile,
                    )

                    def save(layout):
                        self.show("Play")
                        self.change_mapping(layout)

                    edit(self.root, self.selected, layout, save)
                else:
                    self.tell("No supported web keys. Play shows the active layout.")

            review = button(p, "Review web keybinds", review_keys)
            review.pack(fill="x", pady=2)
            self.control.append(review)
            saved = tk.Checkbutton(
                p,
                text="Prefer my saved bindings over automatic controls",
                variable=self.prefer_saved,
                command=self.resolve_plan,
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
            )
            saved.pack(anchor="w")
            self.control.append(saved)
            helptext(
                "Sends public game name or video ID to Steam, Wikipedia and YouTube. Verify the title, player and controls. Notes are saved locally."
            )
        elif page == "Chat":
            title("Ask the team")
            helptext(
                "Auto and All agents use local models. Selecting Claude sends your question, recent chat and game notes to Anthropic. Sign in with claude auth login."
            )
            chooser = ttk.Combobox(
                p, values=discussion.OPTIONS, textvariable=self.route, state="readonly"
            )
            chooser.pack(fill="x")
            self.control.append(chooser)
            chooser.bind("<<ComboboxSelected>>", lambda _: self.populate())
            transcript = ScrolledText(
                p, height=13, width=38, bg=WELL, fg=TEXT, wrap="word", padx=8, pady=8
            )
            transcript.pack(fill="both", expand=True, pady=6)
            self.markdown(transcript, self.chat_log.get(self.chat_key(), ""))
            transcript.see("end")
            transcript.configure(state="disabled")
            field("Ask a question or explain your plan", self.question)
            self.control[-1].bind("<Return>", lambda _: self.start("chat"))
            command("Send", "chat", True)
        elif page == "Screen":
            title("Watch any game")
            helptext(
                "Choose your screen in OBS, then switch to the game. The vision model describes changes between recent frames. This mode sends no controls."
            )
            label(p, "Play and OBS capture target  ·  fps", 10, TEXT, True).pack(
                fill="x", pady=(8, 0)
            )
            self.control += segmented(p, ["15", "30", "60"], self.fps)
            field("What to look for  ·  optional", self.observe_goal)
            command("Share Wayland window", "portal", True)
            command("Watch with OBS", "watch")
            command("Test one frame", "test")
            helptext(
                "Test describes one frame. Watch follows changes across frames. Neither mode sends controls or learns keys."
            )
        elif page in ("Play", "Teach"):
            self.game_page(p, page, field, helptext)
        elif page == "Tips":
            title("Local DeepSeek tips")
            helptext(
                "DeepSeek runs through local Ollama. Press F7 during Play to request a tip when tips are enabled."
            )
            field("Game name", self.game_name)
            label(p, "Guide topic", 10, TEXT, True).pack(fill="x", pady=(4, 2))
            topics = ttk.Combobox(
                p,
                textvariable=self.tip_topic,
                values=["auto", *tips.TOPICS],
                state="readonly",
            )
            topics.pack(fill="x", pady=(1, 8))
            self.control.append(topics)
            self.tip_checkbox(p)
            command("Find tips now", "lookup", True)
            label(p, textvariable=self.advice, size=10, wraplength=435).pack(fill="x")
            helptext(
                "Only the game and topic are included in a tip request. No online guide searches are made."
            )
            helptext(
                "Advice may be inaccurate. A tip cannot change controls or trigger a keystroke."
            )

    def tip_checkbox(self, parent):
        toggle = tk.Checkbutton(
            parent,
            text="Ask local DeepSeek when stuck",
            variable=self.auto_tips,
            bg=PANEL,
            fg=TEXT,
            selectcolor=WELL,
            activebackground=PANEL,
            activeforeground=MINT,
            font=("Ubuntu", 10),
        )
        toggle.pack(anchor="w", pady=(0, 5))
        self.control.append(toggle)

    def keyboard(self, keys=()):
        for key, button in self.caps.items():
            button.configure(
                bg=MINT if key in keys else CARD, fg=BG if key in keys else TEXT
            )

    def build_keys(self, p):
        self.caps = {}
        for child in p.winfo_children():
            child.destroy()
        for i, (key, name) in enumerate(
            zip(self.mapping.keys, (*SLOTS, *self.mapping.labels))
        ):
            if not key:
                continue
            cap = tk.Label(
                p,
                text=f"{key.upper()}\n{name[:10]}",
                bg=CARD,
                fg=TEXT,
                font=("Ubuntu", 9, "bold"),
                pady=8,
            )
            cap.grid(row=i // 4, column=i % 4, sticky="ew", padx=2, pady=2)
            self.caps[key] = cap
        for i in range(4):
            p.grid_columnconfigure(i, weight=1, uniform="key")

    def tell(self, text):
        try:
            self.messages.put_nowait(str(text))
        except queue.Full:
            pass

    def enable_review(self, yes):
        for w in [self.prev, self.next, self.slider, self.clear]:
            w.configure(state="normal" if yes else "disabled")

    def discard(self):
        self.timeline = Timeline()
        self.review = []
        self.view.configure(image="", text="No frames in memory")
        self.view.image = None
        if self.page.get() == "Teach":
            self.keyboard()
        self.metric.configure(text="0 frames")
        self.info.configure(text="In memory only")
        self.slider.configure(to=1)
        self.slider.set(0)
        self.enable_review(False)

    def chat_key(self):
        return (
            self.selected.slug if self.selected else "",
            self.game_name.get().strip().casefold(),
            self.route.get(),
        )

    def start(self, mode):
        custom = {
            "autoplay": "play",
            "step": "step",
            "preview": "preview",
            "learn": "teach",
            "predict": "predict",
        }.get(mode)
        if custom and self.worker:
            self.tell("Stop the active session first.")
            return
        if custom and not self.selected:
            self.tell(
                "Select a game or browser window first. Use X11 or XWayland if it is missing."
            )
            return
        seconds = 120
        if custom in ("play", "preview"):
            try:
                seconds = play_seconds(self.length.get())
            except ValueError as exc:
                self.tell(str(exc))
                if hasattr(self, "section") and self.page.get() != "Play":
                    self.show("Play")
                self.timer_entry.focus_set()
                self.timer_entry.selection_range(0, "end")
                return
        local_demo = bool(
            custom
            and self.demo is not None
            and self.demo.poll() is None
            and self.selected.pid == self.demo.pid
            and self.selected.title == "Beacon Run"
        )
        requested=self.input_mode.get()
        observe=mode=="autoplay" and requested=="Observe Only"
        if mode=="continuous" and (requested not in ("Foreground","Automatic") or isolated.active):
            self.tell("Continuous rotation requires an authorized foreground Steam session.")
            return
        if custom in ("play","step") and not observe:
            try:
                if requested=="Observe Only":
                    raise Stop("Observe Only disables calibration input.")
                devices.resolve(requested,self.selected,local_demo and custom=="play")
            except Stop as exc:
                self.tell(str(exc))
                return
        if custom in ("play", "step") and not local_demo and not observe:
            from tkinter import messagebox

            if not messagebox.askyesno(
                "Game permission",
                "Is this single-player, private testing, or explicitly open to bots? Choose No for observation only.",
                default="no",
            ):
                if custom == "step":
                    return
                mode = custom = "preview"
        public = self.game_name.get().strip()
        if custom:
            if self.plan_name != public:
                self.resolve_plan()
            self.describe()
        video = self.video.get().strip()
        route, question, key = (
            self.route.get(),
            self.question.get().strip(),
            self.chat_key(),
        )
        history = self.chat_log.get(key, "")
        if (
            mode in ("test", "watch", "portal")
            and not self.session
            and mode != "portal"
        ):
            self.tell("Screen integration unavailable in this session.")
            return
        session = bool(custom or mode in ("test", "watch", "portal"))
        name, resources = self.workload(mode)
        if observe:
            name="Observe only"
        reason = self.jobs.conflict(mode, resources)
        if reason:
            self.tell(reason)
            return
        if mode == "chat":
            if not question:
                return
            if route == "Claude":
                from tkinter import messagebox

                if not messagebox.askyesno(
                    "External conversation",
                    "Send your question, recent conversation and game notes to Claude? Local chat stays on this computer.",
                    default="no",
                ):
                    return
            self.question.set("")
            self.chat_log[key] = (history + "You · " + question + "\n\n")[-30000:]
            self.populate()
        if mode == "research" and not public:
            self.tell("Enter a public game name in Game Library.")
            return
        experiment = self.active_mode.get() == "Experiment" and mode == "autoplay"
        if experiment and not self.experiment_available():
            self.tell(
                "No approved movement probes. Configure a calibrated profile first."
            )
            return
        if session:
            self.discard()
            self.state.set(name)
            self.try_demo.configure(state="disabled")
        fps = int(self.fps.get())
        goal = self.observe_goal.get()[:300]
        topic = self.tip_topic.get()
        auto_tips = self.auto_tips.get()
        background = local_demo and custom=="play" and (requested=="Background" or requested=="Automatic" and not isolated.active)
        temporal = self.temporal.get()
        auto_learning = self.auto_learning.get()
        lab_enabled = self.lab_enabled.get()
        demo = (
            custom in ("play", "preview")
            and local_demo
            and self.objective.get() == DEMO_GOAL
        )
        if demo:
            auto_tips = False
        target, layout = self.selected, self.mapping
        objective, mouse = self.objective.get(), self.allow_mouse.get()
        timeline = self.timeline
        record, practice, reflex = (
            self.record.get(),
            self.practice.get(),
            self.reflex.get(),
        )
        config = self.prefs.copy()
        if experiment:
            objective = "auto"
        if mode == "chat":
            name = "Chat · " + route

        def work(job):
            stop = job.stop
            stop.hotkey = config["key"]

            def report(line):
                job.report(line)
                self.tell(line)

            if observe:
                devices.resolve(requested,target,observe=True)
                with monitor(stop,report):
                    return devices.observe(target,layout,timeline,stop,report,fps,seconds)
            guide = research.load(public)
            if mode == "research":
                return research.study(public, video, stop, report)
            if mode == "chat":
                lesson = " ".join(
                    guide.get(k, "") for k in ("progression", "tactics", "comparison")
                )
                context = (
                    f"{public} · {objective} · {layout.keys} {layout.labels} · {lesson}"
                )
                if target:
                    context += " Recent sessions (estimates) " + str(
                        [r[4:] for r in coach.history(target.slug)[:3]]
                    )
                    context += str(guide.get("sources", [])[:4])[:280]
                return discussion.answer(
                    route, question, history, context, stop, report
                )
            if mode == "lookup":
                result = tips.search(
                    public, "general" if topic == "auto" else topic, stop
                )
                return result.message() if result else "No local tip available."
            if mode in ("continuous", "experience", "team", "development"):
                return self.run_ai_module(job, mode)
            if mode == "portal":
                from .portal import watch

                return watch(stop, timeline, report, goal)
            if mode in ("test", "watch"):
                return self.session(mode, goal, report, stop, timeline, fps)
            with monitor(stop, report):
                game = Run(
                    target,
                    layout,
                    custom,
                    objective,
                    seconds,
                    mouse,
                    report,
                    stop,
                    timeline,
                    game=public if auto_tips else "",
                    topic=topic,
                    background=background,
                )
                self.game = game
                game.input_mode=requested
                game.paused = job.paused
                if custom in ("play", "preview"):
                    game.prompt_goal = (public + " · " if public else "") + objective
                    game.guide_notes = research.play_notes(guide)
                    game.record, game.practice, game.reflex = record, practice, reflex
                game.temporal_enabled = temporal
                game.capture_fps = fps
                game.capture_width = config["width"]
                game.allow_experiments = experiment
                game.learn_manual = auto_learning
                game.lab_enabled = lab_enabled
                game.demo_controller = demo
                if demo and background:
                    game.demo_pipe = self.demo.stdin
                game.run()
                if (
                    not demo
                    and mode == "autoplay"
                    and auto_learning
                    and not stop.is_set()
                    and game.language_enabled
                    and game.outcomes
                    and game.outcomes.changes
                ):
                    return str(game.outcomes.path)

        def finish(job, value):
            if session:
                self.worker = None
                self.game = None
                self.try_demo.configure(state="normal")
                self.state.set("Ready")
                self.review = timeline.snapshot()
                if self.review:
                    self.enable_review(True)
                    self.slider.configure(to=len(self.review) - 1)
                    self.slider.set(len(self.review) - 1)
                    self.scrub(self.slider.get())
                if target and custom:
                    self.remember(target, public, mode, job, timeline)
                if value and mode == "autoplay" and job.state == "Completed":
                    self.submit(
                        "experience",
                        "Analyze gameplay memory",
                        {"model"},
                        lambda j: self.run_ai_module(j, "experience", value),
                    )
            elif mode == "chat":
                reply = (
                    value
                    if job.state == "Completed"
                    else job.state + " · " + job.message
                )
                self.last_answers[key] = reply or "No response"
                if self.read_aloud.get() and value:
                    voice.speak(value)
                self.chat_log[key] = (
                    self.chat_log.get(key, "") + (reply or "") + "\n\n"
                )[-30000:]
                if self.page.get() == "Chat" and key == self.chat_key():
                    self.populate()
            elif mode == "research" and job.state == "Completed" and value:
                if target == self.selected and public == self.game_name.get().strip():
                    if not self.worker:
                        self.resolve_plan()
                    if self.page.get() == "Guide":
                        self.populate()
                self.tell("Guide ready in Game Library")
            elif mode == "lookup" and value:
                self.tell(value)
                self.advice.set(value[:760])
            self.sync()

        job = self.submit(
            mode,
            name,
            resources,
            work,
            finish,
            route if mode == "chat" else ("Controller" if session else "Local worker"),
            mode == "autoplay" and not observe,
        )
        if job and session:
            self.stop = job.stop
            self.worker = job.thread
            self.current_job = job
            self.last_mode = mode
        self.sync()

    def workload(self, mode):
        return {
            "autoplay": ("Autonomous play", {"game"}),
            "step": ("Test step", {"game"}),
            "preview": ("Assist", {"game", "model"}),
            "learn": ("Teach", {"game"}),
            "predict": ("Predict", {"game"}),
            "watch": ("OBS observation", {"game", "model"}),
            "portal": ("Wayland observation", {"game", "model"}),
            "test": ("Frame analysis", {"game", "model"}),
            "development": ("Development review", {"model"}),
            "experience": ("Analyze gameplay memory", {"model"}),
            "team": ("Run AI team", {"model"}),
            "chat": ("Conversation", {"model"}),
            "continuous": ("Continuous training", {"train", "model"}),
            "lookup": ("Local tips", {"model"}),
            "research": ("Game research", {"research", "model"}),
        }[mode]

    def run_ai_module(self, job, module, *args):
        from .jobs import child

        return child(
            job,
            [sys.executable, "-u", "-m", "gamesight." + module, *args],
            Path(__file__).resolve().parent.parent,
            self.tell,
        )

    def stop_run(self):
        if self.worker:
            self.state.set("Stopping…")
            self.current_job.cancel()

    def emergency(self):
        self.jobs.cancel_all()
        self.stop_run()
        self.tell("Emergency stop requested. Releasing inputs.")

    def draw(self, item, live=False):
        cached, rgb = self.timeline.live_rgb
        if live and cached is item and rgb is not None:
            im = Image.fromarray(rgb)
        else:
            im = Image.open(io.BytesIO(item.jpg))
        with im:
            im.thumbnail(
                (
                    min(self.prefs["quality"], max(80, self.view.winfo_width())),
                    max(50, self.view.winfo_height()),
                ),
                Image.Resampling.BILINEAR,
            )
            if live:
                self.overlay(im, item)
            if self.full and self.full.winfo_exists():
                w, h = max(self.full_image.winfo_width(), 300), max(
                    self.full_image.winfo_height(), 200
                )
                scale = min(w / im.width, h / im.height)
                pic = im.resize(
                    (round(im.width * scale), round(im.height * scale)),
                    Image.Resampling.BILINEAR,
                )
                self.full_image.image = ImageTk.PhotoImage(pic)
                self.full_image.configure(image=self.full_image.image)
            photo = getattr(self.view, "image", None)
            if live and photo and (photo.width(), photo.height()) == im.size:
                photo.paste(im)
            else:
                self.view.image = ImageTk.PhotoImage(im)
                self.view.configure(image=self.view.image, text="")
        self.metric.configure(
            text=f"Frame {item.index:,}   ·   {self.timeline.fps:.1f} capture fps"
        )
        if self.page.get() == "Teach":
            self.keyboard(item.keys)
        detail = self.timeline.detail if live else item.detail
        self.info.configure(
            text=detail[:23]
            or f"{item.start - self.timeline.first:.2f}s   ·   {item.changed:.1%} changed"
        )

    def scrub(self, value):
        if self.review:
            self.draw(self.review[min(len(self.review) - 1, int(float(value)))])

    def step(self, offset):
        if self.review:
            self.slider.set(
                max(0, min(len(self.review) - 1, self.slider.get() + offset))
            )

    def update(self):
        if self.closing:
            return
        try:
            self.jobs.drain(self.tell)
            lines = []
            for _ in range(32):
                try:
                    lines.append(str(self.messages.get_nowait())[:2000])
                except queue.Empty:
                    break
            if lines:
                self.log.configure(state="normal")
                self.log.insert("end", "\n".join(lines) + "\n")
                if int(self.log.index("end-1c").split(".")[0]) > 240:
                    self.log.delete("1.0", "end-201l")
                self.log.see("end")
                self.log.configure(state="disabled")
                self.notice.set(lines[-1].splitlines()[0][:116] if lines[-1] else "")
            if self.worker:
                self.update_clock()
                item = self.timeline.latest()
                if item and item is not self.last_drawn and self.view.winfo_ismapped():
                    self.draw(item, True)
                    self.last_drawn = item
            self.pulse()
        finally:
            self.root.after(
                int(1000 / self.prefs["preview_fps"]) if self.worker else 125,
                self.update,
            )

    def close(self):
        if not self.closing:
            self.closing = True
            self.jobs.closing = True
            self.jobs.cancel_all()
            self.close_at = time.monotonic()
        self.jobs.drain(self.tell)
        if any(
            j.resources & {"game", "train", "install", "data", "process"}
            for j in self.jobs.running.values()
        ) or (self.jobs.running and time.monotonic() - self.close_at < 2):
            self.root.after(70, self.close)
        else:
            try:
                self.save_layout()
            finally:
                self.root.destroy()
