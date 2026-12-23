"""Timer, selection and browser guard tests with no desktop or network access."""

import io
import tkinter as tk
import unittest
from contextlib import nullcontext, redirect_stderr
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

import agent
from gamesight import controls, launcher, tips, ui
from gamesight.controls import GameWindow, Target
from gamesight.frames import Timeline
from gamesight.observe import Stop
from gamesight.picker import matching_windows


BROWSER = Target(0x11, 22, "birth", "/opt/brave/brave", "BrowserApp", "Offline Race")
NATIVE = Target(0x12, 23, "birth", "/games/runner", "Runner", "Running Game")


class TimerTests(unittest.TestCase):
    def test_all_240_minutes_and_presets(self):
        for n in range(1, 241):
            self.assertEqual(ui.play_seconds(str(n)), n * 60)
            self.assertEqual(ui.play_seconds(f"{n} min"), n * 60)
        self.assertEqual(ui.play_seconds("30 sec"), 30)
        self.assertEqual(ui.play_seconds(" 37 Minutes "), 2220)
        self.assertEqual(ui.clock_text(14400), "04:00:00")
        self.assertEqual(ui.clock_text(60.05), "00:01:01")
        self.assertEqual(ui.clock_text(-1), "00:00:00")

    def test_bad_values_do_not_start_worker(self):
        app = ui.Dashboard.__new__(ui.Dashboard)
        app.selected = BROWSER
        app.worker = None
        app.timer_entry = Mock()
        app.tell = Mock()
        app.length = Mock()
        for invalid in ("0", "-1", "1.5", "241", "99999", "15 seconds", "", "zero"):
            app.length.get.return_value = invalid
            with self.assertRaises(ValueError):
                ui.play_seconds(invalid)
            app.start("autoplay")
            self.assertIsNone(app.worker)
        self.assertEqual(app.timer_entry.focus_set.call_count, 8)

    def test_tcl_timer_updates_from_actual_deadline(self):
        interp = tk.Tcl()
        app = ui.Dashboard.__new__(ui.Dashboard)
        app.length = tk.StringVar(interp)
        app.clock = tk.StringVar(interp)
        app.timeline = Timeline()
        app.length.trace_add("write", app.update_clock)
        app.length.set("237")
        self.assertEqual(app.clock.get(), "03:57:00")
        app.timeline.deadline = 14500
        with patch.object(ui.time, "monotonic", side_effect=[100, 101, 14500]):
            for expected in ("04:00:00", "03:59:59", "00:00:00"):
                app.update_clock()
                self.assertEqual(app.clock.get(), expected)

    def test_cli_window_and_minutes(self):
        with patch.object(agent, "windows", return_value=[NATIVE, BROWSER]), patch.object(
                agent, "monitor", return_value=nullcontext()), patch.object(agent, "Run") as run:
            for mode, minutes in (("--play", "240"), ("--preview", "73")):
                agent.main([mode, "--window", "0x11", "--minutes", minutes])
                self.assertEqual(run.call_args.args[0], BROWSER)
                self.assertEqual(run.call_args.args[4], int(minutes) * 60)
            for bad in (["--play", "--minutes", "241"], ["--play", "--minutes", "0"],
                        ["--play", "--minutes", "10", "--seconds", "60"],
                        ["--continuous", "--minutes", "60"]):
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    agent.main(bad)
            self.assertEqual(run.call_count, 2)


class SelectionTests(unittest.TestCase):
    def test_filter_duplicate_windows_search_and_browser_detection(self):
        other = replace(BROWSER, xid=0x13)
        targets = [NATIVE, other, BROWSER]
        self.assertEqual(matching_windows(targets, browsers_only=True), [BROWSER, other])
        self.assertEqual(matching_windows(targets, "RaCE"), [BROWSER, other])
        self.assertEqual(matching_windows(targets, "0x13"), [other])
        self.assertEqual(matching_windows(targets, "runner"), [NATIVE])
        self.assertFalse(matching_windows(targets, "running", True))
        for kind in ("Google-chrome", "Chromium", "Brave-browser", "Navigator firefox",
                     "microsoft-edge", "Vivaldi-stable", "Opera", "LibreWolf"):
            self.assertTrue(replace(NATIVE, kind=kind).browser)
        self.assertFalse(replace(NATIVE, kind="Knowledge", title="Firefox").browser)

    def test_browser_pages_do_not_share_data_or_steam_launch(self):
        new = replace(BROWSER, title="Different Game")
        self.assertNotEqual(BROWSER.slug, new.slug)
        self.assertFalse(BROWSER.same_selection(new))
        self.assertTrue(BROWSER.same(new))
        self.assertTrue(NATIVE.same_selection(replace(NATIVE, title="Score 100")))
        self.assertFalse(launcher.matches(replace(BROWSER, kind="steam_app_105600"), "105600"))
        with patch.object(tips, "catalog", side_effect=AssertionError("Steam consulted")):
            self.assertEqual(tips.game_name(BROWSER), "")

    def test_different_tab_stops_both_input_paths(self):
        win = GameWindow.__new__(GameWindow)
        win.selected = BROWSER
        win.client = Mock(id=BROWSER.xid)
        win.d = Mock()
        win.d.get_input_focus.return_value.focus = win.client
        win.held = set()
        win.read_only = False
        win.permitted = {frozenset(["a"])}
        win.direct = False
        with patch.object(controls, "inspect_window", return_value=replace(BROWSER, title="Mail")), \
             patch.object(controls.xtest, "fake_input") as fake:
            for background in (False, True):
                win.background = background
                with self.assertRaisesRegex(Stop, "Browser title changed"):
                    win.set_keys({"a"})
            win.client.send_event.assert_not_called()
            fake.assert_not_called()

    def test_refresh_clears_changed_browser_selection(self):
        app = ui.Dashboard.__new__(ui.Dashboard)
        app.page = SimpleNamespace(get=lambda: "Play")
        app.game_name = Mock()
        app.objective = Mock()
        app.video = Mock()
        app.guide_names = {}
        app.allow_mouse, app.background = Mock(), Mock()
        app.tell, app.describe = Mock(), Mock()
        app.selected = BROWSER
        with patch.object(ui, "windows", return_value=[replace(BROWSER, title="Another page")]):
            app.refresh_windows()
        self.assertIsNone(app.selected)
        app.allow_mouse.set.assert_called_once_with(False)
        app.video.set.assert_called_once_with("")
        app.background.set.assert_called_once_with(False)
