#!/usr/bin/env bash
# Reinstall on this Ubuntu account. Never unpack over existing game data.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
python="$HOME/local-ai-agent/venv/bin/python"
if [[ ! -x "$python" ]]; then
    printf '%s\n' "Cannot find the existing Game Vision virtual environment at $python." >&2
    exit 1
fi
lock="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/game-vision.lock"
# flock can reserve an existing local Linux lock without truncating it.
if [[ -f "$lock" ]]; then
    exec 9<"$lock"
else
    exec 9>>"$lock"
fi
if ! flock -n 9; then
    printf '%s\n' 'Stop the running Game Vision session before reinstalling.' >&2
    exit 1
fi
backup="$(mktemp -d "$PWD/upgrade-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")"
(
    cd "$HOME"
    tar --exclude=local-ai-agent/venv -cf "$backup/installed-and-learning.tar" \
        local-ai-agent .local/share/game-vision .local/share/applications/local-game-vision.desktop
    tar -df "$backup/installed-and-learning.tar"
    find .local/share/game-vision -type f -exec sha256sum '{}' + > "$backup/data.sha256"
)
(cd "$backup" && sha256sum installed-and-learning.tar > SHA256SUMS)
printf 'Verified backup in %s\n' "$backup"
./verify.sh
"$python" -B agent.py --install-only
desktop-file-validate "$HOME/.local/share/applications/local-game-vision.desktop"
(
    cd "$HOME"
    sha256sum -c "$backup/data.sha256"
    cd local-ai-agent
    "$python" -B -c 'import gamesight.autoplay, gamesight.continuous, gamesight.ui, gamesight.development'
    "$python" -B game_vision.py --help >/dev/null
)
if [[ "${GV_KEEP_BACKUPS:-0}" != 1 ]]; then
    "$python" -B -m gamesight.backend.maintenance
fi
"$python" -B verify_install.py
if git diff --quiet HEAD -- agent.py gamesight && [[ -z "$(git ls-files --others --exclude-standard gamesight)" ]]; then
    git rev-parse HEAD > "$HOME/local-ai-agent/.game-vision-version.tmp"
    mv -f "$HOME/local-ai-agent/.game-vision-version.tmp" "$HOME/local-ai-agent/.game-vision-version"
fi
printf '%s\n' 'Upgrade and data checks finished. Reopen Game Vision from Applications.'
