#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
py="$HOME/local-ai-agent/venv/bin/python"
"$py" -B -m unittest discover
xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" "$py" -B smoke.py
