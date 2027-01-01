#!/home/jace/local-ai-agent/venv/bin/python
"""Measure Beacon Run player displacement from pixels, independent of action counts.

Default uses the actual Tk game and X11 driver. --headless runs the same game
callbacks with a software canvas and SDL's event queue. It cannot test X11.
"""

import os
import argparse
import ctypes
import json
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image, ImageDraw

from gamesight import demo
from gamesight.autoplay import Decision, Run
from gamesight.controls import GameWindow, Mapping, Target, windows
from gamesight.emergency import monitor
from gamesight.frames import Timeline
from gamesight.storage import exclusive


def position(frame):
    # Select only the solid blue player body. Exclude text, rings and the beacon.
    mask = cv2.inRange(frame, (246, 130, 30), (255, 146, 50))
    y, x = np.nonzero(mask)
    if not 500 <= len(x) <= 1300 or np.ptp(x) > 40 or np.ptp(y) > 40:
        raise RuntimeError("Cannot identify the blue player unambiguously.")
    return np.array([x.mean(), y.mean()])


class SoftwareCanvas:
    """Small offscreen adapter for the canvas primitives used by Beacon Run."""

    def __init__(self, root, width, height, bg, **kwargs):
        self.image = Image.new("RGB", (width, height), bg)
        self.painter = ImageDraw.Draw(self.image)
        self.base = None

    def pack(self):
        pass

    def create_rectangle(self, *coords, fill=None, outline=None, width=1, **kwargs):
        self.painter.rectangle(coords, fill or None, outline or None, width)

    def create_line(self, *coords, fill):
        self.painter.line(coords, fill)

    def create_text(self, x, y, text, fill, **kwargs):
        anchor = {"w": "lm", "e": "rm"}.get(kwargs.get("anchor"), "mm")
        self.painter.text((x, y), text.replace("•", "-"), fill, anchor=anchor)
        return 1

    def itemconfigure(self, tag, text):
        ImageDraw.Draw(self.base).rectangle((710, 8, 850, 53), "#161f39")
        ImageDraw.Draw(self.base).text((754, 30), text, "#ffcf4c")

    def create_oval(self, *coords, fill=None, outline=None, width=1, **kwargs):
        self.painter.ellipse(coords, fill or None, outline or None, width)

    def create_polygon(self, *coords, fill, outline, width, **kwargs):
        self.painter.polygon(coords, fill, outline, width)

    def delete(self, tag):
        if self.base is None:
            self.base = self.image.copy()
        self.image.paste(self.base)

    def after(self, ms, callback):
        self.next = callback


class SDLFixture:
    """Exercise the real game's key bindings, collision, scoring, and draw loop."""

    def __init__(self):
        self.sdl = ctypes.CDLL("libSDL2-2.0.so.0")
        if self.sdl.SDL_Init(0x4000):  # SDL_INIT_EVENTS
            raise RuntimeError("SDL2 event support unavailable.")
        self.owner = threading.get_ident()
        self.drawing = threading.Lock()
        self.callbacks = {}
        self.held = set()
        root = SimpleNamespace(title=lambda *_: None, resizable=lambda *_: None,
                               bind=self.callbacks.__setitem__)
        with patch.object(demo.tk, "Canvas", SoftwareCanvas):
            self.game = demo.BeaconRun(root)
        self.target = Target(1, 1, "0", "demo.py", "BeaconRun", "Beacon Run")

    def check(self):
        # SDL_KeyboardEvent starts with type, timestamp, windowID, state/repeat,
        # followed by SDL_Keysym (scancode, sym, mod). SDL_Event is 56 bytes.
        buf = (ctypes.c_uint32 * 14)()
        while self.sdl.SDL_PollEvent(ctypes.byref(buf)):
            if buf[0] in (0x300, 0x301):
                callback = "<KeyPress>" if buf[0] == 0x300 else "<KeyRelease>"
                self.callbacks[callback](SimpleNamespace(keysym=chr(buf[5])))
        with self.drawing:
            self.game.screen.next()
        return True

    def set_keys(self, keys):
        for key in self.held ^ keys:
            down = key in keys
            buf = (ctypes.c_uint32 * 14)()
            buf[0], buf[3], buf[5] = 0x300 if down else 0x301, int(down), ord(key)
            if self.sdl.SDL_PushEvent(ctypes.byref(buf)) != 1:
                raise RuntimeError("SDL rejected a keyboard event.")
        self.held = set(keys)
        self.check()

    def frame(self):
        # Only the event owner advances the simulation. The asynchronous
        # camera copies a completed draw and never polls SDL or mutates PIL.
        if threading.get_ident() == self.owner:
            self.check()
        with self.drawing:
            rgb = np.asarray(self.game.screen.image)
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    def release(self):
        self.set_keys(set())

    def close(self):
        self.release()
        self.sdl.SDL_Quit()


def measure(window, target, stop, route, output):
    run = Run(target, Mapping.preset("WASD"), "play", "Move the blue player", 15,
              False, lambda *_: None, stop, Timeline(), background=route == "background")
    run.win = window
    results = []
    start = time.monotonic()
    run.end = start + 15
    run.tick(start + 0.15)
    for i, (name, dx, dy) in enumerate(
        (("right", 1, 0), ("down", 0, 1), ("left", -1, 0), ("up", 0, -1))
    ):
        first = window.frame()
        old = position(first)
        if not i and output:
            cv2.imwrite(str(output / (route + "-start.png")), first)
        run.act(Decision("Key displacement check", name, "none", "step"), "Test")
        if route == "background" and not window.direct:
            raise RuntimeError("Window gained focus. Background path was not exercised.")
        run.tick(run.held_until + 0.10)
        last = window.frame()
        new = position(last)
        run.tick(time.monotonic() + 0.15)
        rest = position(window.frame())
        delta = new - old
        if delta @ [dx, dy] < 25 or abs(delta @ [-dy, dx]) > 3:
            raise RuntimeError(f"Player did not move as expected for {name}: {delta}")
        if np.linalg.norm(rest - new) > 3:
            raise RuntimeError(f"Player kept moving after release of {name}.")
        if output:
            cv2.imwrite(str(output / f"{route}-{i + 1}-{name}.png"), last)
        results.append(dict(direction=name, before=old.round(1).tolist(),
                            after=new.round(1).tolist(), released=rest.round(1).tolist()))
    print(json.dumps(dict(route=route, player_pixels=results), indent=2))


def check_private_devices(process, target, pump):
    """Verify displacement inside the cooperative child, with no desktop injection."""
    from gamesight.devices import Action, send

    assert process.pid == target.pid and process.poll() is None
    with closing(GameWindow(target, Mapping.preset("WASD"), True, foreground=False)) as win:
        win.demo_direct = True
        win.demo_pipe = process.stdin
        os.set_blocking(process.stdin.fileno(), False)
        for action, dx, dy in (
            (Action(keys=("d","w")),1,-1),
            (Action(buttons=("down",)),0,1),
            (Action(sticks=(.8,0,.5,0),triggers=(0,1)),1,0),
            (Action(pointer="click",x=12,y=53),-1,0),
            (Action(keys=("a",), pointer="aim", x=30,y=40,sticks=(0, .75,0, .5),triggers=(.25,0)),-1,1),
        ):
            old=position(win.frame())
            send(win,action)
            pump(.19)
            win.release()
            pump(.07)
            new=position(win.frame())
            delta=new-old
            assert (not dx or delta[0]*dx>7) and (not dy or delta[1]*dy>7), (action,delta)
            pump(.11)
            assert np.linalg.norm(position(win.frame())-new)<3,action
            assert not win.held and not getattr(win,"auxiliary",False)
            print("Private delivery",action.keys,action.buttons,action.pointer,action.sticks,action.triggers,"pixels",delta.round(1),flush=True)


def desktop(stop, route, output):
    with exclusive(), monitor(stop, print):
        process = subprocess.Popen([sys.executable, "-m", "gamesight.demo", "--control-pipe"], stdin=subprocess.PIPE,bufsize=0,cwd=Path(__file__).resolve().parent)
        try:
            deadline = time.monotonic() + 35
            print(f"Beacon Run · keep the demo {'unfocused' if route == 'background' else 'focused'}.")
            while time.monotonic() < deadline and not stop.wait(0.1):
                if process.poll() is not None:
                    raise RuntimeError("Demo exited before measurement.")
                target = next((w for w in windows() if w.pid == process.pid
                               and w.title == "Beacon Run"), None)
                if target:
                    with closing(GameWindow(target, Mapping.preset("WASD"), True,
                                            foreground=route != "background")) as win:
                        if route=="background":
                            win.demo_direct=True
                            win.demo_pipe=process.stdin
                            os.set_blocking(process.stdin.fileno(),False)
                        if bool(win.focused()[0]) == (route == "foreground"):
                            measure(win, target, stop, route, output)
                            return
            raise RuntimeError("No eligible demo window or verification cancelled.")
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=4)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", choices=["foreground", "background", "headless"],
                        default="foreground")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        args.output.mkdir(exist_ok=True, parents=True)
    stop = threading.Event()
    if args.route == "headless":
        with closing(SDLFixture()) as win:
            measure(win, win.target, stop, args.route, args.output)
    else:
        desktop(stop, args.route, args.output)
