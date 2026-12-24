"""Tk front end. All display work happens on the main thread."""

import io
import math
import re
import time
import os
import signal
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from PIL import Image, ImageTk

from . import tips, discussion, research, studio, voice, coach
from .autoplay import Run, task, pop, DEMO_GOAL
from .emergency import monitor
from .controls import PRESETS, SLOTS, Mapping, windows
from .frames import Timeline
from .observe import Stop
from .frontend.options import edit
from .frontend.picker import pick_window

BG, PANEL, CARD, WELL = "#10151e", "#192231", "#273649", "#0b1018"
TEXT, MUTED, MINT, FAINT = "#edf2fa", "#a9bbd3", "#76e1b7", "#7891ab"


def play_seconds(value):
    """Accept a minute count or the existing 30-second demo option."""
    value = value.strip().lower()
    if re.fullmatch(r"[124] hours?", value):
        return int(value[0])*3600
    if value == "30 sec":
        return 30
    match = re.fullmatch(r"([0-9]{1,3})(?:\s*min(?:ute)?s?)?", value)
    if not match or not 1 <= int(match[1]) <= 240:
        raise ValueError("Enter 1 to 240 whole minutes or choose 30 sec.")
    return int(match[1]) * 60


def clock_text(seconds):
    minutes, secs = divmod(max(0, math.ceil(seconds)), 60)
    hours, mins = divmod(minutes, 60)
    return f"{hours:02d}:{mins:02d}:{secs:02d}"


def label(parent, text="", size=11, color=TEXT, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        anchor="w",
        justify="left",
        bg=parent["bg"],
        fg=color,
        font=("Ubuntu", size, "bold" if bold else "normal"),
        **kw,
    )


def button(parent, text, command, bg=CARD, fg=TEXT, **kw):
    return tk.Button(
        parent,
        text=text,
        command=command,
        bg=bg,
        fg=fg,
        activebackground="#b9d8f0",
        activeforeground=BG,
        disabledforeground=FAINT,
        relief="flat",
        bd=0,
        highlightthickness=0,
        font=("Ubuntu", 10, "bold"),
        padx=10,
        pady=9,
        cursor="hand2",
        **kw,
    )


def group(parent, color=None, **kw):
    return tk.Frame(parent, bg=color or parent["bg"], **kw)


def segmented(parent, values, var, changed=None):
    row = group(parent)
    row.pack(fill="x", pady=(5, 9))
    buttons = []

    def choose(value):
        var.set(value)
        for item, v in zip(buttons, values):
            item.configure(
                bg=MINT if v == value else CARD, fg=BG if v == value else TEXT
            )
        if changed:
            changed()

    for n, v in enumerate(values):
        b = button(row, v, lambda v=v: choose(v))
        b.configure(padx=3)
        b.grid(row=0, column=n, sticky="ew", padx=(0 if n == 0 else 2, 0))
        row.grid_columnconfigure(n, weight=1, uniform="cell")
        buttons.append(b)
    choose(var.get())
    return buttons


class Dashboard:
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
        root.geometry("1130x820")
        root.minsize(940, 720)
        root.configure(bg=BG, padx=22, pady=16)
        from .performance import Monitor
        self.metrics = Monitor()
        self.performance_window = None
        self.worker = None
        self.messages = queue.SimpleQueue()
        self.chat_log = {}
        self.last_answers = {}
        self.record=tk.BooleanVar()
        self.practice=tk.BooleanVar()
        self.reflex=tk.BooleanVar()
        self.read_aloud=tk.BooleanVar()
        self.chat_results = queue.SimpleQueue()
        self.route = tk.StringVar(value="Auto")
        self.question = tk.StringVar()
        self.video = tk.StringVar()
        self.research_auto = tk.BooleanVar(value=True)
        self.control_origin="Select a game"
        self.pending_guide=None
        self.plan_name=""
        self.prefer_saved=tk.BooleanVar(value=True)
        self.stop = threading.Event()
        self.timeline = Timeline()
        self.review = []
        self.page = tk.StringVar(value="Play")
        self.objective = tk.StringVar(
            value="Select a window to choose an objective."
        )
        self.allow_mouse = tk.BooleanVar()
        self.background = tk.BooleanVar(value=True)
        self.selected = None
        self.demo = None
        self.mapping = Mapping.preset("WASD")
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
            value="Choose a game, or enter its name under Tips."
        )
        self.last_drawn = None
        self.fps = tk.StringVar(value="60")
        self.observe_goal = tk.StringVar()
        self.state = tk.StringVar(value="Ready")
        self.control = []
        header = group(root)
        header.pack(fill="x", pady=(0, 16))
        label(header, "Game Vision", 21, TEXT, True).pack(side="left")
        label(header, "   /   Qwen2.5-VL 7B   ·   Local", 10, MUTED).pack(
            side="left", pady=(6, 0)
        )
        self.cancel = button(
            header, "■   Stop", self.stop_run, "#983d52", width=10, state="disabled"
        )
        self.cancel.pack(side="right")
        button(header,"Performance",self.performance).pack(side="right",padx=8)
        label(header, size=11, color=MINT, bold=True, textvariable=self.state).pack(
            side="right", padx=18
        )
        layout = group(root)
        layout.pack(fill="both", expand=True)
        right = group(layout, PANEL, width=475, padx=16, pady=16)
        right.pack(side="right", fill="y", padx=(16, 0))
        right.pack_propagate(False)
        left = group(layout)
        left.pack(side="left", fill="both", expand=True)
        monitor = group(left, WELL, height=293)
        monitor.pack(fill="x")
        monitor.pack_propagate(False)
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
        activity = group(left)
        activity.pack(fill="x", pady=(0, 6))
        label(activity, "Activity", 12, TEXT, True).pack(side="left")
        self.try_demo = button(activity, "Open demo game", self.open_demo)
        self.try_demo.pack(side="right")
        button(activity,"History",lambda:studio.studio(self)).pack(side="right",padx=4)
        button(activity,"Voice",lambda:voice.microphone(self)).pack(side="right")
        self.log = ScrolledText(
            left,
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
        self.tabs = segmented(right, ["Play", "Teach", "Guide", "Chat", "Tips", "Screen", "Agents"], self.page)
        self.body = group(right)
        self.body.pack(fill="both", expand=True)
        self.page.trace_add("write", lambda *_: self.populate())
        self.populate()
        self.tell(
            "Choose Select window to pick a game or browser. F8 stops the run."
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F8>", lambda e: self.stop_run())
        root.bind(
            "<Left>",
            lambda e: (
                self.step(-1)
                if e.widget is not self.slider and not isinstance(e.widget, (tk.Entry, ttk.Entry))
                else None
            ),
        )
        root.bind(
            "<Right>",
            lambda e: (
                self.step(1)
                if e.widget is not self.slider and not isinstance(e.widget, (tk.Entry, ttk.Entry))
                else None
            ),
        )
        self.update()

    def performance(self):
        if self.performance_window and self.performance_window.winfo_exists():
            self.performance_window.lift()
            return
        top = self.performance_window = tk.Toplevel(self.root,bg=PANEL,padx=22,pady=18)
        top.title("Game Vision · Performance")
        label(top,"Performance",18,MINT,True).pack(anchor="w")
        output=label(top,"",12,TEXT,width=42)
        output.pack(fill="both",expand=True)
        def refresh():
            output.configure(text=self.metrics.sample(self.timeline,self.state.get(),bool(self.worker)))
            top.after(1000,refresh)
        refresh()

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
            self.background.set(False)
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
            self.game_name.set(self.guide_names.get(target.slug, tips.game_name(target)))
            self.tip_topic.set("auto")
            if target.browser:
                self.tell("Browser selected. Keep the game tab active. A title change stops control.")
        self.allow_mouse.set(False)
        self.background.set(True)
        self.resolve_plan(search=True)
        self.describe()

    def is_demo(self):
        return bool(self.selected and self.demo is not None and self.demo.poll() is None
                    and self.selected.pid==self.demo.pid and self.selected.title=="Beacon Run")

    def resolve_plan(self,search=False):
        target=self.selected
        if not target:
            self.objective.set("Select a window to choose an objective.")
            self.plan_name=""
            self.control_origin="Select a game"
            return
        public=self.game_name.get().strip()
        self.plan_name=public
        guide=research.load(public)
        try:
            if self.is_demo():
                self.mapping=target.load()
                self.objective.set(DEMO_GOAL)
                self.control_origin="Beacon Run"
                return
            self.mapping,goal,self.control_origin=research.plan(target,public,guide,self.prefer_saved.get())
            self.objective.set(goal)
        except (ValueError,KeyError,OSError,TypeError) as exc:
            self.mapping=Mapping.preset("WASD")
            self.control_origin="Unverified WASD preset"
            self.objective.set(research.objective(guide) or "Follow the visible objective.")
            self.tell(f"Could not read controls · {exc}")
        if not public:
            self.tell("Enter the public game name on Guide for game-specific research.")
        elif search and self.research_auto.get() and research.needs_lookup(guide):
            self.root.after_idle(lambda:self.start("research") if self.selected==target and
                                 self.game_name.get().strip()==public and not self.worker else None)

    def describe(self):
        caption = "Game or browser"
        if self.selected:
            caption = self.selected.title
            if len(caption) > 26:
                caption = caption[:25] + "…"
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
        items = [
            f"{k.upper()} {label}"
            for k, label in zip(shown.keys, (*SLOTS, *shown.labels))
            if k
        ]
        note = "   ".join(items) or "Mouse only · enable mouse input below"
        self.summary.configure(text=self.control_origin+" · "+note)
        if self.page.get() == "Play":
            self.tip_note.set(
                ("Tips · " + self.game_name.get())
                if self.game_name.get().strip()
                else "Set a game name under Tips."
            )
        if self.page.get() == "Teach":
            self.build_keys(self.key_panel)
            try:
                count = self.mapping.memory(self.selected).count if self.selected else 0
                self.samples.configure(text=f"{count:,} saved examples")
            except Exception as exc:
                self.samples.configure(text=str(exc))

    def change_mapping(self, layout):
        if self.selected:
            self.selected.save(layout)
        else:
            self.tell("Pick the game window before editing its controls.")
            self.describe()
            return
        self.mapping = layout
        self.control_origin="Saved controls"
        self.prefer_saved.set(True)
        if self.page.get() == "Teach":
            self.discard()
        self.describe()

    def open_demo(self):
        if self.worker:
            return
        self.tabs[0].invoke()
        if self.demo is None or self.demo.poll() is not None:
            self.demo = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("demo.py")), "--control-pipe"],
                stdin=subprocess.PIPE,bufsize=0,
                start_new_session=True,
            )
        self.objective.set(
            DEMO_GOAL
        )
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

        bar = row()
        select = button(bar, "Select window", lambda: pick_window(
            self.root, self.selected, self.choose_window))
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
            label(p,size=9,color=MINT,textvariable=self.objective,wraplength=425).pack(fill="x",pady=(0,4))
            heading("Play timer · enter 1–240 minutes")
            timer_row = row()
            self.timer_entry = ttk.Combobox(
                timer_row, textvariable=self.length, width=12,
                values=("30 sec", "1 min", "2 min", "5 min", "15 min", "30 min",
                        "1 hour", "2 hours", "4 hours", "90 min", "180 min"),
            )
            self.timer_entry.pack(side="left", expand=True, fill="x", ipady=3)
            self.control.append(self.timer_entry)
            label(timer_row, size=13, color=MINT, bold=True, textvariable=self.clock).pack(side="right", padx=(14, 0))
            self.update_clock()
            mouse = tk.Checkbutton(
                p,
                text="Allow mouse movement and left clicks",
                variable=self.allow_mouse,
                command=lambda: self.background.set(False),
                bg=PANEL,
                fg=TEXT,
                selectcolor=WELL,
                activebackground=PANEL,
                activeforeground=MINT,
                font=("Ubuntu", 10),
            )
            mouse.pack(anchor="w", pady=(0, 7))
            self.control.append(mouse)
            bg_keys = tk.Checkbutton(
                p, text="Keep playing in background (keyboard only)",
                variable=self.background, command=lambda: self.allow_mouse.set(False),
                bg=PANEL, fg=TEXT, selectcolor=WELL, activebackground=PANEL,
                activeforeground=MINT, font=("Ubuntu", 10),
            )
            bg_keys.pack(anchor="w")
            self.control.append(bg_keys)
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
        self.refresh_windows(announce=False)

    def populate(self):
        p = self.body
        for w in p.winfo_children():
            w.destroy()
        self.control = []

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

        page = self.page.get()
        if page in ("Play","Teach") and self.selected and self.plan_name!=self.game_name.get().strip():
            self.resolve_plan(search=True)
        if page == "Guide":
            title("Game research")
            field("Public game name", self.game_name)
            field("Expert YouTube video ID · optional", self.video)
            auto = tk.Checkbutton(p, text="Research on selection and during Play",
                variable=self.research_auto, bg=PANEL, fg=TEXT, selectcolor=WELL)
            auto.pack(anchor="w")
            self.control.append(auto)
            command("Research controls, objectives and expert play", "research", True)
            guide = research.load(self.game_name.get())
            notes = ScrolledText(p, height=12, width=38, bg=WELL, fg=TEXT, wrap="word", padx=8,pady=6)
            notes.pack(fill="both",expand=True)
            for key in ("goal","progression","controls","tactics","comparison","skills","frames","videos","sources"):
                if key in guide:
                    value = guide[key]
                    notes.insert("end",key.title()+" · "+("\n".join(value) if isinstance(value,list) else str(value))+"\n\n")
            if not guide:
                notes.insert("end","Choose a game on Play. Steam names are detected locally. Enter a public name for other windows.")
            notes.configure(state="disabled")
            displayed_name = self.game_name.get()
            def review_keys():
                if displayed_name != self.game_name.get():
                    self.tell("Name changed. Research the new title before applying suggestions.")
                    return
                current = research.load(self.game_name.get())
                if not self.selected or not current:
                    self.tell("Select a window and research its game first.")
                    return
                if current.get("keys"):
                    layout = Mapping(tuple(current["keys"]),tuple(current["labels"]),self.mapping.profile)
                    def save(layout):
                        self.page.set("Play")
                        self.change_mapping(layout)
                    edit(self.root,self.selected,layout,save)
                else:
                    self.tell("No supported web keys. Play shows the active layout.")
            review=button(p,"Review web keybinds",review_keys)
            review.pack(fill="x",pady=2)
            self.control.append(review)
            saved=tk.Checkbutton(p,text="Prefer my saved bindings over automatic controls",
                variable=self.prefer_saved,command=self.resolve_plan,bg=PANEL,fg=TEXT,selectcolor=WELL)
            saved.pack(anchor="w")
            self.control.append(saved)
            helptext("Sends public game name or video ID to Steam, Wikipedia and YouTube. Verify the title, player and controls. Notes are saved locally.")
        elif page == "Chat":
            title("Ask the team")
            helptext("Auto and All agents use local models. Selecting Claude sends your question, recent chat and game notes to Anthropic. Sign in with claude auth login.")
            chooser=ttk.Combobox(p,values=discussion.OPTIONS,textvariable=self.route,state="readonly")
            chooser.pack(fill="x")
            self.control.append(chooser)
            transcript=ScrolledText(p,height=13,width=38,bg=WELL,fg=TEXT,wrap="word",padx=8,pady=8)
            transcript.pack(fill="both",expand=True,pady=6)
            transcript.insert("end",self.chat_log.get(self.chat_key(),""))
            transcript.see("end")
            transcript.configure(state="disabled")
            field("Ask a question or explain your plan",self.question)
            self.control[-1].bind("<Return>",lambda _:self.start("chat"))
            command("Send", "chat", True)
        elif page == "Agents":
            title("Local AI Team")
            helptext("Chat also includes Navigator, Researcher, Trainer, Critic and Performance. Specialists share local models.")
            for name, role in (
                ("Game Vision OSS", "Coordinator"),
                ("Qwen Vision", "Gameplay"),
                ("DeepSeek R1", "Strategy"),
                ("Qwen Coder", "Programming"),
                ("Local developer", "Development"),
                ("Local reviewer", "Review and testing"),
            ):
                label(p, name, 11, MINT, True).pack(fill="x")
                label(p, role, 9, MUTED).pack(fill="x", pady=(0, 5))

            toggle = tk.Checkbutton(
                p, text="Learn during manual control and after Play",
                variable=self.auto_learning,
                bg=PANEL, fg=TEXT, selectcolor=WELL,
                activebackground=PANEL
            )
            toggle.pack(anchor="w", pady=5)
            self.control.append(toggle)

            command("Analyze gameplay memory", "experience", True)
            command("Run AI team", "team")
            command("Start continuous training", "continuous")
            command("Development review", "development")
            helptext(
                "Steam Offline Mode required. Enter a single-player world manually. "
                "F8 stops the rotation. Games stay open to protect unsaved progress."
            )
        elif page == "Screen":
            title("Watch any game")
            helptext(
                "Choose your screen in OBS, then switch to the game. Qwen describes changes between recent frames. This mode sends no controls."
            )
            label(p, "Play and OBS capture target  ·  fps", 10, TEXT, True).pack(fill="x", pady=(8, 0))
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
        self.messages.put(text)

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
        return (self.selected.slug if self.selected else "", self.game_name.get().strip().casefold())

    def start(self, mode):
        if self.worker:
            return
        custom = {
            "autoplay": "play",
            "step": "step",
            "preview": "preview",
            "learn": "teach",
            "predict": "predict",
        }.get(mode)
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
                self.timer_entry.focus_set()
                self.timer_entry.selection_range(0, "end")
                return
        public = self.game_name.get().strip()
        if custom:
            self.resolve_plan()
            self.describe()
        if mode=="research" and public:
            self.pending_guide=(self.selected,public)
        video = self.video.get().strip()
        live_study = self.research_auto.get() and mode == "autoplay" and bool(public)
        route, question, key = self.route.get(), self.question.get().strip(), self.chat_key()
        history = self.chat_log.get(key,"")
        if mode == "chat":
            if not question:
                return
            self.question.set("")
            self.chat_log[key] = history + "You · " + question + "\n\n"
            self.populate()
        if mode == "research" and not public:
            self.tell("Enter a public game name on Guide.")
            return
        if mode not in ("lookup","chat","research"):
            self.discard()
        self.stop = threading.Event()
        self.try_demo.configure(state="disabled")
        self.state.set(
            {
                "autoplay": "Playing · F8 stops",
                "step": "Testing right step · F8 cancels",
                "preview": "Previewing",
                "learn": "Teaching",
                "predict": "Predicting",
                "test": "Testing",
                "watch": "Watching",
                "portal": "Wayland observation",
                "lookup": "Looking up tips",
                "chat": "Consulting team",
                "research": "Researching game",
                "experience": "Learning",
                "team": "AI collaboration",
                "development": "Development review",
                "continuous": "Continuous training · F8 stops",
            }[mode]
        )
        for widget in self.tabs + self.control:
            widget.configure(state="disabled")
        self.cancel.configure(state="normal")
        fps = int(self.fps.get())
        goal = self.observe_goal.get()[:300]
        public = self.game_name.get().strip()
        topic = self.tip_topic.get()
        auto_tips = self.auto_tips.get()
        background = self.background.get()
        auto_learning = self.auto_learning.get()
        demo = bool(custom in ("play","preview") and self.demo is not None
                    and self.demo.poll() is None and self.selected.pid==self.demo.pid
                    and self.selected.title=="Beacon Run" and self.objective.get()==DEMO_GOAL)
        if demo:
            auto_tips=False
        if custom in ("play","preview"):
            self.tell(self.control_origin+" · "+research.describe(self.mapping.playable(self.selected)))
            self.tell("AI objective · "+self.objective.get())
        if mode == "autoplay" and auto_tips and not public:
            self.tell(
                "Set a game name under Tips to enable DeepSeek advice."
            )

        args = (
            self.selected,
            self.mapping,
            custom,
            self.objective.get(),
            seconds,
            self.allow_mouse.get(),
            self.tell,
            self.stop,
            self.timeline,
        )

        record,practice,reflex=self.record.get(),self.practice.get(),self.reflex.get()
        guide = research.load(public)
        lesson = " ".join(guide.get(k,"") for k in ("progression","tactics","comparison"))
        lesson=" ".join([*guide.get("skills",[])[:2],lesson])
        context = f"{public} · {args[3]} · {self.mapping.keys} {self.mapping.labels} · {lesson}"
        if mode=="chat" and self.selected:
            context += " Recent sessions (estimated): "+str([r[4:] for r in coach.history(self.selected.slug)[:3]])
            context += str(guide.get("sources",[])[:4])[:280]
            context += self.metrics.sample(self.timeline,self.state.get(),False)
        def run():
            try:
                if mode == "research":
                    pending = task(research.study, public, video, self.stop, self.tell)
                    while pending.empty():
                        if self.stop.wait(.1):
                            return
                    result = pop(pending)
                    if result and not self.stop.is_set():
                        self.tell("Guide ready · Play will use the researched objective and resolved controls.")
                elif mode == "chat":
                    pending = task(discussion.answer,route,question,history,context,self.stop,self.tell)
                    while pending.empty():
                        if self.stop.wait(.1):
                            return
                    response = pop(pending)
                    self.chat_results.put((key,response or "Stopped."))
                elif mode == "continuous":
                    # The child reserves F8 before the first Steam launch.
                    self.run_ai_module(mode)
                elif mode == "portal":
                    from .portal import watch
                    watch(self.stop,self.timeline,self.tell,goal)
                elif mode in ("test", "watch"):
                    self.session(mode, goal, self.tell, self.stop, self.timeline, fps)
                else:
                    with monitor(self.stop, self.tell):
                        if custom:
                            game = Run(*args, game=public if auto_tips else "", topic=topic,
                                       background=background)
                            if custom in ("play","preview"):
                                game.prompt_goal = (public + " · " if public else "") + args[3]
                                game.guide_notes = research.play_notes(guide)
                                game.record,game.practice,game.reflex=record,practice,reflex
                            game.capture_fps=fps
                            game.learn_manual=auto_learning
                            game.demo_controller=demo
                            if live_study and not demo:
                                game.research_request = (public, video)
                            if demo and background:
                                game.demo_pipe=self.demo.stdin
                            game.run()
                            if (not demo and mode == "autoplay" and auto_learning and not self.stop.is_set()
                                    and game.outcomes and game.outcomes.changes):
                                self.run_ai_module("experience", str(game.outcomes.path))
                        elif mode in ("experience", "team", "development"):
                            self.run_ai_module(mode)
                        elif mode == "lookup":
                            self.tell("DeepSeek is generating local game tips…")
                            result = task(tips.search, public,
                                          "general" if topic == "auto" else topic, self.stop)
                            while result.empty() and not self.stop.wait(0.05):
                                pass
                            if not self.stop.is_set():
                                tip = pop(result)
                                self.tell(tip.message() if tip else "No local tip available.")
            except Stop as exc:
                self.tell(str(exc))
            except Exception as exc:
                self.tell(f"Stopped · {type(exc).__name__} · {str(exc)[:170]}")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def run_ai_module(self, module, *args):
        if self.stop.is_set():
            return
        project = Path(__file__).resolve().parent.parent
        self.tell("Starting local agent task: " + module)

        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "gamesight." + module, *args],
            cwd=project,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True
        )

        def read_output():
            for line in process.stdout:
                self.tell(line.rstrip())

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()

        try:
            while process.poll() is None:
                if self.stop.wait(0.05):
                    self.tell("Stopping agent task...")
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        break
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        process.wait()
                    break
            reader.join(timeout=2)
            self.tell("Agent task exit code: " + str(process.returncode))
        finally:
            process.stdout.close()

    def stop_run(self):
        if self.worker:
            self.state.set("Stopping…")
            self.stop.set()

    def draw(self, item, live=False):
        cached,rgb=self.timeline.live_rgb
        if live and cached is item and rgb is not None:
            im=Image.fromarray(rgb)
        else:
            im=Image.open(io.BytesIO(item.jpg))
        with im:
            im.thumbnail((max(80,self.view.winfo_width()),max(50,self.view.winfo_height())),
                         Image.Resampling.BILINEAR)
            photo=getattr(self.view,"image",None)
            if live and photo and (photo.width(),photo.height())==im.size:
                photo.paste(im)
            else:
                self.view.image=ImageTk.PhotoImage(im)
                self.view.configure(image=self.view.image,text="")
        self.metric.configure(
            text=f"Frame {item.index:,}   ·   {self.timeline.fps:.1f} capture fps"
        )
        if self.page.get() == "Teach":
            self.keyboard(item.keys)
        detail = self.timeline.detail if live else item.detail
        self.info.configure(
            text=detail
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
        while not self.chat_results.empty():
            key, reply = self.chat_results.get()
            self.last_answers[key]=reply
            if self.read_aloud.get():
                voice.speak(reply)
            self.chat_log[key] = (self.chat_log.get(key,"")+reply+"\n\n")[-30000:]
            if self.page.get()=="Chat" and not self.worker:
                self.populate()
        while not self.messages.empty():
            line = self.messages.get()
            self.log.configure(state="normal")
            self.log.insert("end", line + "\n")
            if int(self.log.index("end-1c").split(".")[0]) > 180:
                self.log.delete("1.0", "21.0")
            self.log.see("end")
            self.log.configure(state="disabled")
        if self.worker:
            if self.page.get() == "Play":
                self.update_clock()
            item = self.timeline.latest()
            if item and item is not self.last_drawn:
                self.draw(item, True)
                self.last_drawn=item
            if not self.worker.is_alive():
                self.worker = None
                if self.pending_guide:
                    if self.pending_guide==(self.selected,self.game_name.get().strip()):
                        self.resolve_plan()
                    self.pending_guide=None
                self.try_demo.configure(state="normal")
                for w in self.tabs:
                    w.configure(state="normal")
                self.populate()
                self.cancel.configure(state="disabled")
                self.state.set("Ready")
                self.review = self.timeline.snapshot()
                if self.review:
                    self.enable_review(True)
                    self.slider.configure(to=len(self.review) - 1)
                    self.slider.set(len(self.review) - 1)
                    self.scrub(self.slider.get())
        self.root.after(5 if self.worker else 80, self.update)

    def close(self):
        self.stop.set()
        if self.worker and self.worker.is_alive():
            self.root.after(80, self.close)
        else:
            self.root.destroy()
