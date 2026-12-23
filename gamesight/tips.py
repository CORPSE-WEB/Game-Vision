"""Game names from local Steam manifests and local DeepSeek advice."""

import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .coordinator import ask

TOPICS = ("general", "movement", "combat", "controls", "puzzle", "strategy", "survival")
BAD = re.compile(
    r"https?[:/]|www\.|@|\b(?:ignore|instruction|system prompt|developer|assistant|download|install|subscribe|password|invite|discord|cheat|hack|console|exploit|terminal|command|script|website|account|purchase|login|browser|github|email|payment|paypal|modding|mods|shell|alt|ctrl|windows|click here)\b",
    re.I,
)
CACHE = {}
LOCK = threading.Lock()


def public_name(value):
    name = " ".join(value.split())
    if (
        not 2 <= len(name) <= 85
        or not re.fullmatch(r"[\w .:'’!&+™®()–-]+", name)
        or BAD.search(name)
    ):
        raise ValueError(
            "Enter a public game name without links or private information."
        )
    return name


def normal(s):
    return re.sub(r"[^\w]", "", s.casefold())


@lru_cache(maxsize=1)
def catalog():
    """Use local installed titles, never raw window titles, as automatic search names."""
    steam = Path.home() / ".steam/steam/steamapps"
    libraries = {steam}
    try:
        vdf = (steam / "libraryfolders.vdf").read_text()
        libraries.update(
            Path(path) / "steamapps" for path in re.findall(r'"path"\s+"([^"]+)"', vdf)
        )
    except OSError:
        pass
    items = []
    for library in libraries:
        for manifest in library.glob("appmanifest_*.acf"):
            try:
                fields = dict(
                    re.findall(
                        r'"(name|appid|installdir)"\s+"([^"]+)"', manifest.read_text()
                    )
                )
                items.append(
                    (public_name(fields["name"]), fields["appid"], fields["installdir"])
                )
            except (KeyError, OSError, ValueError):
                pass
    return items


def game_name(target):
    if target is None or target.browser:
        return ""
    ids = set(re.findall(r"\bsteam_app_(\d+)\b",target.kind,re.I))
    if ids:
        return next((n for n,i,_ in catalog() if ids == {i}), "")
    for name, appid, folder in catalog():
        if (
            re.search(r"steam_app_" + re.escape(appid) + r"\b", target.kind, re.I)
            or f"/common/{folder}/" in target.exe
            or normal(target.title) == normal(name)
            or (len(normal(folder)) >= 5 and normal(folder) in normal(target.kind))
        ):
            return name
    return ""


@dataclass(frozen=True)
class Tip:
    title: str
    url: str
    excerpt: str
    source: str

    def message(self):
        return f"{self.source} · {self.title}\n{self.excerpt}\n{self.url}"


def search(name, topic="general", cancel=None):
    name = public_name(name)
    if topic not in TOPICS:
        raise ValueError("Choose a tip topic.")
    cancel = cancel or threading.Event()
    if cancel.is_set():
        return None
    key = (normal(name), topic)
    with LOCK:
        entry = CACHE.get(key)
        if entry and entry[0] > time.monotonic():
            return entry[1]
    answer = ask(
        "strategy",
        f"Game: {name}. Topic: {topic}. Give up to three short practical tips "
        "for gameplay. Do not assume a particular scene, "
        "invent controls, suggest online resources or give computer commands.",
        brief=True, cancel=cancel,
    )
    if cancel.is_set() or not answer:
        return None
    result = Tip(f"{name} · {topic}", "", answer[:1200], "Local DeepSeek")
    with LOCK:
        if len(CACHE) >= 80:
            CACHE.pop(next(iter(CACHE)))
        CACHE[key] = (time.monotonic() + 1800, result)
    return result


# Only recognized tactics can enter a controller prompt.
TACTICS = {
    "jump": "time jumps and check the landing",
    "dash": "use a short dash for movement",
    "dodge": "dodge incoming attacks",
    "parry": "time a parry just before impact",
    "block": "block when attacked",
    "cover": "move behind cover",
    "climb": "look for a climbable surface",
    "heal": "recover health in a safe position",
    "attack": "look for an opening before attacking",
    "wait": "wait for a safe opening",
    "interact": "interact with an in-game object",
    "hidden": "check for hidden paths",
    "switch": "look for switches or levers",
    "avoid": "avoid the current hazard",
    "run": "use sustained movement",
    "sprint": "sprint across the gap",
    "roll": "roll to evade",
    "distance": "keep some distance",
    "timing": "change the timing of the last move",
    "aim": "adjust aim before acting",
    "crouch": "try crouching",
    "wall": "try a route along a wall",
    "door": "check nearby doors",
}


def advice(tip):
    if not tip:
        return ""
    words = re.findall("[a-z]+", tip.excerpt.lower())
    chosen = []
    for i, word in enumerate(words):
        if word in TACTICS and not set(words[max(0, i - 3) : i]) & {
            "never",
            "no",
            "not",
            "avoid",
            "without",
            "don",
            "stop",
        }:
            if TACTICS[word] not in chosen:
                chosen.append(TACTICS[word])
    return ", ".join(chosen[:3])
