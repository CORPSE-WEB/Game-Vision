"""Editor for per-game control bindings. Only fixed key choices are offered."""

import tkinter as tk
from tkinter import ttk

from ..controls import KEYS, PRESETS, SLOTS, Mapping


def edit(root, target, current, apply):
    from ..ui import BG, MINT, MUTED, PANEL, TEXT, WELL, button, group, label

    top = tk.Toplevel(root, bg=PANEL, padx=20, pady=16)
    top.title("Game controls")
    top.transient(root)
    top.resizable(False, False)
    top.grab_set()
    label(top, "Game controls", 17, TEXT, True).pack(fill="x")
    label(
        top,
        target.title[:48] if target else "Defaults for your next selection",
        10,
        MUTED,
    ).pack(fill="x", pady=4)
    grid = group(top)
    grid.pack(fill="x")
    keyvars = [tk.StringVar(value=k) for k in current.keys]
    labels = [tk.StringVar(value=n) for n in current.labels]
    name = tk.StringVar(value=current.profile)

    def entry(var):
        return tk.Entry(
            grid,
            textvariable=var,
            relief="flat",
            font=("Ubuntu", 10),
            bg=WELL,
            fg=TEXT,
            insertbackground=TEXT,
            bd=5,
            width=24,
        )

    def preset(event):
        layout = Mapping.preset(event.widget.get())
        for var, value in zip(keyvars + labels, layout.keys + layout.labels):
            var.set(value)

    label(grid, "Start from a preset", 10, MUTED).grid(
        row=0, column=0, sticky="w", pady=7
    )
    choice = ttk.Combobox(grid, values=list(PRESETS), state="readonly", width=13)
    choice.set(current.summary)
    choice.grid(row=0, column=1, padx=(12, 0), sticky="ew")
    choice.bind("<<ComboboxSelected>>", preset)
    for i, var in enumerate(keyvars):
        what = label(grid, SLOTS[i].title(), 11) if i < 4 else entry(labels[i - 4])
        what.grid(row=i + 1, column=0, sticky="ew", pady=3)
        ttk.Combobox(
            grid, textvariable=var, values=KEYS, state="readonly", width=13, height=11
        ).grid(row=i + 1, column=1, padx=(12, 0), sticky="ew", pady=3)
    label(grid, "Profile name (optional)", 10, MUTED).grid(
        row=9, column=0, sticky="w", pady=6
    )
    entry(name).grid(row=10, column=0, columnspan=2, sticky="ew")
    label(
        top,
        "Blank keys are off. Rename the four actions to match the game. Use a different profile name to keep separate lessons for shared launchers.",
        10,
        MUTED,
        wraplength=332,
    ).pack(fill="x", pady=9)
    error = label(top, "", 10, "#ff939d", wraplength=332)
    error.pack(fill="x")

    def save():
        try:
            layout = Mapping(
                tuple(x.get() for x in keyvars),
                tuple(x.get().strip() for x in labels),
                name.get().strip(),
            )
            apply(layout)
        except (ValueError, OSError) as exc:
            error.configure(text=str(exc))
            return
        top.destroy()

    button(top, "Save controls", save, MINT, BG).pack(fill="x", pady=(5, 0))
    top.bind("<Escape>", lambda e: top.destroy())
