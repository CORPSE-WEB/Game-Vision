"""Task ownership, aggregate-only metrics, backups and failure handling."""

from pathlib import Path
import os
import sys
import threading
import tempfile
import time
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from gamesight import coach, insights, jobs, models, preferences, storage, updates
from gamesight.frames import Timeline
from gamesight.performance import Monitor, Timing
from gamesight.runtime_lock import activity_lock, Busy
from verify_install import verify


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp)
        self.enterContext(patch.object(storage, "DATA", self.root / "data"))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=tmp))
        self.enterContext(
            patch.multiple(
                updates,
                AGENT=self.root / "agent",
                BACKUPS=self.root / "backups",
                LAUNCHER=self.root / "applications/desktop",
            )
        )
        self.enterContext(patch.object(models, "ROOT", self.root / "models"))
        self.jobs = jobs.Manager()
        self.jobs.reserve_mb = 0
        self.addCleanup(self.jobs.cancel_all)

    def test_independent_cancellation_drain_and_owner_thread(self):
        calls = []
        callback = lambda j, v: calls.append((j.state, threading.get_ident()))
        agent = self.jobs.start(
            "team", "AI team", ["model"], lambda j: j.stop.wait(5), callback
        )
        with self.assertRaises(jobs.Busy):
            self.jobs.start("other", "Model", ["model"], lambda _: None)
        with self.assertRaises(jobs.Busy):
            self.jobs.start("team", "Same", [], lambda _: None)
        game = self.jobs.start(
            "session",
            "Play",
            ["game"],
            lambda j: j.stop.wait(5),
            callback,
            pausable=True,
        )
        self.assertTrue(self.jobs.conflict("restore", {"install"}))
        self.assertTrue(self.jobs.conflict("train", {"train"}))
        game.pause()
        self.assertTrue(game.paused.is_set())
        game.pause()
        self.assertFalse(game.paused.is_set())
        agent.cancel()
        agent.thread.join(1)
        self.assertFalse(calls)
        self.jobs.drain(self.fail)
        self.assertEqual(calls, [("Cancelled", threading.get_ident())])
        self.assertFalse(game.stop.is_set())
        self.assertTrue(self.jobs.conflict("other", {"model"}))
        game.report("Evaluating 45%")
        self.assertAlmostEqual(game.progress, 0.45)
        game.cancel()
        game.thread.join(1)
        self.jobs.drain(self.fail)
        self.assertFalse(self.jobs.running)

    def test_failure_and_resource_limit(self):
        errors = []
        job = self.jobs.start("bad", "Model", ["model"], lambda j: 1 / 0)
        job.thread.join(1)
        self.jobs.drain(errors.append)
        self.assertIn("ZeroDivisionError", errors[0])
        self.jobs.reserve_mb = 10**12
        job = self.jobs.start("bad", "Model", ["model"], lambda j: None)
        job.thread.join(1)
        self.jobs.drain(errors.append)
        self.assertIn("reserve", job.message)
        self.jobs.closing = True
        self.assertTrue(self.jobs.conflict("bad", []))

    def test_child_stop_paused_group(self):
        def run(j):
            jobs.child(
                j,
                [
                    sys.executable,
                    "-u",
                    "-c",
                    "import time;print('ready');time.sleep(9)",
                ],
                self.root,
                lambda _: None,
            )

        job = self.jobs.start("process", "Training", ["train"], run, pausable=True)
        until = time.monotonic() + 4
        while not job.message and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual(job.message, "ready")
        job.pause()
        time.sleep(0.11)
        job.cancel()
        job.thread.join(5)
        self.assertFalse(job.thread.is_alive())
        self.assertEqual(job.state, "Cancelled")

    def test_preferences_reject_code_unknown_fields_and_bad_types(self):
        config = preferences.load() | dict(
            fps=30, geometry="1000x720+15+8", collapsed=True
        )
        preferences.save(config)
        self.assertEqual(preferences.load(), config)
        for entry in (
            {"workers": True},
            {"opacity": 150},
            {"overlays": ["bad"]},
            {"split": 0.99},
            {"geometry": "1x1"},
            {"command": "anything"},
            {"key": "Return"},
        ):
            with self.assertRaises(ValueError):
                preferences.save(entry)
        (storage.DATA / "desktop.json").write_text("no json")
        self.assertEqual(preferences.load(), preferences.DEFAULTS)

    def test_preserve_data_on_failed_update(self):
        app = updates.AGENT
        app.mkdir()
        (app / "game_vision.py").write_text("original")
        updates.LAUNCHER.parent.mkdir()
        updates.LAUNCHER.write_text("shortcut")
        storage.atomic(storage.DATA / "game.json", {"reward": 8})

        def apply():
            (app / "game_vision.py").write_text("failed")
            (app / "gamesight").mkdir()
            (app / "gamesight" / "extra.py").write_text("# Managed by Game Vision")
            updates.LAUNCHER.write_text("damaged")
            storage.atomic(storage.DATA / "game.json", {"reward": 1})

        with self.assertRaisesRegex(ValueError, "changed learning data"):
            updates.transaction(apply, lambda: None)
        self.assertEqual((app / "game_vision.py").read_text(), "original")
        self.assertFalse((app / "gamesight" / "extra.py").exists())
        self.assertEqual(updates.LAUNCHER.read_text(), "shortcut")
        self.assertEqual(insights.read(storage.DATA / "game.json", {}), {"reward": 8})
        snapshot = updates.local_backup(None)
        storage.atomic(storage.DATA / "game.json", {"reward": 9})
        self.assertTrue(updates.recover(None, snapshot).is_dir())
        self.assertEqual(insights.read(storage.DATA / "game.json", {}), {"reward": 8})
        (snapshot / "data" / "game.json").write_text("modified")
        with self.assertRaises(ValueError):
            updates.restore(snapshot)
        with self.assertRaises(ValueError):
            updates.restore(self.root)
        with activity_lock(), self.assertRaises(Busy):
            updates.install(None, {})
        (storage.DATA / "link").symlink_to(self.root)
        with self.assertRaises(ValueError):
            updates.backup()

    def test_update_refuses_unsigned_changed_or_untrusted_tags(self):
        job = jobs.Job("install", "install", frozenset(["install"]))
        data = {
            "sha": "1" * 40,
            "commit": {
                "verification": {"verified": False},
                "message": "Never run this content",
            },
        }
        with patch.object(updates, "api", return_value=data):
            result = updates.check("development")
            self.assertFalse(result["verified"])
            with self.assertRaises(ValueError):
                updates.install(job, result)
        with (
            patch.object(updates, "api", return_value={"tag_name": "../../x"}),
            self.assertRaises(ValueError),
        ):
            updates.check("stable")
        with patch.object(
            updates, "api", side_effect=[{"tag_name": "v1.2.3", "body": "note"}, data]
        ):
            self.assertEqual(updates.check("stable")["notes"], "note")
        with (
            patch.object(
                updates,
                "check",
                return_value=result | {"sha": "0" * 40, "verified": True},
            ),
            self.assertRaises(ValueError),
        ):
            updates.install(job, result)
        with self.assertRaises(ValueError):
            updates.check("remote")
        with patch("gamesight.updates.httpx.get") as get:
            get.return_value.json.return_value = data
            self.assertEqual(updates.api("commits/HEAD"), data)
            self.assertFalse(get.call_args.kwargs["follow_redirects"])

    def test_installed_comparison(self):
        app = updates.AGENT
        app.mkdir()
        src = self.root / "agent.py"
        src.write_text("hello")
        target = app / "game_vision.py"
        target.write_text("# Managed by Game Vision\nhello")
        link = self.root / "launcher"
        link.write_text(f'Exec="{app}/venv/bin/python" "{target}"')
        self.assertEqual(verify(self.root, app, link), 1)
        target.write_text("modified")
        with self.assertRaises(RuntimeError):
            verify(self.root, app, link)

    def test_hardware_and_model_validation(self):
        with (
            patch.dict(os.environ, GV_NO_LANGUAGE_MODELS="1"),
            patch.object(insights.shutil, "which", return_value=None),
        ):
            self.assertFalse(insights.hardware()["available"])
        with (
            patch.object(
                insights,
                "hardware",
                return_value=dict(available=["valid"], loaded={"valid": (1, 1)}),
            ),
            patch.object(models, "supports", return_value=True),
        ):
            with self.assertRaises(ValueError):
                insights.configure_model("vision", "not-installed")
            insights.configure_model("strategy", "valid")
            self.assertEqual(models.config()["models"]["strategy"], "valid")
            with patch.object(insights.httpx, "post") as post:
                insights.unload("valid")
                self.assertEqual(post.call_args.kwargs["json"]["keep_alive"], 0)
            with self.assertRaises(ValueError):
                insights.unload("missing")

    def test_import_game_profile_preserves_existing_calibration(self):
        from gamesight.controls import Mapping, Target

        target = Target(1, 2, "3", "free-game", "Game", "Learning")
        layout = Mapping.preset("WASD")
        src = Path("examples/room.realtime.json")
        dest = target.settings.with_suffix(".realtime.json")
        self.assertEqual(insights.import_profile(src, target, layout), "egocentric")
        self.assertEqual(dest.read_bytes(), src.read_bytes())
        with self.assertRaisesRegex(ValueError, "preserved"):
            insights.import_profile(
                Path("examples/racing.realtime.json"), target, layout
            )
        self.assertEqual(dest.read_bytes(), src.read_bytes())
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)

    def test_timing_and_outcome_queries(self):
        t = Timeline()
        t.timing = Timing()
        now = time.monotonic()
        t.timing.add("Camera", now - 0.03, 0.002, now - 0.01, True)
        report, m = insights.measure(Monitor(), t, "Watching", True)
        self.assertGreaterEqual(m["reaction_ms"], 30)
        self.assertNotIn("decisions_hz", m)
        self.assertIn("Software reaction", report)
        insights.session_sample(NS(elapsed=5), t.timing)
        (sample,) = insights.read(storage.DATA / "session-performance.json", [])
        self.assertIsNone(sample["rate"])
        self.assertGreaterEqual(sample["reaction"], 30)
        self.assertNotIn("Camera", str(sample))
        self.assertFalse(insights.outcomes())
        session = coach.Coach("test", "travel", "controls")
        db = session.db
        db.execute(
            "INSERT INTO actions (session,step,origin,action) VALUES(?,?,?,?)",
            (session.id, 1, "GRU", "right"),
        )
        db.execute(
            "INSERT INTO actions (session,step,origin,action) VALUES(?,?,?,?)",
            (session.id, 2, "Route", "left"),
        )
        db.execute(
            "INSERT INTO transitions VALUES(?,?,?,?,?,?,?,?)",
            (session.id, 1, now, "a", "b", 10, "explore", "marker"),
        )
        session.save(
            NS(
                sent=2,
                reward_total=10,
                timeline=t,
                timing=t.timing,
                trial=NS(version="sample"),
            ),
            "Done",
        )
        result = insights.outcomes("test")
        self.assertEqual((result[0]["successes"], result[0]["unknown"]), (1, 1))
        self.assertEqual(
            insights.outcomes("test", "GRU", checkpoint="sam")[0]["unknown"], 0
        )
        self.assertFalse(insights.outcomes(origin="Other"))
        self.assertFalse(insights.outcomes(checkpoint="future"))
        with patch.object(insights.tips, "catalog", return_value=[("Game", "1", "G")]):
            insights.save_game("Manual", dict(custom=True, play=7))
            titles = insights.save_game("Manual", dict(play=4))
            self.assertIn("Game", titles)
            self.assertEqual(titles["Manual"]["play"], 11)
