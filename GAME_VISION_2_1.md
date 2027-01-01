# Game Vision 2.1 development report

Local development and testing on 1 January 2027. Use only in single-player, private tests or explicitly permitted environments. See [setup and safety](README.md) and [worker boundaries, controls, label collection, rewards and rollback](REALTIME.md).

## Reliability work toward 2.1.3 · unreleased

Keep the 2.1.2 version until survival and safe recovery are repeatable. This round addresses the reliability milestone. No model download, driver change or server migration is required.

### Failure analysis

The installed baseline dispatched movement. It also spent 2,555 checks waiting at a suspected drop. The previous one-turn limit left it with no alternate after a second obstruction. A travel veto could release a defensive jump on the very next frame. Ten standalone defensive jumps averaged 15 ms between dispatch and release in that run. Defensive inputs consumed the ordinary route budget, and damage could count as collision evidence. A single count of decisions or positive rewards hid these distinctions.

The [controller and input changes](REALTIME.md#defense-and-route-recovery) bound route changes by confirmed travel, remembered obstructions and time. The attack and evasion logic uses the current threat, range and cooldown. Travel interrupted by an emergency is excluded from movement evidence. Capture and input both check private-session ownership. A stale chord releases on expiry, including between device operations. Performance separates missing pipeline work, explicit vetoes, repeated proposals, new actions, renewals, physical transport writes, motion estimates and cue-confirmed goals.

### Live single-player trials

Ubuntu GNOME Wayland, Core Ultra 5 250KF Plus, RX 6900 XT, RADV Vulkan. Each run used a fresh copy of the same disposable Terraria world and character, classic HUD, private Xwayland, 1280 × 994 client, 640 × 497 analysis, keyboard and mouse, open exploration and an empty test memory directory. The dashboard was navigated and minimized. The controller used calibrated rules because there was no compatible GRU in this temporary layout. Language access was disabled and instrumented. The game generated different encounters on successive runs.

| Build and test | Seconds | New inputs + renewals | Terrain estimates | Damage / deaths | First death after input | p95 dispatch / reaction, ms | Mean system CPU / GPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Installed baseline 6056c3a | 120.52 | 40 + 163 | 162 | 14 / 3 | 38.77 s | 2.52 / 17.41 | 16.3% / 12.7% |
| First checkout candidate | 120.60 | 93 + 300 | 230 | 16 / 2 | 36.03 s | 4.28 / 23.70 | 17.8% / 12.6% |
| First installed candidate | 120.55 | 221 + 235 | 145 | 23 / 3 | 33.41 s | 6.98 / 24.85 | 15.6% / 15.0% |
| Installed with interruption filtering | 120.55 | 85 + 136 | 125 | 10 / 2 | 46.04 s | 5.59 / 24.42 | 14.4% / 11.6% |
| Installed with stair check, before HUD fix | 120.65 | 181 + 154 | 125 | 35 / 3 | 30.69 s | 6.43 / 23.67 | 14.3% / 12.1% |
| Final installed, overlay off | 120.60 | 230 + 131 | 86 | 13 / 3 | 33.53 s | 4.77 / 21.69 | 13.9% / 12.0% |
| Final installed, MangoHud on | 120.65 | 62 + 188 | 174 | 12 / 2 | 47.56 s | 6.61 / 25.32 | 14.5% / 11.9% |

The software p95 window contains up to 300 dispatches, including renewals. It measures capture start to input return and excludes presentation and game processing. A terrain shift is an estimate of aligned motion that can include knockback. A key event or pointer update confirms transport activity only. Damage counts are apparent health decreases, including false repeats before the HUD fix. New controller runs gave no verified goal, collection or kill. No labeled ground truth for enemy accuracy was available.

The first installed candidate performed poorly. It made 25 rapid horizontal reversals between consecutive defensive actions less than 1.5 seconds apart and attributed a collision to an 18 ms interrupted recovery. With interruption filtering and a limit on overhead reversals, the next run recorded two such reversals, 19 interrupted travel actions and 249 ms mean duration across 15 standalone defensive jumps. That run still logged 2,419 suspected drop waits. Frame inspection showed some gradual paths mixed with steep falls. This prompted the additional continuous stair check and tests for holes, deep steps and sudden incoming threats. Encounter differences and changed attribution prevent a conclusion about learning or survival improvement.

**Attribution error found in live play.** The first staircase trial had 863 suspected drop waits, but an independently bad reward signal. The session journal showed 17 action-linked five-to-four heart transitions in about 15 seconds, with readings bouncing back about every 0.9 seconds. Counting all 35 health events as distinct hits would be misleading. The adapted profile now waits for 1.05 seconds of consistent evidence before accepting a higher reading. Further decreases still use two frames. In the next off-overlay trial, the first life produced a descending sequence of 5, 4, 3, 2 and 1 before death. This detector still has coarse resolution. A visible damage number can precede the loss of a whole heart. Historical rewards cannot be compared directly across these builds.

**Final installation without MangoHud.** The last rolling rates were 59.72 capture FPS, 59.73 perception updates/s and 59.76 checks/s. Over the full session there were 7,159 checks, 1,380 coalesced proposals, 386 selections, 361 dispatches (2.99/s), 230 new dispatches (1.91/s), 30 interrupted travel holds and 26 higher-priority hold rejections. These counters are independent. A repeated defensive proposal can be rejected while a key is held. At the transport there were 286 key presses, 286 releases and 42 pointer updates (5.09 operations/s). No expired decisions or discarded frames were recorded. New-action p95 was 24.54 ms, perception 5.88 ms, decision 0.10 ms and pre-dispatch frame age 15.81 ms. The process peaked at 168 MiB RSS. Mean GPU memory use for the system was 3.60 GiB.

Frame review showed movement through the world, jumping and close-range aim at visible flying sprites. The journal recorded two detours, 12 recovery attempts, 10 rapid defensive reversals, 49 drop waits and 648 inconclusive recovery waits. Wait counts refer to individual checks. The three death indicators occurred at 33.53, 60.56 and 101.25 seconds after the first dispatch. Reward was −504 versus −478 in the baseline, with different attribution. Survival did not improve in this comparison. The baseline recorded more terrain motion. In the candidate, attack and escape scrolling cannot earn travel credit.

**Final installation with MangoHud.** The overlay obscured the toolbar. Play still started and recovered after death. The test recorded 59.70 capture FPS, 59.71 checks/s, 80 key presses and releases each, two pointer updates, three priority rejections and one expired decision. New-action p95 was 26.26 ms, above target. There were 2,017 drop waits. A frame shortly before the first death showed the character above a gap with nearby enemies. The controller cannot reliably prevent a fall in combat.

With MangoHud logging about every 200 ms, median in-game FPS was 60.11 over 55 samples in the 11 seconds before control and 60.10 over 589 samples during control. The fifth percentiles were 60.05 and 60.04. These intervals use approximate log start and test frame times with a one-second margin. The game was capped. The controller started after a longer initial wait to collect the idle interval. This is a within-run comparison on different scenes. It cannot establish the uncapped FPS impact target or isolate overlay overhead.

**Shutdown failure.** Terraria exited with native Mono SIGSEGV (139) after a normal close request in the overlay run. Game Vision had released its inputs before the close. The log contained no native backtrace that identified the faulty library. The same close procedure exited with status 0 in all six non-overlay runs. Leave MangoHud off for this combination pending diagnosis. The application does not change global overlay settings.

**Isolation.** Both final trials logged zero attempted gameplay language calls, zero held inputs at stop and no changes in sampled host pointer coordinates. The separate host entry received zero key or button events in each 118-second observation. It had focus for 5,422 of 5,796 samples without the overlay and 5,421 of 5,798 with it. Inputs continued while the controller window was minimized. Both disposable session databases passed SQLite quick checks.

### Independent tests and recovery

- Baseline quality run passed 212 tests and 25 subtests with 81% combined coverage. The revised suite passed 234 tests and 25 subtests with 82% combined coverage. One sandbox run could not connect to Xvfb after pytest. The full rerun with access to the isolated test display passed, including manual handoff, F8 and crash release for movement, jump and mouse. Those desktop checks used the demo.
- In two 27-second synthetic runs with a 25-second strategy stall, both versions dispatched 108 actions, 99 during the stall, cleared the obstacle and released input. Capture-to-input p95 was 5.37 ms before and 9.45 ms after. The first attack took 23.16 and 22.76 ms respectively.
- A separate 45.05-second development run trained and tested a disposable Beacon Run GRU with network and language calls trapped. It recorded 59.6 checks/s, 592 GRU dispatches, 28 collections, 1.73 ms p95 GRU latency, a 24.84 ms projectile response, zero calls and no held inputs at exit. These numbers describe the offline fixture only.
- The installed source, application imports, desktop entry and preserved data were checked using the repository installer with backups retained. The existing shortcut was launched through GIO on an isolated display. The test game ran with the installed dashboard on the physical workstation. Local archives exclude the existing virtual environment, which was unchanged.

### Operational limits

Steam's external reporter submitted a minidump on exit after each of the first two trials. The service returned `Discarded=1` for both. Payload contents and deletion could not be verified. Subsequent tests applied a temporary Linux Landlock TCP restriction to the disposable game process and its children. Standard TCP connections outside the three Steam IPC ports were denied. This was a port filter and the existing Steam client was separate. Restricting to Unix sockets failed during game initialization. A separate network namespace or denying all TCP prevented contact with the local Steam client. A display identity mismatch aborted a launch. No user settings or system security policy were changed. No game data or crash reports are in the repository.

### Release criteria

- **2.1.3 remains open.** Require repeatable route recovery, stronger target discrimination, independently confirmed defense and survival across more encounters. Keyboard and pointer tests used private Xwayland. The host test wrote text locally into a separate entry. No typing into a browser, real human takeover in Terraria, desktop workspace switch or physical gamepad isolation study was performed. Native Wayland background input remains unsupported.
- **2.2 through 2.4** depend on that evidence. Evaluate tracking, spatial estimates and calibration on labeled footage. Compare outcome-based training to a held-out baseline before policy promotion. Validate transferred skills per game and genre.
- **2.5** still needs matched uncapped performance measurements, an eight-hour soak and a controlled signed upgrade and rollback. The existing updater stages an exact commit, checks Git integrity and requires GitHub verification, but lacks an independent signer pin and a complete atomic environment switch. It reuses the installed environment. No signing policy or release configuration changed.
- Dedicated server work, Windows support and distribution remain later milestones. This change keeps the current application local.

## 2.1.2 dispatch, perception and input isolation

**Scope.** Single-player Terraria, disposable character and world, Ubuntu GNOME Wayland, Core Ultra 5 250KF Plus, RX 6900 XT with RADV Vulkan. Captured the 1280 × 994 X client, reduced it to 640 × 497 for perception and used temporary storage. No user saves, footage, models or local databases are included. The live tests disabled language-model requests and recorded zero attempted gameplay language calls. No compatible trained GRU was present for this test layout. These are live **visual-rule fallback** results. The trained GRU test used the offline fixture below.

### Why play looked busy without acting

The previous capture and policy workers ran even when the scene gate refused every view. The toolbar was under MangoHud. A classic HUD check depended on recognizing that toolbar, so no proposal reached the input owner. With no dispatched action there was no reaction sample or attributed reward. A missing or incompatible policy also left confidence empty. The old timeline reused the last manual demonstration text after handoff. These failures were reproducible without a language model. The original video alone cannot establish whether the foreground guard rejected additional events.

The compact profile now uses a geometrically checked map and aligned health cells, world texture, consecutive observations and menu vetoes. On 138 samples taken every tenth frame of one 50-second recording, the old gate accepted zero. The new profile returned 95 playable views, 23 death indicators and 20 missing health readings. During live inventory testing, the controller withheld input, then resumed after the menu closed and new views were confirmed.

### Measurements

The rows cover different live runs. Rates are recent rolling rates at shutdown. CPU and GPU are mean system samples. Software timing measures capture start to completion of the input call, including hold renewals. It excludes display scanout, server acceptance and time to a visible change.

| Trial | Duration | Frames | Capture / checks per second | Accepted dispatches | Relative terrain shifts | p95 dispatch / reaction | CPU / GPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2.1.1 installed, host Xwayland, overlay on | 55.25 s | 2,051 | 33.15 / 35.17 | 0 | 0 | unavailable | 74.1% / 14.1% |
| Development UI, private Xwayland, overlay on | 120.45 s | 7,136 | 59.72 / 59.68 | 89 | 71 | 2.13 / 16.63 ms | 16.0% / 13.6% |
| Installed before final sprite adjustment, private, overlay off | 120.48 s | 7,150 | 59.49 / 59.62 | 214 | 164 | 2.45 / 16.36 ms | 17.7% / 13.0% |
| Installed with night profile, private, overlay off | 120.43 s | 7,157 | 59.74 / 59.75 | 222 | 188 | 2.32 / 17.12 ms | 16.5% / 14.6% |

The baseline enabled generic OCR. Updated sessions used its new opt-in default, with OCR off. The game scene, display path and monitoring work also varied. No single change can be credited with the CPU difference. MangoHud samples taken inside the first two trials gave median game FPS of 60.09 and 60.10 respectively, compared with 60.09 immediately before each. The fifth percentiles were 47.44 and 60.04. These capped and unmatched runs cannot establish a general FPS cost. With MangoHud visible, both the baseline and private client reported a native Mono SIGSEGV on game exit after testing. The controller had already released inputs. No cause was established.

In the first installed off-overlay trial, the controller made 42 key presses, 42 releases and 19 pointer updates. A separate focused test field received zero events over 116.45 seconds. The game jumped, changed direction once at a ledge and responded to threats. Some aims were near foliage. The character died twice. This motivated a stricter minimum body size, a narrower health-strip test and a dim flying-sprite candidate in the profile.

The second installed off-overlay trial evaluated 7,157 views. It selected 2,929 proposals, accepted 222 dispatches including 186 hold renewals and recorded 92 transport events (43 presses, 43 releases, six pointer updates). That is 1.84 dispatches/s and 0.76 device events/s. Three proposals lost to higher-priority holds. One capture expired. Movement continued while the host controller carried `_NET_WM_STATE_HIDDEN` and the dispatch count rose from 40 to 76. All ten pages were exercised. The test field received zero stray events in 118 seconds, with focus for part of that run.

Observed a recovery jump, a stop at a ledge after 14.1 seconds, a single change of direction at 14.9 seconds and subsequent leftward travel. The detector first reported death at 31.4 seconds, resumed after respawn, then reported another death at 91.3 seconds. It withheld travel at a second ledge for long periods. The policy attributed 188 positive terrain observations and seven negative results, with 12 additional unassigned setbacks. The estimated total reward was −312. Six captured click targets showed four near flying sprites and two on trunks. Added a vertical surface veto, which rejected both trunk locations and retained the other four on replay.

A further 75.16-second run used the revised checkout controller with the same active private display and no overlay. It evaluated 4,477 frames at 59.68 checks/s, made 172 dispatches including 92 renewals, and wrote 105 key presses, 105 releases and 23 pointer updates (3.10 transport events/s). It produced 40 threat dispatches, five retreats and eight recovery actions. One recovery was associated with visual progress. The log recorded four rejections, one expired observation, 103 terrain shifts and 18 negative outcomes. Observed combined movement, jump and click commands with several aims tracking flying sprites. Some targets remained ambiguous. Death indicators appeared at 15.4, 42.0 and 66.1 seconds. Estimated reward was −672. No controls were held at shutdown. Measured p95 dispatch was 3.53 ms and p95 software reaction 18.93 ms. Mean CPU and GPU utilization were 15.7% and 12.1%. The two off-overlay clients exited cleanly.

### Limits on verification

- Terrain motion is a directional visual proxy. Camera movement, knockback and other motion can confound it. A click or jump command by itself earns no success. Enemy kills, sustained survival, exact distance, independent recovery from every pit and long-term learning in Terraria remain unverified.
- On 19 manually inspected daytime and dusk frames sampled from the same recording at 60-frame intervals, a green enemy was visible in 15. Eight of those produced a correctly located raw scene candidate. Four negative frames gave no candidate. This includes low-health abstentions and corresponds to 8/15 recall on this small, biased sample. On a separate hand-picked night calibration set, six positive and nine negative frames matched the flier presence labels. These checks cover candidate locations before temporal confirmation. They are neither held-out accuracy estimates nor combat success rates.
- Tested camera directions, aim, three mouse buttons and wheel directions on the guest display. The host pointer position did not change during the test. Guest pointer state and release were observable. In-game semantics for every mouse action remain unverified. Tested independent keyboard, pad buttons, sticks/triggers, virtual pointer and combined packets against the paired desktop game. A focused text field stayed unchanged with zero stray input events. A controller packet only reaches a cooperating game. No system virtual gamepad was created.
- The GNOME portal advertised window capture. A native Wayland window share, real browser typing, human mouse movement, workspace changes and arbitrary gamepad-enabled games were not exercised. The unattended test used a separate field with locally generated text. PipeWire and portal services were present. Gamescope and Weston were unavailable. The backend matrix and limits are in [the desktop guide](DESKTOP.md#input-modes).
- The offline fixture with a trained GRU and trapped network and language calls initially missed its collection threshold in a 30-second run. Later instrumented 25 and 65-second reruns collected 15 and 41 targets. The 65-second run made 877 GRU dispatches, used all four directions, measured 59.67 checks/s, 1.76 ms p95 GRU time and 41.68 ms projectile-to-retreat latency. It ended with no held controls. The unmodified 30-second exercise rerun with the saved simulation checkpoint made 402 GRU dispatches, collected 18 targets and retreated after 25.86 ms with zero language or network calls. Reproducibility across seeds and timings remains a risk. A separate 27-second simulation made 100 dispatches during an injected 25-second strategy delay, cleared a step and initiated a simultaneous attack in 23.56 ms.
- Local quality checks passed 212 tests and 25 subtests with 81% combined coverage including the Xvfb smoke and desktop exercises. One installer run caught a smoke-test race between the backend announcement and initial focus acquisition. The focus-loss exercise now waits for actual dispatch. The installer repeated the unit and desktop checks, verified preserved data and compared 69 installed files. The existing desktop entry was tested separately via GIO. The sustained live trials lasted two minutes each. No one-hour stability or universal compatibility claim is made.

## 2.1.1 desktop and cross-game validation

The comparison starts at `c80fdb4`. See the [desktop guide](DESKTOP.md), [game profile guide](UNIVERSAL.md) and [screenshots](screenshots/). Earlier 2.1 measurements follow this section and refer to a different build.

### Application checks

- The old task launcher explicitly disabled every tab. The new task owner reserves conflicting resources and marshals results to Tk. Autonomous play requires no model reservation. Settings and logs remain accessible.
- Local quality checks passed with 199 tests and 25 subtests. Unit coverage measured 61% and combined coverage with the Tk and X11 checks reached 82%. The tests exercised held-input crash release, F8, takeover, profile import and preservation, failure rollback using disposable data and resource conflicts.
- The virtual desktop test deliberately stalled four worker types one at a time. Memory analysis, team, continuous training and development review stayed alive through ten page switches each. Individual cancellation succeeded. Maximum switch time was 9.41 ms in the coverage run and 8.00 ms using installed modules. These were injected stalls. No long training job or large model was benchmarked by this check.
- All page groups and settings categories opened, including a compact window test. The installed demo captured 214 frames at 40.08 FPS and collected two beacons while exercising pause, resume, navigation and emergency stop. Settings survived a restart. The shortcut opened the installed 2.1.1 window on a private X server with temporary preferences and closed normally.
- The verified installer compared 67 managed source files and the launcher. All 48 previously stored application data files matched their original SHA-256 values. The development branch keeps a repository-wide [completion workflow](AGENTS.md).

### Short measurements on the development system

| Workload | Before | 2.1.1 |
| --- | ---: | ---: |
| Idle desktop, 8 seconds, process CPU as a share of one core | 0.14% | 0.34% |
| Idle desktop peak RSS | 100,116 KiB | 100,468 KiB |
| Headless endurance harness, 18.1 seconds | 59.71 FPS | 59.75 FPS |
| Harness peak RSS | 115,232 KiB | 115,224 KiB |
| Harness actions / collections | 82 / 11 | 81 / 11 |

These are single samples, including initial background activity. The small differences do not establish a speed improvement. The sustained one-hour test below predates the UI changes. The updated UI has no fresh hour-long test or controlled renderer FPS comparison. The 60 FPS capture, 20–60 Hz decisions, sub-100 ms emergency reaction, sub-20 ms dispatch and under 10% gaming FPS loss figures are targets.

In the delayed-strategy fixture 99 of 108 dispatches occurred during an injected 25-second wait. It cleared the obstacle, combined inputs and attacked after 22.66 ms. Capture ran at 59.69 FPS and decisions at 59.68 Hz. Dispatch p95 was 0.04 ms and capture-to-input p95 was 5.25 ms with simulated input. One obsolete decision expired. There were no held inputs on exit.

With model and network requests trapped, a freshly trained simulator GRU achieved 97.2% accuracy on 2,520 held-out samples out of 12,600 total. Confident correct and wrong fractions were 96.3% and 1.9%. In 30.06 seconds it produced 397 actions in four directions alongside 27 route and four retreat actions. The test recorded 18 collections, 59.64 decisions/s, 1.462 ms p95 neural inference and 75.96 ms from injected projectile to retreat. No model service or network calls occurred. This validates the trained controller in the offline test environment only.

### Offline gameplay

| Environment | Observed result | Limits |
| --- | --- | --- |
| Terraria single-player, installed build, private X11 display | 25.22 seconds, 1,491 frames, 59.63 capture FPS, 59.67 perception Hz, 59.65 decisions/s. 60 route, one threat and one recovery dispatch. No language calls, reversals or held keys at exit. Inventory check sent zero inputs in 179 frames. | 55 terrain shifts were visual estimates. The character reached a dark pit. No verified kills, resource gains or reliable cave exit. A later death occurred after the timed controller stopped. |
| SuperTux 0.6.3, real desktop | Moved from x 96 to 362 and jumped onto a platform in one run. Other trials produced retreats, jumps and a death. | The final sensitivity trial produced 20 defensive attempts with no rated progress. Platformer control still needs calibration. |
| MiniWorld OneRoom, first-person | Reached the goal in 23, 20, 33 and 41 steps on seeds 1–4. | Single room, bounded visual search. |
| CarRacing-v3 | Reached 62, 70, 76 and 75 new tiles on seeds 1–4. | Partial laps. |
| Crafter survival | Collected 1, 2, 1 and 1 wood on seeds 1–4. | One trial ended early. Long-term survival remains unproven. |
| Beacon Run, top-down, and transfer to Crafter | Four donor collections. With shared approach evidence the recipient chose the target over the opposite default route and collected one wood. | One positive transfer trial. It does not demonstrate general cross-game mastery. |

The installed Terraria run had 12.75 ms p95 frame age, 1.25 ms p95 input dispatch and 13.72 ms p95 software reaction. The parent peaked at 124,872 KiB RSS. System-wide averages over 124 samples were 42.5% CPU, 31.4% GPU, 2.56 GiB VRAM used and 18.21 GiB RAM available. These include other workloads. No independent game-renderer sample was obtained in this run. The three simulator environments used rendered pixels and software keys. All 13 simulator trials including transfer passed their narrow checks with no language calls or held controls. The desktop runs used real windows. Universal autonomous gameplay remains experimental.

### Remaining gaps

Game-specific recognition depends on calibration. Unseen games, robust combat and repeatable cross-session improvement need longer trials. The desktop supports reviewed templates and existing detectors. End-to-end detector training, an independent server, per-agent GPU accounting, arbitrary runtime device selection, automatic hardware quotas and a production signed update drill remain outstanding. Some network cancellations complete when the in-flight call returns. No Steam release or Windows build has been certified.

## Initial 2.1 report

### What changed

The local starting point was `ed4a484` on `feature/local-realtime-overhaul`. It already had independent workers. The earlier implementation on `main` is covered by the [historical comparison](REALTIME.md#historical-measurements-before-21). The 2.1 baseline exposed a second cause of pauses. At night the character moved while its visual progress counter stayed at zero. This exhausted the retry budget, even though the model and input threads were responsive.

- Capture, visual processing, policy, input, strategic planning and storage have separate responsibilities. Each live handoff retains only the most recent work. The owner renews validated movement without releasing the key between steps. It rechecks focus, manual override, scene and proposal age before dispatch. Attacks, jumps, retreat and interaction can preempt travel.
- The controller uses stable HUD cues, color and optional sprite tracking, short-lived IDs, projectile motion estimates, ground patches and a high-pass fallback for dim terrain. An active profile can continue while model requests are pending. Unknown windows need local calibration or matching prior lessons. A language model cannot authorize, delay or veto movement. Reversal detection, progress budgets, obstacle jumps and bounded retries can stop a route when evidence runs out.
- Profiles extend the original key editor. The temporal GRU uses five-frame history, calibrated confidence, repeated proposals, an action margin and mapped action combinations. Local visual safety and current targets constrain it. Development agents, online research, chat and training stay outside Play.
- A journal links input attempts to later observations. Only supported outcomes affect action preferences. Bounded prioritized replay, narrowly scoped jump transfer and offline checkpoint evaluation are separate from demonstration storage. Rated live outcomes can trigger automatic rollback. Metrics distinguish tentative detections, skipped work, successful and failed attempts, setbacks and rewards.
- A nonblocking adapter contract prepares for a future dedicated machine. This release has no remote policy service. Current gameplay, training and inference run locally. No system graphics settings or existing model weights were changed.

## Language models disabled

The final Play path uses no language model for recognition, manual resume, travel, safety, aiming or recovery. The old reviewer is restricted to Preview. Even with advisory planning enabled, optional text suggestions are limited to `gather` or `explore` for open-ended practice. The local policy publishes first. Unknown or unsafe scenes pause on local evidence alone.

### Trained offline controller

`verify_offline.py` trained a 32-unit GRU on 12,600 five-frame sequences from 90 separate simulator sessions, using the live 640-pixel scale, a mix of target distances and more axis-aligned motion. A scripted teacher supplied training labels only. The held-out 2,520 sequences measured 97.3% accuracy, 96.6% confident correct and 2.1% confident wrong, with a 34.2% majority baseline. This simulator checkpoint was temporary and never installed for real games.

The test used the normal worker pipeline and the shipped Beacon Run game callbacks in the software adapter. It disabled language models, trapped model clients, warmup, scene review, tips, strategy and network connect calls, and counted accepted dispatches by source. It added one approaching test projectile to the observed pixels after three seconds. The game itself handles movement, scoring and changing target locations. The test fails on any attempted connection, insufficient trained-policy activity, missing evasion, no subsequent neural progress or held input at exit.

- The 60.07-second run processed 3,576 frames at 59.66 rolling decisions/s. GRU evaluation p95 was 1.63 ms. The GRU supplied 806 of 870 dispatched actions in all four directions. Local route logic supplied 60 and the hazard policy issued four retreats. There were 37 collections, 25.98 ms from projectile appearance to retreat, zero language-model or network attempts and no held keys at exit.
- A second 60.03-second run imported the installed desktop modules and used another separately trained simulator checkpoint. It processed 3,577 frames at 59.46 decisions/s with GRU p95 of 1.49 ms. It recorded 796 neural, 65 local route and four retreat actions, 37 collections, 25.89 ms to retreat, zero language-model or network attempts and no held input. Both checks disabled access inside the application process and left the system Ollama service untouched.
- Early testing found a short-tap renewal could erase movement evidence and a stationary background could incorrectly indicate collision. Both were corrected. In a 12-second ablation with the visual goal fallback removed the retrained GRU collected three targets before stalling. With the normal local steering fallback it collected seven. The production controller combines the trained policy with local visual rules. General autonomous play from GRU predictions alone remains unproven.

### Installed Terraria, language models disabled

Two additional single-player trials ran the installed final application modules with `GV_NO_LANGUAGE_MODELS=1` and instrumented language-model entry points. Both used local visual control and the reviewed patches. A trained Terraria policy was unavailable.

| Result | Left, 30 seconds | Right, 25 seconds |
| --- | ---: | ---: |
| Frames / confirmed views | 1,790 / 1,062 | 1,491 / 931 |
| Decisions/s | 59.69 | 59.65 |
| Dispatches / matching terrain shifts | 34 / 20 | 63 / 56 |
| Threat jumps / recovery jumps | 9 / 9 | 2 / 2 |
| Capture through dispatch p95 | 12.92 ms | 12.88 ms |
| Input dispatch p95 | 1.71 ms | 1.55 ms |
| Language-model calls / held inputs at stop | 0 / 0 | 0 / 0 |
| Estimated net reward | −160 | +46 |

The left run included damage and death. The right run stopped progressing in a dark cave. No model gate was involved. Lost HUD cues and uncertainty still suppress input. These short tests verified movement and jump reactions without language assistance. They did not verify trained Terraria combat.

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

A 50-second leftward run exposed a 23.30 s gap after dim ground went unrecognized. A first attempted fix still had a 24.27 s gap in a separate 40-second run. The dim-terrain fallback uses agreement across three of four disjoint filtered regions. On the two saved sequences it recognized seven and nine consecutive shifts, then correctly classified stationary frames. It abstained on some vertical changes.

| Terrain fix before the model-independence update, mouse enabled | 35 s run | 22 s run |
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
| pytest / subtests | 133 / 15 | 182 / 15 |
| Package statement coverage with pytest | 50% | 65% |
| Package coverage including Tk/Xvfb | not measured | 81% (6,116 of 7,512) |
| Injected stall, rolling timeline FPS | 59.77 | 59.58 |
| Attempts in 27 s / during first 25 s stall | 92 / 85 | 109 / 100 |
| Simulated capture through input p50 / p95 / p99 | 8.07 / 8.25 / 8.56 ms | 4.93 / 5.17 / 6.17 ms |
| Simulated enemy appearance to first attack | 8.07 ms | 22.49 ms |

The final delay fixture processed 1,610 frames with 59.59 perception and 59.56 decision updates per second. It had one expired proposal, zero overwrites, 107 terrain matches and 0.07 ms p95 simulated dispatch. It cleared the obstacle, combined movement, jump and aim, ignored the late left command and released all inputs. Requiring two sightings increased the first-attack latency. A 25-second model wait was deliberately injected, not measured as a natural LLM stall.

`./quality.sh` passed the configured critical Flake8 checks, Black and mypy for the backend and frontend, pytest and the isolated desktop exercise. Desktop tests cover manual interruption and resume, reload of seven examples, collection, F8, foreground step, UI routing and crash release of movement, jump and mouse. The verified desktop upgrade also checked existing learning data by checksum. A separate `./verify.sh` pass in the installed environment completed all 182 tests and the Xvfb exercise.

A controlled unmarked step illustrates the replay effect. Across four fresh controllers sharing one temporary store, the first two failed to walk, then jumped at about 246 and 243 ms. The next two jumped on the first action at about 24 ms. Final simulated distance rose from about 77 to 112 units after 0.58 s. The automated test checks the first three decisions across sessions. This demonstrates scoped adaptation on one fixture. There is no measured cross-game gain.

### Endurance

The first endurance runs exposed a resource split by the player label. Earlier trials stopped progressing near 305 and 377 collections. A resource-specific closing operation and regression checks address the occlusion. The hour test uses a separate temporary data directory, foreground software callbacks, no external input or models, and stops on 15 seconds without a pickup. It reports process RSS and checks release at exit.

The 3,600-second software run completed 214,746 frames, 16,211 dispatches and 2,161 collections. It ended at 59.65 rolling FPS with 120,932 KiB process RSS and no held keys. This was an intermediate build after the resource fix, before the journal, proposal deadline, dim-terrain and language-model changes. A separate 120.1-second check after the terrain fix recorded 7,160 frames, 541 actions, 72 collections and no held inputs at exit. The hour result does not certify the latest revision. Continuous one-hour Terraria testing remains unverified.

```sh
./quality.sh
python verify_latency.py --seconds 27 --delay 25
python verify_endurance.py --seconds 3600
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 python verify_temporal.py
GV_NO_LANGUAGE_MODELS=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 python verify_offline.py --seconds 60
```

### Earlier temporal comparison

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
| Integration under `gamesight/` | — | `coordinator.py`, `models.py`, `performance.py`, `portal.py`, `ui.py` |
| `gamesight/backend/` | — | `lab.py`, `lab_worker.py`, `lessons.py`, `metrics.py`, `vision.py`, `yolox.py` |
| Tests and verification | `test_autonomous.py`, `test_offline_workers.py`, `verify_endurance.py`, `verify_offline.py` | `quality.sh`, `smoke.py`, `test_coach.py`, `test_motion.py`, `test_realtime.py`, `test_repair.py`, `test_upgrade.py`, `test_v2.py`, `verify_latency.py`, `verify_temporal.py` |
| Configuration | — | `.dockerignore`, `.env.example`, `.gitignore`, `requirements-dev.txt`, `requirements-vision.txt` |
| Documentation | `GAME_VISION_2_1.md` | `README.md`, `REALTIME.md`, `GAME_VISION_2.md`, `CHANGELOG.md` |

## Rollback

Stop all game control and training before reinstalling. Preserve the verified installer backup and local data. To reinstall just the earlier application from this checkout without switching the development branch, create a separate worktree at the starting commit and run its installer. Disable any new profile options the older build cannot read. The installer takes a fresh backup and retains local learning data.

```sh
git worktree add --detach ../game-vision-rollback ed4a484
GV_KEEP_BACKUPS=1 ../game-vision-rollback/reinstall-game-vision.sh
```
