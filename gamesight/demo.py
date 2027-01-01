"""Beacon Run, a standalone keyboard game for trying out a controller."""

import json
import math
import sys
import os
import time
import tkinter as tk


class BeaconRun:
    def __init__(self, root):
        root.title("Beacon Run")
        root.resizable(False, False)
        self.screen = c = tk.Canvas(
            root, width=856, height=500, bg="#0b1125", highlightthickness=0
        )
        c.pack()
        c.create_rectangle(0, 0, 856, 65, fill="#161f39", outline="")
        self.text(26, 33, "BEACON RUN", 18, "#e3efff", "w")
        self.score = self.text(828, 33, "SCORE   0", 16, "#ffcf4c", "e")
        for x in range(27, 830, 32):
            c.create_line(x, 86, x, 444, fill="#172341")
        for y in range(86, 445, 32):
            c.create_line(27, y, 828, y, fill="#172341")
        c.create_rectangle(26, 85, 830, 445, outline="#34466d", width=2)
        self.text(
            428,
            472,
            "W A S D   /   ARROW KEYS        •        COLLECT THE GOLD BEACONS",
            11,
            "#b4c7e5",
        )
        self.x, self.y = 190.0, 265.0
        self.count = 0
        self.targets = [
            (667, 265),
            (667, 152),
            (324, 152),
            (195, 365),
            (630, 355),
            (192, 265),
        ]
        self.held = set()
        self.remote = {}
        self.pad = None
        self.aim = [428, 265]
        self.radius = 9
        self.buffer = b""
        self.last = time.monotonic()
        self.phase = 0.0
        root.bind("<KeyPress>", lambda e: self.held.add(e.keysym.lower()))
        root.bind("<KeyRelease>", lambda e: self.held.discard(e.keysym.lower()))
        root.bind("<FocusOut>", lambda e: self.held.clear())
        self.draw()

    def text(self, x, y, label, size, color, anchor="center", tag="fixed"):
        return self.screen.create_text(
            x,
            y,
            text=label,
            font=("Ubuntu", size, "bold"),
            anchor=anchor,
            fill=color,
            tags=tag,
        )

    def receive(self, stream, mask):
        data = os.read(stream.fileno(), 1024)
        if not data:
            self.remote.clear()
            self.pad = None
            self.screen.tk.deletefilehandler(stream)
            return
        self.buffer += data
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            if line.startswith(b"@"):
                from gamesight.devices import Action, Stop

                self.pad = None
                try:
                    event = json.loads(line[1:])
                    if event:
                        now = time.monotonic()
                        until = event.pop("until")
                        if now < until <= now + 0.3:
                            a = Action(**event)
                            self.pad = (a, until)
                            if a.pointer in (
                                "click",
                                "right_click",
                                "middle_click",
                                "aim",
                            ):
                                self.aim = [8.56 * a.x, 5 * a.y]
                            if a.pointer.startswith("scroll_"):
                                self.radius = max(
                                    5,
                                    min(
                                        20,
                                        self.radius
                                        + (1 if a.pointer == "scroll_up" else -1),
                                    ),
                                )
                except (KeyError, TypeError, ValueError, AttributeError, Stop):
                    pass
                continue
            key = line[1:].decode("ascii", "ignore").lower()
            if key not in ("a", "s", "d", "w", "up", "down", "left", "right"):
                continue
            if line.startswith(b"+"):
                self.remote[key] = time.monotonic() + 0.75
            else:
                self.remote.pop(key, None)

    def draw(self):
        now = time.monotonic()
        dt = min(now - self.last, 0.08)
        self.last = now
        self.phase += dt * 4

        active = self.held | {key for key, end in self.remote.items() if now < end}

        def down(*keys):
            return int(bool(set(keys) & active))

        if self.pad and self.pad[1] <= now:
            self.pad = None
        if self.pad:
            a = self.pad[0]
            active.update(k.lower() for k in a.keys)
            active.update(set(a.buttons) & {"up", "down", "left", "right"})
        dx = down("d", "right") - down("a", "left")
        dy = down("s", "down") - down("w", "up")
        speed = 210
        if self.pad:
            lx, ly, rx, ry = a.sticks
            dx += lx
            dy += ly
            speed *= 1 + 0.6 * (a.triggers[1] - a.triggers[0])
            self.aim[0] = min(
                852,
                max(
                    4,
                    self.aim[0]
                    + dt
                    * 250
                    * (rx + (a.pointer == "look_right") - (a.pointer == "look_left")),
                ),
            )
            self.aim[1] = min(
                496,
                max(
                    4,
                    self.aim[1]
                    + dt
                    * 250
                    * (ry + (a.pointer == "look_down") - (a.pointer == "look_up")),
                ),
            )
            if a.pointer in ("click", "right_click") or "a" in a.buttons:
                sign = -1 if a.pointer == "right_click" else 1
                dx += sign * (self.aim[0] - self.x) / 30
                dy += sign * (self.aim[1] - self.y) / 30
            if a.pointer == "middle_click" or "b" in a.buttons:
                dx = dy = 0
        amount = dt * speed / max(1, math.hypot(dx, dy))
        self.x = max(56, min(800, self.x + dx * amount))
        self.y = max(117, min(413, self.y + dy * amount))
        c = self.screen
        tx, ty = self.targets[self.count % len(self.targets)]
        if math.hypot(tx - self.x, ty - self.y) < 40:
            self.count += 1
            c.itemconfigure(self.score, text=f"SCORE   {self.count}")
            tx, ty = self.targets[self.count % len(self.targets)]
        c.delete("moving")

        def ring(x, y, r, color, width=2):
            c.create_oval(
                x - r, y - r, x + r, y + r, outline=color, width=width, tags="moving"
            )

        def diamond(x, y, r, fill, edge):
            c.create_polygon(
                x,
                y - r,
                x + r,
                y,
                x,
                y + r,
                x - r,
                y,
                fill=fill,
                outline=edge,
                width=2,
                tags="moving",
            )

        if self.pad:
            ring(*self.aim, self.radius, "#ffffff")
        ring(tx, ty, 34 + math.sin(self.phase) * 3, "#745020")
        ring(tx, ty, 27, "#d28c23")
        diamond(tx, ty, 20, "#ffbd20", "#ffe582")
        diamond(tx, ty, 8, "#fff1aa", "#ffdc61")
        self.text(tx, ty - 51, "BEACON", 10, "#ffcf4c", tag="moving")
        x, y = self.x, self.y
        ring(x, y, 30, "#1e4775")
        ring(x, y, 23, "#6ec9ff", 3)
        c.create_oval(
            x - 17, y - 17, x + 17, y + 17, fill="#2789ff", outline="", tags="moving"
        )
        ring(x, y, 6, "#e1f6ff", 4)
        self.text(x, y - 44, "PLAYER", 10, "#7ccaff", tag="moving")
        c.after(16, self.draw)


if __name__ == "__main__":
    root = tk.Tk(className="BeaconRun")
    game = BeaconRun(root)
    if "--control-pipe" in sys.argv:
        root.tk.createfilehandler(sys.stdin, tk.READABLE, game.receive)
    root.mainloop()
