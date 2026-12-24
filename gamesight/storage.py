"""Local model data, atomic saves and exclusive game control."""

import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .observe import Stop

DATA = Path.home() / ".local/share/game-vision"


@contextmanager
def atomic_file(path, mode="w"):
    """Publish completed files only, removing partial writes on failure."""
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    temp = tempfile.NamedTemporaryFile(mode=mode, dir=path.parent, delete=False)
    try:
        with temp as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def atomic(path, data):
    with atomic_file(path) as f:
        json.dump(data, f, indent=2, sort_keys=True, allow_nan=False)


@contextmanager
def exclusive():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = (
        Path(os.getenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        / "game-vision.lock"
    )
    with lock.open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Stop("A game session is already running.") from exc
        yield
