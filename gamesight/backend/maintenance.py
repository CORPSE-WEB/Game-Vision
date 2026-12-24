"""Keep recent checked installer snapshots. Ignore foreign and partial directories."""

import hashlib
import re
from pathlib import Path

ARCHIVE = "installed-and-learning.tar"
FILES = {ARCHIVE, "SHA256SUMS", "data.sha256"}


def verified(folder: Path) -> bool:
    if not re.fullmatch(r"upgrade-\d{8}T\d{6}Z-[0-9A-Za-z]{6}", folder.name):
        return False
    if folder.is_symlink() or not folder.is_dir():
        return False
    if {p.name for p in folder.iterdir()} != FILES:
        return False
    if any(p.is_symlink() or not p.is_file() for p in folder.iterdir()):
        return False
    with (folder / ARCHIVE).open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return (folder / "SHA256SUMS").read_bytes() == f"{digest}  {ARCHIVE}\n".encode()


def prune(root: Path, keep: int = 5) -> int:
    if keep < 2:
        raise ValueError("Keep at least two backups")
    snapshots = sorted((p for p in root.glob("upgrade-*") if verified(p)), reverse=True)
    for folder in snapshots[keep:]:
        for name in FILES:
            (folder / name).unlink()
        folder.rmdir()
    return len(snapshots[keep:])


if __name__ == "__main__":
    print(f"Removed {prune(Path.cwd())} old verified snapshots")
