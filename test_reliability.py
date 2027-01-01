"""Regression checks for bounded recovery, defensive inputs and diagnostics."""

from dataclasses import replace
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np

from gamesight import devices
from gamesight.controls import GameWindow
from gamesight.entities import Track
from gamesight.observe import RetiredInput, Stop, Window
from gamesight.performance import Timing
from gamesight.profiles import Profile
from gamesight.realtime import Pipeline
from gamesight.reflex import Applied, outcome
from gamesight.terraria_profile import night_targets
import test_autonomous


class Decisions(test_autonomous.Local):
    def test_pulsing_health_cannot_rearm_damage_without_sustained_healing(self):
        from gamesight.profiles import Detector
        from gamesight.visual_rules import Scene

        detector = Detector(Profile.parse(self.target, {"kind": "terraria"}))
        readings = [5, 5, 4, 4] + ([5] * 7 + [4] * 2) * 4
        readings += [3, 3] + [4] * 13 + [3, 3]
        views = []
        with patch("gamesight.terraria_profile.inspect") as sense:
            for i, health in enumerate(readings):
                sense.return_value = Scene(True, (50, 50), health)
                self.tl.image(self.bgr, started=self.t + i * 0.1)
                views.append(detector.inspect(self.bgr, self.tl.latest(), "game"))
            self.assertEqual([v.health for v in views if v.lost_health], [4, 3, 3])
            self.assertTrue(all(v.health == 4 for v in views[3:40]))
            self.assertEqual(views[-3].health, 4)
            detector.reset()
            sense.return_value = Scene(True, (50, 50), 5)
            for i in range(2):
                self.tl.image(self.bgr, started=self.t + 10 + i * 0.1)
                view = detector.inspect(self.bgr, self.tl.latest(), "respawn")
            self.assertEqual(view.health, 5)
            self.assertFalse(view.lost_health)

    def test_second_escape_needs_travel_then_refuses_same_edge(self):
        c = self.ctrl
        first = self.after(0, drop="right")
        self.assertIsNone(c.plan(first))
        self.assertIsNone(c.plan(self.after(0.1, drop="right")))
        turn = c.plan(self.after(1, drop="right"))
        self.assertEqual(turn.move.direction, "left")
        self.assertEqual(c.route, "right")
        self.assertFalse(c.routes.turns)
        c.applied(Applied(1, turn, first, self.t + 1))
        self.assertEqual(c.route, "left")
        self.assertIsNone(c.plan(self.after(1.7, drop="left")))
        self.assertIsNone(c.plan(self.after(2, drop="left")))
        self.assertIsNone(c.plan(self.after(9, drop="left")))
        for _ in range(10):
            c.routes.progress(self.action(direction="left"), "progress", "terrain")
        second = self.after(10, drop="left")
        turn = c.plan(second)
        self.assertEqual(turn.move.direction, "right")
        c.applied(Applied(2, turn, second, self.t + 10))
        for _ in range(10):
            c.routes.progress(self.action(), "progress", "terrain")
        self.assertFalse(c.routes.permits(self.after(18), "right"))
        self.assertTrue(
            c.routes.permits(
                replace(self.after(18), ground=np.full((120, 320), 120, np.uint8)),
                "right",
            )
        )

    def test_defensive_chords_do_not_spend_navigation_retries(self):
        c = self.ctrl
        c.plan(self.start)
        for step in range(1, 11):
            a = replace(
                self.action("Threat", "left", "click"), step=step, sent=self.t + step
            )
            c.applied(a)
            with patch("gamesight.tracking.response", return_value="terrain"):
                self.assertIsNone(outcome(a, self.after(step + 0.26)))
        self.assertFalse(c.recent)
        self.assertEqual(c.attempts, 0)
        self.assertEqual(c.plan(self.after(11)).move.direction, "right")

    def test_danger_overrides_route_but_not_unsafe_view(self):
        c = self.ctrl
        c.plan(self.start)
        c.stalled = True
        c.blocked_edge = "right"
        v = self.after(0.1, lost_health=True)
        jump = c.plan(v)
        self.assertEqual(jump.label, "still|jump")
        c.applied(Applied(1, jump, v, self.t + 0.1))
        self.assertTrue(c.plan(self.after(0.13)).maintain)
        self.assertIsNone(c.plan(self.after(0.16, unsafe=True)))
        self.assertIsNone(c.last)

    def test_incoming_projectile_takes_priority_over_opposite_enemy(self):
        t = Track("projectile", 3, (59, 50), (-38, 0), 0.96, self.t, 2, "color")
        v = self.after(enemy=(45, 50), incoming=True, tracks=(t,))
        self.assertEqual(self.ctrl.plan(v).move.direction, "left")

    def test_new_projectile_interrupts_higher_priority_attack(self):
        p = Pipeline(self.r, None, self.memory, None)
        c = p.controller
        initial = replace(self.start, enemy=(45, 50))
        attack = c.plan(initial)
        self.assertEqual(attack.move.direction, "right")
        p.current = Applied(1, attack, initial, self.t)
        c.applied(p.current)
        self.r.win.held = {"d", "space"}
        self.r.held_until = self.t + 0.10
        t = Track("projectile", 3, (59, 50), (-38, 0), 0.96, self.t, 2, "color")
        p.latest = self.after(0.02, enemy=(45, 50), incoming=True, tracks=(t,))
        escape = c.plan(p.latest)
        self.assertEqual(escape.move.direction, "left")
        self.assertLess(escape.priority, attack.priority)
        p.execute(p.latest, 0, escape, 0)
        self.r.win.release.assert_called_once()
        self.r.win.set_keys.assert_called_once_with({"a"})

    def test_profile_range_and_cooldown_cover_neural_proposals(self):
        for config in (
            {"attack_range": 0},
            {"attack_range": 21},
            {"attack_interval_ms": 120},
            {"attack_range": True},
            {"attack_interval_ms": 3001},
        ):
            with self.assertRaises(Stop):
                Profile.parse(self.target, config)
        self.rules = Profile.parse(
            self.target, dict(route="right", attack_range=6, attack_interval_ms=480)
        )
        self.init()
        c = self.ctrl
        for far in (59, 72):
            v = self.after(
                enemy=(far, 50),
                example=("right|aim_attack", "tap", "GRU"),
                confidence=0.99,
            )
            intent = c.plan(v)
            self.assertNotIn(intent and intent.move.button, ("attack", "click"))
        v = self.after(0.6, enemy=(54, 50))
        attack = c.plan(v)
        self.assertEqual(attack.move.button, "click")
        c.applied(Applied(1, attack, v, self.t + 0.6))
        self.assertAlmostEqual(c.next_attack, self.t + 1.08)
        self.assertNotEqual(
            c.plan(self.after(0.87, enemy=(54, 50))).move.button, "click"
        )

    def test_click_releases_independently_without_restarting_jump(self):
        p = Pipeline(self.r, None, self.memory, None)
        v = replace(self.start, enemy=(54, 50))
        attack = p.controller.plan(v)
        self.assertEqual(attack.extra, ("jump",))
        p.current = Applied(1, attack, v, self.t)
        self.r.win.held = {"a", "space"}
        self.r.win.pressed = True
        self.r.win.watch = None
        self.r.held_until = self.t + 0.105
        self.assertTrue(p.keep_jump(self.after(0.03), self.t + 0.03))
        self.r.win.release_button.assert_called_once()
        self.r.win.set_keys.assert_not_called()
        self.assertFalse(p.keep_jump(self.after(0.04, drop="left"), self.t + 0.04))
        self.assertFalse(p.keep_jump(self.after(0.05, unsafe=True), self.t + 0.05))
        self.assertFalse(p.keep_jump(self.after(0.13), self.t + 0.13))

    def test_diagnoses_missing_stage_and_releases(self):
        p = Pipeline(self.r, None, self.memory, None)
        t = p.started + 1
        self.r.win.held = {"d"}
        p.diagnose(t)
        self.r.win.release.assert_called_once()
        self.assertIn("capture", self.r.timing.scene)
        self.r.timing.captures.append(t + 1)
        p.diagnose(t + 1)
        self.assertIn("perception", self.r.timing.scene)
        self.r.timing.captures.append(t + 2)
        self.r.timing.views.append(t + 2)
        p.diagnose(t + 2)
        self.assertIn("decision", self.r.timing.scene)
        self.r.win.set_keys.assert_not_called()


class Transport(unittest.TestCase):
    def test_cooperative_key_expiry_does_not_prevent_release(self):
        w = GameWindow.__new__(GameWindow)
        w.demo_pipe = Mock()
        w.demo_pipe.write.return_value = 3
        w.input_valid = lambda: False
        with self.assertRaises(RetiredInput):
            w.send_key("a", True)
        w.send_key("a", False)
        w.demo_pipe.write.assert_called_once_with(b"-a\n")

    def test_chord_expires_during_second_key_check(self):
        w = Window.__new__(Window)
        w.read_only = False
        w.d = Mock()
        w.held = set()
        w.codes = {"a": 12, "space": 42}
        w.permitted = {frozenset(w.codes)}
        w.check = Mock(return_value=True)
        valid = Mock(side_effect=[True, True, False])
        with patch("gamesight.observe.xtest.fake_input") as send:
            with self.assertRaises(RetiredInput):
                devices.send(w, devices.Action(("a", "space")), valid=valid)
            self.assertEqual(send.call_count, 2)
            self.assertEqual(
                send.call_args_list[0].args[-1], send.call_args_list[1].args[-1]
            )
        self.assertFalse(w.held)
        self.assertIsNone(w.input_valid)

    def test_capture_lost_isolation_disallows_read(self):
        w = GameWindow.__new__(GameWindow)
        w.private = Mock()
        w.private.check.side_effect = Stop("lost guest")
        w.selected = Mock()
        with self.assertRaisesRegex(Stop, "lost guest"):
            w.validate_client()

    def test_no_estimate_counts_as_a_verified_goal(self):
        t = Timing()
        t.perception.append(0.005)
        t.predictions.append((1, 0.001))
        t.evidence("progress")
        t.evidence("death")
        now = time.monotonic()
        t.add("Route", now - 0.01, 0.001, now, True)
        t.add("Route", now - 0.08, 0.001, now, True, renewal=True)
        t.renewals = 1
        data = t.counters()
        self.assertEqual(
            (data["verified_goals"], data["movement_estimates"], data["deaths"]),
            (0, 1, 1),
        )
        self.assertEqual((data["perception_p95_ms"], data["decision_p95_ms"]), (5, 1))
        self.assertEqual(data["new_dispatches"], 1)
        self.assertEqual(len(t.new_actions), 1)

    def test_dim_candidates_need_correlated_body_and_marker(self):
        image = np.full((497, 640, 3), (12, 9, 9), np.uint8)
        image[216:220, 362:366] = (18, 18, 18)
        image[235:239, 274:277] = (2, 4, 6)
        self.assertFalse(night_targets(image))
        image[220:225, 359:369] = (3, 3, 16)
        image[240:248, 270:280] = (6, 9, 9)
        self.assertEqual(len(night_targets(image)), 2)
        self.assertFalse(night_targets(np.full_like(image, 90)))


class Evidence(test_autonomous.Local):
    def test_unsafe_decisions_are_worker_heartbeats(self):
        p = Pipeline(self.r, None, self.memory, None)
        view = self.after(
            unsafe=True, active=False, death=True, reason="death indicator"
        )
        p.started -= 1
        p.next_diagnosis = 0
        p.execute(view, 0, None, 0)
        p.diagnose(time.monotonic())
        self.assertEqual(self.r.timing.counts()[1], {"death indicator": 1})

    def test_damage_alone_does_not_trigger_collision_recovery(self):
        self.ctrl.plan(self.start)
        self.ctrl.applied(self.action())
        v = self.after(health=4, lost_health=True)
        self.assertEqual(self.ctrl.evaluate(v)[1], "damage")
        self.assertFalse(self.r.history.failures)
        self.assertEqual(self.db.samples[-1][-1], "damage")

    def test_displacement_recheck_is_bounded_and_does_not_reward(self):
        c = self.ctrl
        c.plan(self.start)
        terrain = np.random.default_rng(32).integers(10, 160, (120, 320), np.uint8)
        retreat = self.action("Retreat", "left", ground=terrain)
        for i in range(3):
            c.stalled = True
            c.applied(replace(retreat, sent=self.t + i, step=i + 1))
            moved = self.after(i + 0.36, ground=np.roll(terrain, 9, axis=1))
            self.assertEqual(c.plan(moved) is None, i == 2)
        self.assertEqual(c.routes.rechecks, 2)
        self.assertFalse(self.db.samples)

    def test_basin_needs_continuous_floor_and_far_bank(self):
        from gamesight.terraria_profile import slope

        im = np.zeros((497, 640, 3), np.uint8)
        im[:267] = 20
        for i, depth in enumerate(
            [59, 68, 87, 91, 107, 118, 123, 119, 119, 110, 100, 94]
        ):
            im[208 : 208 + depth, 320 + i * 12 : 332 + i * 12] = 20
        self.assertFalse(slope(im))
        im[267:, 400:430] = 20
        self.assertEqual(slope(im), "right")

    def test_gradual_stairs_do_not_hide_a_cliff_or_a_gap(self):
        from gamesight.terraria_profile import slope

        im = np.zeros((500, 640, 3), np.uint8)
        im[:260] = 20
        for i, step in enumerate((0, 4, 9, 14, 23, 36, 41, 44, 48, 53, 56, 56)):
            im[260 : 260 + step, 320 + i * 12 : 332 + i * 12] = 20
        self.assertFalse(slope(im))
        gap = im.copy()
        gap[:, 420] = 0
        self.assertEqual(slope(gap), "right")
        im[260:360, 440:] = 20
        self.assertEqual(slope(im), "right")

    def test_custom_short_alert_range_still_loads(self):
        p = Profile.parse(self.target, {"kind": "terraria", "threat_range": 4})
        self.assertEqual(p.attack_range, 4)

    def test_interrupted_jump_does_not_teach_collision_or_progress(self):
        p = Pipeline(self.r, None, self.memory, None)
        c = self.ctrl
        c.plan(self.start)
        for step in (1, 2, 3):
            a = replace(
                self.action("Recovery", button="jump"), step=step, sent=time.monotonic()
            )
            c.applied(a)
            p.current = a
            p.release()
            self.assertTrue(a.interrupted.is_set())
            self.assertIsNone(outcome(a, self.after(0.35)))
            self.assertIsNone(c.evaluate(self.after(0.4)))
        self.assertEqual(c.recovery, 1)
        self.assertEqual(self.r.timing.interruptions, 3)
        self.assertFalse(c.h.failures)
        self.assertFalse(self.db.samples)

    def test_overhead_crossing_does_not_reverse_escape(self):
        c = self.ctrl
        v = self.after(0.1, enemy=(54, 48))
        a = c.plan(v)
        c.applied(Applied(1, a, v, self.t + 0.1))
        self.assertEqual(a.move.direction, "left")
        cross = c.plan(self.after(0.52, enemy=(47, 46)))
        self.assertNotEqual(cross and cross.move.direction, "right")
        danger = c.plan(self.after(0.58, lost_health=True, enemy=(47, 46)))
        self.assertEqual(danger.move.direction, "right")
        blocked = c.plan(
            self.after(0.61, lost_health=True, enemy=(47, 46), drop="right")
        )
        self.assertNotEqual(blocked and blocked.move.direction, "right")
