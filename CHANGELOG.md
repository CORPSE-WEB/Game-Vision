# Changelog

## Unreleased

### Gameplay reliability candidate

- Separate defensive inputs and health penalties from navigation retries. Give safe jumps time to finish and interrupt stale clicks. Check weapon range and cooldown against the local profile.
- Bound alternate routes using acknowledged turns, travel evidence, a cooldown and short-term terrain signatures. Reconsider a stalled path after observed movement during a retreat.
- Track additional night candidates, distinguish gradual paths from drops and filter pulsing health readings in the Terraria adapter. Keep screen-specific cues outside the shared controller.
- Pin the capture reader to the private session, recheck input leases between device writes and distinguish missing workers from deliberate pauses.
- Add stage latency, new-action latency, repeated proposals, movement estimates, health events and verified goal counts. See [hardware results and outstanding release criteria](GAME_VISION_2_1.md).

### 2.1.2 gameplay dispatch and isolated input

- Separate evaluated views, proposals, dispatches, renewals, transport events, rejection reasons and visually attributed results. Clear stale demonstration labels on return to Play.
- Add compact HUD recognition behind an obscured hotbar, low-light sprite candidates and surface checks in the Terraria profile. Limit alternate-route recovery and keep it profile-independent.
- Bound GRU work, preserve observation deadlines and continue local reactions through inference failures. Make generic OCR opt-in and bound its CPU thread pools.
- Add a global input selector, private cooperative device packets, selected-client observation and an experimental authenticated Xwayland launcher. Reject unsupported background targets, browsers and terminals for input.
- Add transport, blocked policy, capture, desktop and recovery tests. See the [development report](GAME_VISION_2_1.md) for live hardware results and remaining limits.

### 2.1.1 desktop and multi-game profiles

- Replace global navigation locking with independent background jobs, conflict checks, individual cancellation, pause where supported and a persistent emergency stop.
- Consolidate the desktop into ten sidebar pages. Add a live viewer, configurable overlays, local library, session charts, agent management, measured performance history and settings.
- Add manual GitHub update checks, confirmation, integrity checks and recovery. Verify the installed sources and launcher during local upgrades.
- Isolate game-specific recognition, add declarative movement and sensor profiles, support bounded trials and share verified effects across compatible games.
- Add regression tests, a multi-game harness, screenshots and the [mandatory completion workflow](AGENTS.md). See [measurements and limitations](GAME_VISION_2_1.md).

### 2.1 autonomous gameplay

- Remove language-model authorization from all Play and takeover paths. Use local recognition for generic profiles. Restrict optional asynchronous planning to broad objectives, and add a process-wide language-model off switch and an offline trained-policy test.
- Score short directional approaches before renewal. A moving avatar against a static background no longer counts as blocked.

- Renew movement without a release gap, revalidate model deadlines at dispatch and track visible targets, approach velocity and dim terrain. Add reactive jumps, aimed attacks, retreat, resource navigation and configurable keyboard combinations.
- Enable confidence-gated GRU proposals on active profiles. Separate fixture data, demonstrations and video estimates. Compare candidates against the current policy and roll back sustained live regressions.
- Record paired observations, action traces and rewards with duplicate protection. Replay bounded evidence by priority and keep unassigned damage or death separate from skill learning.
- Add private clip labeling, reviewed sprite templates, scored YOLOX detections, optional CPU ONNX Runtime execution and local-only future backend contracts.
- Expand performance diagnostics, desktop checks, test coverage and controlled endurance verification. See [results and limitations](GAME_VISION_2_1.md).

### Earlier real-time changes

- Split live capture, OpenCV perception, decisions, input, strategy and journal work. Discard stale frames, cancel obsolete holds and keep input independent of local model latency.
- Added configurable visual and reward profiles, stationary Terraria HUD recognition, simultaneous keyboard and mouse actions, obstacle recovery and bounded outcome replay. See [architecture and benchmarks](REALTIME.md).
- Added a separate input release process, late target checks, crash tests and a reproducible delayed-strategy benchmark. Closed SQLite readers and bounded retained history.
- Made online research opt-in outside Play. Added optional CPU ONNX Runtime support for the isolated Lab and a backup retention switch.

### Previous changes

- Added [local 2.0 experiments and benchmark details](GAME_VISION_2.md). Preserve waits, normalize outcomes, review during holds and pause on focus loss.
- Added sampled per-profile series, GRU and inverse training, offline video estimates, optional decoded YOLOX exports and lab controls.
- Added per-action session history and mean and p95 latency reports.

- Split vision review, progress tracking and UI widgets. Disable thinking for supported vision models.
- Discover modules automatically during local installation and keep five verified snapshots. Reinstall no longer commits or pushes.

- Extracted window controls and movement learning into frontend and backend packages with compatible imports.
- Added SQLite indexes for recent sessions and replay clips, plus optional numeric session reports.
- Added headless integration checks, coverage, development containers and a manually triggered release workflow.
