# Contributing to Game Vision

Use short-lived branches from main and open a pull request. Keep changes small. Use Conventional Commits such as `fix: preserve verified jump examples` or `feat: add a session counter`. Never commit captures, user data, keys, tokens, local settings or installed environments.

## Code map

- gamesight/frontend contains the window picker and control editor. gamesight/ui.py coordinates Tk and workers.
- gamesight/backend contains movement examples and session metrics. gamesight/autoplay.py owns the control loop and gamesight/coach.py owns SQLite sessions.
- The older picker, options and lessons import paths remain compatible. The installer discovers Python modules recursively under gamesight. Keep experiments outside the package and verify the installed copy.
- Keep input scoped to the selected game. Preserve release on stop and the F8 emergency path.

## Checks

Follow the README setup. Run ./quality.sh and the Xvfb smoke test. Flake8 checks syntax and undefined names across the app and tests. Black and mypy cover the extracted feature folders. Pytest writes coverage.xml. Tests use synthetic windows or an isolated display. Do not connect the test container to your desktop or mount game credentials.

## Containers

```sh
docker build --target runtime -t gv-runtime .
docker run --rm gv-runtime
docker build --target dev -t gv-dev .
docker run --rm gv-dev ./quality.sh
docker run --rm -e GV_TEST_DEMO=1 gv-dev xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" python smoke.py
docker run --rm -v "$PWD/gamesight:/app/gamesight:ro" gv-dev
```

The runtime image shows CLI help. The last command watches Python source changes and restarts tests. It never automatically restarts game control. The container has no host screen, OBS, model service or Steam session by default.

## Releases

Pushes to main and pull requests run container builds, quality checks and a demo test. To publish, a maintainer runs the Game Vision workflow manually on main and selects release. The release job runs only after checks pass. Review the proposed commit history first. Reinstalling never commits or pushes. Use backup.sh only for an explicit source backup and push.
