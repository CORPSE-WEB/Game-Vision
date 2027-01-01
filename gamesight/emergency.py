"""An independent X11 F8 listener that remains active between gameplay sessions."""

import threading
from contextlib import closing, contextmanager

from Xlib import X, XK, display, error

from .observe import Stop


@contextmanager
def monitor(stop, tell):
    ready, done = threading.Event(), threading.Event()
    failures = []

    def watch():
        try:
            with closing(display.Display()) as d:
                extra = getattr(stop, "hotkey", "F8")
                keys = (
                    ("F8", extra) if extra in ("F9", "F10", "F11", "F12") else ("F8",)
                )
                codes = [d.keysym_to_keycode(XK.string_to_keysym(k)) for k in keys]
                code = codes[0]
                if not all(codes):
                    raise Stop("F8 is unavailable.")
                root = d.screen().root
                grab_error = error.CatchError()
                for code in codes:
                    root.grab_key(
                        code,
                        X.AnyModifier,
                        False,
                        X.GrabModeAsync,
                        X.GrabModeAsync,
                        onerror=grab_error,
                    )
                d.sync()
                if grab_error.get_error():
                    raise Stop("Could not reserve F8. Check other shortcut bindings.")
                while not done.is_set() and not stop.is_set():
                    pressed = d.query_keymap()
                    down = any(pressed[c // 8] & (1 << (c % 8)) for c in codes)
                    while d.pending_events():
                        event = d.next_event()
                        if event.type == X.KeyPress and event.detail in codes:
                            down = True
                    if down:
                        stop.set()
                        tell("F8 pressed. Stopping the entire training system.")
                    ready.set()
                    done.wait(0.025)
        except Exception as exc:
            stop.set()
            failures.append(str(exc))
            tell(f"Emergency monitor failed · {exc}")
        finally:
            ready.set()

    watcher = threading.Thread(target=watch, daemon=True, name="Game Vision F8")
    watcher.start()
    try:
        if not ready.wait(4):
            stop.set()
            raise Stop("F8 monitor startup timed out.")
        if stop.is_set():
            raise Stop(failures[0] if failures else "Stopped before startup.")
        yield
    finally:
        done.set()
        watcher.join(timeout=1)
