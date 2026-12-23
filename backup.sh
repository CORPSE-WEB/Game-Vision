#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
git add -u
git diff --cached --quiet || git commit -qm "Verified Game Vision $(date -u +%FT%TZ)"
mkdir -p backups
chmod 700 backups
bundle="backups/$(git rev-parse --short HEAD).bundle"
git bundle create "$bundle" main HEAD
git bundle verify "$bundle"
repo=CORPSE-WEB/Game-Vision
if [[ "$(gh api user --jq .login 2>/dev/null || true)" != CORPSE-WEB ]]; then
    echo "Local backup verified. GitHub CLI login pending."
    exit 0
fi
if ! gh repo view "$repo" >/dev/null 2>&1; then
    gh repo create "$repo" --private || { echo "GitHub creation failed. Local backup retained."; exit 0; }
fi
if [[ "$(gh repo view "$repo" --json visibility --jq .visibility)" == PRIVATE ]]; then
    git -c credential.helper= -c 'credential.helper=!gh auth git-credential' push "https://github.com/$repo.git" main || echo "Remote backup failed. Local backup retained."
else
    echo "Private visibility unconfirmed. Local backup only."
fi
