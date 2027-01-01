# Real-time Play

Use only in single-player, private testing or explicitly permitted environments. A player confirms permission in the desktop dialog or supplies `--bots-allowed` for CLI Play. Game Vision cannot infer server rules from pixels. Continuous Steam rotation still requires its offline and game authorization checks.

## Running locally

Follow the [installation and first test](README.md). Use an X11 or XWayland window. Focus the selected game, keep the HUD visible and test F8. Manual mapped input yields control. Focus loss releases controls and requires the original client to regain focus. Use Stop or F8 to end the session. Start with mouse control disabled. Preserve a backup of saves and supervise the first run.

Select 60 FPS for a small game window or 30 FPS to reduce capture work. The 15 FPS power-saving option remains available. OpenCV uses one thread for live Play. Keep optional recording, practice reviews and Lab detectors off unless needed. The built-in demo uses its own pixel tracker. Detailed Preview retains the read-only model path.

## Device and capture boundary

`gamesight.devices.resolve` pins an authorized transport before opening input. `Run.act` and calibration route validated actions through `devices.send`. Policy, strategy, training and recovery have no separate injector. A session lock and a single owner serialize writes. Input release does not depend on a fresh view or inference. Foreground relies on the X server's focus at dispatch. Use a private session when desktop isolation matters.

- **Paired child.** Beacon Run accepts leased key states or a bounded atomic JSON line over a private nonblocking pipe. The device interface supports held chords, aim, look, left/right/middle, scroll, normalized sticks, triggers and pad buttons. The demo maps a subset to movement, speed, brakes and an in-game reticle. Auxiliary state expires after 300 ms, key leases after 750 ms. EOF clears both. An unavailable transport fails closed.
- **Private X server.** The launcher opens the Tk connection on the host first, then owns a rootful [Xwayland](https://manpages.ubuntu.com/manpages/noble/en/man1/Xwayland.1.html) server with a temporary MIT cookie, an allocated display number and no TCP listener. Input, capture, keyboard checks and crash releases use the guest. Check server liveness, display name, game process group, client XID, process start and client identity. Reject a client outside the child group. No system-wide [uinput device](https://docs.kernel.org/input/uinput.html) or ydotool injection is used. [Gamescope](https://github.com/ValveSoftware/gamescope) is a separate possible host and is unvalidated here.
- **Capture.** Read the selected client, using a Composite backing pixmap where available for background capture. Never substitute the root desktop. Without redirection, occluded pixels may be unavailable. Hidden, changed, invalid or stale views inhibit input. The two-second unchanged-frame guard after input is a heuristic. Animated overlays can conceal a freeze. [ScreenCast](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) offers user-approved window sharing via PipeWire. That permission alone supplies no game-specific background input.
- **Policy.** One pending GRU job and one result are allowed. Carry the observation deadline through selection and dispatch. Ignore wrong-generation or late results. Detach failed or unresponsive inference and continue with calibrated rules. A lost scene or permission always wins over a proposal. A demonstrated horizontal hazard or failed route may permit a bounded detour for an open objective. A fixed direction cannot be reversed by that recovery.

## Worker boundaries

| Worker | Responsibilities |
| --- | --- |
| Capture | Own a separate read-only X connection. Verify client identity and focus around the read. Publish the newest pixels and capture start time. |
| Vision | Resize to at most 640 pixels wide, create the bounded timeline preview, estimate scene changes and detect profile features. Sample manual lesson matches at most every 80 ms. |
| Optional GRU | Consume the latest image independently, return timestamped proposals and confidence, never wait in the control path. |
| Policy | Evaluate only acknowledged actions against later views. Recompute safety, priorities and objectives on each fresh view. |
| Input | Own the session's input connection. Recheck identity, focus, manual input and the latest frame before dispatch. A stop, stale stream, invalid view or higher-priority reaction can end a hold early. |
| Strategy | Read a compact summary in optional open-ended practice. Return only an objective through a one-slot queue. The model has no device access. |
| Journal | Record attempts, observed results and optional replay images on one writer. Release input before waiting for persistence at shutdown. |

Capture, processed views and planned commands each have one pending slot. New data replaces unread work. A 100 ms budget starts before reading the window. A changed scene generation, newer processed frame, expired command or invalid capture prevents dispatch. The input worker checks for a stop at least once per queue wait of up to 8 ms. OS scheduling and display round trips still affect timing. The separate release process receives held key codes, mouse state and deadlines through a pipe. It can only release inputs. It handles missed release deadlines and loss of the parent process while X is operational.

Play never calls the model-based Preview reviewer. Focus, identity, manual override, local scene evidence and input freshness are independent of all language models. Manual release starts a fresh local check after the quiet interval. A high-confidence repeated GRU proposal may guide an active foreground profile. Local perception owns hazard responses, goal tracking and recovery. Attacks require a current target. Mouse input requires explicit consent. Unresolved danger, a blocked route or unrecognized gameplay can pause input even with no model running.

The policy publishes its intent before checking optional advisory work. For open-ended Practice with a goal such as `auto`, an asynchronous helper may suggest `explore` or `gather`. It receives a compact text summary without screenshots, uses at most 1,024 context tokens and 24 generated tokens, and runs at most one request at a time on loopback. It cannot express permission, a direction, a click, a key, a wait or an action duration. Explicit goals, local recovery and reactive behavior operate without it. Reject stale, invalid and changed-scene replies. Back off after failures and suspend requests on memory errors. F7 tips are advisory. Set `GV_NO_LANGUAGE_MODELS=1` in the launching shell to suppress strategic work and tips and refuse language-model client creation. Development agents, Guide research and cloud chat are separate.

## Profiles and controls

Save the key layout with **Edit keys**. To customize the same window profile, create a sibling of `~/.local/share/game-vision/games/<slug>.json` named `<slug>.realtime.json`. Restart Play after edits. Use the following example only with matching test pixels. Colors are blue, green, red in the range 0–255. Extra keys must be supported key names with no duplicates across the active layout. Profiles are data and cannot execute code.

```json
{
  "kind": "platform",
  "route": "right",
  "strategy": false,
  "navigation": "horizontal",
  "bindings": {"sprint": "Shift_L", "crouch": "c", "tool1": "1"},
  "combos": [["sprint", "jump"]],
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

- **generic** is the default for unknown games. Use a calibrated player plus a visible world marker or HUD. Where the player is absent, calibrate both HUD and health. Browser and CS2 windows require local calibration. On other native windows with no configured colors, a textured view close to five existing Teach examples for that layout can establish familiarity. No model reply can enable an unfamiliar scene. Set a route or objective, use a matching demonstration or load a validated policy. With Marker reflexes enabled, give a two-color goal in player-then-target order. Calibrate a menu marker where possible.
- **terraria** is selected by the native executable. The classic heart row, highlighted hotbar and visible scene establish play without requiring movement. Inventory and missing HUD cues veto input. Grass edges, local motion, nearby green slimes with a visible health bar and heart count are estimates. The detector separates thin bridges between hearts and confirms decreases over multiple views. Default travel is right. Use a single direction in the objective to override it or “hold position” to stay still.
- **platform** requires a unique player marker and a second visible world cue or a configured `hud` marker. Optional classes include enemy, resource, obstacle, interact, projectile, menu, death and a horizontally moving health indicator. An explicit menu marker vetoes input. A HUD or player disappearing stops the controller. Matching uses a tolerance of 12 per color channel and rejects ambiguous regions. A gather or collect objective can stop near a tracked resource. A calibrated resource or interaction marker does not establish inventory changes.
- Fresh Lab detections can supply compatible object labels. The optional YOLOX path takes a trusted local decoded export and label file, `<layout>.yolox.onnx` and `<layout>.yolox.json`, beside the layout memory. It uses OpenCV by default. Install `requirements-vision.txt` in the existing Lab vision environment and set `GV_ONNX_RUNTIME=1` to try one-thread CPU inference with OpenCV fallback.

For declarative sensors, anchored first-person views, steering and controlled trials, see the [multi-game guide](UNIVERSAL.md). Use `navigation: "four_way"` for a top-down resource objective. The default assumes horizontal travel and jumps. Map up to eight extra actions from sprint, crouch, tool1–tool9, dash, jump, attack and interact. Choose up to eight chords of two or three mapped action names. The example assumes the base layout already maps jump and leaves the three extra keys free. The combined action space is capped at 255. Browser and CS2 profiles cannot extend the layout. Changing bindings gives demonstrations a separate layout identity. Keyboard attacks require an attack binding. Aiming uses only a current tracked target with mouse explicitly enabled.

## Local labels and templates

1. In History enable **Record local replays** for a permitted single-player session, then stop Play. Use only recordings you can keep privately. The label export persists separately from the rolling clip history.
2. Run the commands below in the checkout with the desktop Python environment active. Replace session 1, clip IDs and box corners with actual values. To find sessions, query `SELECT id,started FROM sessions ORDER BY id DESC LIMIT 10` in the local `sessions.sqlite`. Export prints the folder under `~/.local/share/game-vision/labels/<session>`. Inspect its `images` and `classes.json` files.
3. Supply every box for an image in a single review command, in original image pixels from upper left to lower right. A review replaces that image’s labels. Mark an empty image only after checking it. The resulting per-image text uses zero-based class IDs and normalized center, width and height. Reserve entire sessions from different scenes for testing.
4. For local template matching, put `"templates": [[1, 5]]` in the same game’s platform or Terraria profile. Use at most six small, textured, tightly cropped enemy, projectile, resource, interact or obstacle boxes in total. The matcher searches near the player at a normalized width of 320 pixels, requiring the same aspect ratio and correlation of at least 0.84. Camera zoom, animation and lighting can all break the match. Test in Preview and supervise first use. Delete the templates entry to disable it.

```sh
python -m gamesight.labels export 1
python -m gamesight.labels review 1 5 --box enemy 218 220 241 256
python -m gamesight.labels review 1 6 --empty
# Optional evaluation on a DIFFERENT, already reviewed session
python -m gamesight.labels check 2 /path/to/trusted/model.onnx
```

The check command requires a same-stem JSON array of class names and a local decoded YOLOX export with output shape `[1,N,5+C]` on a 416-square padded BGR input. It compares reviewed images only, matching each reference at most once at same-class IoU ≥ 0.5. It reports counts, precision and recall. Use a Python environment with the desktop dependencies and optional ONNX Runtime if selected. Keep footage, annotations and trained weights private. No game-specific YOLOX weights ship with Game Vision.

The optional worker retains at most 500 candidates before class-wise NMS and returns at most 12 scored boxes. Set `GV_DETECTOR_OCR=1` to add OCR when using a custom detector. Visual tracking pairs new positions with predicted positions of the same class and source. Two distinct samples at confidence ≥ 0.80 are needed before target use. Repeating one slow detection cannot confirm it. A track ID denotes a short-lived association, never ground truth. Approaching projectiles are estimated from velocity. A dim-terrain fallback compares four disjoint high-pass patches and requires three clear, matching offsets. UI motion or one moving sprite is insufficient.

## Defense and route recovery

The controller reads one semantic view per decision. The Terraria profile supplies classic HUD checks, low-light sprite candidates and a terrain contour. A continuously visible shallow depression with a rising far bank can be traversable. Gradual descents also require small steps and a continuous contour before smoothing. Deep or missing contours retain the drop veto. The night palette and geometry are calibration estimates. Other games can use independent sensors. The tracker needs successive observations before a candidate can drive a targeted attack.

- Set `threat_range` for awareness and optionally `attack_range` for reach. Both use Euclidean distance in normalized screen coordinates. Reach must be a positive integer no larger than the awareness range. Terraria defaults to 6 for the starting short weapon. These units are screen percentages, not game-world distances. Set `attack_interval_ms` between 150 and 3000 for the minimum interval after dispatch. The default is 250. Changing the combat calibration isolates the replay context and retains the old data.
- A closing projectile has escape priority. The controller can move away from a target outside attack range. New walls, drops, unsafe scenes and focus changes can interrupt held inputs. Losing the click target releases the button. A safe jump may finish within its original deadline. An adapter with no separate mouse release ends the entire chord.
- An overhead crossing alone cannot immediately reverse the previous escape. A new contact, health loss or incoming projectile can still trigger a reversal. An urgent change of escape direction can preempt an attack even when its normal priority is lower.
- The input owner flags early travel releases before the smaller of 160 ms and half the planned hold. These interruptions supply no collision or movement evidence. A controller can return at most two interrupted obstacle attempts to its retry budget. Cooldowns and fresh visual checks still apply.
- A defensive tap consumes no ordinary travel retry. Health loss remains a negative event. It does not prove a collision. Scrolling during a strike or retreat provides no combat credit. A stalled horizontal route can be assessed again after an acknowledged retreat and fresh aligned terrain displacement, at most twice per controller. This recheck earns no reward.
- The classic heart profile requires 1.05 seconds of consistent higher readings before accepting healing. This limits repeat penalties when a partially filled cell pulses. The first reading and drops still need two consecutive samples. Scene resets clear this history. Fast healing followed immediately by a new hit can therefore go uncounted.
- An open horizontal route can turn after a supported obstruction and a pause. The input owner must acknowledge the turn. Another turn requires ten aligned travel estimates, six seconds and a different view from any remembered same-direction obstacle. The controller retains up to four small signatures in memory per controller lifetime. Static or recognizable repeat traps can still require takeover. Route recovery never overrides an explicit direction. Immediate avoidance can still move away from danger.

The input owner checks for retired commands again after X server round trips, including between keys of a chord, before pointer motion and before button down. Partial sends release on failure. Private capture and input validate display and game ownership. X atom identifiers are cached per connection. Client identity, visibility and focus remain live checks. Foreground XTest still cannot guarantee an atomic focus check and send across desktop applications. Use a private display for isolation.

**Read the counters** in Performance. Policy checks include abstentions. Repeated proposals for the current hold are counted separately. Selected proposals can still be rejected or superseded. Dispatch counts include renewals. New-action latency excludes renewals. A pointer update describes one transport operation and can include more than one X event. Movement estimates and cue-confirmed goals are separate. No game engine acknowledgement or kill is implied. Perception and decision latencies cover their respective worker computations. The input owner reports missing capture, perception or decision work after half a second without a command. Active safety vetoes, including death screens, count as worker activity.

## Learning and recovery

The input owner acknowledges an actual dispatch before the policy attributes an outcome. Damage and death take precedence when observed during evaluation. Directional movement requires a closer tracked objective, movement toward a resource or supporting terrain motion. A stationary scene after attempted travel or a persistent collision can count as blocked. Unverified changes receive no credit. Repeated failures suppress the same command and reversals have a cooldown. A lack of verified progress also consumes a retry budget without inventing a reward.

Each game, layout, objective and reward configuration has a bounded local replay of 512 attributed outcomes. On reload, chronological replay discounts older values by 0.8 per observation. At least two observations are needed to change an action preference. Negative evidence can favor a jump over another failed step. Successful wall jumps can change jump duration. Reward overrides must preserve the event sign and have magnitude at most 100. Sharing is off by default. Matching groups can share a direction-specific wall jump preference and bounded evidence for [compatible skills](UNIVERSAL.md#what-is-shared). A local setback can veto transferred advice. No keys, frames or full policies cross games. Manual demonstrations and validated GRU suggestions remain separate from rewards.

Replay also samples up to 16 rows weighted by surprise, refining scores without adding visits. A single adverse sample does not permanently ban a jump. A blocked route has a limited retry budget and may end in a deliberate pause. An emergency reaction can interrupt it. The controller never treats a direction change as exploration.

| Event in the profile | Default | Evidence required in Play |
| --- | ---: | --- |
| `objective` | +100 | Rising, confirmed completion marker |
| `kill` | +25 | Attack, tracked enemy gone and new defeat marker |
| `collect` | +15 | Nearby tracked item, relevant movement or interaction, item gone and new pickup marker |
| `explore` | +10 | Travel, scene change, new area cue and unseen scene |
| `dodge` | +5 | Same projectile receding after evasion with unchanged observed health |
| `progress` | +1 | Aligned goal approach or supporting terrain motion |
| `loop` | −10 | Alternating travel returning to the same view |
| `blocked` | −10 | Failed motion or collision |
| `damage` | −20 | Health loss |
| `stuck` | −25 | Repeated blockage |
| `death` | −100 | Death cue |

Configure colors for `objective`, `kill`, `collect` and `explore` only when a game exposes distinct indicators. Default Terraria cannot confirm every event. Estimates can be wrong. A score is a proxy for the visible outcome. The journal joins `actions`, `action_trace` and `transitions` by session and step, including monotonic observation and dispatch times, before/after state, evidence and reward. Unknown outcomes remain unrated. Late health loss and death go to `session_events` without training a guessed action. Training and gameplay use the same nonblocking process lock.

### Temporal policy and promotion

Teach and verified manual demonstrations supply labeled sequences. Offline video estimates, simulator examples and real demonstrations are separate. The forward GRU processes five observations with gaps under 160 ms, with a 360-feature format and compatibility for older 324-feature policies. Live predictions must exceed the saved confidence gate (at least 0.85), have a top-two margin of at least 0.30, repeat and pass local safety checks. The action set includes mapped chords and target-relative aim. The inverse model is for offline estimation. No training occurs in the input loop.

The evaluator holds out whole sessions, uses a separate calibration split when available and compares candidates with the existing policy and training majority. Promotion requires ≥70% accuracy, more than 0.5 percentage point improvement, ≥25% confident correct with no decline, and ≤5% confident errors with at most 0.5 percentage point regression. These fractions use the entire held-out sample. With at least 12 rated GRU outcomes per goal and checkpoint, the last 12 cause rollback between sessions at ≤20% success or a drop of at least 25 points against a previous policy with ≥12 ratings. Without a previous policy, the failed checkpoint is quarantined. Only rated GRU decisions count. Keep backups when experimenting.

### Inference boundary

Play uses local perception and policy, an optional high-level advisor and a journal writer. The coordinator shares an inference lock. Offline learning, coding agents and chat do not schedule movements. The Performance panel and optional metrics expose rolling stage rates, age, timing, feedback and track counts. See [session diagnostics](README.md#session-diagnostics) for independent game FPS.

`policy_port.py` defines optional standalone and dedicated configuration, device lists, an offline candidate interface and a nonblocking policy adapter. The default has no transport. A future adapter attached as `Run.policy_link` receives timestamped JPEG packets with stream, epoch and frame identifiers. Only mapped, recent, in-order proposals may be considered. The local clock measures round-trip age and expires missing responses (250 ms by default). The input owner continues to enforce focus, scene and the 100 ms frame deadline. Disconnection stops the run and releases controls. These contracts and fake-link tests do not implement a LAN server, remote training or multi-GPU scheduling. No listener, discovery or upload is enabled.

## Historical measurements before 2.1

See [Game Vision 2.1](GAME_VISION_2_1.md) for the current tests and limits.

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
