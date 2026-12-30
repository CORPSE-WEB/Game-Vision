"""Independent XTest key-up failsafe for foreground sessions."""

import threading
import time
from Xlib import display, X
from Xlib.ext import xtest
from .observe import Stop


class Watch:
    """Normal releases use the owner connection. An overdue lease ends the session."""

    def __init__(self, stop, connect=display.Display):
        self.stop = stop
        self.cv = threading.Condition()
        self.deadline = None
        self.closed = False
        self.tripped = False
        self.keys = ()
        self.button = False
        self.d = connect()
        self.worker = threading.Thread(
            target=self.loop, daemon=True, name="input release"
        )
        self.worker.start()

    def arm(self, deadline, keys, button):
        with self.cv:
            if self.tripped:
                raise Stop("Input watchdog stopped this session")
            self.keys = tuple(keys)
            self.button = button
            self.deadline = deadline + 0.035 if self.keys or button else None
            self.cv.notify_all()

    def cancel(self):
        with self.cv:
            self.deadline = None
            self.cv.notify_all()

    def loop(self):
        try:
            with self.cv:
                while not self.closed:
                    if self.deadline is None:
                        self.cv.wait()
                        continue
                    delay = self.deadline - time.monotonic()
                    if delay > 0 and not self.stop.is_set():
                        self.cv.wait(min(delay, 0.01))
                        continue
                    self.tripped = True
                    self.stop.set()
                    for code in self.keys:
                        xtest.fake_input(self.d, X.KeyRelease, code)
                    if self.button:
                        xtest.fake_input(self.d, X.ButtonRelease, 1)
                    self.d.sync()
                    break
        finally:
            self.d.close()

    def close(self):
        with self.cv:
            self.closed = True
            self.cv.notify_all()
        self.worker.join(timeout=0.2)
