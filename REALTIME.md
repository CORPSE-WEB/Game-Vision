# Real-time Play

Use only in single-player, private testing or explicitly permitted environments. A player confirms permission in the desktop dialog or supplies `--bots-allowed` for CLI Play. Game Vision cannot infer server rules from pixels. Continuous Steam rotation still requires its offline and game authorization checks.

## Running locally

Follow the [installation and first test](README.md). Use an X11 or XWayland window. Focus the selected game, keep the HUD visible and test F8. Manual mapped input yields control. Focus loss releases controls and requires the original client to regain focus. Use Stop or F8 to end the session. Start with mouse control disabled. Preserve a backup of saves and supervise the first run.

Select 60 FPS for a small game window or 30 FPS to reduce capture work. The 15 FPS power-saving option remains available. OpenCV uses one thread for live Play. Keep optional recording, practice reviews and Lab detectors off unless needed. The built-in demo uses its own pixel tracker. Detailed Preview retains the read-only model path.

## Worker boundaries

| Worker | Responsibilities |
| --- | --- |
| Capture | Own a separate read-only X connection. Verify client identity and focus around the read. Publish the newest pixels and capture start time. |
| Vision | Resize to at most 640 pixels wide, create the bounded timeline preview, estimate scene changes and detect profile features. Sample manual lesson matches at most every 80 ms. |
| Policy | Evaluate only acknowledged actions against later views. Recompute safety, priorities and objectives on each fresh view. |
| Input | Own the session's input connection. Recheck identity, focus, manual input and the latest frame before dispatch. A stop, stale stream, invalid view or higher-priority reaction can end a hold early. |
| Strategy | Submit at most one local route request at a time. Return advisory decisions through a queue. The model has no device access. |
| Journal | Record attempts, observed results and optional replay images on one writer. Release input before waiting for persistence at shutdown. |

Capture, processed views and planned commands each have one pending slot. New data replaces unread work. A 100 ms budget starts before reading the window. A changed scene generation, newer processed frame, expired command or invalid capture prevents dispatch. The input worker checks for a stop at least once per queue wait of up to 8 ms. OS scheduling and display round trips still affect timing. The separate release process receives held key codes, mouse state and deadlines through a pipe. It can only release inputs. It handles missed release deadlines and loss of the parent process while X is operational.

Known active routes can run without the model. Generic windows need an accepted local review, so an unknown game or ambiguous screen may wait. Strategy drops changed scenes and results over three seconds old, and expires accepted plans. Model coordinates have tighter checks. Threat clicks use a current visual target and require mouse opt-in. A target that moves away interrupts the hold. If a jump is unavailable or recovery fails, the policy pauses movement and permits up to two route requests for the blockage. It rejects a direct reversal against a single explicit direction. A new verified route, changed scene or manual takeover can resume it.

Local Ollama is restricted to loopback. A compact general route review uses a 384-pixel preview, 2,048 context tokens and up to 108 output tokens. The first-person validator uses a separate schema. Selection is lazy, with a 15-minute model keep-alive, a 10-second client timeout and retry backoff. Reported memory exhaustion disables strategic requests for that controller. A blocked request cannot own the input connection. Development agents, Guide research and cloud chat are outside Play. F7 can request separate local tips.

## Profiles and controls

Save the key layout with **Edit keys**. To customize the same window profile, create a sibling of `~/.local/share/game-vision/games/<slug>.json` named `<slug>.realtime.json`. Restart Play after edits. Use the following example only with matching test pixels. Colors are blue, green, red in the range 0–255. The profile cannot define executable code or extra keys.

```json
{
  "kind": "platform",
  "route": "right",
  "strategy": false,
  "colors": {
    "player": [230, 30, 25],
    "enemy": [24, 12, 214],
    "resource": [10, 190, 242],
    "obstacle": [160, 36, 166],
    "interact": [30, 224, 15]
  },
  "rewards": {"progress": 3, "blocked": -5, "damage": -30, "death": -100},
  "transfer": "private_platform_tests"
}
```

- **generic** is the default for unknown games. It requires reviewed gameplay and can track distinct markers. Browser and CS2 selections retain generic validation. Disabling strategy here leaves input paused.
- **terraria** is selected by the native executable. The classic heart row, highlighted hotbar and visible scene establish play without requiring movement. Inventory and missing HUD cues veto input. Grass edges, local motion, nearby green slimes with a visible health bar and heart count are estimates. The detector separates thin bridges between hearts and confirms decreases over multiple views. Default travel is right. Use a single direction in the objective to override it or “hold position” to stay still.
- **platform** requires a unique player marker and a second world marker. Optional classes include enemy, resource, obstacle, interact and death. Matching uses a tolerance of 12 per color channel and rejects ambiguous regions. A gather or collect objective can stop near a tracked resource. A calibrated resource or interaction marker does not establish inventory changes.
- Fresh Lab detections can supply compatible object labels. The optional YOLOX path takes a trusted local decoded export and label file, `<layout>.yolox.onnx` and `<layout>.yolox.json`, beside the layout memory. It uses OpenCV by default. Install `requirements-vision.txt` in the existing Lab vision environment and set `GV_ONNX_RUNTIME=1` to try one-thread CPU inference with OpenCV fallback.

## Learning and recovery

The input owner acknowledges an actual dispatch before the policy attributes an outcome. Damage and death take precedence when observed during evaluation. Directional movement requires a closer tracked objective, movement toward a resource or supporting terrain motion. A stationary scene after attempted travel or a persistent collision can count as blocked. Unverified changes receive no credit. Repeated failures suppress the same command and reversals have a cooldown. A lack of verified progress also consumes a retry budget without inventing a reward.

Each game, layout, objective and reward configuration has a bounded local replay of 512 attributed outcomes. On reload, chronological replay discounts older values by 0.8 per observation. At least two observations are needed to change an action preference. Negative evidence can favor a jump over another failed step. Successful wall jumps can change jump duration. Reward overrides must preserve the event sign and have magnitude at most 100. Sharing is off by default. Matching nonempty transfer names share only a direction-specific wall jump preference after four consecutive verified successes and positive value. No keys, frames or full policies cross games. Manual demonstrations and validated GRU suggestions remain separate from rewards.

## Measurements on the development machine

Intel Core Ultra 5 250KF Plus, 32 GB DDR5, RX 6900 XT 16 GB. Tests used an isolated Xvfb desktop and a disposable Terraria single-player character and world. The original controller came from commit `58d41b4`. The two 15-second runs started at spawn, with the same 800 × 600 client, rightward exploration objective and mouse off. World lighting and background load varied. These samples preceded final input and learning hardening.

| Measurement | Original | Real-time |
| --- | ---: | ---: |
| Frames processed | 854 | 893 |
| Rolling capture FPS | 56.99 | 59.64 |
| Input attempts | 13 | 50 |
| Capture start to input dispatch p50 | 1,066.42 ms | 10.53 ms |
| p95 | 1,287.05 ms | 11.96 ms |
| p99 | 1,319.93 ms | 13.04 ms |
| Longest gap between actions | 1.27 s | 0.57 s |
| Last vision inference | 1.059 s | 0.813 s |
| Recorded directional terrain shifts | 0 | 41 |
| System CPU mean | 46.98% | 39.83% |
| System GPU busy mean | 71.73% | 20.84% |
| System VRAM used mean | 7.11 GiB | 9.04 GiB |
| System available RAM mean | 19.47 GiB | 18.68 GiB |
| Controller parent peak RSS | 116.2 MiB | 117.4 MiB |

The in-game FPS display showed about 59–61 FPS in sampled views. Capture FPS uses recent processed frames. Dispatch times exclude the game's rendering and response delay. Hardware measurements were system-wide at about 200 ms intervals, except the parent RSS. VRAM use increased. These short runs do not isolate controller cost or establish sustained FPS. Terrain shift counts also reflect a changed detector. The original character visibly moved.

The rightward run crossed a ledge after a blocked step and recovery jump. A second 15-second run to the left recorded 894 frames, 53 attempts, two threat jumps and 11.90 ms p95. A two-second settings check produced zero inputs across 119 frames. A tall cave wall caused a pause after failed recovery. After the live run, replaying eight compressed gameplay samples exposed joined heart icons. The corrected detector counted five on all eight and four on a later damage frame. The tests did not establish general cave navigation, reliable combat, confirmed kills or long-term skill improvements. Mouse aiming and attacks were exercised with fixtures, not live Terraria combat.

### Reproduce a strategy stall

```sh
python verify_latency.py --seconds 27 --delay 25
```

The 25-second delay was injected. It was not observed as a natural pause in the short stock Terraria run. A pre-change scripted test had a 25.835-second maximum gap and no actions during the delay. The new synthetic scrolling fixture exercises the real pipeline with simulated input. One local run processed 1,612 frames at 59.70 FPS, sent 92 actions including 85 during the first stall, cleared the obstacle and combined movement, jump and aimed click. Enemy appearance to attack took 8.11 ms. Dispatch p50, p95 and p99 were 8.06, 8.48 and 8.79 ms. No stale left turn or held input remained. The fixtures differ and isolate scheduling behavior. A separate intermediate live Terraria delay injection recorded 87 attempts during the 25-second wait.

### Local backend checks

The installed Ollama llama.cpp runner used ROCm. The runner enumerated the card with both ROCm and Vulkan. Only ROCm was timed with the vision model. On a synthetic scene, two original Gemma 4 E4B calls took 1.264 and 0.994 seconds after a 5.629-second warmup. Two compact calls took 1.131 and 0.987 seconds. Lazy model selection took 15 ms and excludes cold loading. One-thread ONNX Runtime CPU execution of an existing small OCR orientation model on fixed input measured 0.570 ms median and 0.815 ms p95 across 100 runs after five warmups. No game-specific detector weights were benchmarked. These workloads cannot rank backends against each other.

Run `./quality.sh` for lint, type checks, unit tests and coverage. Run `./verify.sh` with the installed environment for the Xvfb integration and hard-exit checks. For local session counters set `GV_METRICS=1`. Keep raw frames, local histories, model files and credentials out of Git.
