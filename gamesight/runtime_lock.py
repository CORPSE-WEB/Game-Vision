"""Shared Linux activity lock for the desktop and isolated training interpreters."""

import fcntl
import os
from pathlib import Path
from contextlib import contextmanager


@contextmanager
def activity_lock():
    root = Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    if not root.is_dir():
        root = Path.home() / ".local/share/game-vision"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "game-vision.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy(
                "Finish the running gameplay or training session first."
            ) from exc
        yield


class Busy(RuntimeError):
    pass
