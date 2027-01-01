#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
py="$HOME/local-ai-agent/venv/bin/python"
"$py" -B -m unittest discover
GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" "$py" -B smoke.py
GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 2304x960x24 -nolisten tcp" "$py" -B verify_desktop.py
