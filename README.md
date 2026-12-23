# Game Vision

Launch Game Vision from Applications or run ./agent.py in this folder. Reopen the application after upgrades. Use ./reinstall-game-vision.sh with the existing ~/local-ai-agent/venv to back up the desktop installation and learning data, run tests and install.

## Select and research

1. Open the desired game on the intended account. For online games choose a mode where automated play is permitted. The controller uses the current window and does not change Steam accounts, log in, join matches or bypass anti-cheat.
2. In Play, choose Select window. A recognized Steam game starts research on first selection. Guide has a switch for this. For other windows, including browsers, enter the public title on Guide and choose Research. Keep browser games in a dedicated window. A title change stops browser control.
3. Research sends public game identifiers and search terms to Steam, Wikipedia and YouTube. It uses yt-dlp, local Ollama and the configured vision model. A YouTube video ID overrides automatic expert selection. Recommendations rely on titles, descriptions, available English captions and sampled preview frames. A title cannot verify professional status. Review the source links in Guide, especially for sequels or custom keybinds. Search again to refresh saved notes.
4. Use Review suggested keys to check and save the mapping. Use suggested goal copies the objective into Play. Correct any errors in Edit keys and Goal. The controller supports four directions, four actions and optional mouse controls. Notes about progression and tactics inform Preview and Play. This is inference with saved context, without model weight updates.
5. Choose 1 hour, 2 hours, 4 hours, a shorter preset or type 1–240 minutes. Preview sends no inputs. Start Play in a playable scene and focus the selected window. F8 or Stop ends a run. Verify F8 before relying on it. Background keys require game support. Keep mouse control in the foreground. Native Wayland-only windows, some input systems and some game genres are unsupported.

## Team

Chat shares recent conversation across the six local roles for the selected game while the app is open. Auto asks the coordinator to route your question. All agents requests sequential replies and asks the coordinator to select one. You can pick a single specialist. Responses are advisory and the ranking can be wrong. Chat runs between sessions. Local Ollama tasks and answers are logged under ~/.local/share/game-vision/agents/memory. Research is stored under ~/.local/share/game-vision/guides. Keep credentials out of chat.

Teach records demonstrations. Predict tests lessons without sending keys. Tips and F7 request local advice. Screen uses OBS for observation. The separate continuous Steam rotation in Agents still requires Offline Mode and the authorized list in ~/.local/share/game-vision/agents/autonomous.json.


## Development and monitoring

Open Performance in the header during a session for Linux CPU, memory, AMD GPU, capture throughput and recent local inference timings. Screen → Share Wayland window opens a one-window desktop portal for observation with the local vision model. Use Stop to close sharing. Game input requires a verified X11 or XWayland window.

Run ./verify.sh for the unit suite and Xvfb dashboard check. The reinstall script checks the existing data, runs verification and creates a local Git bundle before installation. If GitHub CLI is authenticated as CORPSE-WEB, it also tries a private source push. Use git bundle verify on a bundle and git clone <bundle> <new-directory> to recover the source in a fresh directory. Keep bundles and application data private.
