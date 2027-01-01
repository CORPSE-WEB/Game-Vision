"""Safety, timing, visual rules and outcome replay without desktop access."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from gamesight import autoplay, motion, storage
from gamesight.backend.vision import Decision
from gamesight.controls import Mapping, Target
from gamesight.frames import Timeline
from gamesight.observe import Stop
from gamesight.profiles import Detector, Profile, View
from gamesight.terraria_profile import surface
from gamesight.realtime import Pipeline, Strategy
from gamesight.reflex import Applied, Controller, Intent, Replay, outcome
from verify_latency import COLORS, World, exercise


class ReflexTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(storage, "DATA", Path(tmp)))
        self.target = Target(1, 2, "3", "fixture", "fixture", "fixture")
        self.layout = Mapping.preset("WASD")
        self.memory = self.layout.memory(self.target)
        self.r = autoplay.Run(
            self.target,
            self.layout,
            "play",
            "go right",
            3,
            True,
            lambda _: None,
            threading.Event(),
            Timeline(),
        )
        self.r.history = motion.History()
        self.r.win = Mock(held=set(), pressed=False)
        self.r.win.set_keys.side_effect = lambda keys: setattr(self.r.win, "held", keys)
        self.r.win.release.side_effect = lambda: self.r.win.held.clear()
        self.rules = Profile("platform", "right", transfer="test_platform")
        self.db = Replay(self.memory, self.target.slug, self.r.goal, self.rules)
        self.ctrl = Controller(self.r, self.rules, self.db)
        self.t = time.monotonic()
        self.frame = self.r.timeline.push(
            self.t, b"", np.full((63, 112), 120, np.uint8)
        )
        self.v = View(self.frame, "s", True, player=(50, 50), resource=(80, 50))
        self.a = Applied(1, self.ctrl.plan(self.v), self.v, self.t)

    def after(self, dt, **changes):
        return replace(
            self.v, frame=replace(self.frame, index=2, start=self.t + dt), **changes
        )

    def test_profile_validation(self):
        path = self.target.settings.with_suffix(".realtime.json")
        for data in (
            {"kind": "platform"},
            {"route": "Tab"},
            {"rewards": {"death": 5}},
            {"colors": {"player": [300, 2, 4]}},
        ):
            storage.atomic(path, data)
            with self.assertRaises(Stop):
                Profile.load(self.target)
        storage.atomic(path, dict(route="up", rewards={"progress": 7}, strategy=False))
        self.assertEqual(Profile.load(self.target).rewards["progress"], 7)
        self.assertFalse(Profile.load(self.target).strategy)

    def test_stationary_hud_and_overlay(self):
        bgr = np.full((400, 640, 3), 85, np.uint8)
        bgr[135:] = np.random.default_rng(51).integers(30, 160, (265, 640, 3), np.uint8)
        cv2.rectangle(bgr, (310, 176), (329, 218), (65, 65, 195), -1)
        bgr[230:268] = 35
        for i in range(5):
            cv2.circle(bgr, (500 + i * 16, 14), 5, (0, 0, 235), -1)
        for i in range(10):
            cv2.rectangle(
                bgr,
                (10 + i * 21, 10),
                (25 + i * 21, 25),
                (150, 80, 55) if i else (2, 222, 250),
                -1,
            )
        detector = Detector(Profile("terraria", "right"))
        t = Timeline()
        for i in range(3):
            t.image(bgr, started=self.t + i * 0.02)
            v = detector.inspect(bgr, t.latest(), "flat")
        self.assertTrue(v.active)
        self.assertEqual(v.health, 5)
        self.assertEqual(v.frame.changed, 0)
        self.assertTrue(
            detector.inspect(bgr, t.latest(), "s", [("inventory", 0, 0, 1, 1)]).unsafe
        )
        bgr[:50] = 0
        self.assertTrue(detector.inspect(bgr, t.latest(), "s").unsafe)

    def test_compressed_hearts_stay_separate(self):
        from gamesight.terraria_profile import hud

        bgr = np.zeros((480, 640, 3), np.uint8)
        for i in range(5):
            cv2.circle(bgr, (520 + 10 * i, 11), 4, (0, 0, 230), -1)
        cv2.line(bgr, (520, 11), (560, 11), (0, 0, 170), 1)
        self.assertEqual(hud(bgr)[0], 5)
        bgr[:, 555:] = 0
        self.assertEqual(hud(bgr)[0], 4)

    def test_no_jump_stalls_and_rejects_an_opposing_route(self):
        self.ctrl.actions = {
            k: v for k, v in self.ctrl.actions.items() if not k.endswith("|jump")
        }
        wall = replace(self.v, wall="right")
        self.assertIsNone(self.ctrl.plan(wall))
        self.assertTrue(self.ctrl.stalled)
        self.assertFalse(
            self.ctrl.accept(Decision("reverse", "left", "none", "step"), wall, wall)
        )
        self.assertFalse(
            self.ctrl.accept(Decision("detour", "up", "none", "step"), wall, wall)
        )
        self.assertIsNone(self.ctrl.plan(wall))
        strategy = Strategy(self.r, None, "fixture")
        strategy.update(self.ctrl, wall)
        self.assertIsNone(strategy.pending)

    def test_wall_drop_and_interaction(self):
        self.assertEqual(
            self.ctrl.plan(replace(self.v, wall="right")).move.button, "jump"
        )
        self.assertEqual(
            self.ctrl.plan(replace(self.v, interact=(52, 49))).move.button, "interact"
        )
        im = np.zeros((400, 640, 3), np.uint8)
        im[212:218, :333] = (20, 210, 10)
        im[218:, :333] = (12, 40, 90)
        im[275:281, 333:] = (20, 210, 10)
        im[281:, 333:] = (12, 40, 90)
        self.assertEqual(surface(im)[1], "right")
        self.assertIsNone(self.ctrl.plan(replace(self.v, drop="right")))

    def test_current_enemy_interrupts_and_combines(self):
        p = Pipeline(self.r, None, self.memory, None)
        p.latest = self.v
        p.execute(self.v, 0, self.a.intent, 0)
        p.controller.applied(p.sent.get_nowait())
        v = p.latest = self.after(0.01, enemy=(60, 48))
        intent = p.controller.plan(v)
        self.r.pipeline = p
        p.execute(v, 0, intent, 0)
        self.r.win.set_keys.assert_called_with({"d", "space"})
        self.r.win.pointer.assert_called_once_with("click", 60, 48, hold=True)
        self.r.mouse = False
        self.assertEqual(self.ctrl.plan(v).move.button, "attack")
        p.latest = self.after(0.02, unsafe=True)
        p.execute(p.latest, 0, None, 0)
        self.assertFalse(self.r.win.held)

    def test_lost_target_interrupts_and_release_never_rearms(self):
        p = Pipeline(self.r, None, self.memory, None)
        v = p.latest = replace(self.v, enemy=(60, 48))
        intent = p.controller.plan(v)
        p.execute(v, 0, intent, 0)
        p.controller.applied(p.sent.get_nowait())
        self.assertIsNone(p.controller.plan(self.after(0.02)))
        self.assertIsNone(p.controller.plan(self.after(0.02, enemy=(67, 48))))
        p.release()
        p.latest = self.after(0.03, enemy=(60, 48))
        hint = p.controller.plan(p.latest)
        self.assertTrue(hint.maintain)
        p.execute(p.latest, 0, hint, 0)
        self.r.win.pointer.assert_called_once()

    def test_expiry_and_replaced_frames(self):
        p = Pipeline(self.r, None, self.memory, None)
        for view, latest, gen in [
            (self.v, self.after(0.01), 0),
            (self.v, self.v, 1),
            (self.after(-1), self.after(-1), 0),
        ]:
            p.latest = latest
            p.execute(view, gen, self.a.intent, 0.001)
        self.r.win.set_keys.assert_not_called()
        self.assertEqual(self.r.timing.expired, 3)
        for view in [
            self.after(4),
            self.after(0.2, epoch=5),
            self.after(0.01, unsafe=True),
        ]:
            self.assertFalse(self.ctrl.accept(self.a.intent.move, self.v, view))

    def test_guard_revalidates_before_dispatch(self):
        p = Pipeline(self.r, None, self.memory, None)
        p.latest = self.v
        self.r.win.check.side_effect = (
            lambda: setattr(p, "latest", self.after(0.01, unsafe=True)) or True
        )
        p.execute(self.v, 0, self.a.intent, 0)
        self.r.win.set_keys.assert_not_called()
        self.assertTrue(p.sent.empty())
        self.assertEqual(self.r.timing.expired, 1)

    def test_moving_target_alone_does_not_earn_progress(self):
        evidence = outcome(self.a, self.after(0.25, resource=(63, 50)))
        self.assertNotEqual(evidence and evidence[0], "progress")
        self.r.goal = "collect the resource"
        c = Controller(self.r, self.rules, self.db)
        self.assertEqual(c.plan(self.v).move.direction, "right")
        self.assertIsNone(c.plan(self.after(0.3, player=(79, 50))))
        self.assertTrue(c.goal_reached)

    def test_no_credit_for_attempt_or_noise(self):
        self.ctrl.applied(self.a)
        self.assertFalse(self.db.samples)
        self.assertIsNone(outcome(self.a, self.after(0.01)))
        unrelated = self.after(0.25)
        unrelated.frame.gray[:] = 99
        before = replace(
            self.v, frame=replace(self.frame, gray=np.full((63, 112), 80, np.uint8))
        )
        self.assertIsNone(outcome(replace(self.a, view=before), unrelated))
        self.assertIsNone(outcome(self.a, self.after(0.3, epoch=2)))
        self.assertIsNone(outcome(self.a, self.after(0.9, player=(67, 50))))
        self.assertFalse(self.db.samples)

    def test_success_once_and_damage_precedence(self):
        self.ctrl.applied(self.a)
        self.assertEqual(
            self.ctrl.evaluate(self.after(0.28, player=(61, 50)))[1], "progress"
        )
        self.assertIsNone(self.ctrl.evaluate(self.after(0.3, player=(66, 50))))
        self.assertEqual(len(self.db.samples), 1)
        a = replace(self.a, step=2, view=replace(self.v, health=4))
        self.ctrl.applied(a)
        self.assertIsNone(
            self.ctrl.evaluate(self.after(0.36, health=2, player=(63, 50)))
        )
        self.assertEqual(
            self.ctrl.evaluate(self.after(0.42, health=2, player=(63, 50)))[1], "damage"
        )
        self.assertEqual(
            outcome(a, self.after(0.26, death=True, unsafe=True))[0], "death"
        )

    def test_failed_recovery_stops_without_ping_pong(self):
        self.ctrl.applied(self.a)
        view = self.after(0.28)
        self.assertEqual(self.ctrl.evaluate(view)[1], "blocked")
        recovery = self.ctrl.plan(view)
        self.assertEqual((recovery.source, recovery.move.button), ("Recovery", "jump"))
        self.ctrl.applied(Applied(2, recovery, view, self.t + 0.29))
        self.assertEqual(self.ctrl.evaluate(self.after(0.58))[1], "stuck")
        for dt in (1, 2, 4, 9, 16):
            self.assertIsNone(self.ctrl.plan(self.after(dt)))
        self.assertEqual(self.r.history.recoveries, 1)

    def test_open_goal_changes_route_only_once_after_a_drop(self):
        self.ctrl.explicit_route = ""
        self.assertIsNone(self.ctrl.plan(self.after(0.1, drop="right")))
        self.assertIsNone(self.ctrl.plan(self.after(0.15, drop="right")))
        other = self.ctrl.plan(self.after(1.1))
        self.assertEqual((other.source, other.move.direction), ("Detour", "left"))
        for dt in (1.3, 1.5, 3, 6):
            self.assertIsNone(self.ctrl.plan(self.after(dt, drop="left")))

    def test_stalled_gru_does_not_gate_gameplay(self):
        storage.atomic(
            self.target.settings.with_suffix(".realtime.json"),
            dict(kind="platform", route="right", colors=COLORS),
        )
        r = self.r
        r.win = w = World()
        r.end = w.t0 + 0.72
        unstick = threading.Event()
        r.fast = Mock()
        r.fast.predict.side_effect = lambda *a: unstick.wait(3)
        r.language_enabled = False
        try:
            with self.assertRaisesRegex(Stop, "Session complete"):
                r.drive(None, self.memory, None)
            self.assertIsNone(r.fast)
            self.assertGreater(len(w.commands), 1)
            self.assertTrue(w.jumped)
            self.assertFalse(w.held)
        finally:
            unstick.set()
            if r.rewards:
                r.rewards.db.close()

    def test_replay_changes_next_decision_and_decays(self):
        for i in range(2):
            self.db.record("open", "right|none", "blocked")
            if not i:
                self.assertEqual(self.ctrl.plan(self.v).move.button, "none")
        self.db.save()
        new = Replay(self.memory, self.target.slug, self.r.goal, self.rules)
        self.assertEqual(
            Controller(self.r, self.rules, new).plan(self.v).move.button, "jump"
        )
        self.assertEqual(
            Replay(self.memory, self.target.slug, "another goal", self.rules).score(
                "open", "right|none"
            ),
            0,
        )
        for _ in range(10):
            new.record("open", "right|none", "progress")
        self.assertGreater(new.score("open", "right|none"), 0)

    def test_transfer_is_scoped_and_needs_repetition(self):
        other = replace(self.target, exe="fixture2")
        for i in range(4):
            self.db.record("wall", "right|jump", "progress")
            self.db.save()
            peer = Replay(
                self.layout.memory(other), other.slug, self.r.goal, self.rules
            )
            self.assertEqual(peer.jump_skill("right"), i == 3)
            self.assertEqual(len(peer.samples), 0)
        self.assertFalse(
            Replay(
                self.layout.memory(other), other.slug, self.r.goal, Profile()
            ).jump_skill("right")
        )
        self.assertEqual(
            Controller(self.r, self.rules, peer)
            .plan(replace(self.v, wall="right"))
            .move.duration,
            "hold",
        )

    def test_oom_releases_slot_and_keeps_rules_running(self):
        self.r.practice = True
        self.r.goal = "auto"
        self.ctrl = Controller(self.r, self.rules, self.db)
        s = Strategy(self.r, None, "fixture")
        with patch(
            "gamesight.realtime.advise", side_effect=RuntimeError("out of memory")
        ) as model:
            s.update(self.ctrl, self.v)
            s.pending.put(s.pending.get(timeout=2))
            s.update(self.ctrl, self.v)
            s.update(self.ctrl, self.v)
            self.assertTrue(s.disabled)
            model.assert_called_once()
            self.assertEqual(self.ctrl.plan(self.v).move.direction, "right")

    def test_slow_strategy_does_not_block_movement(self):
        result = exercise(2, 25)
        self.assertGreater(result["during_delay"], 3)
        self.assertTrue(result["simultaneous"])
        self.assertTrue(result["obstacle_cleared"])
        self.assertGreater(result["terrain"], 0)
        self.assertEqual(result["requests"], 1)
        self.assertFalse(result["held"] or result["left"])

    def test_repeated_sessions_learn_to_clear_an_unmarked_step(self):
        # Only the pixels provide feedback. The controller cannot see the wall
        # label or read the simulator's distance, jump flag or input history.
        storage.atomic(
            self.target.settings.with_suffix(".realtime.json"),
            dict(
                kind="platform",
                route="right",
                strategy=False,
                colors={k: COLORS[k] for k in ("player", "resource")},
            ),
        )
        first = []
        for _ in range(3):
            run = autoplay.Run(
                self.target,
                self.layout,
                "play",
                "Explore right",
                1,
                False,
                lambda _: None,
                threading.Event(),
                Timeline(),
            )
            world = run.win = World()
            world.distance = 32
            run.end = world.t0 + 0.58
            try:
                with self.assertRaisesRegex(Stop, "Session complete"):
                    run.drive(None, self.layout.memory(self.target))
            finally:
                if run.rewards:
                    run.rewards.db.close()
            self.assertTrue(world.jumped)
            self.assertFalse(world.held)
            first.append(world.commands[0][1])
        self.assertEqual(first, [("d",), ("d",), ("d", "space")])
