#!/bin/bash
set -euo pipefail
if [[ -x .venv/bin/python ]]; then export PATH="$PWD/.venv/bin:$PATH"; fi
export OPENBLAS_NUM_THREADS=1 OPENCV_FOR_THREADS_NUM=2
cd "$(dirname "$0")"
python -m flake8 -j1 --select=E9,F821,F822,F823 agent.py gamesight test_*.py smoke.py verify_*.py
python -m black --check gamesight/frontend gamesight/backend
python -m mypy gamesight/frontend gamesight/backend
python -m pytest -q --cov=gamesight --cov-report=term --cov-report=xml test_*.py
# Include actual Tk/X11 event delivery when a disposable display is available.
if command -v xvfb-run >/dev/null && command -v xdotool >/dev/null; then
    GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" \
        python -m coverage run --append smoke.py
    GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 2304x960x24 -nolisten tcp" \
        python -m coverage run --append verify_desktop.py
    python -m coverage report
    python -m coverage xml
fi
