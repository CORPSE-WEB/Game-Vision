"""Desktop task ownership. Workers never invoke Tk, even during cancellation."""

from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import os
import queue
import re
import signal
import subprocess
import threading
import time


class Busy(Exception):
    pass


@dataclass
class Job:
    key: str
    name: str
    resources: frozenset
    worker: str = "Local"
    pausable: bool = False
    started: float = field(default_factory=time.monotonic)
    stop: threading.Event = field(default_factory=threading.Event)
    paused: threading.Event = field(default_factory=threading.Event)
    state: str = "Running"
    message: str = ""
    progress: float | None = None
    finished: float | None = None
    thread: threading.Thread | None = None

    def report(self, text, fraction=None):
        self.message = str(text).strip()[:240]
        if fraction is None:
            match = re.search(r"\b(\d{1,3})(?:\.\d+)?%", self.message)
            if match and int(match[1]) <= 100:
                fraction = int(match[1]) / 100
        if fraction is not None:
            self.progress = min(1, max(0, fraction))

    def pause(self):
        if not self.pausable or self.finished or self.stop.is_set():
            return
        if self.paused.is_set():
            self.paused.clear()
            self.state = "Running"
        else:
            self.paused.set()
            self.state = "Paused"

    def cancel(self):
        if not self.finished and not (
            "install" in self.resources
            and self.progress is not None
            and self.progress >= 0.65
        ):
            self.state = "Cancelling"
            self.stop.set()
            self.paused.clear()

    @property
    def elapsed(self):
        return (self.finished or time.monotonic()) - self.started


class Manager:
    """The owner thread reserves resources and consumes completed callbacks."""

    def __init__(self):
        self.running = {}
        self.recent = deque(maxlen=24)
        self.results = queue.SimpleQueue()
        self.capacity = 4
        self.reserve_mb = 1536
        self.closing = False
        self.priority = True

    def conflict(self, key, resources):
        if self.closing:
            return "Shutting down"
        if key in self.running:
            return "Already running"
        if (
            sum(j.finished is None for j in self.running.values()) >= self.capacity
            and "game" not in resources
        ):
            return "Worker limit reached"
        for task in self.running.values():
            used = task.resources
            if (
                "install" in used
                or "install" in resources
                or used.intersection(resources)
                or "train" in used
                and "game" in resources
                or "game" in used
                and ("train" in resources or self.priority and "model" in resources)
            ):
                return "Busy · " + task.name
        return ""

    def start(
        self, key, name, resources, work, done=None, worker="Local", pausable=False
    ):
        resources = frozenset(resources)
        reason = self.conflict(key, resources)
        if reason:
            raise Busy(reason)
        job = Job(key, name, resources, worker, pausable)
        self.running[key] = job

        def run():
            result = None
            state = "Completed"
            try:
                if resources & {"model", "train"} and "game" not in resources:
                    path = Path("/proc/meminfo")
                    if path.exists():
                        available = (
                            int(path.read_text().split("MemAvailable:")[1].split()[0])
                            // 1024
                        )
                        if available < self.reserve_mb:
                            raise Busy("Free RAM below the configured reserve")
                if not job.stop.is_set():
                    result = work(job)
            except Exception as exc:
                state = "Failed"
                job.report(f"{type(exc).__name__} · {str(exc)[:196]}")
            finally:
                job.finished = time.monotonic()
                job.state = "Cancelled" if job.stop.is_set() else state
                self.results.put((job, result, done))

        job.thread = threading.Thread(target=run, daemon=True, name="gv-" + key)
        try:
            job.thread.start()
        except Exception:
            del self.running[key]
            raise
        return job

    def drain(self, report):
        for _ in range(32):
            try:
                job, result, callback = self.results.get_nowait()
            except queue.Empty:
                break
            self.running.pop(job.key, None)
            self.recent.appendleft(job)
            if job.state == "Failed":
                report(job.name + " · " + job.message)
            if callback and not self.closing:
                try:
                    callback(job, result)
                except Exception as exc:
                    report(f"Display · {exc}")

    def cancel_all(self):
        for job in self.running.values():
            job.cancel()


def child(job, args, cwd, tell):
    """Isolate a local process tree. Never suspend an owner of live input."""
    if job.stop.is_set():
        return
    proc = subprocess.Popen(
        args,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )

    def read():
        for line in proc.stdout:
            job.report(line)
            tell(line.rstrip()[:1200])

    def send(sig):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            pass

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    paused = False
    try:
        while proc.poll() is None:
            if job.stop.wait(0.05):
                if paused:
                    send(signal.SIGCONT)
                send(signal.SIGTERM)
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    send(signal.SIGKILL)
                    proc.wait()
                break
            if job.pausable and paused != job.paused.is_set():
                paused = job.paused.is_set()
                send(signal.SIGSTOP if paused else signal.SIGCONT)
        reader.join(timeout=1)
        if proc.returncode and not job.stop.is_set():
            raise RuntimeError(f"Exit {proc.returncode} · {job.message}")
    finally:
        if proc.poll() is None:
            send(signal.SIGKILL)
            proc.wait()
        if not reader.is_alive():
            proc.stdout.close()
