# Game Vision 2.1.2

Game Vision controls a selected X11 or XWayland game window in single-player, private tests or explicitly permitted environments. The live controller reads the latest frame and runs local visual rules independently of optional model requests. See [the 2.1 development report and measured limits](GAME_VISION_2_1.md), [worker architecture and game profiles](REALTIME.md) and the [earlier 2.0 experiments](GAME_VISION_2.md).

Launch Game Vision from Applications or run `python agent.py` in the development environment. To upgrade an existing desktop installation, stop Game Vision and run `GV_KEEP_BACKUPS=1 ./reinstall-game-vision.sh` from this checkout. It uses `~/local-ai-agent/venv`, backs up code and learning data, tests, installs and verifies data checksums. Reopen the app after upgrading.

**[Desktop guide and screenshots](DESKTOP.md) · [Add a game or run genre tests](UNIVERSAL.md) · [Development workflow](AGENTS.md)**

![Game Vision dashboard during a local Beacon Run test](screenshots/dashboard.png)

**Playing while you work** — In Play, choose **Input** before starting. Use **Background** for the paired demo. For a compatible offline X11 game on GNOME Wayland, use **Launch isolated**, choose a trusted standalone executable and select the game in the second Game Vision window. A private Xwayland server and `xauth` are required. An existing desktop game cannot be moved into that display. Use **Observe Only** for capture without input. For coverage, startup instructions, emergency stop behavior and limitations see [input modes](DESKTOP.md#input-modes) and [live results](GAME_VISION_2_1.md).

The sidebar stays available during gameplay and agent tasks. **Tasks** shows active workers, conflicts and individual cancellation. **Emergency stop** and F8 remain available on every page. For a first test open the demo game and choose Play. Training and model selection are optional. Game compatibility is experimental.

### Play with language models disabled

Play never requires a language model to approve inputs, recognize gameplay, resume after manual control or recover from a collision. For a supervised offline test start the installed launcher with the following environment setting. It applies only to this process. Leave optional game research and chat closed.

```sh
GV_NO_LANGUAGE_MODELS=1 GV_METRICS=1 ~/local-ai-agent/venv/bin/python -B ~/local-ai-agent/game_vision.py
```

Use Play. A calibrated game can run from local visual rules alone. Enable **Temporal GRU** for an existing validated, compatible checkpoint. For a new game, calibrate a [local profile](REALTIME.md#profiles-and-controls) or explicitly teach examples. Unrecognized scenes stay paused for safety. The separate detailed model Preview needs Ollama and is unavailable with this switch.

To reproduce the trained offline test, use the development setup below with the isolated Lab training environment. `verify_offline.py` trains from disposable simulator sessions, disables language access, traps attempted model and network calls and requires sustained GRU dispatch, real Beacon Run collections, a response to a test projectile, continued neural movement and release. It never installs simulator weights in the desktop.

### Reliability candidate on the development branch

The installed version remains 2.1.2 while the next milestone is being tested. Choose an open exploration objective to allow evidence-based detours. Use a single direction to prevent route reversal during recovery. Configure `attack_range` and `attack_interval_ms` in a [local profile](REALTIME.md#defense-and-route-recovery) to match the equipped weapon. Keep pointer input off until you have checked the cues in a disposable world.

In **Performance**, check new dispatches separately from renewals, the current scene and waiting reason, health losses, and verified goals. A terrain estimate measures relative motion and can include knockback. It cannot establish combat success. See the [development report](GAME_VISION_2_1.md) for the installed hardware trials and remaining issues.

**Terraria test warning.** Use disposable saves and leave MangoHud off for now. The Vulkan client crashed during shutdown with the overlay enabled. Steam's own crash reporter can submit dumps independently of Game Vision's local-only model settings. The controller still dies in combat and can pause at a suspected drop. Supervise the session and be ready to stop.

### First single-player test

Use a disposable Terraria world, a windowed client and the classic heart and hotbar display. Select the game, verify the key bindings, enter “Explore right and jump over obstacles” and start Play with mouse control off. Confirm permission and focus the game. Check the Performance panel, then press F8 to stop. Try the opposite direction in a new run. Open inventory or settings should interrupt input. If the HUD is unrecognized, stop and check the profile. Recognition and route selection are estimates. Supervise the test.

The native Terraria profile expects a classic HUD. It can move and jump using the current view. It may pause for a drop, a lost target or insufficient evidence. For aim and attack, enable mouse input only after verifying local enemy cues in an approved test. The lightweight rules do not cover every enemy, biome, UI scale or inventory. No game footage, learned weights or personal bindings ship with the repository.

### Teach a local policy

1. Check the selected layout and open Training → Demonstrations and press Teach during authorized gameplay. Use at least three separate sessions for held-out evaluation, preferably five or more for calibration. Stop before changing the layout.
2. After gameplay, open Advanced → Learning lab → Dataset, then Train GRU + inverse. The Lab expects a separate Linux Python environment at `~/.local/share/game-vision-lab/vision/bin/python` with NumPy, OpenCV and a compatible PyTorch build. Set `GV_SERIES_LIMIT` to change the default 100,000-sample limit. PyTorch runs only in the training interpreter.
3. Enable the temporal controller for a supervised foreground test. Low-confidence actions are withheld. A separately confirmed visual route can continue. Review outcomes in Learning. An inferred video action never becomes a human label.
4. For object calibration use the [private clip review workflow](REALTIME.md#local-labels-and-templates). Keep recordings and weights outside the checkout.

## Select and research

1. Open the desired game on the intended account. For online games choose a mode where automated play is permitted. The controller uses the current window and does not change Steam accounts, log in, join matches or bypass anti-cheat.
2. In Play, choose Select window. Game Library → Research can optionally research a recognized Steam game on selection. This is off by default. For other windows, including browsers, enter the public title under Research and choose Research. Browser windows support observation only. A title change stops capture.
3. Research sends public game identifiers and search terms to Steam, Wikipedia and YouTube. It uses yt-dlp, local Ollama and the configured vision model. A YouTube video ID overrides automatic expert selection. Recommendations rely on titles, descriptions, available English captions and sampled preview frames. A title cannot verify professional status. Review the source links under Research, especially for sequels or custom keybinds. Search again to refresh saved notes.
4. Play automatically shows the AI objective and active key bindings. Your saved edits take priority, followed by supported Steam game files (Valve user_keys_default.vcfg plus overrides when the game process identifies its account), then documented guide keys. Research can switch off saved-key priority for the current selection. Edit keys saves corrections. An unverified WASD preset is clearly labeled. When research is unavailable the AI follows the visible in-game objective. The editor supports four directions, four actions and optional mouse controls. [Realtime profiles](REALTIME.md#profiles-and-controls) can extend the mapped actions with sprint, crouch, tools and chords. CLI sessions and offline training reuse available cached guides.
5. Choose 1 hour, 2 hours, 4 hours, a shorter preset or type 1–240 minutes. Preview sends no inputs. Start Play in a playable scene and focus the selected window. F8 or Stop ends a run. Verify F8 before relying on it. Foreground loses control on focus change. Use the second controller window for isolated sessions. For native Wayland games use the capture portal for observation. Verify the in-app emergency stop before playing.

## Team

AI Team → Conversation shares recent conversation across the local roles for the selected game while the app is open. Auto asks the coordinator to route your question. All agents requests sequential replies and asks the coordinator to select one. You can pick a single specialist. Responses are advisory and the ranking can be wrong. Conversations run as background tasks. Local Ollama tasks and answers are logged under ~/.local/share/game-vision/agents/memory. Research is stored under ~/.local/share/game-vision/guides. Keep credentials out of chat.

Teach records demonstrations. Predict tests lessons without sending keys. Advice and F7 request local advice. Play → Capture uses OBS for observation. The separate continuous Steam rotation in Training → Practice still requires Offline Mode and the authorized list in ~/.local/share/game-vision/agents/autonomous.json.


## Development and monitoring

Open Performance in the sidebar during a session for Linux CPU, memory, AMD GPU, capture throughput and recent local inference timings. Play → Capture → Share Wayland window opens a one-window desktop portal for observation with the local vision model. Use Stop to close sharing. Game input requires a verified X11 or XWayland window.

Run `./verify.sh` for offline unit tests and the Xvfb dashboard check. Reinstallation normally keeps the five newest verified installer snapshots. Use `GV_KEEP_BACKUPS=1 ./reinstall-game-vision.sh` to retain them all. Unknown or incomplete backup folders are left alone. Reinstall performs no Git operations. The separate `./backup.sh` can commit and push changes. Review it before use.

## Choosing local models

The local configuration is `~/.local/share/game-vision/agents/config.json`. Its `models` object maps vision, strategy, coordinator, developer, coder and reviewer to installed Ollama tags. The app uses the configured model first and checks local availability. Gameplay never downloads weights. Vision requests disable thinking for Gemma 4. During Play an optional asynchronous advisor can only suggest a broad objective for open-ended practice. It receives compact text summaries. Vision-model action review is confined to read-only Preview.

The default profile uses `gemma4:e4b` for vision and review, `deepseek-r1:8b` for strategy, `gpt-oss:20b` for coordination and development, and `devstral:latest` for coding. Optional smaller vision alternatives include `moondream:latest` and `minicpm-v:latest`. Verify structured output and timing before relying on a different model. Existing selections are preserved on reinstall. Run `python -m gamesight.models --use-defaults` to verify the full set and apply these roles. The initial configuration is saved beside config.json as config.before-gemma.json.

## Diagnosing movement

Select Play for control. Preview observes only. In a playable scene, use Test step and focus the selected game to test a single right step without a model. When an input attempt is missing, check the log for expired decisions, changing views, Ollama errors and spectator or HUD warnings. A confirmed view and a sent key still need a visible response from the game.

## Training and review

Choose a game and open Learning → Replay → Open replay inspector. Play now records local session summaries and per-scene action values under ~/.local/share/game-vision/sessions.sqlite. A sent input is an attempt. Live Play rates changes in tracked movement, terrain, health and other supported visual evidence. Unclear outcomes carry no learning credit. The history graph shows the share of rated actions associated with progress, oldest on the left, up to 16 runs with the selected window profile. Sessions can have different objectives and lengths.

* Practice loop permits optional strategic suggestions for an open-ended goal such as “auto”. Explicit objectives remain local. A bounded local replay of attributed outcomes adjusts future movement and jump choices. Continuous offline training uses practice mode and cached guides.
* Marker reflexes use an explicit two-color goal such as “Move blue player to yellow beacon” on a locally recognized scene. Losing either marker interrupts tracking.
* Record local replays saves a sampled game image every two seconds and on estimated setbacks. Recording is off by default. History can scrub the last 1,800 saved samples across profiles and skip to setbacks. These samples can include material visible in the game. They stay outside Git.
* Voice listens locally for three seconds per click. Commands include stop, show performance, show history, show guide, show chat, read goal and read answer. Use Stop or F8 for emergencies. Enable spoken chat replies in History. Requires arecord, pocketsphinx, pocketsphinx-en-us and espeak-ng.
* Chat adds navigator, researcher, trainer, critic and performance roles sharing the existing models. All agents passes excerpts of earlier answers to later specialists. History searches saved session notes and guide suggestions. YouTube comparisons depend on finding two distinct channels and usable evidence. Samples are sparse, creator credentials and tactics are unverified.
* Transient strategy failures back off, and a reported memory allocation failure suspends strategy for that controller. Confirmed local rules can continue. Checkpoints survive interruptions. Interrupted sessions require a new start.

## Beacon Run

Use Open demo game, then Play. The built-in collection goal uses a local pixel tracker scoped to the demo process that this dashboard launched. It recognizes the blue player and gold diamond at rest and accepts WASD or arrow controls. Other games use independent profiles and optional local vision review. The Xvfb smoke test uses xdotool to verify actual collection and focus-loss stopping.

During Play, manual gameplay keys temporarily yield control. After release and a short quiet interval, Game Vision checks a new frame before acting. The session clock continues. F8 or Stop ends the run. Live input outside the built-in demo requires the selected window to have focus. The CLI requires --bots-allowed for live Play. Use this only offline or where bots are explicitly permitted. Keep the game open and unminimized.

Play → Capture → Play and OBS capture target adjusts preview sampling (15, 30 or 60 FPS, default 60). Capture FPS measures Game Vision frames. Game rendering and model decisions have separate rates. The live dashboard skips duplicates and prioritizes the newest preview.
## Manual learning during Play

Enable learning under Agents and focus the selected game. Hold mapped movement keys to demonstrate a route. Local profiles check sampled frames for gameplay. Generic windows need calibrated visual markers or a close match to five existing layout examples. Resume never waits for model review. Demonstrations are hints and receive no success credit by themselves. It ignores unfocused windows and does not learn mouse trajectories. F8 stops the run.

For CS2, spawn as your own player in Practice with bots. Close the buy menu and scoreboard and wait for the round to start. A spectator nameplate, including a BOT card, blocks movement. Slow or stale vision results can still delay input.

## Development setup

On Debian or Ubuntu install Python 3.13 or 3.14, python3-venv, python3-tk, SDL2, xvfb, xauth and xdotool. Use a desktop session with X11 or XWayland for local control. Run the following in the checkout.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
./quality.sh
python verify_latency.py --seconds 27 --delay 25
python verify_endurance.py --seconds 3600
# Optional with the isolated training environment
OPENBLAS_NUM_THREADS=1 python verify_temporal.py
GV_NO_LANGUAGE_MODELS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 python verify_offline.py --seconds 60
GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" python smoke.py
python agent.py --help
```

For runtime only, install `requirements.txt` in the virtual environment and run `python agent.py`. Use `python agent.py --install-only` to install the desktop launcher for this account. Detailed model Preview needs a compatible installed vision model on local Ollama at 127.0.0.1 port 11434. Public video research needs yt-dlp. OBS observation, Steam and Claude are optional. See [Contributing](CONTRIBUTING.md), [Changes](CHANGELOG.md) and the [MIT license](LICENSE).

## Interfaces and privacy

The desktop, CLI and local SQLite databases are the application interfaces. Run `python agent.py --help` for modes. Start with Preview and test against Beacon Run. There is no inbound HTTP API. Keep .env files, OBS credentials, Steam accounts and Claude sign-ins outside Git. GitHub Actions uses its repository token for the manual release job. Put future deployment credentials in GitHub Actions Secrets and restrict access to the job that needs them.

Play uses cached guide information and local inference only. Guide research is a separate opt-in network feature. Binding changes apply to the next run. Supported installed controls include the active Terraria input profile. AI Team → Conversation → Claude sends your question, recent conversation and game context to Anthropic through the signed-in Claude CLI. Auto and All agents use local models outside Play.

## Session diagnostics

Set GV_METRICS=1 in the environment or copy .env.example to .env beside agent.py and enable it. Reading the file requires python-dotenv. The installed launcher uses ~/local-ai-agent/.env. Environment settings take precedence. With reporting enabled, each completed Play session replaces last-session.json and last-session.prom in ~/.local/share/game-vision. They contain numeric counters and a timestamp. No collector or network port is started. A local Prometheus textfile collector can read the .prom file with appropriate file permissions.

The Performance panel shows capture, perception and decision rates, discarded work, confidence when available, frame age, input timings, reward history and system utilization. To display actual game FPS, export `GV_GAME_FPS_FILE` with the path to an independently updated numeric FPS sample or FPS-first CSV. Optionally export `GV_GAME_FPS_BASELINE` with the same scene's unassisted rate. A missing or stale sample is reported as unavailable. A screenshot rate cannot establish game performance.

Compare capture_fps, strategy_mean_ms (when available), per-source reaction percentiles, confirmed_views, input_attempts, marker_moves and terrain_shifts to distinguish gameplay recognition problems from unconfirmed input. Pixel changes alone do not prove the game accepted an action.

## Optional learning lab

Open **Advanced → Learning lab**. The desktop runs without the optional environments. On the provisioned Linux machine they live under `~/.local/share/game-vision-lab`. Version inventories are in its logs directory. Model weights, third-party repositories and game files are excluded from the Git repository.

- **Local HUD detections** starts a CPU worker on the next Play or Preview. It checks a limited vocabulary and draws labeled boxes in the preview. The worker has no input access. Play can use recent profile detections for object positions and menu vetoes. Browser windows are excluded. For optional single-thread CPU inference on custom YOLOX exports, install `requirements-vision.txt` into the Lab vision environment and launch with `GV_ONNX_RUNTIME=1`. The Hollow Knight worker uses the bundled detector with the existing Linux capture path.
- **Train movement** fits a small classifier on a selected profile's demonstrations. It holds out blocks of frames. A model must beat the most common action and reach at least 60% validation accuracy. It only breaks uncertain votes for mapped movement when similar examples agree. A rejected run keeps the active checkpoint. Restore previous takes effect next run.
- **Compare models** uses the last in-memory frame after Preview stops. Results are local and do not change the active model. **Session scores** shows movement attempts and estimates, which may be wrong.
- **Index video** accepts local gameplay recordings with spoken English commentary. It uses PySceneDetect, Whisper tiny.en, MiniLM and FAISS. The local transcript, timestamps and search index remain under the selected game profile in the video folder. Search returns similar commentary. It does not infer ground-truth keys or automatically train a policy from video.
- **CS2 telemetry** runs a player-only listener on 127.0.0.1 port 4213. Start it before launching CS2. The optional Steam configuration is gamestate_integration_gamevision.cfg in game/csgo/cfg. Remove that file to disable the feed. **BeamNG dash** uses UDP 4444 and http://127.0.0.1:8080. Set BeamNG.drive OutGauge to localhost. **Warframe OCR** expects a running game and EE.log. These helpers are observational. Close Lab to stop its running helper.
- **HKRL link** starts a localhost connection check for F1 in the separate modded practice copy. It is not a running training policy. The Main desktop has separate practice launchers for HKRL and tModLoader with TerraBlind. Use disposable worlds and saves. Review third-party mod configuration before enabling any generated scripts or cloud providers.

BeamNGpy requires a compatible simulator. TAPIR, Gymnasium, imitation and Stable-Baselines3 are available in isolated research environments. Their installation does not enable autonomous training in a new game. Live gameplay is still subject to focus, freshness and scene checks.
