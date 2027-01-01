"""Reproduce controller, emergency stop, Steam, inference and rotation regressions."""

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import numpy as np
from Xlib import X

import agent
from gamesight import (autoplay, continuous, controls, coordinator, development,
                       emergency, experience, launcher, models, storage)
from gamesight.autoplay import Decision, GameplayUncertain, Run, parse
from gamesight.controls import GameWindow, Mapping, Target
from gamesight.frames import Timeline
from gamesight.learning import Outcomes
from gamesight.observe import Stop, TransientView

TERRARIA = Target(57, 2147483646, "01",
                  "/run/media/user/SSD/SteamLibrary/steamapps/common/Terraria/Terraria.bin.x86_64",
                  "Terraria.bin.x86_64 Terraria.bin.x86_64", "Terraria: Dig Peon, Dig!")
LAYOUT = Mapping.preset("WASD")


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(storage, "DATA", self.root))
        self.enterContext(patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}))
        self.config = self.root / "autonomous.json"
        self.enterContext(patch.object(launcher, "CONFIG", self.config))
        self.enterContext(patch.object(continuous, "CONFIG", self.config))
        self.login = self.root / "loginusers.vdf"
        self.enterContext(patch.object(launcher, "LOGIN", self.login))
        self.login.write_text('{"timestamp" "100" "WantsOfflineMode" "1"}')
        fixtures = {"105600": "Terraria", "284160": "BeamNG.drive", "204360": "Castle Crashers",
                    **{str(i): f"Test {i}" for i in range(10, 16)}}
        self.enterContext(patch.dict(launcher.GAMES, fixtures, clear=True))
        self.cfg = dict(authorized_games=list(launcher.GAMES), session_seconds=14400,
                        next_game=0, repeat=True, automatic_learning=True,
                        offline_only=True, launch_timeout=180)
        storage.atomic(self.config, self.cfg)
        self.stop = threading.Event()
        self.log = []

    def make_run(self, **kwargs):
        return Run(TERRARIA, LAYOUT, "play", "explore", 14400, False, self.log.append,
                   self.stop, Timeline(), **kwargs)

    def test_verified_manual_move_reaches_keyboard_before_full_planner(self):
        from gamesight.lessons import Memory
        win = Mock(held=set(), request_help=False)
        win.focused.return_value = (True, 1)
        win.frame.return_value = np.random.default_rng(5).integers(0,255,(200,300,3),np.uint8)
        win.set_keys.side_effect = lambda keys: self.stop.set()
        run = self.make_run(background=False)
        # The generic controller requires a strong local scene match.
        run.target=replace(TERRARIA,exe="/bin/fixture")
        run.seconds=3
        from gamesight.backend.lessons import features
        memory=LAYOUT.memory(run.target)
        for _ in range(5):
            memory.add(features(win.frame.return_value),"right|jump",1)
        memory.save()
        with patch.object(autoplay, "GameWindow", return_value=win), patch.object(
                autoplay, "warm", return_value=(Mock(), "test")), patch.object(
                Memory, "predict", return_value=("right|jump","hold")), patch.object(
                autoplay, "confirm_demo", return_value=True) as verify, patch.object(
                autoplay, "decide", side_effect=AssertionError("unexpected full planner")):
            run.run()
        verify.assert_not_called()
        win.set_keys.assert_called_once_with({"d", "space"})
        self.assertEqual(run.sent, 1)

    def test_learned_step_requires_current_gameplay(self):
        with patch.object(autoplay, "confirm_demo", return_value=False):
            with self.assertRaises(GameplayUncertain):
                autoplay.verified_step(None, "test", b"a", b"b", "right")

    def test_live_profile_survives_and_mouse_requires_consent(self):
        layout = replace(LAYOUT, keys=(*LAYOUT.keys[:6], "Right", "q"))
        TERRARIA.save(layout)
        clean = TERRARIA.load().playable(TERRARIA)
        self.assertEqual(set(clean.buttons), {"none", "jump"})
        self.assertEqual(TERRARIA.load(), layout)
        self.assertFalse(self.make_run().mouse)
        self.assertTrue(self.make_run(background=True).background)
        denied=Run(TERRARIA, LAYOUT, "play", "", 1, True, self.log.append, self.stop, Timeline(), background=True)
        with self.assertRaisesRegex(Stop,"window-only"), patch.object(autoplay, "GameWindow") as opened:
            denied._run()
        opened.assert_not_called()

    def test_detection_by_appid_exe_and_reject_title_spoof(self):
        with patch.object(launcher, "catalog", return_value=[("Terraria", "105600", "Terraria")]):
            self.assertTrue(launcher.matches(replace(TERRARIA, title="Loading…"), "105600"))
            self.assertTrue(launcher.matches(replace(TERRARIA, kind="CastleCrashers steam_app_204360",
                                                     exe="/bin/wine64"), "204360"))
            for appid in launcher.GAMES:
                x = replace(TERRARIA, kind="steam_app_" + appid, exe="/bin/wine64")
                self.assertTrue(launcher.matches(x, appid))
                self.assertFalse(launcher.matches(replace(x, exe="/bin/firefox"), appid))
            self.assertFalse(launcher.matches(replace(TERRARIA, exe="/bin/editor",
                                                     kind="Editor"), "105600"))
            self.assertFalse(launcher.matches(replace(TERRARIA, kind="steam_app_123"), "105600"))

    def test_offline_authorization_and_deduplication(self):
        with patch.object(launcher.subprocess, "Popen") as popen, patch.object(
                launcher, "find", return_value=TERRARIA):
            self.assertEqual(launcher.launch("105600"), TERRARIA)
            with self.assertRaises(ValueError):
                launcher.launch("9999")
            self.login.write_text('{"timestamp" "200" "WantsOfflineMode" "0"}'
                                  '{"timestamp" "100" "WantsOfflineMode" "1"}')
            with self.assertRaises(launcher.OfflineRequired):
                launcher.launch("105600")
            self.stop.set()
            with self.assertRaises(InterruptedError):
                launcher.launch("105600", self.stop)
            popen.assert_not_called()

    def test_steam_command_waits_for_stable_window(self):
        with patch.object(launcher.subprocess, "Popen") as popen, patch.object(
                launcher, "find", side_effect=[None, TERRARIA, TERRARIA]), patch.object(
                    launcher, "catalog", return_value=[("Terraria", "105600", "Terraria")]):
            control = Mock(is_set=lambda: False, wait=lambda _: False)
            self.assertEqual(launcher.launch("105600", control), TERRARIA)
            self.assertEqual(popen.call_args.args[0], ["steam", "-offline", "-applaunch", "105600"])
            self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_unsafe_and_malformed_views_never_promoted(self):
        reply = dict(evidence="Character, trees, terrain and hotbar", state="playing",
                     direction="right", button="none", duration="step")
        for change in [dict(state="uncertain"), dict(state="menu"), dict(state="other"),
                       dict(evidence="player loading"), dict(evidence="multiplayer lobby"),
                       dict(evidence="paused character"), dict(extra="click")]:
            with self.assertRaises(GameplayUncertain):
                parse(json.dumps(reply | change), LAYOUT, False)
        self.assertEqual(parse(json.dumps(reply), LAYOUT, False).direction, "right")

    def test_blank_menu_and_unrecognized_generic_never_use_model_permission(self):
        run=self.make_run()
        run.target=replace(TERRARIA,exe="/bin/fixture")
        run.seconds=2
        win=Mock(held=set(),pressed=False,request_help=False)
        win.set_keys.side_effect=lambda keys: setattr(win,"held",set(keys))
        win.release.side_effect=lambda: win.held.clear()
        image=np.full((200,300,3),120,np.uint8)
        storage.atomic(run.target.settings.with_suffix(".realtime.json"),dict(
            colors={"player":[200,40,41],"hud":[10,150,199],"menu":[90,90,200]},route="right"))
        def frame():
            n=win.frame.call_count
            if n==1:
                raise TransientView("blank")
            sample=image.copy()
            if n>=6:
                sample[80:95,80:95]=[200,40,41]
                sample[10:25,20:35]=[10,150,199]
            if 6<=n<10 or n>=22:
                sample[60:80,230:250]=[90,90,200]
            if n==32:
                self.stop.set()
            return sample
        win.frame.side_effect=frame
        with patch.object(autoplay,"GameWindow",return_value=win), patch.object(
                autoplay, "warm") as warm, patch.object(
                autoplay, "decide",return_value=Decision("world","left","none","tap")) as ai:
            run.run()
        warm.assert_not_called()
        ai.assert_not_called()
        self.assertEqual([c.args[0] for c in win.set_keys.call_args_list],[{"d"}])
        self.assertFalse(win.held)
        self.assertEqual(run.outcomes.changes,0)
        with closing(sqlite3.connect(self.root/"rewards.db")) as db:
            self.assertEqual(db.execute("SELECT action,reward FROM rewards").fetchall(),[])

    def test_f8_during_wait_stops_and_releases(self):
        run = self.make_run()
        win = Mock(held=set())
        win.check.side_effect = Stop("Manual control restored by F8.")
        with patch.object(autoplay, "GameWindow", return_value=win):
            run.run()
        self.assertTrue(self.stop.is_set())
        win.close.assert_called_once()
        win.set_keys.assert_not_called()

    def test_f8_tap_during_launch(self):
        d = Mock()
        d.keysym_to_keycode.return_value = 74
        d.query_keymap.return_value = bytes(32)
        events = []
        d.pending_events.side_effect = lambda: len(events)
        d.next_event.side_effect = events.pop
        with patch.object(emergency.display, "Display", return_value=d):
            with emergency.monitor(self.stop, self.log.append):
                events.append(NS(type=X.KeyPress, detail=74))
                self.assertTrue(self.stop.wait(1))
        d.close.assert_called_once()

    def test_monitor_failure_blocks_start(self):
        with patch.object(emergency.display, "Display", side_effect=OSError("display down")):
            with self.assertRaises(Stop), emergency.monitor(self.stop, self.log.append):
                self.fail("Should never start")
        self.assertTrue(self.stop.is_set())

    def test_background_events_are_addressed_and_released(self):
        win = GameWindow.__new__(GameWindow)
        win.d = Mock()
        win.d.screen.return_value.root = 123
        win.d.query_keymap.return_value = bytes(32)
        win.d.get_input_focus.return_value.focus = 0
        win.client = Mock(id=TERRARIA.xid)
        win.client.get_full_property.return_value = None
        win.client.__window__ = lambda *_: TERRARIA.xid
        win.codes = {"F8": 74, "d": 40}
        win.help_code = 0
        win.selected = TERRARIA
        win.held, win.permitted = set(), {frozenset(["d"])}
        win.background, win.direct, win.read_only = True, False, False
        with patch.object(controls, "inspect_window", return_value=TERRARIA), patch.object(
                controls.xtest, "fake_input") as global_input:
            win.set_keys({"d"})
            win.release()
            global_input.assert_not_called()
            messages = win.client.send_event.call_args_list
            self.assertEqual([call.args[0].type for call in messages], [X.KeyPress, X.KeyRelease])
            self.assertTrue(all(not call.kwargs["propagate"] for call in messages))
            self.assertFalse(win.held)
        with patch.object(controls, "inspect_window", return_value=replace(TERRARIA, birth="2")):
            with self.assertRaises(Stop):
                win.set_keys({"d"})

    def test_simulated_four_hour_rotation_with_real_run_deadlines(self):
        clock = NS(now=10.0)
        visits = []
        clock.monotonic = lambda: clock.now

        def advance(session, *args):
            for seconds in (0, 1, 3600, 7200, 10800, 14399):
                clock.now = session.end - 14400 + seconds
                session.guard()
            self.assertEqual(session.seconds, 14400)
            visits.append(session.game)
            clock.now += 1
            session.guard()
            self.fail("Did not stop at the four-hour deadline.")

        win = Mock(held=set())
        with patch.object(autoplay, "time", clock), patch.object(
                autoplay, "warm", return_value=(None, "test")), patch.object(
                autoplay, "GameWindow", return_value=win), patch.object(
                continuous, "launch", return_value=TERRARIA), patch.object(
                Run, "drive", advance), patch.object(
                continuous, "tell", side_effect=self.log.append), patch.object(
                self.stop, "wait", side_effect=lambda _: len(visits) == 9):
            continuous.rotate(self.stop)
        self.assertEqual(visits, list(launcher.GAMES.values()))
        self.assertEqual(launcher.configuration()["next_game"], 0)
        self.assertEqual(clock.now, 10 + 9 * 14400)
        self.assertEqual(self.log.count("Session complete."), 9)

    def test_failure_skips_then_f8_prevents_next_launch(self):
        visits = []

        def attempt(appid, cfg, stop):
            visits.append(appid)
            if len(visits) == 1:
                raise TimeoutError("loading")
            stop.set()

        with patch.object(continuous, "train", attempt), patch.object(
                self.stop, "wait", return_value=False):
            continuous.rotate(self.stop)
        self.assertEqual(visits, ["105600", "284160"])
        self.assertEqual(launcher.configuration()["next_game"], 1)

    def test_f8_cancels_analysis(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(continuous.subprocess, "Popen", return_value=child), patch.object(
                self.stop, "wait", return_value=True):
            self.assertFalse(continuous.analyze(self.root / "game.outcomes.json", self.stop))
        child.terminate.assert_called_once()
        child.wait.assert_called_once()

    def test_configuration_enforces_duration_and_authorization(self):
        for change in [dict(authorized_games=["999"]), dict(authorized_games=[]),
                       dict(authorized_games=["105600"]*2), dict(session_seconds=14401),
                       dict(offline_only=False), dict(session_seconds=True)]:
            storage.atomic(self.config, self.cfg | change)
            with self.assertRaises((ValueError, launcher.OfflineRequired)):
                launcher.configuration()

    def test_cli_four_hours(self):
        with patch.object(agent, "windows", return_value=[TERRARIA]), patch.object(
                agent, "monitor", return_value=autoplay.nullcontext()), patch.object(
                agent, "Run") as run:
            agent.main(["--play", "--window", "57", "--seconds", "14400",
                        "--no-tips", "--background"])
            self.assertEqual(run.call_args.args[4], 14400)
            self.assertTrue(run.call_args.kwargs["background"])

    def test_ollama_local_only_and_alias_fallback(self):
        ai = Mock()
        ai.list.return_value.models = [NS(model="gpt-oss:20b")]
        with patch.object(models, "config", return_value={"models": {"developer": "missing"}}), patch.object(
                models.httpx, "post") as post:
            post.return_value.json.return_value = {}
            self.assertEqual(models.select(ai, "developer"), "gpt-oss:20b")
            self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11434/api/show")
            self.assertFalse(post.call_args.kwargs["trust_env"])
            post.return_value.json.return_value = {"remote_host": "cloud"}
            with self.assertRaises(RuntimeError):
                models.select(ai, "developer")

    def test_development_cli_local_and_read_only(self):
        with patch.object(development, "client"), patch.object(
                development, "select", side_effect=["gpt-oss:20b", "qwen3:8b"]), patch.object(
                development, "run_agent", return_value="findings") as call, patch.object(
                development.subprocess, "run"):
            development.main()
            codex, claude = [c.args for c in call.call_args_list]
            self.assertIn("read-only", codex[1])
            self.assertIn("gpt-oss:20b", codex[1])
            self.assertIn("http://127.0.0.1:11434/v1", " ".join(codex[1]))
            self.assertEqual(claude[3]["ANTHROPIC_BASE_URL"], models.HOST)
            self.assertIn("Read", claude[1])
            self.assertIn("qwen3:8b", claude[1])

    def test_deepseek_memory_roundtrip(self):
        mem = LAYOUT.memory(TERRARIA)
        scores = Outcomes(mem, "goal")
        for i in range(400):
            scores.record(str(i), "right|jump", "progress")
        scores.record("0", "right|jump", "progress")
        scores.save()
        self.assertEqual(len(Outcomes(mem, "goal").rows), 400)
        root = self.root / "agents"
        with patch.object(experience, "GAMES", mem.path.parent), patch.object(
                experience, "ROOT", root), patch.object(coordinator, "ROOT", root), patch.object(
                coordinator, "client") as ai, patch.object(
                coordinator, "select", return_value="deepseek-r1:8b"):
            ai.return_value.chat.return_value.message.content = "Time the jump."
            experience.analyze(scores.path)
            self.assertEqual(ai.return_value.chat.call_args.kwargs["model"], "deepseek-r1:8b")
        path = next((root / "memory/games").glob("*.json"))
        self.assertEqual(json.loads(path.read_text())["game"], scores.path.name)
        self.assertEqual(json.loads(path.read_text())["strategy"], "Time the jump.")
        self.assertTrue((root / "memory/history.jsonl").exists())

    def test_motion_evidence_and_stationary_control(self):
        from gamesight.tracking import response
        noise = np.random.default_rng(19).integers(0, 255, (63, 112), np.uint8)
        scene = NS(gray=noise)
        still = NS(gray=noise.copy())
        still.gray[4:17] = 0  # animated HUD with stationary terrain
        moved = NS(gray=np.roll(noise, -4, axis=1))
        self.assertEqual(response(scene, moved, "right", scrolling=True), "terrain")
        self.assertEqual(response(scene, moved, "left", scrolling=True), "no match")
        self.assertEqual(response(scene, still, "right", scrolling=True), "no match")
        self.assertIsNone(response(scene, moved, "right"))

    def test_active_controller_four_hour_virtual_clock(self):
        # Drive the real input worker directly with virtual frame timestamps.
        from gamesight import motion, realtime
        from gamesight.profiles import View
        from gamesight.reflex import Intent
        target = replace(TERRARIA, exe="/bin/fixture", kind="Fixture")
        run = Run(target, LAYOUT, "play", "explore", 14400, False, self.log.append,
                  self.stop, Timeline(5))
        clock = NS(now=100.0)
        clock.monotonic = lambda: clock.now
        run.end = clock.now + 14400

        class Window:
            def __init__(self):
                self.held = set()
                self.request_help = False
                self.releases = 0
                self.elapsed = []

            def check(self):
                return True

            def set_keys(self, keys):
                if self.held:
                    raise AssertionError("Keys still held at next decision")
                self.held = keys
                self.started = clock.now

            def release(self):
                self.held.clear()
                self.releases += 1
                self.elapsed.append(clock.now - self.started)

        run.win = Window()
        image = np.full((160, 240, 3), 111, np.uint8)
        run.win.frame = lambda: image
        decision = Decision("world", "right", "none", "hold")

        run.history=motion.History()
        memory=LAYOUT.memory(target)
        run.outcomes=Outcomes(memory,"session")
        pipeline=realtime.Pipeline(run,None,memory,"test")
        intent=Intent(decision,"Route",30,"open")
        with patch.object(autoplay,"time",clock),patch.object(realtime,"time",clock):
            with self.assertRaisesRegex(Stop,"Session complete"):
                while True:
                    run.guard()
                    run.timeline.image(image,started=clock.now)
                    v=pipeline.latest=View(run.timeline.latest(),"test",active=True)
                    pipeline.execute(v,0,intent,0)
                    pipeline.sent.get_nowait()
                    clock.now=run.held_until
                    run.guard()
                    pipeline.release()
                    clock.now+=2.35
        self.assertGreaterEqual(run.sent, 4799)
        self.assertEqual(run.win.releases, run.sent)
        self.assertTrue(all(abs(elapsed - 0.56) < 0.001 for elapsed in run.win.elapsed))
        self.assertLessEqual(len(run.timeline.snapshot()), 5)
        self.assertEqual(run.outcomes.changes, 0)
        self.assertEqual(run.marker_moves, 0)
        self.assertEqual(run.terrain_shifts, 0)

    def test_background_composite_pixmap_freed_after_read(self):
        win = GameWindow.__new__(GameWindow)
        win.background, win.d, win.win = True, Mock(), Mock()
        pixmap = win.win.composite_name_window_pixmap.return_value
        size = NS(width=800, height=450, border_width=1)
        self.assertEqual(win.read_pixels(size), pixmap.get_image.return_value)
        pixmap.free.assert_called_once()
        win.win.get_image.assert_not_called()

    def test_capture_worker_does_not_drive_sdl_or_draw(self):
        from verify_gameplay import SDLFixture
        with closing(SDLFixture()) as game:
            expected = game.frame()
            frames = []
            with patch.object(game, "check", wraps=game.check) as pump:
                reader = threading.Thread(target=lambda: frames.append(game.frame()))
                reader.start()
                reader.join(timeout=2)
                self.assertFalse(reader.is_alive())
                pump.assert_not_called()
            np.testing.assert_array_equal(frames[0], expected)

    def test_beacon_controller_reaches_goal_using_pixels(self):
        # A local profile and pixels are sufficient. No scripted model response.
        from verify_gameplay import SDLFixture, position
        with closing(SDLFixture()) as game:
            game.request_help = False
            initial = position(game.frame())
            run = Run(game.target, LAYOUT, "play", "Collect a beacon", 8,
                      False, self.log.append, self.stop, Timeline())
            run.win = game
            run.end = time.monotonic() + 8

            storage.atomic(game.target.settings.with_suffix(".realtime.json"),dict(
                kind="generic",navigation="four_way",
                colors=dict(player=[255,137,39],resource=[32,189,255])))
            original=game.check
            def check():
                ok=original()
                if game.game.count:
                    self.stop.set()
                return ok
            try:
                with patch.object(game,"check",check), patch.object(autoplay, "decide") as model:
                    with self.assertRaisesRegex(Stop, "Stopped"):
                        run.drive(None, LAYOUT.memory(game.target))
                    model.assert_not_called()
                final = position(game.frame())
                self.assertEqual(game.game.count, 1)
                self.assertGreater(final[0] - initial[0], 420)
                self.assertGreaterEqual(run.marker_moves, 3)
                self.assertFalse(game.held)
                print(f"Headless Beacon Run · blue player {initial} to {final} · "
                      f"beacons {game.game.count} · matching marker shifts {run.marker_moves}")
            finally:
                run.rewards.db.close()

    def test_window_replacement_requires_same_process_and_two_observations(self):
        other = replace(TERRARIA, xid=12, birth="other")
        restored = replace(TERRARIA, xid=42, title="Terraria: Another caption")
        with patch.object(continuous, "find", side_effect=[
            None, other, other, restored, restored
        ]) as find, patch.object(self.stop, "wait", return_value=False):
            got = continuous.replacement("105600", TERRARIA, self.stop, time.monotonic() + 5)
        self.assertEqual(got, restored)
        self.assertEqual(find.call_count, 5)
