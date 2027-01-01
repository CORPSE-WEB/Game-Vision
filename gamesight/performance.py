"""Read-only Linux telemetry. Measurement never controls the game."""

import time
import os
import math
import stat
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
                active[(threading.get_ident(), name)] = name
            try:
                return fn(*args, **kwargs)
            finally:
                with lock:
                    last[name] = time.monotonic() - start
                    active.pop((threading.get_ident(), name), None)

        return run

    return decorate


def game_rate():
    """Optional local telemetry from a game or frame-time logger. Never infer FPS from capture."""
    name = os.getenv("GV_GAME_FPS_FILE")
    if not name:
        return None
    try:
        path = Path(name)
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or not 0 <= time.time() - info.st_mtime < 4:
            return None
        with path.open("rb") as f:
            f.seek(max(0, info.st_size - 2048))
            # One FPS value or a MangoHud data row with FPS in its first column.
            fps = float(f.read().strip().splitlines()[-1].split(b",")[0])
        baseline = float(os.environ.get("GV_GAME_FPS_BASELINE", "0"))
        if not 0 < fps <= 2000 or not math.isfinite(baseline):
            return None
        return fps, 100 * (1 - fps / baseline) if baseline > 0 else None
    except (IndexError, OSError, ValueError):
        return None


class Monitor:
    def __init__(self):
        self.prev = None
        self.gpus = list(
            Path("/sys/class/drm").glob("card[0-9]*/device/gpu_busy_percent")
        )

    def sample(self, timeline, state, running):
        lines = [state, ""]
        try:
            cpu = list(
                map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9])
            )
            total, idle = sum(cpu), sum(cpu[3:5])
            if self.prev and total > self.prev[0]:
                usage = 100 * (1 - (idle - self.prev[1]) / (total - self.prev[0]))
                lines.append(f"CPU   {usage:.1f}%")
            self.prev = total, idle
            mem = {
                r.split(":")[0]: int(r.split()[1])
                for r in Path("/proc/meminfo").read_text().splitlines()
            }
            lines.append(
                f"RAM   {(mem['MemTotal']-mem['MemAvailable'])/2**20:.1f} / {mem['MemTotal']/2**20:.1f} GiB"
            )
        except (OSError, ValueError, KeyError):
            lines.append("System metrics unavailable")
        for path in self.gpus:
            try:
                lines.append("GPU   " + path.read_text().strip() + "%")
                used, total = [
                    int((path.parent / ("mem_info_vram_" + key)).read_text()) / 2**30
                    for key in ("used", "total")
                ]
                lines.append(f"VRAM  {used:.1f} / {total:.1f} GiB")
            except (OSError, ValueError):
                lines.append("GPU data unavailable")
        if not self.gpus:
            lines.append("GPU counters unavailable")
        frame = timeline.latest()
        fps = (
            timeline.fps
            if running and frame and time.monotonic() - frame.start < 2
            else 0
        )
        lines.extend(["", f"Preview   {fps:.1f} fps"])
        game = game_rate()
        if game:
            rate, impact = game
            lines.append(
                f"Game   {rate:.1f} fps"
                + (f" · FPS loss {impact:.1f}%" if impact is not None else "")
            )
        else:
            lines.append("Game FPS · no current renderer sample")
        with lock:
            lines.append("Active calls   " + (", ".join(active.values()) or "None"))
            lines.extend(f"Last {role}   {sec:.2f} s" for role, sec in last.items())
        if getattr(timeline, "timing", None):
            lines.extend(timeline.timing.summary())
            h = getattr(timeline, "motion", None)
            if h:
                lines.append(
                    f"Reversals {h.reversals} · jump progress {h.jumps} · recovery {h.successes}/{h.recoveries}"
                )
        return "\n".join(lines)


class Timing:
    """Rolling timings per controller. Capture timestamps precede pixel reads."""

    def __init__(self):
        from collections import deque

        self.rows = deque(maxlen=300)
        self.predictions = deque(maxlen=300)
        self.inference = deque(maxlen=120)
        self.misses = self.expired = self.dropped = 0
        self.captures = deque(maxlen=180)
        self.views = deque(maxlen=180)
        self.perception = deque(maxlen=300)
        self.new_actions = deque(maxlen=300)
        self.scene = "Waiting for a fresh view"
        self.combat = ""
        self.events = {}
        self.coalesced = self.interruptions = 0
        self.ages = deque(maxlen=300)
        self.gru = deque(maxlen=180)
        self.rewards = deque(maxlen=180)
        self.good = self.bad = self.loops = self.reward = 0
        self.unassigned = 0
        self.confidence = None
        self.tracks = (0, 0)
        self.link_ms = None
        self.created = time.monotonic()
        self.selected = self.iterations = self.dispatched = self.renewals = 0
        self.selections = deque(maxlen=300)
        self.device_events = deque(maxlen=1024)
        self.device_counts = {}
        self.rejected = {}
        self.waits = {}
        self.backend = "Awaiting window"
        self.policy = "Local rules"
        self.last_reason = ""
        self._count_lock = threading.Lock()

    def observe(self, view, objective, combat):
        state = view.reason if not view.active or view.unsafe else "active"
        threats = []
        if view.enemy and view.player:
            distance = math.dist(view.player, view.enemy)
            threats.append(f"enemy candidate {distance:.1f}% away")
        if view.incoming:
            threats.append("incoming projectile")
        if view.lost_health:
            threats.append("health loss")
        if view.danger:
            threats.append("nearby motion")
        self.combat = combat
        self.scene = " · ".join([state or "unconfirmed", objective, *threats])

    def evidence(self, event):
        with self._count_lock:
            self.events[event] = self.events.get(event, 0) + 1

    def note(self, reason, *, rejected=False):
        with self._count_lock:
            counts = self.rejected if rejected else self.waits
            counts[reason] = counts.get(reason, 0) + 1
            self.last_reason = reason

    def delivered(self, kind):
        # A transport write is not evidence that the game accepted the input.
        with self._count_lock:
            self.device_counts[kind] = self.device_counts.get(kind, 0) + 1
            self.device_events.append(time.monotonic())

    def counts(self):
        with self._count_lock:
            return self.rejected.copy(), self.waits.copy()

    def selection(self, stamp, chosen):
        self.iterations += 1
        if chosen:
            self.selections.append(stamp)
            self.selected += 1

    def recent(self, stamps):
        return sum(time.monotonic() - t < 1 for t in stamps)

    @staticmethod
    def rate(series):
        stamps = list(series)
        return (
            (len(stamps) - 1) / max(0.001, stamps[-1] - stamps[0])
            if len(stamps) > 1
            else 0.0
        )

    def counters(self):
        pred = list(self.predictions)
        rejections, _ = self.counts()
        with self._count_lock:
            sends = self.device_counts.copy()
            events = self.events.copy()
            rate = self.recent(self.device_events)
        values = dict(
            device_hz=rate,
            device_events=sum(sends.values()),
            key_presses=sends.get("press", 0),
            key_releases=sends.get("release", 0),
            pointer_updates=sends.get("pointer", 0),
            cooperative_packets=sends.get("packet", 0),
            policy_checks=self.iterations,
            coalesced_proposals=self.coalesced,
            interrupted_travel=self.interruptions,
            new_dispatches=self.dispatched - self.renewals,
            movement_estimates=events.get("progress", 0),
            deaths=events.get("death", 0),
            damage_events=events.get("damage", 0),
            confirmed_kills=events.get("kill", 0),
            verified_goals=sum(
                events.get(k, 0)
                for k in ("kill", "dodge", "objective", "collect", "explore")
            ),
            selected_actions=self.selected,
            dispatched_inputs=self.dispatched,
            renewed_holds=self.renewals,
            rejected_actions=sum(rejections.values()),
            selected_hz=self.recent(list(self.selections)),
            dispatch_hz=self.recent([row[1] for row in list(self.rows) if row[5]]),
            capture_fps=self.rate(self.captures),
            perception_hz=self.rate(self.views),
            decisions_hz=self.rate([t for t, _ in pred]),
            discarded_frames=self.dropped,
            expired_decisions=self.expired,
            successes=self.good,
            failures=self.bad,
            unassigned_setbacks=self.unassigned,
            reward=self.reward,
            loops=self.loops,
            confirmed_tracks=self.tracks[0],
            tentative_tracks=self.tracks[1],
        )
        if self.confidence is not None:
            values["controller_confidence"] = float(self.confidence)
        if self.link_ms is not None:
            values["policy_latency_ms"] = float(self.link_ms)
        for name, data in (
            ("frame_age", self.ages),
            ("perception", self.perception),
            ("decision", [d for _, d in pred]),
            ("new_action_reaction", self.new_actions),
            ("gru", self.gru),
            ("inference", self.inference),
        ):
            rows = sorted(list(data))
            if rows:
                values[name + "_p95_ms"] = 1000 * rows[round(0.95 * (len(rows) - 1))]
        return values

    def setback(self, penalty):
        self.unassigned += 1
        self.reward += penalty
        self.rewards.append(self.reward)

    def outcome(self, reward, loops):
        self.good += int(reward > 0)
        self.bad += int(reward < 0)
        self.loops = loops
        self.reward += reward
        self.rewards.append(self.reward)

    def add(self, source, start, infer, dispatch, live, *, renewal=False):
        now = time.monotonic()
        self.rows.append((source, now, infer, now - dispatch, now - start, live))
        self.dispatched += int(live)
        if live and not renewal:
            self.new_actions.append(now - start)

    def summary(self):
        import numpy as np

        rows = list(self.rows)
        counts = self.counters()
        rejected, waits = self.counts()
        extra = [self.backend + " · " + self.policy]
        if self.iterations:
            extra.append("Scene · " + self.scene)
            if self.combat:
                extra.append(self.combat)
            for key, title in (
                ("perception", "Perception"),
                ("decision", "Decision"),
                ("new_action_reaction", "Capture → new input (excludes renewals)"),
            ):
                value = counts.get(key + "_p95_ms")
                if value is not None:
                    extra.append(f"{title} p95 {value:.2f} ms")
            extra.append(
                f"Early travel releases {self.interruptions} · travel estimates {counts['movement_estimates']} · verified goals {counts['verified_goals']} · damage {counts['damage_events']} · deaths {counts['deaths']}"
            )
        if rejected or waits:
            for title, reasons in (("Rejected", rejected), ("Waiting", waits)):
                if reasons:
                    extra.append(
                        title
                        + " · "
                        + " · ".join(
                            f"{k} {n}"
                            for k, n in sorted(reasons.items(), key=lambda x: -x[1])[:6]
                        )
                    )
        if self.captures:
            extra.extend(
                [
                    f"Capture {counts['capture_fps']:.1f} fps · perception {counts['perception_hz']:.1f} Hz",
                    f"Selected {self.selected} · repeated proposals skipped {self.coalesced} · dispatched {self.dispatched} ({self.renewals} renewals) · rejected {counts['rejected_actions']}",
                    f"Policy checks {counts['decisions_hz']:.1f}/s · dropped {self.dropped} · expired {self.expired}",
                    f"Device events {counts['device_events']} · keys ↓{counts['key_presses']} ↑{counts['key_releases']} · pointer {counts['pointer_updates']} · packets {counts['cooperative_packets']}",
                    f"Tracks {self.tracks[0]} confirmed · {self.tracks[1]} tentative",
                    f"Outcomes +{self.good} / −{self.bad} · loops {self.loops}",
                    f"Unassigned setbacks {self.unassigned}",
                    "Reward " + (" → ".join(map(str, list(self.rewards)[-5:])) or "0"),
                ]
            )
        if self.confidence is not None:
            extra.append(
                f"GRU confidence {self.confidence:.0%} · p95 {counts.get('gru_p95_ms',0):.2f} ms"
            )
        if self.link_ms is not None:
            extra.append(f"Policy return {self.link_ms:.2f} ms")
        if "inference_p95_ms" in counts:
            extra.append(
                f"Strategy last {self.inference[-1]:.2f} s · p95 {counts['inference_p95_ms']:.0f} ms"
            )
        if not rows:
            return extra + ["Reaction unavailable · no input dispatched"]
        source = rows[-1][0]
        latest = [r for r in rows if r[0] == source]
        rate = (len(latest) - 1) / max(0.001, latest[-1][1] - latest[0][1])
        times = np.array([r[2:5] for r in latest]) * 1000
        stats = np.percentile(times, [50, 95, 99], axis=0).T
        if "frame_age_p95_ms" in counts:
            extra.append(
                f"Frame age at dispatch p95 {counts['frame_age_p95_ms']:.2f} ms"
            )
        return (
            extra
            + [f"{source} · {rate:.1f} dispatches/s", "p50 / p95 / p99 ms"]
            + [
                f"{name}  {median:.1f} / {p95:.1f} / {p99:.1f}"
                for name, (median, p95, p99) in zip(
                    (
                        "Review",
                        "Dispatch",
                        "Capture → dispatch" if rows[-1][-1] else "Preview total",
                    ),
                    stats,
                )
            ]
            + [f"Expired {self.expired} · skipped {self.dropped}"]
        )
