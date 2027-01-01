# Changelog

## Unreleased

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
