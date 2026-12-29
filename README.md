# Game Vision

See [the 2.0 local development report](GAME_VISION_2.md) for setup, training, checkpoints, measured performance and current limits.

Launch Game Vision from Applications or run `python agent.py` in the development environment. Reopen the application after upgrades. Use ./reinstall-game-vision.sh with the existing ~/local-ai-agent/venv to back up the desktop installation and learning data, run tests and install.

## Select and research

1. Open the desired game on the intended account. For online games choose a mode where automated play is permitted. The controller uses the current window and does not change Steam accounts, log in, join matches or bypass anti-cheat.
2. In Play, choose Select window. A recognized Steam game starts research on first selection. Guide has a switch for this. For other windows, including browsers, enter the public title on Guide and choose Research. Keep browser games in a dedicated window. A title change stops browser control.
3. Research sends public game identifiers and search terms to Steam, Wikipedia and YouTube. It uses yt-dlp, local Ollama and the configured vision model. A YouTube video ID overrides automatic expert selection. Recommendations rely on titles, descriptions, available English captions and sampled preview frames. A title cannot verify professional status. Review the source links in Guide, especially for sequels or custom keybinds. Search again to refresh saved notes.
4. Play automatically shows the AI objective and active key bindings. Your saved edits take priority, followed by supported Steam game files (Valve user_keys_default.vcfg plus overrides when the game process identifies its account), then documented guide keys. Guide can switch off saved-key priority for the current selection. Edit keys saves corrections. An unverified WASD preset is clearly labeled. When research is unavailable the AI follows the visible in-game objective. The controller supports four directions, four actions and optional mouse controls. CLI sessions and offline training reuse available cached guides.
5. Choose 1 hour, 2 hours, 4 hours, a shorter preset or type 1–240 minutes. Preview sends no inputs. Start Play in a playable scene and focus the selected window. F8 or Stop ends a run. Verify F8 before relying on it. Background control is available for the built-in demo. Keep mouse control in the foreground. Native Wayland-only windows, some input systems and some game genres are unsupported.

## Team

Chat shares recent conversation across the local roles for the selected game while the app is open. Auto asks the coordinator to route your question. All agents requests sequential replies and asks the coordinator to select one. You can pick a single specialist. Responses are advisory and the ranking can be wrong. Chat runs between sessions. Local Ollama tasks and answers are logged under ~/.local/share/game-vision/agents/memory. Research is stored under ~/.local/share/game-vision/guides. Keep credentials out of chat.

Teach records demonstrations. Predict tests lessons without sending keys. Tips and F7 request local advice. Screen uses OBS for observation. The separate continuous Steam rotation in Agents still requires Offline Mode and the authorized list in ~/.local/share/game-vision/agents/autonomous.json.


## Development and monitoring

Open Performance in the header during a session for Linux CPU, memory, AMD GPU, capture throughput and recent local inference timings. Screen → Share Wayland window opens a one-window desktop portal for observation with the local vision model. Use Stop to close sharing. Game input requires a verified X11 or XWayland window.

Run `./verify.sh` for offline unit tests and the Xvfb dashboard check. Reinstallation uses the existing desktop environment, checks learning data and keeps the five newest verified installer snapshots. Unknown or incomplete backup folders are left alone. Reinstall performs no Git operations. Run `./backup.sh` separately only when you intend to commit tracked changes, create a source bundle and push to the private repository.

## Choosing local models

The local configuration is `~/.local/share/game-vision/agents/config.json`. Its `models` object maps vision, strategy, coordinator, developer, coder and reviewer to installed Ollama tags. The app uses the configured model first and checks local availability. Gameplay never downloads weights. Vision requests disable thinking for Gemma 4. The selected model is shown at startup.

The default profile uses `gemma4:e4b` for vision and review, `deepseek-r1:8b` for strategy, `gpt-oss:20b` for coordination and development, and `devstral:latest` for coding. Optional smaller vision alternatives include `moondream:latest` and `minicpm-v:latest`. Verify structured output and timing before relying on a different model. Existing selections are preserved on reinstall. Run `python -m gamesight.models --use-defaults` to verify the full set and apply these roles. The initial configuration is saved beside config.json as config.before-gemma.json.

## Diagnosing movement

Select Play for control. Preview observes only. In a playable scene, use Test step and focus the selected game to test a single right step without a model. When an input attempt is missing, check the log for expired decisions, changing views, Ollama errors and spectator or HUD warnings. A confirmed view and a sent key still need a visible response from the game.

## Training and review

Choose a game and open History in the Activity toolbar. Play now records local session summaries and per-scene action values under ~/.local/share/game-vision/sessions.sqlite. Scores are model estimates. The history graph shows the share of rated actions associated with progress, oldest on the left, up to 16 runs with the selected window profile. Sessions can have different objectives and lengths.

* Practice loop adjusts route advice every eight confirmed views. A repeatedly unsuccessful movement can be replaced with a short, previously successful movement for that scene and objective. Continuous offline training also uses practice mode and cached guides.
* Marker reflexes allow at most one extra movement tap for an already confirmed, moving player approaching a distinct colored target. This requires stable foreground keyboard gameplay. The vision model reviews the result before another move.
* Record local replays saves a sampled game image every two seconds and on estimated setbacks. Recording is off by default. History can scrub the last 1,800 saved samples across profiles and skip to setbacks. These samples can include material visible in the game. They stay outside Git.
* Voice listens locally for three seconds per click. Commands include stop, show performance, show history, show guide, show chat, read goal and read answer. Use Stop or F8 for emergencies. Enable spoken chat replies in History. Requires arecord, pocketsphinx, pocketsphinx-en-us and espeak-ng.
* Chat adds navigator, researcher, trainer, critic and performance roles sharing the existing models. All agents passes excerpts of earlier answers to later specialists. History searches saved session notes and guide suggestions. YouTube comparisons depend on finding two distinct channels and usable evidence. Samples are sparse, creator credentials and tactics are unverified.
* Startup retries model loading twice. Checkpoints survive interruptions and unfinished runs are marked interrupted on the next Play. Gameplay never resumes after a process crash without a new session.
## Beacon Run

Use Open demo game, then Play. The built-in collection goal uses a local pixel tracker scoped to the demo process that this dashboard launched. It recognizes the blue player and gold diamond at rest and accepts WASD or arrow controls. Other games use the vision model. The Xvfb smoke test uses xdotool to verify actual collection and focus-loss stopping.

During Play, manual gameplay keys temporarily yield control. After release and a short quiet interval, Game Vision checks a new frame before acting. The session clock continues. F8 or Stop ends the run. Live input outside the built-in demo requires the selected window to have focus. The CLI requires --bots-allowed for live Play. Use this only offline or where bots are explicitly permitted. Keep the game open and unminimized.

Screen → Play and OBS capture target adjusts preview sampling (15, 30 or 60 FPS, default 60). Capture FPS measures Game Vision frames. Game rendering and model decisions have separate rates. The live dashboard skips duplicates and prioritizes the newest preview.
## Manual learning during Play

Enable learning under Agents and focus the selected game. Hold mapped movement keys to demonstrate a route. After release, Game Vision checks the first and last sampled views for gameplay before saving examples. It ignores unfocused windows and does not learn mouse trajectories. F8 stops the run.

For CS2, spawn as your own player in Practice with bots. Close the buy menu and scoreboard and wait for the round to start. A spectator nameplate, including a BOT card, blocks movement. Slow or stale vision results can still delay input.

## Development setup

On Debian or Ubuntu install Python 3.13 or 3.14, python3-venv, python3-tk, SDL2, xvfb, xauth and xdotool. Use a desktop session with X11 or XWayland for local control. Run the following in the checkout.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
./quality.sh
GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 1440x960x24 -nolisten tcp" python smoke.py
python agent.py --help
```

For runtime dependencies only, install requirements.txt. The local model service uses 127.0.0.1 on port 11434. Gameplay needs an installed vision model. Public video research needs yt-dlp. OBS observation, Steam and Claude are optional. See [Contributing](CONTRIBUTING.md), [Changes](CHANGELOG.md) and the [MIT license](LICENSE).

## Interfaces and privacy

The desktop, CLI and local SQLite databases are the application interfaces. Run `python agent.py --help` for modes. Start with Preview and test against Beacon Run. There is no inbound HTTP API. Keep .env files, OBS credentials, Steam accounts and Claude sign-ins outside Git. GitHub Actions uses its repository token for the manual release job. Put future deployment credentials in GitHub Actions Secrets and restrict access to the job that needs them.

With Guide research enabled, Play starts a background lookup for the public game name. Research samples YouTube preview frames and captions. New guidance can inform the current session. Keyboard binding changes take effect on the next run. Supported installed controls include the active Terraria input profile. Chat → Claude sends your question, recent conversation and game context to Anthropic through the signed-in Claude CLI. Auto and All agents use local models.

## Session diagnostics

Set GV_METRICS=1 in the environment or copy .env.example to .env beside agent.py and enable it. Reading the file requires python-dotenv. The installed launcher uses ~/local-ai-agent/.env. Environment settings take precedence. With reporting enabled, each completed Play session replaces last-session.json and last-session.prom in ~/.local/share/game-vision. They contain numeric counters and a timestamp. No collector or network port is started. A local Prometheus textfile collector can read the .prom file with appropriate file permissions.

Compare confirmed_views, input_attempts, marker_moves and terrain_shifts to distinguish gameplay recognition problems from unconfirmed input. Pixel changes alone do not prove the game accepted an action.

## Optional learning lab

Open **Lab** in the header. The desktop runs without the optional environments. On the provisioned Linux machine they live under `~/.local/share/game-vision-lab`. Version inventories are in its logs directory. Model weights, third-party repositories and game files are excluded from the Git repository.

- **Local HUD detections** starts a CPU worker on the next Play or Preview. It checks a limited vocabulary and draws labeled boxes in the preview. It does not click or send keys. Browser windows are excluded. The Hollow Knight worker uses the bundled detector with the existing Linux capture path.
- **Train movement** fits a small classifier on a selected profile's demonstrations. It holds out blocks of frames. A model must beat the most common action and reach at least 60% validation accuracy. It only breaks uncertain votes for mapped movement when similar examples agree. A rejected run keeps the active checkpoint. Restore previous takes effect next run.
- **Compare models** uses the last in-memory frame after Preview stops. Results are local and do not change the active model. **Session scores** shows movement attempts and estimates, which may be wrong.
- **Index video** accepts local gameplay recordings with spoken English commentary. It uses PySceneDetect, Whisper tiny.en, MiniLM and FAISS. The local transcript, timestamps and search index remain under the selected game profile in the video folder. Search returns similar commentary. It does not infer ground-truth keys or automatically train a policy from video.
- **CS2 telemetry** runs a player-only listener on 127.0.0.1 port 4213. Start it before launching CS2. The optional Steam configuration is gamestate_integration_gamevision.cfg in game/csgo/cfg. Remove that file to disable the feed. **BeamNG dash** uses UDP 4444 and http://127.0.0.1:8080. Set BeamNG.drive OutGauge to localhost. **Warframe OCR** expects a running game and EE.log. These helpers are observational. Close Lab to stop its running helper.
- **HKRL link** starts a localhost connection check for F1 in the separate modded practice copy. It is not a running training policy. The Main desktop has separate practice launchers for HKRL and tModLoader with TerraBlind. Use disposable worlds and saves. Review third-party mod configuration before enabling any generated scripts or cloud providers.

BeamNGpy requires a compatible simulator. TAPIR, Gymnasium, imitation and Stable-Baselines3 are available in isolated research environments. Their installation does not enable autonomous training in a new game. Live gameplay is still subject to focus, freshness and scene checks.
