"""Reusable Tk controls and time formatting."""

import math
import re
import tkinter as tk

BG, PANEL, CARD, WELL = "#10151e", "#192231", "#273649", "#0b1018"
TEXT, MUTED, MINT, FAINT = "#edf2fa", "#a9bbd3", "#76e1b7", "#7891ab"


def play_seconds(value):
    """Accept a minute count or the existing 30-second demo option."""
    value = value.strip().lower()
    if re.fullmatch(r"[124] hours?", value):
        return int(value[0]) * 3600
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
