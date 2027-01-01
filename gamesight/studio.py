"""Local training history, skill search and session replay."""

import io
import time
import tkinter as tk
from tkinter.scrolledtext import ScrolledText
from PIL import Image, ImageTk
from . import coach, research


def studio(app):
    from .ui import PANEL, BG, WELL, TEXT, MINT, MUTED, label, button, group

    top = tk.Toplevel(app.root, bg=PANEL, padx=18, pady=15)
    top.title("Game Vision · Training history")
    top.geometry("920x690")
    name = app.game_name.get()
    target = app.selected
    label(
        top,
        name or (target.title if target else "Select a game on Play"),
        17,
        MINT,
        True,
    ).pack(fill="x")
    label(top, app.objective.get(), 10, TEXT, wraplength=840).pack(fill="x")
    options = group(top)
    options.pack(fill="x")
    for text, var in [
        ("Record local replays", app.record),
        ("Marker reflexes", app.reflex),
        ("Read chat replies", app.read_aloud),
        ("Practice loop", app.practice),
    ]:
        tk.Checkbutton(
            options,
            text=text,
            variable=var,
            bg=PANEL,
            fg=TEXT,
            selectcolor=WELL,
            activebackground=PANEL,
        ).pack(side="left")
    label(
        top,
        "Settings apply next run. Practice adapts actions within the Play timer. Recording retains up to 1,800 sampled frames across games.",
        9,
        MUTED,
        wraplength=830,
    ).pack(fill="x", pady=5)
    rows = []
    panel = group(top)
    panel.pack(fill="both", expand=True)
    left = group(panel)
    left.pack(side="left", fill="y", padx=(0, 12))
    right = group(panel)
    right.pack(side="left", expand=True, fill="both")
    label(left, "Estimated progress per rated action", 11, TEXT, True).pack()
    plot = tk.Canvas(left, width=330, height=100, bg=WELL, highlightthickness=0)
    plot.pack(fill="x", pady=6)
    listing = tk.Listbox(
        left,
        width=40,
        height=9,
        bg=WELL,
        fg=TEXT,
        selectbackground=MINT,
        selectforeground=BG,
        exportselection=False,
    )
    listing.pack(fill="x")
    summary = label(left, "No Play sessions recorded yet.", 10, MUTED, wraplength=320)
    summary.pack(fill="x", pady=6)
    search = tk.StringVar()
    label(left, "Search suggested skills and strategies", 11, TEXT, True).pack(fill="x")
    tk.Entry(left, textvariable=search, bg=WELL, fg=TEXT, insertbackground=MINT).pack(
        fill="x"
    )
    results = ScrolledText(left, height=6, width=36, wrap="word", bg=WELL, fg=TEXT)
    results.pack(fill="both", expand=True)
    guide = research.load(name)
    skills = (
        [guide.get(k, "") for k in ("progression", "tactics", "comparison")]
        + list(guide.get("skills", []))
        + [r[8] for r in rows]
    )

    def filter_skills(*_):
        results.delete("1.0", "end")
        results.insert(
            "end",
            "\n\n".join(
                dict.fromkeys(
                    s for s in skills if s and search.get().lower() in s.lower()
                )
            ),
        )

    search.trace_add("write", filter_skills)
    filter_skills()
    picture = tk.Label(
        right, bg=WELL, fg=MUTED, text="Enable recording before Play to save a replay."
    )
    picture.pack(fill="both", expand=True)
    detail = label(right, "", 10, TEXT, wraplength=450)
    detail.pack(fill="x")
    frames = []

    def draw(value):
        if not frames:
            return
        step, event, note, jpg = frames[int(value)]
        im = Image.open(io.BytesIO(jpg))
        im.thumbnail((470, 285))
        picture.image = ImageTk.PhotoImage(im)
        picture.configure(image=picture.image)
        detail.configure(text=f"Action {step} · {event} · {note}")

    slider = tk.Scale(
        right,
        orient="horizontal",
        command=draw,
        bg=PANEL,
        fg=TEXT,
        highlightthickness=0,
    )
    slider.pack(fill="x")

    def select(*_):
        if not listing.curselection():
            return
        row = rows[listing.curselection()[0]]
        summary.configure(text=f"{row[3]} · Reward {row[7]:g}\n{row[2]}\n{row[8]}")

        def ready(job, result):
            if (
                not top.winfo_exists()
                or not listing.curselection()
                or rows[listing.curselection()[0]] != row
                or result is None
            ):
                return
            frames[:] = result
            slider.configure(to=max(0, len(frames) - 1))
            slider.set(0)
            draw(0)

        frames.clear()
        app.submit(
            "replay-" + str(row[0]),
            "Read replay",
            set(),
            lambda j: coach.replay(row[0]),
            ready,
        )
        picture.configure(image="")
        detail.configure(text="")
        slider.configure(to=max(0, len(frames) - 1))
        slider.set(0)
        draw(0)

    def mistake():
        for i in range(1, len(frames) + 1):
            j = (slider.get() + i) % len(frames)
            if frames[j][1] in ("blocked", "damage", "death"):
                slider.set(j)
                return
        detail.configure(text="No recorded setbacks in this session.")

    button(right, "Next setback", mistake).pack(fill="x")
    listing.bind("<<ListboxSelect>>", select)

    def loaded(job, result):
        if not top.winfo_exists() or not result:
            return
        rows[:] = result
        skills.extend(r[8] for r in rows)
        filter_skills()
        for i, row in enumerate(reversed(rows[:16])):
            good, bad = row[5:7]
            x = 6 + i * 20
            if good + bad:
                plot.create_rectangle(
                    x, 90 - 80 * good / (good + bad), x + 14, 92, fill=MINT, outline=""
                )
        for row in rows:
            listing.insert(
                "end",
                time.strftime("%b %d  %H:%M", time.localtime(row[1]))
                + f"    {row[4]} actions   +{row[5]} / −{row[6]}",
            )
        listing.selection_set(0)
        select()

    if target:
        app.submit(
            "studio-history",
            "Read session history",
            set(),
            lambda j: coach.history(target.slug),
            loaded,
        )
    return top
