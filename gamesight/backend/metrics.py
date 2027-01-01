"""Opt-in numeric session summaries, with no game, text or image data."""

import json
import os
from pathlib import Path
import time
from typing import Any


def enabled() -> bool:
    setting = os.getenv("GV_METRICS")
    if setting is None:
        try:
            from dotenv import dotenv_values
        except ImportError:
            return False
        setting = dotenv_values(
            Path(__file__).resolve().parents[2] / ".env", interpolate=False
        ).get("GV_METRICS")
    return setting == "1"


def report(run: Any) -> None:
    """Export only the latest session. Never prevent release of game controls."""
    try:
        if not enabled():
            return
        from .. import storage

        folder = storage.DATA
        values = {
            "timestamp_seconds": int(time.time()),
            "frames": run.timeline.count,
            "confirmed_views": run.confirmed,
            "input_attempts": run.sent,
            "marker_moves": run.marker_moves,
            "terrain_shifts": run.terrain_shifts,
        }
        if hasattr(run.timeline, "fps"):
            values["capture_fps"] = float(run.timeline.fps)
        timing = getattr(run, "timing", None)
        if timing and getattr(timing, "captures", None):
            values.update(timing.counters())
            from ..performance import game_rate

            sample = game_rate()
            if sample:
                values["game_fps"] = sample[0]
                if sample[1] is not None:
                    values["game_fps_loss_percent"] = sample[1]
        if timing and getattr(timing, "inference", None):
            values["strategy_samples"] = len(timing.inference)
            values["strategy_mean_ms"] = (
                1000 * sum(timing.inference) / len(timing.inference)
            )
        if timing and timing.rows:
            import numpy as np

            values["expired_decisions"] = timing.expired
            values["skipped_during_review"] = timing.dropped
            for source in {r[0] for r in timing.rows}:
                records = [r for r in timing.rows if r[0] == source]
                name = source.lower().replace(" ", "_")
                values[name + "_samples"] = len(records)
                for idx, metric in enumerate(("review", "dispatch", "reaction"), 2):
                    samples = np.asarray([r[idx] for r in records]) * 1000
                    values[f"{name}_{metric}_median_ms"] = float(np.median(samples))
                    values[f"{name}_{metric}_p99_ms"] = float(
                        np.percentile(samples, 99)
                    )
                    values[f"{name}_{metric}_mean_ms"] = float(samples.mean())
                    values[f"{name}_{metric}_p95_ms"] = float(
                        np.percentile(samples, 95)
                    )
        for ext, body in (
            ("json", json.dumps(values) + "\n"),
            ("prom", "".join(f"gamevision_last_{k} {v}\n" for k, v in values.items())),
        ):
            with storage.atomic_file(folder / ("last-session." + ext)) as f:
                f.write(body)
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        if callable(getattr(run, "tell", None)):
            run.tell("Session metrics unavailable · " + type(exc).__name__)
