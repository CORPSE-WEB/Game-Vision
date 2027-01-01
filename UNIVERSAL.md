# Calibrating a local game

Game Vision 2.1.1 has one local gameplay loop. The controller can use a data-only profile, human demonstrations, bounded trials and observed outcomes. Support is experimental. A profile describes how to interpret pixels and send approved controls. A new game using these mechanics needs calibration but no change to Python. A new visual concept or control primitive may still require development.

## Set up a supervised offline test

1. Choose a disposable single-player world or another explicitly approved test. In Play select the specific game window and check **Edit keys**. Verify F8. Leave the mouse off until the target and mapping are reliable.
2. Inspect a local capture, including a stationary scene, menus, damage and interruptions. Copy the closest [example](examples/) outside Git. Choose an unambiguous player marker or a fixed camera anchor with two independent visible cues. Calibrate menu and death markers. Work at the intended capture width and UI scale.
3. Open **Game Library → Profiles** for the selected window and import your JSON. Validation rejects unsupported fields, key conflicts and oversized files. Import preserves an existing profile. Back it up before editing its local JSON. Review [controls and label collection](REALTIME.md#profiles-and-controls).
4. Run a short, supervised test. Confirm the intended window loses control on focus loss. Check that menus and ambiguous scenes cause a pause. Check for motion in both directions and actual outcomes in Learning. If a detector fires on an unrelated scene, stop and recalibrate it.
5. Collect human labels under **Training → Demonstrations**. Use multiple sessions and keep one or more for evaluation. In **Training → Models & data** train and compare a candidate. An unlabeled video, a confident guess and a dispatch alone supply no human label.

## Profile vocabulary

| Navigation | Input interpretation | Sample calibration |
| --- | --- | --- |
| horizontal | Side view with movement, jump and optional tracked travel | [Platformer](examples/platform.realtime.json) |
| four_way | Choose a screen axis to approach or avoid a tracked object | [Survival](examples/survival.realtime.json) |
| egocentric | Turn to center a target and approach. Search stops after a bounded turn | [First-person room](examples/room.realtime.json) |
| steer | Follow the nearest visible corridor with steering and throttle | [Racing](examples/racing.realtime.json) |

The illustrative profiles use BGR channel bounds in `sensors`. Each `box` is left, top, right, bottom in percentages of the captured image. Set `pixels` to the minimum matching pixel count. The default `unique` rejects ambiguity. Use `presence` for a marker, `nearest` for eligible tracked objects or `center` for a path strip. An `anchor` is a fixed reference point in screen percentages. It is a configured assumption. A missing path, out-of-date view or unsupported scene does not authorize a new input.

Use `controls` for base keys, `bindings` and `combos` for extra capabilities, and `rewards` for signed event values. The local Terraria implementation is isolated in `terraria_profile.py`. Its HUD, enemy cues and terrain are specific to that profile. Generic perception lives in `profiles.py` and `visual_rules.py`. The shared `navigation.py` and `reflex.py` use semantic observations.

For controlled experimentation configure an array such as `"experiments": ["right", "up"]`, select **Experiment**, and use the open-ended objective `auto`. Only mapped, approved directions can be probed. Each dispatched probe consumes its slot for the session. Negative evidence and known hazards veto probes. Safety and threat handling remain active. Do not use an online matchmaking session.

## What is shared

Each game keeps local evidence. Giving compatible profiles the same nonempty `transfer` group opts in to exchanging small counts of supported effects. A donor needs four qualifying observations. A local failure overrides donor advice. Two local successes can re-establish a preference. The receiving controller still needs matching visible cues and permitted capabilities. Skills currently cover approach, vault, sidestep, aim, strike, harvest and evade. For example, firing without a confirmed kill cannot teach aimed combat. Game-specific keys, pixels, demonstrations and policy weights stay separate. Cross-game combat transfer has only regression coverage.

## Reproduce the genre trials

Use a separate Python 3.11 environment with Tk, GLU, SDL2, Xvfb and xauth available. The optional simulator packages are excluded from the desktop runtime.

```sh
python3.11 -m venv .games-venv
.games-venv/bin/python -m pip install -r requirements-games.txt
LIBGL_ALWAYS_SOFTWARE=1 SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  GV_NO_LANGUAGE_MODELS=1 OPENBLAS_NUM_THREADS=1 xvfb-run -a \
  .games-venv/bin/python verify_genres.py --seconds 10 --seeds 1 2 3 4 --transfer
```

The harness passes rendered observations to the real controller and translates its virtual keys to engine controls. Environment counters score each run separately from the visual policy. The checks cover short tasks. They cannot establish desktop input reliability, full laps, sustained survival or success on arbitrary unseen games. See the [measured results](GAME_VISION_2_1.md).
