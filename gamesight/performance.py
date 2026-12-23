"""Read-only Linux telemetry. Measurement never controls the game."""
import time
import threading
from pathlib import Path
from functools import wraps

active = {}
last = {}
lock = threading.Lock()


def measured(label):
    def decorate(fn):
        @wraps(fn)
        def run(*args, **kwargs):
            name = args[0] if label == "agent" else label
            start = time.monotonic()
            with lock:
                active[(threading.get_ident(),name)] = name
            try:
                return fn(*args, **kwargs)
            finally:
                with lock:
                    last[name] = time.monotonic()-start
                    active.pop((threading.get_ident(),name),None)
        return run
    return decorate


class Monitor:
    def __init__(self):
        self.prev = None
        self.gpus = list(Path("/sys/class/drm").glob("card[0-9]*/device/gpu_busy_percent"))

    def sample(self, timeline, state, running):
        lines = [state, ""]
        try:
            cpu = list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
            total, idle = sum(cpu),sum(cpu[3:5])
            if self.prev and total > self.prev[0]:
                usage = 100*(1-(idle-self.prev[1])/(total-self.prev[0]))
                lines.append(f"CPU   {usage:.1f}%")
            self.prev = total,idle
            mem = {r.split(':')[0]:int(r.split()[1]) for r in Path("/proc/meminfo").read_text().splitlines()}
            lines.append(f"RAM   {(mem['MemTotal']-mem['MemAvailable'])/2**20:.1f} / {mem['MemTotal']/2**20:.1f} GiB")
        except (OSError,ValueError,KeyError):
            lines.append("System metrics unavailable")
        for path in self.gpus:
            try:
                lines.append("GPU   "+path.read_text().strip()+"%")
                used,total = [int((path.parent/("mem_info_vram_"+key)).read_text())/2**30 for key in ("used","total")]
                lines.append(f"VRAM  {used:.1f} / {total:.1f} GiB")
            except (OSError,ValueError):
                lines.append("GPU data unavailable")
        if not self.gpus:
            lines.append("GPU counters unavailable")
        frame = timeline.latest()
        fps = timeline.fps if running and frame and time.monotonic()-frame.start<2 else 0
        lines.extend(["",f"Capture   {fps:.1f} fps"])
        with lock:
            lines.append("Active calls   "+(", ".join(active.values()) or "None"))
            lines.extend(f"Last {role}   {sec:.2f} s" for role,sec in last.items())
        return "\n".join(lines)

