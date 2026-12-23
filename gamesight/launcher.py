"""Detect an authorized Steam game by process identity, never a title substring."""

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

from .controls import windows
from .models import ROOT
from .tips import catalog

GAMES = {appid: name for name, appid, _ in catalog() if appid.isdecimal()}
CONFIG = ROOT / "autonomous.json"
LOGIN = Path.home() / ".steam/steam/config/loginusers.vdf"


class OfflineRequired(RuntimeError):
    pass


def configuration():
    cfg = json.loads(CONFIG.read_text())
    games = cfg.get("authorized_games")
    if not isinstance(games, list) or not games or any(not isinstance(g, str) or g not in GAMES for g in games):
        raise ValueError("No valid authorized game list in autonomous.json.")
    if len(set(games)) != len(games) or cfg.get("selection_mode", "rotate") != "rotate":
        raise ValueError("Rotation requires distinct authorized games.")
    if cfg.get("offline_only") is not True:
        raise OfflineRequired("Continuous training requires offline_only.")
    for field, limit in (("session_seconds", 14400), ("launch_timeout", 900)):
        if type(cfg.get(field)) is not int or not 1 <= cfg[field] <= limit:
            raise ValueError(f"Invalid {field}.")
    if any(type(cfg.get(key)) is not bool for key in ("repeat", "automatic_learning")):
        raise ValueError("repeat and automatic_learning must be booleans.")
    if type(cfg.get("next_game", 0)) is not int:
        raise ValueError("Invalid next_game.")
    return cfg


def require_offline():
    # Ignore account names and identifiers. A launch flag alone cannot switch
    # an already running online client into offline mode.
    try:
        users = []
        for block in re.findall(r"\{([^{}]+)\}", LOGIN.read_text()):
            values = dict(re.findall(r'"(timestamp|wantsofflinemode)"\s+"(\d+)"',
                                     block.lower()))
            if "timestamp" in values:
                users.append((int(values["timestamp"]), values.get("wantsofflinemode")))
        if users and max(users, key=lambda item: item[0])[1] == "1":
            return
    except OSError:
        pass
    raise OfflineRequired("Set Steam to Offline Mode before training. Offline preference unconfirmed.")


def matches(target, appid):
    if appid not in GAMES or target.browser:
        return False
    base = Path(target.exe).name.lower()
    if re.search(r"browser|chrome|firefox|brave|terminal|launcher|crash(?:report|handler|sender)|server|steamwebhelper",
                 base + " " + target.kind, re.I) or base == "steam":
        return False
    ids = set(re.findall(r"\bsteam_app_(\d+)\b", target.kind, re.I))
    try:
        env = (Path("/proc") / str(target.pid) / "environ").read_bytes()
        ids.update(i.decode() for i in re.findall(
            rb"(?:^|\0)(?:SteamAppId|SteamGameId)=(\d+)(?=\0|$)", env) if i != b"0")
    except OSError:
        pass
    if ids:
        return ids == {appid}
    return any(
        game_id == appid and f"/common/{folder}/" in target.exe
        for _, game_id, folder in catalog()
    )


def find(appid):
    candidates = [t for t in windows() if matches(t, appid)]
    if len(candidates) > 1:
        raise RuntimeError(f"Multiple matching windows for {GAMES[appid]}.")
    return candidates[0] if candidates else None


def launch(appid, stop=None):
    cfg = configuration()
    if appid not in cfg["authorized_games"]:
        raise ValueError("Game has not been authorized.")
    stop = stop or threading.Event()
    if stop.is_set():
        raise InterruptedError("Launch cancelled.")
    require_offline()
    existing = find(appid)
    if existing:
        return existing
    if not any(game_id == appid for _, game_id, _ in catalog()):
        raise FileNotFoundError(f"{GAMES[appid]} has no installed Steam manifest.")
    if stop.is_set():
        raise InterruptedError("Launch cancelled.")
    print(f"Launching {GAMES[appid]} in Steam offline mode", flush=True)
    subprocess.Popen(
        ["steam", "-offline", "-applaunch", appid],
        env={**os.environ, "SDL_VIDEODRIVER": "x11", "SDL_VIDEO_DRIVER": "x11"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )
    deadline = time.monotonic() + cfg["launch_timeout"]
    previous = None
    while time.monotonic() < deadline and not stop.wait(0.5):
        require_offline()
        target = find(appid)
        if target and target.same(previous):
            return target
        previous = target
    if stop.is_set():
        raise InterruptedError("Launch cancelled.")
    raise TimeoutError(f"No stable X11 window for {GAMES[appid]}.")


if __name__ == "__main__":
    for appid in configuration()["authorized_games"]:
        print(f"{appid}  {GAMES[appid]}")
