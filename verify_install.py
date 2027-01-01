"""Compare the managed source and desktop entry with the tested checkout."""

from pathlib import Path


def verify(root, installed, launcher):
    files = [(root / "agent.py", installed / "game_vision.py")]
    files.extend(
        (p, installed / p.relative_to(root)) for p in (root / "gamesight").rglob("*.py")
    )
    for src, dest in files:
        if (
            dest.is_symlink()
            or not dest.is_file()
            or dest.read_bytes().replace(b"# Managed by Game Vision\n", b"", 1)
            != src.read_bytes()
        ):
            raise RuntimeError(f"Installed source mismatch · {src.name}")
    entry = launcher.read_text()
    if f'Exec="{installed}/venv/bin/python" "{installed}/game_vision.py"' not in entry:
        raise RuntimeError("Unexpected desktop target")
    return len(files)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    print(
        "Matched installed sources and desktop target",
        verify(
            root,
            Path.home() / "local-ai-agent",
            Path.home() / ".local/share/applications/local-game-vision.desktop",
        ),
    )
