"""Opt-in numeric session summaries, with no game, text or image data."""

import json
import os
from pathlib import Path
import tempfile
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
        for ext, body in (
            ("json", json.dumps(values) + "\n"),
            ("prom", "".join(f"gamevision_last_{k} {v}\n" for k, v in values.items())),
        ):
            with tempfile.NamedTemporaryFile("w", dir=folder, delete=False) as f:
                f.write(body)
            os.replace(f.name, folder / ("last-session." + ext))
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        if callable(getattr(run, "tell", None)):
            run.tell("Session metrics unavailable · " + type(exc).__name__)
