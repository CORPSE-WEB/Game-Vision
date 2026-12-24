"""Select a visible X11 client. Browser tabs are represented by the active title."""

import tkinter as tk
from tkinter import ttk

from ..controls import windows


def matching_windows(targets, query="", browsers_only=False):
    query = query.strip().casefold()
    return sorted(
        (
            t
            for t in targets
            if (not browsers_only or t.browser)
            and query in f"{t.title} {t.application} {t.kind} {t.xid:#x}".casefold()
        ),
        key=lambda t: (
            not t.browser,
            t.application.casefold(),
            t.title.casefold(),
            t.xid,
        ),
    )


def pick_window(parent, selected, apply):
    from ..ui import BG, CARD, MINT, MUTED, PANEL, TEXT, WELL, button, group, label

    dialog = tk.Toplevel(parent, bg=PANEL, padx=18, pady=16)
    dialog.title("Select window")
    dialog.transient(parent)
    dialog.geometry("750x465")
    dialog.minsize(600, 390)
    dialog.grab_set()
    label(dialog, "Select window", 16, TEXT, True).pack(fill="x")
    label(
        dialog,
        "For a browser game, keep its tab active in a separate window.",
        10,
        MUTED,
    ).pack(fill="x", pady=(3, 12))

    query = tk.StringVar(dialog)
    browsers = tk.BooleanVar(dialog)
    status = tk.StringVar(dialog)
    targets = []
    visible = {}
    toolbar = group(dialog)
    toolbar.pack(fill="x", pady=(0, 10))
    label(toolbar, "Search", 10, TEXT, True).pack(side="left", padx=(0, 9))
    search = tk.Entry(
        toolbar,
        textvariable=query,
        bg=WELL,
        fg=TEXT,
        insertbackground=MINT,
        relief="flat",
        bd=8,
        width=16,
    )
    search.pack(side="left", fill="x", expand=True)
    tk.Checkbutton(
        toolbar,
        text="Browsers only",
        variable=browsers,
        bg=PANEL,
        fg=TEXT,
        selectcolor=WELL,
        activebackground=PANEL,
        activeforeground=MINT,
        font=("Ubuntu", 10),
    ).pack(side="left", padx=10)
    footer = group(dialog)
    footer.pack(side="bottom", fill="x", pady=(12, 0))
    label(footer, size=9, color=MUTED, textvariable=status, wraplength=330).pack(
        side="left"
    )

    table = group(dialog)
    table.pack(fill="both", expand=True)
    style = ttk.Style(dialog)
    style.configure(
        "Windows.Treeview",
        background=WELL,
        fieldbackground=WELL,
        foreground=TEXT,
        rowheight=30,
        borderwidth=0,
    )
    style.map(
        "Windows.Treeview",
        background=[("selected", MINT)],
        foreground=[("selected", BG)],
    )
    style.configure(
        "Windows.Treeview.Heading",
        background=CARD,
        foreground=TEXT,
        font=("Ubuntu", 10, "bold"),
        padding=5,
    )
    tree = ttk.Treeview(
        table,
        columns=("title", "app", "id"),
        show="headings",
        selectmode="browse",
        style="Windows.Treeview",
    )
    for key, title, width in (
        ("title", "Window title", 370),
        ("app", "Application", 165),
        ("id", "Window ID", 105),
    ):
        tree.heading(key, text=title, anchor="w")
        tree.column(key, width=width, minwidth=80, stretch=key == "title", anchor="w")
    scroll = ttk.Scrollbar(table, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)

    def current():
        selection = tree.selection()
        return visible.get(selection[0]) if selection else None

    def render(*_):
        previous = current() or selected
        tree.delete(*tree.get_children())
        visible.clear()
        for target in matching_windows(targets, query.get(), browsers.get()):
            xid = f"{target.xid:#x}"
            visible[xid] = target
            tree.insert(
                "", "end", iid=xid, values=(target.title, target.application, xid)
            )
            if target.same_selection(previous):
                tree.selection_set(xid)
                tree.see(xid)
        select.configure(state="normal" if current() else "disabled")
        if not targets:
            status.set(
                "No visible X11 or XWayland windows. Check the display and refresh."
            )
        elif not visible:
            status.set("No matches. Check the active tab or clear the filter.")
        else:
            status.set(
                f"{len(visible)} window{'s' if len(visible) != 1 else ''} available"
            )

    def refresh():
        try:
            targets[:] = windows()
        except Exception as exc:
            targets.clear()
            render()
            status.set(f"Window list unavailable · {str(exc)[:90]}")
            return
        render()

    def accept(event=None):
        target = current()
        if target is None:
            return
        # The user may have switched tabs or the window ID may have been reused.
        refresh()
        if not any(target.same_selection(t) for t in targets):
            status.set("Window or browser tab changed. Select it again.")
            return
        dialog.destroy()
        apply(target)

    button(toolbar, "Refresh", refresh).pack(side="right")
    select = button(footer, "Select window", accept, MINT, BG, state="disabled")
    select.pack(side="right")
    button(footer, "Cancel", dialog.destroy).pack(side="right", padx=7)
    tree.bind(
        "<<TreeviewSelect>>",
        lambda _: select.configure(state="normal" if current() else "disabled"),
    )
    tree.bind("<Double-1>", lambda e: accept() if tree.identify_row(e.y) else None)
    tree.bind("<Return>", accept)
    dialog.bind("<Escape>", lambda _: dialog.destroy())
    dialog.bind("<F5>", lambda _: refresh())
    query.trace_add("write", render)
    browsers.trace_add("write", render)
    refresh()
    search.focus_set()
