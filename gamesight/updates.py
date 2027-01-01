"""Manual official-channel updates. Never interpret release notes or shell text."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import quote

import httpx

from . import storage
from .runtime_lock import activity_lock

REPO = "CORPSE-WEB/Game-Vision"
REMOTE = "https://github.com/" + REPO + ".git"
BRANCH = "game-vision-2.1-autonomous-gameplay"
AGENT = Path.home() / "local-ai-agent"
BACKUPS = Path.home() / ".local/share/game-vision-backups"
LAUNCHER = Path.home() / ".local/share/applications/local-game-vision.desktop"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def installed():
    try:
        value = (AGENT / ".game-vision-version").read_text().strip()
        if re.fullmatch("[0-9a-f]{40}", value):
            return value
    except OSError:
        pass
    return "Unrecorded local build"


def api(path):
    endpoint = "/repos/" + REPO + "/" + path
    r = httpx.get(
        "https://api.github.com" + endpoint,
        timeout=12,
        trust_env=False,
        follow_redirects=False,
    )
    if r.status_code in (403, 404) and shutil.which("gh"):
        # Use the signed-in CLI for private repos. Never read or log its token.
        return json.loads(
            subprocess.run(
                ["gh", "api", "--hostname", "github.com", endpoint],
                check=True,
                capture_output=True,
                timeout=15,
            ).stdout
        )
    r.raise_for_status()
    return r.json()


def check(channel):
    if channel not in ("stable", "development"):
        raise ValueError("Unknown channel")
    tag = BRANCH
    release = {}
    if channel == "stable":
        try:
            release = api("releases/latest")
        except (httpx.HTTPStatusError, subprocess.CalledProcessError) as exc:
            raise ValueError(
                "No accessible stable release. Check GitHub access or choose development."
            ) from exc
        tag = release["tag_name"]
        if not re.fullmatch(r"v?\d+\.\d+\.\d+", tag):
            raise ValueError("Unsupported stable version tag")
    response = api("commits/" + quote(tag, safe=""))
    sha = response["sha"]
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid commit ID")
    commit = response["commit"]
    return dict(
        sha=sha,
        channel=channel,
        version=tag,
        verified=commit["verification"]["verified"] is True,
        notes=str(release.get("body") or commit["message"])[:3000],
    )


def destinations():
    return {"app": AGENT, "data": storage.DATA, "launcher": LAUNCHER.parent}


def files(group):
    base = destinations()[group]
    if group == "app":
        paths = [
            AGENT / f for f in ("game_vision.py", "vision.py", ".game-vision-version")
        ]
        paths += list((AGENT / "gamesight").rglob("*.py"))
    elif group == "data":
        paths = base.rglob("*")
    else:
        paths = [LAUNCHER]
    if base.is_symlink():
        raise ValueError("Cannot back up a linked root")
    for f in paths:
        if f.is_symlink() or not f.resolve().is_relative_to(base.resolve()):
            raise ValueError("Linked files are unsupported")
        if f.is_file():
            yield f


def backup():
    BACKUPS.mkdir(mode=0o700, exist_ok=True, parents=True)
    root = Path(
        tempfile.mkdtemp(dir=BACKUPS, prefix=time.strftime("desktop-%Y%m%d-%H%M%S-"))
    )
    manifest = {}
    for group, base in destinations().items():
        for f in files(group):
            name = group + "/" + f.relative_to(base).as_posix()
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copy2(f, dest)
            manifest[name] = digest(dest)
            if manifest[name] != digest(f):
                raise ValueError("A file changed during backup")
    storage.atomic(root / "manifest.json", manifest)
    return root


def restore(root, groups=("data",)):
    if (
        root.is_symlink()
        or root.resolve().parent != BACKUPS.resolve()
        or not root.name.startswith("desktop-")
    ):
        raise ValueError("Choose a local desktop backup")
    manifest = json.loads((root / "manifest.json").read_text())
    copies = []
    for name, expected in manifest.items():
        group, rel = name.split("/", 1)
        if group not in groups:
            continue
        base = destinations()[group]
        src = root / name
        dest = base / rel
        if (
            not src.resolve().is_relative_to(root.resolve())
            or not dest.resolve().is_relative_to(base.resolve())
            or src.is_symlink()
            or dest.is_symlink()
            or Path(rel).is_absolute()
            or ".." in Path(rel).parts
            or group == "launcher"
            and dest != LAUNCHER
            or digest(src) != expected
        ):
            raise ValueError("Backup integrity check failed")
        copies.append((src, dest, expected))
    for src, dest, expected in copies:
        with storage.atomic_file(dest, "wb") as stream, src.open("rb") as original:
            shutil.copyfileobj(original, stream)
            os.fchmod(stream.fileno(), 0o700 if os.access(src, os.X_OK) else 0o600)
        if digest(dest) != expected:
            raise ValueError("Restored content differs")


def local_backup(job):
    with activity_lock():
        return backup()


def recover(job, root):
    with activity_lock():
        old = backup()
        try:
            restore(root)
        except Exception:
            restore(old)
            raise
        return old


def transaction(apply, verify):
    previous = backup()
    try:
        apply()
        verify()
        manifest = json.loads((previous / "manifest.json").read_text())
        for name, expected in manifest.items():
            if name.startswith("data/") and digest(storage.DATA / name[5:]) != expected:
                raise ValueError("Update changed learning data")
    except BaseException:
        # Remove only new managed source files created by this update.
        manifest = json.loads((previous / "manifest.json").read_text())
        for f in files("app"):
            if "app/" + f.relative_to(AGENT).as_posix() not in manifest and (
                f.name == ".game-vision-version"
                or b"# Managed by Game Vision" in f.read_bytes()[:200]
            ):
                f.unlink()
        restore(previous, ("app", "launcher", "data"))
        raise
    return previous


def install(job, requested):
    with activity_lock(), tempfile.TemporaryDirectory() as temp:
        job.report("Checking official version", 0.05)
        current = check(requested["channel"])
        sha = current["sha"]
        if sha != requested["sha"] or not current["verified"] or sha == installed():
            raise ValueError(
                "Version changed, already installed or missing a verified signature"
            )
        stage = Path(temp)
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("GIT_", "PYTHONPATH"))
        }
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",
        )

        def command(*args, cwd=stage):
            subprocess.run(
                args,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
                timeout=120,
            )

        job.report("Fetching the confirmed commit", 0.2)
        command("git", "init", "-q")
        command(
            "git",
            "-c",
            "fetch.fsckObjects=true",
            "-c",
            "http.followRedirects=false",
            "fetch",
            "--no-tags",
            "--depth=1",
            REMOTE,
            sha,
        )
        command("git", "fsck", "--strict")
        command("git", "checkout", "--detach", sha)
        if any(p.is_symlink() for p in stage.rglob("*")):
            raise ValueError("Unexpected links in update")
        python = AGENT / "venv/bin/python"
        if not python.is_file():
            raise RuntimeError("Use the local installer first")
        job.report("Checking application imports", 0.45)
        command(python, "-B", "agent.py", "--help")
        if job.stop.is_set():
            return
        job.report("Backing up and installing", 0.65)

        def apply():
            command(python, "-B", "agent.py", "--install-only")
            with storage.atomic_file(AGENT / ".game-vision-version") as f:
                f.write(sha)

        def verify():
            job.report("Verifying installation and stored data", 0.9)
            command(python, "-B", "game_vision.py", "--help", cwd=AGENT)
            command(
                python, "-B", "-c", "import gamesight.ui, gamesight.autoplay", cwd=AGENT
            )
            command("desktop-file-validate", LAUNCHER, cwd=AGENT)

        return transaction(apply, verify)
