"""Resolve each session once. No device discovery or backend switch during a hold."""

from dataclasses import dataclass, asdict
import json
import math
import os
import time
from .observe import Stop, TransientView

MODES = ("Automatic", "Foreground", "Background", "Isolated Session", "Observe Only")
PAD_KEYS = frozenset(
    "a b x y lb rb back start leftstick rightstick up down left right".split()
)


@dataclass(frozen=True)
class Action:
    """One bounded update. Stick coordinates are normalized, aim is percent."""

    keys: tuple = ()
    pointer: str = ""
    x: int = 50
    y: int = 50
    buttons: tuple = ()
    sticks: tuple = (0.0, 0.0, 0.0, 0.0)
    triggers: tuple = (0.0, 0.0)

    def __post_init__(self):
        if (
            not isinstance(self.pointer, str)
            or self.pointer
            not in (
                "",
                "click",
                "right_click",
                "middle_click",
                "scroll_up",
                "scroll_down",
                "look_left",
                "look_right",
                "look_up",
                "look_down",
                "aim",
            )
            or len(self.sticks) != 4
            or len(self.triggers) != 2
            or any(
                not isinstance(k, str)
                or len(k) > 32
                or (not k.isidentifier() and not (len(k) == 1 and k.isdigit()))
                for k in self.keys
            )
            or len(self.keys) > 12
            or any(
                type(n) not in (int, float) or not math.isfinite(n) or not -1 <= n <= 1
                for n in self.sticks
            )
            or any(
                type(n) not in (int, float) or not 0 <= n <= 1 for n in self.triggers
            )
            or set(self.buttons) - PAD_KEYS
            or len(self.buttons) > len(PAD_KEYS)
            or any(
                type(n) not in (int, float) or not 0 <= n <= 100
                for n in (self.x, self.y)
            )
        ):
            raise Stop("Unsupported or invalid device action")

    @property
    def pad(self):
        return bool(self.buttons or any(self.sticks) or any(self.triggers))


def resolve(mode, target, cooperative=False, observe=False):
    from . import isolated

    if mode not in MODES:
        raise Stop("Unknown input mode")
    if isolated.active:
        isolated.active.check(target)
    if observe or mode == "Observe Only":
        return "Observe Only"
    if target.browser or any(
        name in target.application.casefold()
        for name in ("terminal", "ptyxis", "konsole", "xterm", "alacritty", "kitty")
    ):
        raise Stop("Browser or terminal input disabled · choose Observe Only")
    if isolated.active and mode == "Foreground":
        return "Isolated Session"
    if mode == "Automatic":
        return (
            "Isolated Session"
            if isolated.active
            else "Background" if cooperative else "Foreground"
        )
    if mode == "Background" and not cooperative:
        raise Stop(
            "No verified window-only adapter · launch an isolated session or choose Foreground"
        )
    if mode == "Isolated Session" and not isolated.active:
        raise Stop("Launch the game in a private session first")
    return mode


def describe(mode):
    return {
        "Foreground": "Foreground · focused XTest · keyboard + pointer",
        "Background": "Background · private game pipe · keys, pointer + analog pad",
        "Isolated Session": "Isolated · private Xwayland · keyboard + pointer",
        "Observe Only": "Observe only · selected client pixels · no input",
    }.get(mode, "Automatic · private pipe when paired, otherwise focused input")


def send(win, action, *, hold=False, valid=None):
    """Recheck freshness after device round trips. Releases never require a lease."""
    if valid is None:
        return _send(win, action, hold)
    from .observe import RetiredInput

    if not valid():
        raise RetiredInput("Retired before dispatch")
    win.input_valid = valid
    try:
        return _send(win, action, hold)
    except Exception:
        win.release()
        raise
    finally:
        win.input_valid = None


def _send(win, action, hold):
    """All live actions end here. Device errors must never trigger a retry on the host."""
    if getattr(win, "read_only", False) is True:
        raise Stop("Observation cannot dispatch input")
    keys = set(action.keys)
    pipe = (
        getattr(win, "demo_pipe", None)
        if getattr(win, "demo_direct", False) is True
        else None
    )
    if action.pad and pipe is None:
        raise Stop("No window-specific controller adapter")
    if getattr(win, "background", False) is True and not pipe:
        raise Stop("Missing private input connection")
    if pipe is not None and (
        action.pad or action.pointer or getattr(win, "auxiliary", False) is True
    ):
        if (
            not win.check()
            or not keys.issubset(win.layout.bound)
            or keys
            and frozenset(keys) not in win.permitted
        ):
            raise Stop("Invalid cooperative target or controls")
        if win.held:
            win.release()
        # One atomic write to the child. Never send a partial packet after a stall.
        packet = (
            b"@"
            + json.dumps(dict(asdict(action), until=time.monotonic() + 0.3)).encode()
            + b"\n"
        )
        win.check_lease()
        try:
            if len(packet) > 2048 or os.write(pipe.fileno(), packet) != len(packet):
                raise Stop("Game adapter disconnected")
        except (OSError, ValueError) as exc:
            raise Stop("Game adapter unavailable or busy") from exc
        if getattr(win, "timing", None):
            win.timing.delivered("packet")
        win.auxiliary = True
        return
    if keys:
        win.set_keys(keys)
    elif win.held:
        win.release()
    if action.pointer:
        if hold:
            win.pointer(action.pointer, action.x, action.y, hold=True)
        else:
            win.pointer(action.pointer, action.x, action.y)
        if getattr(win, "timing", None):
            win.timing.delivered("pointer")


def release_auxiliary(win):
    if getattr(win, "auxiliary", False) is True:
        try:
            os.write(win.demo_pipe.fileno(), b"@{}\n")
        except (OSError, ValueError):
            pass  # A disconnected child also expires the lease.
        win.auxiliary = False


def observe(target, layout, timeline, stop, tell, fps, seconds):
    from .controls import GameWindow
    from contextlib import closing
    import cv2
    from .performance import Timing

    end = time.monotonic() + seconds
    timeline.deadline = end
    timeline.timing = Timing()
    timeline.timing.backend = describe("Observe Only")
    tell(timeline.timing.backend)
    try:
        with closing(GameWindow(target, layout)) as win:
            win.win = win.client
            win.background = True
            if win.d.has_extension("Composite"):
                win.d.composite_query_version()
            last = None
            changed = time.monotonic()
            while not stop.is_set() and time.monotonic() < end:
                now = time.monotonic()
                try:
                    win.validate_client()
                    frame = win.read_frame(win.validate_client)
                    if time.monotonic() - now > 0.15:
                        raise TransientView("Frame expired")
                    thumb = cv2.resize(frame, (96, 54))
                    if last is None or cv2.norm(thumb, last, cv2.NORM_INF) > 1:
                        changed = now
                    last = thumb
                    timeline.timing.captures.append(now)
                    timeline.image(
                        frame,
                        (
                            "Unchanged · rendering may be suspended"
                            if now - changed > 2
                            else "Observe only"
                        ),
                        started=now,
                    )
                except TransientView as exc:
                    if timeline.detail != str(exc):
                        timeline.detail = str(exc)
                        tell(str(exc))
                    stop.wait(0.25)
                stop.wait(max(0, 1 / max(1, min(fps, 60)) - (time.monotonic() - now)))
    finally:
        timeline.deadline = None
