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
        if getattr(timeline,"timing",None):
            lines.extend(timeline.timing.summary())
        return "\n".join(lines)



class Timing:
    """Rolling timings per controller. Capture timestamps precede pixel reads."""
    def __init__(self):
        from collections import deque
        self.rows = deque(maxlen=300)
        self.expired = self.dropped = 0

    def add(self, source, start, infer, dispatch, live):
        now=time.monotonic()
        self.rows.append((source,now,infer,now-dispatch,now-start,live))

    def summary(self):
        import numpy as np
        rows=list(self.rows)
        if not rows:
            return []
        source=rows[-1][0]
        latest=[r for r in rows if r[0]==source]
        rate=(len(latest)-1)/max(.001,latest[-1][1]-latest[0][1])
        times=np.array([r[2:5] for r in latest])*1000
        stats=zip(times.mean(0),np.percentile(times,95,axis=0))
        return [f"{source} · {rate:.1f} decisions/s", "Mean / p95 ms"]+[
            f"{name}  {avg:.1f} / {p95:.1f}" for name,(avg,p95) in
            zip(("Review","Dispatch","Capture → dispatch" if rows[-1][-1] else "Preview total"),stats)
        ]+[f"Expired {self.expired} · skipped {self.dropped}"]
