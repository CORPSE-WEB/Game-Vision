"""Read-only local queries and bounded aggregates for the desktop."""

from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time
import httpx

from . import storage, models, tips


def read(path, default):
    try:
        if path.stat().st_size < 4000000:
            result = json.loads(path.read_text())
            if isinstance(result, type(default)):
                return result
    except (OSError, ValueError):
        pass
    return default


def measure(monitor, timeline, state, running):
    report = monitor.sample(timeline, state, running)
    metrics = {}
    timing = getattr(timeline, "timing", None)
    if timing:
        metrics.update(timing.counters())
        if not timing.predictions:
            metrics.pop("decisions_hz", None)
            metrics.pop("perception_hz", None)
        rows = list(timing.rows)
        if rows:
            for key, index in (("dispatch_ms", 3), ("reaction_ms", 4)):
                metrics[key] = (
                    1000 * sorted(r[index] for r in rows)[round(0.95 * (len(rows) - 1))]
                )
    for k in ("CPU", "GPU", "RAM", "VRAM", "Game"):
        match = re.search("^" + k + r"\s+([0-9.]+)", report, re.M)
        if match:
            metrics[k] = float(match[1])
    for p in Path("/sys/class/drm").glob("card[0-9]*/device/hwmon/hwmon*/temp1_input"):
        try:
            metrics["gpu_c"] = int(p.read_text()) / 1000
            report += f"\nGPU temperature   {metrics['gpu_c']:.1f} °C"
            break
        except (OSError, ValueError):
            pass
    if "reaction_ms" in metrics:
        report += f"\nSoftware reaction p95   {metrics['reaction_ms']:.2f} ms   ·   Input dispatch p95   {metrics['dispatch_ms']:.2f} ms"
    return report, metrics


def hardware():
    def run(args):
        if not shutil.which(args[0]):
            return ""
        try:
            r = subprocess.run(
                args, timeout=4, capture_output=True, text=True, errors="replace"
            )
            return r.stdout if not r.returncode else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    lines = []
    cpu = Path("/proc/cpuinfo")
    if cpu.exists():
        lines.append(
            next(
                (
                    s.partition(":")[2].strip()
                    for s in cpu.read_text().splitlines()
                    if s.startswith("model name")
                ),
                "CPU",
            )
        )
    ram = Path("/proc/meminfo")
    if ram.exists():
        lines.append(f"{int(ram.read_text().split()[1])/2**20:.1f} GiB RAM")
    for s in run(["lspci"]).splitlines():
        if any(
            k in s for k in ("VGA compatible", "3D controller", "Display controller")
        ):
            lines.append(s.partition(": ")[2][:146])
    for p in Path("/sys/class/drm").glob("card[0-9]*/device/mem_info_vram_total"):
        try:
            lines.append(f"{p.parts[4]}  ·  {int(p.read_text())/2**30:.1f} GiB VRAM")
        except (OSError, ValueError):
            pass
    for args, match in (
        (["vulkaninfo", "--summary"], "deviceName"),
        (["rocminfo"], "gfx"),
        (
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            "MiB",
        ),
        (["llama-cli", "--version"], "version"),
    ):
        item = next((s.strip() for s in run(args).splitlines() if match in s), "")
        if item:
            lines.append(args[0] + " · " + item[:115])
    try:
        import onnxruntime

        lines.append(
            "ONNX Runtime · " + ", ".join(onnxruntime.get_available_providers())
        )
    except (ImportError, OSError):
        pass
    result = dict(
        lines=lines, available=[], loaded={}, models=models.config().get("models", {})
    )
    if os.getenv("GV_NO_LANGUAGE_MODELS") == "1":
        result["status"] = "Language models disabled"
        return result
    try:
        with httpx.Client(
            base_url=models.HOST, timeout=2, trust_env=False, follow_redirects=False
        ) as client:
            tags = client.get("/api/tags")
            tags.raise_for_status()
            result["available"] = [
                m["name"]
                for m in tags.json()["models"]
                if "cloud" not in m["name"].lower() and not m.get("remote_host")
            ]
            active = client.get("/api/ps")
            active.raise_for_status()
            result["loaded"] = {
                m["name"]: (m.get("size", 0), m.get("size_vram", 0))
                for m in active.json()["models"]
            }
            result["status"] = "Ollama local"
    except (KeyError, ValueError, httpx.HTTPError):
        result["status"] = "Local Ollama unavailable"
    return result


def configure_model(role, name):
    if (
        role not in models.DEFAULTS
        or name not in hardware()["available"]
        or not models.supports(None, name, role)
    ):
        raise ValueError("Choose a verified, compatible local model")
    cfg = models.config()
    cfg.setdefault("models", {})[role] = name
    storage.atomic(models.ROOT / "config.json", cfg)
    return hardware()


def unload(name):
    if name not in hardware()["loaded"] or not models.supports(None, name, "strategy"):
        raise ValueError("Only a currently loaded local model may be unloaded")
    response = httpx.post(
        models.HOST + "/api/generate",
        json=dict(model=name, keep_alive=0, stream=False),
        timeout=12,
        trust_env=False,
        follow_redirects=False,
    )
    response.raise_for_status()
    return hardware()


def library():
    saved = read(storage.DATA / "library.json", {})
    entries = {}
    for name, appid, directory in tips.catalog():
        if not appid.isdigit():
            continue
        art = Path.home() / ".steam/steam/appcache/librarycache"
        possible = [art / (appid + "_header.jpg"), art / appid / "header.jpg"]
        entries[name] = {
            "steam": appid,
            "art": str(next((p for p in possible if p.is_file()), "")),
        }
    for title, details in saved.items():
        if isinstance(details, dict):
            entries.setdefault(title, {}).update(details)
    return entries


def save_game(title, fields):
    if not title or len(title) > 120:
        raise ValueError("Enter a short public game name")
    path = storage.DATA / "library.json"
    entries = read(path, {})
    item = entries.setdefault(title, {})
    for k, v in fields.items():
        if k in ("teach", "play"):
            v += item.get(k, 0)
        item[k] = v
    storage.atomic(path, entries)
    return library()


def summary(slug, layout=None, target=None):
    details = []
    if layout and target:
        memory = layout.memory(target)
        details.append(f"Demonstrations · {memory.count:,} labeled samples")
        for suffix, title in (
            (".series.gru.npz", "GRU"),
            (".series.gru.previous.npz", "Fallback GRU"),
            (".yolox.onnx", "Detector"),
        ):
            file = memory.path.with_suffix(suffix)
            if file.is_file():
                details.append(
                    f"{title}  ·  {time.strftime('%Y-%m-%d',time.localtime(file.stat().st_mtime))}"
                )
        for p in memory.path.parent.glob(memory.path.stem + ".series.gru.*.live.json"):
            for version, ratings in read(p, {}).items():
                if ratings:
                    details.append(
                        f"Checkpoint {version[:9]}  ·  {sum(ratings)}/{len(ratings)} rated successes"
                    )
        series = memory.path.with_suffix(".series.db")
        if series.is_file():
            with closing(
                sqlite3.connect(series.as_uri() + "?mode=ro", uri=True, timeout=0.15)
            ) as db:
                for source, n in db.execute(
                    "SELECT source,count(*) FROM samples GROUP BY source"
                ):
                    details.append(f"{source}  ·  {n} sequences")
    for file in (storage.DATA / "games").glob("skills-*.json"):
        skills = read(file, {}).get(slug, {})
        for k, n in skills.items():
            if n >= 2:
                details.append(f"Skill · {k} · {n} supporting outcomes")
    return details


def outcomes(slug="", origin="", start="", end="", session="", checkpoint=""):
    path = storage.DATA / "sessions.sqlite"
    if not path.exists():
        return []
    lo = time.mktime(time.strptime(start, "%Y-%m-%d")) if start else 0
    hi = time.mktime(time.strptime(end, "%Y-%m-%d")) + 86400 if end else float("inf")
    with closing(
        sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.2)
    ) as db:
        db.row_factory = sqlite3.Row
        has_meta = db.execute(
            "select 1 from sqlite_master where name='session_meta'"
        ).fetchone()
        query = """SELECT id,started,game,goal,reward FROM sessions WHERE (?='' OR game=?)
          AND started>=? AND started<? AND (?='' OR id=?) ORDER BY id DESC LIMIT 160"""
        data = []
        for row in db.execute(query, (slug, slug, lo, hi, session, session)):
            sid = row["id"]
            meta = (
                db.execute(
                    "SELECT * FROM session_meta WHERE session=?", (sid,)
                ).fetchone()
                if has_meta
                else None
            )
            if checkpoint and (
                not meta or not (meta["checkpoint"] or "").startswith(checkpoint)
            ):
                continue
            rows = db.execute(
                """SELECT a.origin,a.action,t.reward,t.event FROM actions a
                LEFT JOIN transitions t USING(session,step) WHERE a.session=? AND (?='' OR a.origin=?)""",
                (sid, origin, origin),
            ).fetchall()
            if origin and not rows:
                continue
            good = sum((a[2] or 0) > 0 for a in rows)
            bad = sum((a[2] or 0) < 0 for a in rows)
            causes = Counter(a[1] for a in rows if (a[2] or 0) < 0)
            rec = [a for a in rows if a[0] in ("Recovery", "Detour") and a[2]]
            data.append(
                dict(
                    session=sid,
                    stamp=row["started"],
                    game=row["game"],
                    goal=row["goal"],
                    controllers=sorted({a[0] for a in rows if a[0]}),
                    successes=good,
                    failures=bad,
                    unknown=len(rows) - good - bad,
                    reward=sum(a[2] or 0 for a in rows) if origin else row["reward"],
                    mistakes=causes.most_common(3),
                    loops=sum(a[3] == "loop" for a in rows),
                    objectives=sum(a[3] == "objective" for a in rows),
                    recovered=sum(a[2] > 0 for a in rec),
                    recoveries=len(rec),
                    success=100 * good / (good + bad) if good + bad else None,
                    failure=100 * bad / (good + bad) if good + bad else None,
                    seconds=meta["duration"] if meta else None,
                    confidence=meta["confidence"] if meta else None,
                    checkpoint=meta["checkpoint"] if meta else "",
                    survival=meta["survival"] if meta else None,
                )
            )
        return data


def import_profile(path, target, layout):
    """Install a validated data-only profile. Existing settings always win."""
    from .profiles import Profile

    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32768:
        raise ValueError("Select a JSON profile up to 32 KiB")
    raw = path.read_bytes()
    if len(raw) > 32768:
        raise ValueError("Profile too large")
    rules = Profile.parse(target, json.loads(raw))
    layout.with_rules(rules)
    dest = target.settings.with_suffix(".realtime.json")
    dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        with dest.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(raw)
    except FileExistsError as exc:
        raise ValueError(
            "Existing profile preserved. Review its local JSON before replacing it."
        ) from exc
    return rules.navigation


def session_sample(job, timing):
    if not timing or not (timing.rows or timing.iterations):
        return
    rows = list(timing.rows)
    counters = timing.counters()
    summary = dict(
        stamp=int(time.time()),
        duration=round(job.elapsed, 1),
        checks=timing.iterations,
        selected=timing.selected,
        dispatched=timing.dispatched,
        device_events=counters["device_events"],
        renewals=timing.renewals,
        rejected=timing.counts()[0],
        waits=timing.counts()[1],
        successes=timing.good,
        failures=timing.bad,
        rate=round(counters["decisions_hz"], 2) if timing.predictions else None,
        reaction=(
            round(
                sorted(row[4] * 1000 for row in rows)[round(0.95 * (len(rows) - 1))], 2
            )
            if rows
            else None
        ),
        dispatch=(
            round(
                sorted(row[3] * 1000 for row in rows)[round(0.95 * (len(rows) - 1))], 2
            )
            if rows
            else None
        ),
        dropped=counters["discarded_frames"],
        expired=counters["expired_decisions"],
    )
    path = storage.DATA / "session-performance.json"
    storage.atomic(path, (read(path, []) + [summary])[-60:])
