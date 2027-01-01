# Game Vision 2.1.2 desktop

## Use the installed application

Open **Game Vision** from Applications. Use **Play → Open demo game**, then **Play** for a safe local test. Confirm the selected game, controls, duration and permission before enabling autonomous input on another window. Use **Emergency stop** in the controlling window. Test F8 in the game and the controller. GNOME may reserve keys or deliver them only to a focused client. Do not rely on a global hotkey while another native Wayland application has focus.

## Input modes

Change **Play → Input** or **Settings → Keyboard and mouse** before starting. The current session keeps its transport. Check the active backend in Dashboard or Performance. Autonomous and Experiment still require permission. Teach reads mapped human input only. Test step is a real input and is disabled in Observe Only.

| Requested mode | Actual scope |
| --- | --- |
| Automatic | Private server when running inside one, paired pipe for the demo, otherwise foreground after permission. |
| Foreground | Focus-checked XTest. Focus loss releases held input. Pointer control must be explicitly enabled and stays inside the client. |
| Background | Verified private pipe to the locally launched Beacon Run process only. Selecting an unpaired game refuses the request. |
| Isolated Session | Separate authenticated Xwayland display for a newly launched offline X11 game. XTest and the release guard use only that display. |
| Observe Only | Selected X client pixels. No key, pointer or pad commands. For native Wayland use Play → Capture → Share Wayland window and grant one window. |

### Start an isolated game

1. On GNOME Wayland check `command -v Xwayland xauth`. Choose **Launch isolated** in Play and select a trusted game executable. The GUI starts a second controller. Keep it open for its stop controls. For a standalone game requiring arguments, from the installation directory use `./venv/bin/python -m gamesight.isolated /absolute/path/to/game` with the game's documented arguments. Set `GV_NO_LANGUAGE_MODELS=1` before starting to disable optional gameplay language assistance.
2. Select a disposable single-player save manually. In the **second** controller, select that session’s game. Verify bindings and permission, choose a short duration and start in an actual playable view. Movement and look are delivered to the private display. No desktop controller emulation is installed. Start with the mouse off, then opt into aiming only with reliable profile cues.
3. Keep the nested display rendering. You can navigate or minimize the controller. A game, driver or compositor can suspend a hidden game surface. If the stream stops changing after input, inspect Performance and restore the game surface. Exit the game normally after stopping. Closing the controller releases input and leaves the launcher waiting for the game to exit.

This separates X displays and input routing. The executable still runs as your user, with access to your files, physical devices and game saves. Native Wayland clients, external Steam launch handoffs, games requiring global input, and virtual gamepads for arbitrary games are unsupported. The Steam rotation worker is foreground-only. There is no fallback from Background or Isolated Session to desktop-wide input. Never select apps containing sensitive material.

**Reading the counters.** Checks/s counts evaluated views. Selected/s counts non-maintenance proposals, which may repeat while one hold is active. Inputs/s counts transport events including key down/up, pointer operations and cooperative writes. See Performance for accepted dispatches, hold renewals, rejections, wait reasons and visually rated results. A held key may keep moving with zero new events. “Rules” means no neural probability. “No input” means no sample for reaction latency. A terrain shift indicates relative progress only.

## Pages

| Page | What to do |
| --- | --- |
| Dashboard | Choose the operating mode, start, pause, resume or stop a session. See the latest frame, measurements, objective and current action. |
| Play | Select the window and controls. Capture contains the earlier Screen tools. Advice incorporates Tips. Use Overlays for individual layers, Fullscreen to expand and Save frame for a local screenshot. Inspect buffered frames after stopping. |
| Game Library | Discover local Steam entries, add titles, filter and favorite. Research contains Guide. Import [reviewed JSON](UNIVERSAL.md) under Profiles. Discovery alone grants no control. |
| Learning | Filter session outcomes, inspect graphs and open Replay for the earlier History tools. Unrated attempts stay separate. Older sessions can lack newer fields. |
| Training | Demonstrations contains Teach. Practice includes memory analysis and authorized offline rotation. Models & data opens dataset, training and checkpoint tools. |
| AI Team | Choose agents and models, view roles, use individual or team conversations and review advice. |
| Performance | Inspect live readings, recent sessions and charts. Export numeric diagnostics. Game FPS and impact need an external measurement and comparable baseline. |
| Hardware & Models | Review detected devices and local model availability. Assign or unload eligible Ollama models. Runtime device selection is automatic. |
| Advanced | Open the learning lab, development review and detailed logs. Enable developer mode in Settings for extra tools. |
| Settings | Configure the next session, hotkey, capture, resources, layout and storage. Back up data, restore a checked snapshot, import validated settings or check for updates. |

![Dashboard with live Beacon Run](screenshots/dashboard.png)

![Play configuration and viewer](screenshots/play.png)

![Performance and session history](screenshots/performance.png)

Screenshots use the built-in test game on a private virtual display. The demo has its own tracker. Blank metrics have no sample. A visual cue or inferred trajectory remains an estimate and a configured anchor is a reference point. The overlay cannot confirm an enemy identity or a successful action.

## Modes and tasks

Observe requests a read-only window share. Assist previews suggestions. Some observation and advice functions need a local model. Teach records mapped human input. Autonomous uses the real-time controller. Experiment requires approved profile probes. Training and Benchmark open the corresponding local tools for explicit selection. None starts downloads. Use single-player, private or explicitly bot-permitted environments only.

The sidebar and Tasks button stay available across pages. The task manager shows elapsed time, assigned worker, resources, progress when reported, status and errors. Select a task to cancel it or pause a supported worker. An in-flight synchronous request can take time to return. Its resource remains reserved until it ends. The final installation phase cannot be interrupted halfway. Gameplay pause releases held inputs and invalidates outstanding decisions. The session deadline still runs. F8 remains reserved for play even when an additional emergency key is set.

### Worker boundaries

- The Tk owner snapshots controls, reserves jobs and drains completion events. Workers report through messages. Closing a page never owns or terminates a task. A live worker never needs a Tk callback to issue its next permitted action.
- `jobs.Manager` enforces unique keys, resource conflicts, a worker limit and a free RAM reserve. Local model jobs serialize. Training conflicts with live play. With priority enabled, new model jobs wait for the user to retry after play. Play can start during a pending advisory job. The scheduler does not impose OS GPU or CPU quotas.
- Training subprocess groups can pause when safe. Cancellation resumes suspended groups before termination. Shutdown signals workers and waits for critical owners. The independent release monitor remains in place.
- `desktop.py` handles layout, task controls and preview. `pages.py`, `configuration.py` and `insights.py` separate views, preferences and measurements. The viewer samples the latest frame at a separate rate. `session-performance.json` retains up to 60 numeric summaries. Diagnostic exports omit images, titles, prompts and paths. Replay clips are opt-in.
- The standalone controller, training and inference use local resources. Game research and GitHub checks access external services explicitly. The legacy external chat option requires separate confirmation. Dedicated server and remote hardware controls remain disabled.

### Updates and recovery

Settings → Updates offers manual checks against the official repository. Stable uses the latest release and development uses the 2.1 branch. Notes render as text. The user must confirm a different [GitHub-verified commit](https://docs.github.com/en/rest/commits/commits#get-a-commit). The worker rechecks the channel and exact hash, checks Git objects, rejects links and runs installation checks inside the session lock. GitHub signature status is a trust dependency. There is no independent release-key allowlist. Unsigned builds and unavailable releases cannot be installed here.

The desktop transaction backs up managed files and data, verifies existing data checksums and restores its snapshot on failure. Settings → Storage keeps recovery copies under the local Game Vision backups folder. Restoring an earlier snapshot changes local data and requires confirmation. A rollback test with disposable data exercised a failed installation. A signed production upgrade has yet to be exercised.

For development follow [the repository instructions](AGENTS.md). With the application idle run the commands below from the checkout. Retain the private upgrade directory and its checksum file. If verification fails, stop, inspect the failure and recover the previously verified managed files as needed. Never unpack a backup over newer learning data.

```sh
./quality.sh
GV_KEEP_BACKUPS=1 ./reinstall-game-vision.sh
~/local-ai-agent/venv/bin/python -B verify_install.py
```

Verify the existing desktop entry opens the matching version. To repeat the isolated navigation and demo check use a development environment with Tk, Xvfb, xauth and xdotool.

```sh
GV_TEST_DEMO=1 xvfb-run -a -s "-screen 0 2304x960x24 -nolisten tcp" \
  .venv/bin/python -B verify_desktop.py
```

### Toolkit decision

The desktop keeps Tk for this release. The observed contention came from disabling every tab and sharing one task slot. Isolated navigation tests now complete a page switch in milliseconds. [Qt worker signals and slots](https://doc.qt.io/qtforpython-6/PySide6/QtCore/QThread.html) and richer scalable widgets could help a later Windows port. A trial would need to compare startup, packaging, rendering, high-DPI behavior and memory on both platforms and review [Qt for Python licensing](https://doc.qt.io/qtforpython-6/) for the distributed modules. No Qt dependency, GPU renderer or second desktop was introduced.
