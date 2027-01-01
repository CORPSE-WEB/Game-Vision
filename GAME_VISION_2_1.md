# Game Vision 2.1 development report

Local development and testing on 1 January 2027. Use only in single-player, private tests or explicitly permitted environments. See [setup and safety](README.md) and [worker boundaries, controls, label collection, rewards and rollback](REALTIME.md).

## What changed

The local starting point was `ed4a484` on `feature/local-realtime-overhaul`. It already had independent workers. The earlier implementation on `main` is covered by the [historical comparison](REALTIME.md#historical-measurements-before-21). The 2.1 baseline exposed a second cause of pauses. At night the character moved while its visual progress counter stayed at zero. This exhausted the retry budget, even though the model and input threads were responsive.

- Capture, visual processing, policy, input, route review and storage have separate responsibilities. Each live handoff retains only the most recent work. The owner renews validated movement without releasing the key between steps. It rechecks focus, manual override, scene and proposal age before dispatch. Attacks, jumps, retreat and interaction can preempt travel.
- The controller uses stable HUD cues, color and optional sprite tracking, short-lived IDs, projectile motion estimates, ground patches and a high-pass fallback for dim terrain. An active profile can continue while model requests are pending. Unrecognized windows still require review. Reversal detection, progress budgets, obstacle jumps and bounded retries can stop a route when evidence runs out.
- Profiles extend the original key editor. The temporal GRU uses five-frame history, calibrated confidence, repeated proposals, an action margin and mapped action combinations. Local visual safety and current targets constrain it. Development agents, online research, chat and training stay outside Play.
- A journal links input attempts to later observations. Only supported outcomes affect action preferences. Bounded prioritized replay, narrowly scoped jump transfer and offline checkpoint evaluation are separate from demonstration storage. Rated live outcomes can trigger automatic rollback. Metrics distinguish tentative detections, skipped work, successful and failed attempts, setbacks and rewards.
- A nonblocking adapter contract prepares for a future dedicated machine. This release has no remote policy service. Current gameplay, training and inference run locally. No system graphics settings or existing model weights were changed.

## Terraria single-player

Stock Terraria 1.4.6.2 ran in a separate Xvfb X11 session with a disposable character and world. The harness checked the selected window, executable and isolated save directory, used the real Play pipeline, sampled the game display and wrote session data to private temporary directories. The client rendered with Mesa llvmpipe OpenGL at 800 × 600. This tests real game pixels and X11 input. It cannot establish performance on a GPU-rendered desktop.

### Matched 15-second exploration samples

Both started at spawn on copies of the same save with the rightward exploration goal, mouse disabled, recording enabled and the classic HUD. The installed 2.1 sample used two locally reviewed zombie templates. It preceded the last dim-terrain fallback, which was exercised on the leftward tests below. Lighting, enemies and system load vary. These are individual runs.

| Measure | Starting checkout | Installed 2.1 sample |
| --- | ---: | ---: |
| Frames / confirmed views | 895 / 894 | 894 / 893 |
| Rolling timeline FPS | 59.67 | 59.66 |
| Capture / perception / policy Hz | separate rates unavailable | 59.64 / 59.60 / 59.63 |
| Dispatched attempts | 5 | 60 |
| Directional terrain matches | 0 | 52 |
| Capture through input p50 / p95 / p99, ms | 10.21 / 18.50 / 20.04 | 11.52 / 13.43 / 16.47 |
| Frame age at dispatch p95, ms | unavailable | 12.34 |
| Input dispatch p50 / p95 / p99, ms | unavailable | 0.71 / 1.63 / 3.89 |
| Route review time, s | 4.38, 1.06 | no requests |
| System CPU / GPU utilization, mean | 33.30% / 19.08% | 35.53% / 7.42% |
| System VRAM used / RAM available, mean | 6.19 / 20.56 GiB | 6.85 / 18.81 GiB |
| Controller parent peak RSS | 114.9 MiB | 123.0 MiB |

All five starting attempts occurred within about 1.1 seconds of one another, followed by a long pause. Dispatch percentiles cover only attempts that occurred. The starting character visibly moved. The detector and attempt cadence changed, so the counts cannot be interpreted as a speed multiplier. The 2.1 session rated 52 successful shifts and one failure, estimated +42, with zero reported overwrites or expired commands. A single recovery was dispatched. CPU, parent RSS and system VRAM rose in this comparison. The 74 system samples per run, taken about every 200 ms, include other processes.

Terraria's F10 readout showed about 59–61 FPS for the baseline and the installed run, and about 58–61 FPS during the installed run's idle comparison. Median displayed FPS was about 61 in each 12-sample group. These are short, frame-capped samples. The target of less than 10% GPU-rendered game FPS impact remains unverified.

### Navigation, combat and limitations

A 50-second leftward run exposed a 23.30 s gap after dim ground went unrecognized. A first attempted fix still had a 24.27 s gap in a separate 40-second run. The final fallback uses agreement across three of four disjoint filtered regions. On the two saved sequences it recognized seven and nine consecutive shifts, then correctly classified stationary frames. It abstained on some vertical changes.

| Final code, mouse enabled | 35 s run | 22 s run |
| --- | ---: | ---: |
| Processed / confirmed frames | 2,087 / 1,313 | 1,311 / 1,305 |
| Rolling FPS | 59.65 | 59.67 |
| Dispatched attempts / terrain matches | 102 / 49 | 82 / 63 |
| Threat / retreat / recovery attempts | 32 / 24 / 0 | 10 / 5 / 2 |
| Longest interval between dispatched attempts | 1.18 s | 1.33 s |
| Capture through dispatch p95 | 14.56 ms | 13.87 ms |
| Input dispatch p95 | 3.35 ms | 2.15 ms |
| Local route reviews | 1.12, 1.48 s | 0.90, 1.00 s |

- Both used a local pair of reviewed zombie patches. The first issued 18 aimed clicks during movement, five with jump. Reviewed frames showed targeted zombies, health bars and combat damage. Threat-frame capture through dispatch p95 was 14.71 ms. This excludes time to first observe or confirm the threat, the game's response and physical display latency. A separate earlier run showed the game's zombie hover label over the aimed target. No representative detection precision, reliable hit rate or confirmed kill was established.
- The character crossed a Fallen Star during exploration. The item disappeared and the game displayed its pickup text. No calibrated inventory event linked that pickup to a particular action, so the controller did not award collection credit. A separate resource-directed trial ended in death before verified collection. Reliable targeted collection remains open.
- The first run included a respawn wait before the first input, five attributed damage events, two unassigned damage events and an unassigned death. Its net estimated reward was −191. Intervals between dispatched inputs exclude the initial wait and any final pause. Combat retreat can still reverse direction. A marked drop can stop exploration. The second run traversed the dark stretch and used recovery jumps. None of these results proves survival or long-term improvement in Terraria.
- The live settings check had zero attempts over 179 frames in three seconds. Death and missing HUD cues suppressed inputs, with play resuming after respawn. Keep the HUD visible and supervise. Other scales, biomes, menus, games and enemy types need their own validation. No game-specific YOLOX weights or human-trained Terraria GRU were available for validation. Real projectile, sprint, crouch and tool-switch performance is unverified.

## Automated and controlled results

Run from the checkout with [development dependencies](README.md#development-setup). Evidence below is local. The latency fixture generates its own pixels and input events. The SDL exercise runs the shipped Beacon Run game callbacks in a software adapter. Neither is live Terraria.

| Test | Starting checkout | 2.1 |
| --- | ---: | ---: |
| pytest / subtests | 133 / 15 | 177 / 15 |
| Package statement coverage with pytest | 50% | 65% |
| Package coverage including Tk/Xvfb | not measured | 81% (6,154 of 7,557) |
| Injected stall, rolling timeline FPS | 59.77 | 59.67 |
| Attempts in 27 s / during first 25 s stall | 92 / 85 | 109 / 101 |
| Simulated capture through input p50 / p95 / p99 | 8.07 / 8.25 / 8.56 ms | 5.01 / 5.58 / 6.37 ms |
| Simulated enemy appearance to first attack | 8.07 ms | 23.00 ms |

The final delay fixture processed 1,610 frames with 59.67 perception and 59.64 decision updates per second. It had one expired proposal, zero overwrites, 107 terrain matches and 0.07 ms p95 simulated dispatch. It cleared the obstacle, combined movement, jump and aim, ignored the late left command and released all inputs. Requiring two sightings increased the first-attack latency. A 25-second model wait was deliberately injected, not measured as a natural LLM stall.

`./quality.sh` passed the configured critical Flake8 checks, Black and mypy for the backend and frontend, pytest and the isolated desktop exercise. Desktop tests cover manual interruption and resume, reload of seven examples, collection, F8, foreground step, UI routing and crash release of movement, jump and mouse. The verified desktop upgrade also checked existing learning data by checksum. A separate `./verify.sh` pass in the installed environment completed all 177 tests and the Xvfb exercise after the final cross-session regression was added.

A controlled unmarked step illustrates the replay effect. Across four fresh controllers sharing one temporary store, the first two failed to walk, then jumped at about 246 and 243 ms. The next two jumped on the first action at about 24 ms. Final simulated distance rose from about 77 to 112 units after 0.58 s. The automated test checks the first three decisions across sessions. This demonstrates scoped adaptation on one fixture. There is no measured cross-game gain.

### Endurance

The first endurance runs exposed a resource split by the player label. Earlier trials stopped progressing near 305 and 377 collections. A resource-specific closing operation and regression checks address the occlusion. The hour test uses a separate temporary data directory, foreground software callbacks, no external input or models, and stops on 15 seconds without a pickup. It reports process RSS and checks release at exit.

At 1,200.8 seconds the ongoing run had 71,614 frames, 720 collections and 59.61 rolling FPS. A separate 120.1-second check on the final gameplay code recorded 7,160 frames, 541 actions, 72 collections and no held inputs at exit. The one-hour run started after the resource fix and before the final journal, proposal deadline and dim-terrain updates. Continuous one-hour Terraria testing remains unverified.

```sh
./quality.sh
python verify_latency.py --seconds 27 --delay 25
python verify_endurance.py --seconds 3600
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 python verify_temporal.py
```

### Temporal controller

A temporary simulator dataset used a scripted movement teacher, 90 sessions and 12,600 samples. Whole held-out sessions contained 2,520 samples. The forward model reached 92.0% accuracy versus 33.0% majority. Across all validation samples, 80.3% were confident and correct, and 2.7% confident and wrong. Training took 2.16 s. The inverse model reached 92.4%, with 78.0% confident correct and 0.7% confident wrong in 1.72 s. The video exercise emitted 86 unverified estimates from 90 frames. No simulator weights entered live Play.

In separate 12-second Beacon Run trials at about 59.7 cycles/s, the tracker collected eight targets (p95 2.09 ms), the gated GRU collected one (3.61 ms) and an unrestricted offline comparison collected seven (3.65 ms). Good held-out accuracy did not predict good live coverage. The safer tracker remains available and the GRU is opt-in. The unrestricted evaluation does not change live safety gates.

## Local hardware and backend checks

Ubuntu 26.04.1, Intel Core Ultra 5 250KF Plus with 18 logical CPUs, 32 GB DDR5, Radeon RX 6900 XT 16 GB, Mesa RADV 26.2.4. The local Ollama distribution's offline llama.cpp server used the same installed Qwen3 8B weights, a loopback endpoint, 1,024-token context, one request at a time, a fixed text prompt and 32 output tokens. Values are medians of three generations after warmup. They measure text throughput only.

| Backend | Startup | Decode tokens/s |
| --- | ---: | ---: |
| CPU, 6 threads | 6.02 s | 10.92 |
| ROCm | 1.80 s | 76.97 |
| Vulkan, overlay disabled for this process | 2.26 s | 77.49 |

The initial Vulkan process crashed during loading with the overlay enabled. A process-only retry succeeded. The small throughput difference and the startup failure did not justify replacing the existing ROCm path. No drivers or global settings were changed. The desktop uses one OpenCV worker thread and limits inference concurrency. The optional detector runs in its own environment. No CUDA deployment was tested.

- MobileNetV3 Small with random weights in local CPU PyTorch 2.16.0 and torchvision 0.29.2 used two threads and a 224-square resized game frame. Median/p95 forward time was 2.19/2.56 ms. ONNX Runtime 1.32.0 CPU with one thread on an existing OCR orientation classifier and a fixed 48 × 192 tensor took 0.56/0.81 ms. Both measured 100 passes after five warmups. They measure different tasks. Neither establishes Terraria recognition accuracy.
- The [Open Pixel2Play project](https://github.com/elefant-ai/open-p2p) lists larger policy checkpoints. Its [inference implementation](https://github.com/elefant-ai/open-p2p/blob/main/elefant/policy_model/inference.py) uses CUDA device operations and bfloat16, with [additional dependencies](https://github.com/elefant-ai/open-p2p/blob/main/pyproject.toml). The installed training interpreter has CPU PyTorch. The [MIT source license](https://github.com/elefant-ai/open-p2p/blob/main/LICENSE) alone does not confirm all checkpoint terms. No integration, dependency or checkpoint download was made.

## Engineering targets

The measured stage rates are close to the nominal 60 Hz capture and within the 20–60 Hz decision target. Dispatch and measured software threat timings were under the 20 ms and 100 ms targets in these samples. Deadline violations can still occur. The integrated package coverage exceeded 80%. The short client samples cannot establish hour-long gameplay stability, guaranteed maximum reaction time or less than 10% FPS impact on a hardware-rendered game.

## File inventory

Changes relative to `ed4a484`. No tracked files were removed.

| Area | Added | Modified |
| --- | --- | --- |
| Controller and tracking under `gamesight/` | `entities.py`, `policy_port.py` | `autoplay.py`, `controls.py`, `frames.py`, `profiles.py`, `realtime.py`, `reflex.py`, `tracking.py` |
| Training and storage under `gamesight/` | `checkpoints.py`, `labels.py`, `replay.py`, `runtime_lock.py` | `coach.py`, `experience.py`, `learning.py`, `storage.py`, `temporal.py` |
| Integration under `gamesight/` | — | `coordinator.py`, `performance.py`, `portal.py`, `ui.py` |
| `gamesight/backend/` | — | `lab.py`, `lab_worker.py`, `metrics.py`, `vision.py`, `yolox.py` |
| Tests and verification | `test_autonomous.py`, `test_offline_workers.py`, `verify_endurance.py` | `quality.sh`, `smoke.py`, `test_realtime.py`, `verify_latency.py`, `verify_temporal.py` |
| Configuration | — | `.dockerignore`, `.env.example`, `.gitignore`, `requirements-dev.txt`, `requirements-vision.txt` |
| Documentation | `GAME_VISION_2_1.md` | `README.md`, `REALTIME.md`, `GAME_VISION_2.md`, `CHANGELOG.md` |

## Rollback

Stop all game control and training before reinstalling. Preserve the verified installer backup and local data. To reinstall just the earlier application from this checkout without switching the development branch, create a separate worktree at the starting commit and run its installer. Disable any new profile options the older build cannot read. The installer takes a fresh backup and retains local learning data.

```sh
git worktree add --detach ../game-vision-rollback ed4a484
GV_KEEP_BACKUPS=1 ../game-vision-rollback/reinstall-game-vision.sh
```
