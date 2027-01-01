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


class CrashGuard:
    """A separate X client can still send releases after hard process exit."""

    def __init__(self):
        import subprocess, sys, select
        from pathlib import Path

        self.child = subprocess.Popen(
            [sys.executable, "-B", "-m", "gamesight.watch"],
            cwd=Path(__file__).resolve().parents[1],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
            start_new_session=True,
        )
        if (
            not select.select([self.child.stdout], [], [], 4)[0]
            or self.child.stdout.read(1) != b"+"
        ):
            self.close()
            raise Stop("Could not start input crash guard")
        self.armed = False

    def check(self):
        if self.child.poll() is not None:
            raise Stop("Input crash guard stopped")

    def arm(self, deadline, keys, button):
        self.check()
        message = " ".join(map(str, (deadline, int(button), *keys))) + "\n"
        try:
            self.child.stdin.write(message.encode("ascii"))
            self.armed = bool(keys or button)
        except (BrokenPipeError, ValueError) as exc:
            raise Stop("Lost input crash guard") from exc

    def cancel(self):
        if self.armed:
            self.arm(0, (), False)

    def close(self):
        self.child.stdin.close()
        self.child.stdout.close()
        self.child.wait(timeout=3)


def supervise():
    import os, sys
    from contextlib import closing

    tripped = threading.Event()
    with closing(Watch(tripped)) as watch:
        # On timeout exit too, so no subsequent command can silently rearm us.
        def exit_on_trip():
            tripped.wait()
            watch.worker.join()
            os._exit(1)

        threading.Thread(target=exit_on_trip, daemon=True).start()
        sys.stdout.buffer.write(b"+")
        sys.stdout.buffer.flush()
        try:
            for line in sys.stdin.buffer:
                deadline, button, *keys = line.split()
                watch.arm(float(deadline), list(map(int, keys)), bool(int(button)))
        finally:
            with watch.cv:
                if watch.deadline is not None:
                    tripped.set()
                    watch.cv.notify_all()
            if tripped.is_set():
                watch.worker.join()


if __name__ == "__main__":
    supervise()
