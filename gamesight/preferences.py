"""Strict non-secret desktop preferences. No endpoints, commands or credentials."""

from .devices import MODES
import json
import re
from . import storage

CATEGORIES = (
    "Player",
    "Enemy",
    "Obstacle",
    "Resource",
    "Projectile",
    "Motion",
    "Target",
    "Aim",
    "Confidence",
    "Objective",
    "Inputs",
    "Path",
    "Changes",
)
DEFAULTS = dict(
    input_mode="Automatic",
    geometry="",
    collapsed=False,
    split=0.59,
    preview_fps=20,
    quality=640,
    width=640,
    fps=60,
    refresh=2,
    opacity=85,
    overlays=list(CATEGORIES),
    developer=False,
    priority=True,
    workers=4,
    reserve_mb=1536,
    channel="stable",
    key="F8",
    preset="WASD",
    record=False,
    temporal=False,
    auto_learning=True,
    auto_tips=True,
    practice=False,
    reflex=False,
    scale=100,
    context=8192,
    tokens=850,
    warm=5,
)
CHOICES = dict(
    input_mode=MODES,
    preview_fps=(5, 10, 15, 20, 30),
    quality=(320, 480, 640),
    width=(320, 480, 640),
    fps=(15, 30, 60),
    refresh=(1, 2, 5, 10),
    opacity=(25, 50, 75, 85, 100),
    workers=(2, 3, 4, 5, 6),
    reserve_mb=(512, 1024, 1536, 2048, 4096, 8192),
    channel=("stable", "development"),
    key=("F8", "F9", "F10", "F11", "F12"),
    preset=("WASD", "Arrows", "Platform", "Racing"),
    context=(2048, 4096, 8192, 16384),
    tokens=(128, 256, 512, 850, 2048),
    warm=(0, 2, 5, 10),
    scale=(90, 100, 110, 125, 150),
)


def validate(values):
    if not isinstance(values, dict) or values.keys() - DEFAULTS.keys():
        raise ValueError("Unsupported preferences")
    values = DEFAULTS | values
    for k, v in values.items():
        if type(v) != type(DEFAULTS[k]) or k in CHOICES and v not in CHOICES[k]:
            raise ValueError("Invalid preference · " + k)
    if (
        not 0.2 <= values["split"] <= 0.8
        or not re.fullmatch(
            r"(?:\d{3,4}x\d{3,4}[+-]\d{1,5}[+-]\d{1,5})?", values["geometry"]
        )
        or len(values["overlays"]) > len(CATEGORIES)
        or any(x not in CATEGORIES for x in values["overlays"])
    ):
        raise ValueError("Invalid desktop layout or overlays")
    return values


def load():
    try:
        return validate(json.loads((storage.DATA / "desktop.json").read_text()))
    except (ValueError, OSError):
        return validate({})


def save(values):
    storage.atomic(storage.DATA / "desktop.json", validate(values))
