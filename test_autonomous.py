"""Exercise profile, perception, policy and reward boundaries without global input."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import threading
import time
import unittest
from unittest.mock import patch, Mock

import cv2
import numpy as np

from gamesight import (
    autoplay,
    coach,
    labels,
    motion,
    storage,
    temporal,
    performance,
    coordinator,
    tracking,
)
from gamesight.backend.vision import Decision, REWARDS
from gamesight.checkpoints import Trial, version
from gamesight.controls import Mapping, Target
from gamesight.entities import Tracks, Track
from gamesight.frames import Timeline
from gamesight.profiles import Detector, Profile, View
from gamesight.policy_port import Mode, BackendConfig, Proposal, Link
from gamesight.reflex import Controller, Intent, Applied, Replay, outcome
from gamesight.realtime import Pipeline
from gamesight.observe import Stop


class Ground(unittest.TestCase):
    def test_dim_ground_needs_consensus_on_both_sides(self):
        rng = np.random.default_rng(90)
        image = np.clip(rng.normal(8, 2.15, (120, 320)), 0, 15).astype(np.uint8)
        moved = np.roll(image, (5, 17), axis=(0, 1))
        self.assertEqual(tracking.scroll(image, moved, "left"), "terrain")
        self.assertIsNone(tracking.scroll(image, moved, "right"))
        self.assertEqual(tracking.scroll(image, image, "left"), "stationary")
        # A moving object on only one side, two isolated patches and a
        # repeating texture with multiple equally good peaks are insufficient.
        moved[:, :160] = 0
        self.assertIsNone(tracking.scroll(image, moved, "left"))
        two = np.zeros_like(image)
        two[:, 40:70] = image[:, 40:70]
        two[:, 196:228] = image[:, 196:228]
        self.assertIsNone(tracking.scroll(two, np.roll(two, 17, axis=1), "left"))
        stripes = np.tile(image[:, :10], (1, 32))
        self.assertIsNone(
            tracking.scroll(stripes, np.roll(stripes, 17, axis=1), "left")
        )


class Local(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(storage, "DATA", self.tmp))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.tmp)))
        self.target = Target(17, 30, "test", "fixture", "fixture", "fixture")
        self.layout = Mapping.preset("WASD")
        self.path = self.target.settings.with_suffix(".realtime.json")
        self.tl = Timeline()
        self.t = time.monotonic()
        self.bgr = np.zeros((200, 320, 3), np.uint8)
        self.tl.image(self.bgr, started=self.t)
        self.start = View(self.tl.latest(), "initial", True, health=5, player=(50, 50))
        self.rules = Profile("platform", "right", strategy=False)
        self.init()

    def init(self, goal="Explore"):
        self.r = autoplay.Run(
            self.target,
            self.layout,
            "play",
            goal,
            15,
            True,
            lambda _: None,
            threading.Event(),
            self.tl,
        )
        self.r.history = motion.History()
        self.r.win = Mock(held=set(), pressed=False)
        self.memory = self.layout.memory(self.target)
        self.db = Replay(self.memory, self.target.slug, goal, self.rules)
        self.ctrl = Controller(self.r, self.rules, self.db)

    def after(self, dt=0.25, **kw):
        return replace(
            self.start,
            frame=replace(self.start.frame, index=2, start=self.t + dt),
            **kw,
        )

    def action(self, source="Route", direction="right", button="none", **kw):
        d = Decision("test", direction, button, "step")
        return Applied(
            1, Intent(d, source, 50, "open"), replace(self.start, **kw), self.t
        )


class Autonomy(Local):
    def test_no_model_can_grant_control_wait_or_pick_a_key(self):
        from gamesight import realtime

        self.init("auto")
        self.ctrl.plan(self.start)
        for forbidden in (
            Decision("attack", "left", "click", "hold"),
            "wait",
            "right",
            "playing",
            {"objective": "explore", "direction": "left"},
        ):
            self.assertFalse(self.ctrl.accept(forbidden, self.start, self.after()))
        self.assertFalse(self.ctrl.accept("explore", self.start, self.after(3.1)))
        self.assertFalse(self.ctrl.accept("gather", self.start, self.after(epoch=2)))
        self.assertTrue(self.ctrl.accept("gather", self.start, self.after()))
        self.assertEqual(self.ctrl.plan(self.after()).move.direction, "right")
        self.assertIsNone(self.ctrl.plan(self.after(active=False)))
        self.assertIsNone(self.ctrl.plan(self.after(unsafe=True)))
        client = Mock()
        client.chat.return_value = {
            "message": {"content": '{"objective":"gather","button":"click"}'}
        }
        with self.assertRaises(ValueError):
            realtime.advise(client, "test", "summary")
        client.chat.return_value = {"message": {"content": '{"objective":"explore"}'}}
        self.assertEqual(realtime.advise(client, "test", "summary"), "explore")

    def test_live_path_cannot_enter_preview_even_if_accidentally_called(self):
        with patch.object(autoplay, "decide") as decide:
            with self.assertRaises(Stop):
                self.r._play_steps(None, self.memory, None)
            with self.assertRaises(Stop):
                self.r._review_frame(None, self.memory, None, None, None, None, None)
            decide.assert_not_called()

    def test_process_off_switch_blocks_advisory_and_model_client(self):
        from gamesight import models, realtime

        with patch.dict(os.environ, GV_NO_LANGUAGE_MODELS="1"):
            self.init()
            self.r.practice = True
            self.r.game = "Terraria"
            self.r.research_request = ("Terraria", "")
            with patch.object(autoplay, "task") as job:
                self.r.lookup("general", True)
                self.r.start_study()
                realtime.Strategy(self.r, None, None).update(self.ctrl, self.start)
                job.assert_not_called()
            with self.assertRaises(RuntimeError):
                models.client()

    def test_generic_requires_local_scene_even_without_language_models(self):
        from gamesight.backend.lessons import features

        frame = np.random.default_rng(32).integers(0, 255, self.bgr.shape, np.uint8)
        sample = features(frame)
        for i in range(5):
            self.assertFalse(self.memory.recognizes(frame))
            self.memory.add(sample, "right|none")
        self.assertTrue(self.memory.recognizes(frame))
        self.assertFalse(self.memory.recognizes(self.bgr))
        detector = Detector(Profile())
        for i in range(2):
            self.tl.image(frame, started=self.t + i * 0.02)
            v = detector.inspect(frame, self.tl.latest(), "scene", familiar=True)
        self.assertTrue(v.active)
        self.assertTrue(detector.inspect(frame, self.tl.latest(), "scene").unsafe)
        self.r.reflex = True
        self.r.goal = "Move the blue player toward the yellow goal"
        controller = Controller(self.r, self.rules, self.db)
        self.assertEqual(
            controller.plan(
                self.after(markers={"blue": (60, 40), "yellow": (25, 40)})
            ).move.direction,
            "left",
        )
        self.assertIsNone(controller.plan(self.after(markers={"blue": (60, 40)})))

    def test_short_tap_credited_before_renewal_but_never_on_target_motion_alone(self):
        a = self.action(resource=(85, 50))
        a = replace(
            a, intent=replace(a.intent, move=replace(a.intent.move, duration="tap"))
        )
        self.assertEqual(
            outcome(a, self.after(0.056, player=(53, 50), resource=(85, 50))),
            ("progress", "distance"),
        )
        self.assertIsNone(outcome(a, self.after(0.056, resource=(80, 50))))
        self.assertIsNone(
            outcome(a, self.after(0.15, player=(47, 50), resource=(85, 50)))
        )

    def test_binding_chords_confidence_and_tool(self):
        storage.atomic(
            self.path,
            dict(
                bindings=dict(sprint="Shift_L", crouch="c", tool1="1"),
                combos=[["sprint", "jump"]],
            ),
        )
        old = self.memory.path
        self.layout = self.layout.configured(self.target)
        self.init()
        self.assertNotEqual(self.memory.path, old)
        self.assertEqual(
            self.layout.actions["left|sprint+jump"], ("a", "Shift_L", "space")
        )

        def plan(name, conf=0.94, **kw):
            return self.ctrl.plan(
                self.after(example=(name, "hold", "GRU"), confidence=conf, **kw)
            )

        self.assertIsNone(plan("left|sprint+jump", 0.84))
        self.assertIsNone(plan("left|sprint+jump", active=False))
        self.assertEqual(plan("left|sprint+jump").label, "left|sprint+jump")
        self.assertEqual(plan("right|tool1").move.duration, "tap")
        self.assertEqual(plan("still|crouch").move.button, "crouch")
        self.assertIsNone(plan("right|aim_attack"))
        self.assertEqual(plan("right|aim_attack", enemy=(72, 50)).move.button, "click")
        self.assertNotEqual(plan("right|attack").move.button, "attack")
        self.assertNotEqual(plan("right|interact").move.button, "interact")
        self.assertEqual(plan("right|sprint", enemy=(59, 50)).source, "Threat")
        self.assertIsNone(plan("left|sprint", unsafe=True))

    def test_malformed_and_unsafe_profiles(self):
        for cfg in (
            dict(navigation="unknown"),
            dict(bindings=dict(foo="Tab")),
            dict(templates=[[1, 1]]),
            dict(combos=[["jump", "jump"]]),
        ):
            storage.atomic(self.path, cfg)
            with self.assertRaises(Stop):
                Profile.load(self.target)
        self.path.write_text("{")
        with self.assertRaises(Stop):
            Profile.load(self.target)
        for cfg in (
            dict(bindings=dict(sprint="Tab")),
            dict(bindings=dict(tool1="w")),
            dict(combos=[["jump", "missing"]]),
        ):
            storage.atomic(self.path, cfg)
            with self.assertRaises(ValueError):
                self.layout.configured(self.target)

    def test_tracks_associate_unique_boxes_and_expire(self):
        tracker = Tracks()

        def boxes(xs, t, score=0.9):
            return [("enemy", (x, 60), score, t, "detector") for x in xs]

        a, b = tracker.update(2, boxes([40, 52], 2))
        self.assertFalse(a.confirmed)
        self.assertEqual(tracker.update(2.05, boxes([40], 2))[0], a)
        c, d = tracker.update(2.08, boxes([49, 43], 2.08))
        self.assertEqual((b.uid, a.uid), (c.uid, d.uid))
        self.assertTrue(c.confirmed)
        self.assertFalse(tracker.update(2.1, boxes([45], 2.1, 0.65))[0].confirmed)
        self.assertEqual(tracker.update(2.36, boxes([45], 2.1)), ())
        self.assertFalse(tracker.active)
        self.assertNotEqual(tracker.update(2.4, boxes([45], 2.4))[0].uid, a.uid)
        self.assertFalse(tracker.update(2.5, boxes([np.nan], 2.5)))

    def test_player_stationary_threat_incoming_and_menu_veto(self):
        colors = dict(
            player=[200, 50, 20],
            hud=[70, 100, 150],
            menu=[20, 200, 220],
            projectile=[100, 200, 100],
            health=[30, 80, 210],
            objective=[230, 200, 100],
        )
        det = Detector(replace(self.rules, colors=colors))

        def frame(i, x, health=250, paused=False):
            self.bgr[:] = 0
            for label, u, v in [
                ("player", 160, 100),
                ("hud", 10, 10),
                ("projectile", x, 100),
                ("health", health, 10),
                ("objective", 75, 10),
            ]:
                self.bgr[v : v + 10, u : u + 10] = colors[label]
            if paused:
                self.bgr[50:65, 50:65] = colors["menu"]
            self.tl.image(self.bgr, started=self.t + 0.04 * i)
            return det.inspect(self.bgr, self.tl.latest(), "x")

        self.assertFalse(frame(1, 211).active)
        v = frame(2, 201)
        self.assertTrue(v.active and v.incoming)
        self.assertIn("objective", v.signals)
        self.ctrl.stalled = True
        intent = self.ctrl.plan(v)
        self.assertEqual((intent.move.direction, intent.move.button), ("left", "jump"))
        self.assertFalse(frame(3, 191, 200).lost_health)
        self.assertTrue(frame(4, 181, 200).lost_health)
        menu = frame(5, 181, paused=True)
        self.assertTrue(menu.unsafe)
        self.assertIsNone(self.ctrl.plan(menu))
        self.assertFalse(frame(6, 181).active)

    def test_fresh_overlay_only_and_four_way(self):
        detector = Detector(
            Profile("platform", colors={"player": [90, 65, 250], "hud": [120, 90, 40]})
        )
        self.bgr[90:110, 150:170] = (90, 65, 250)
        self.bgr[5:21, 200:215] = (120, 90, 40)

        def scan(t, stamp, score=0.9):
            self.tl.image(self.bgr, started=t)
            return detector.inspect(
                self.bgr,
                self.tl.latest(),
                "a",
                [("enemy", 0.58, 0.49, 0.60, 0.55, score)],
                stamp=stamp,
            )

        self.assertFalse(scan(1, 1).enemy)
        self.assertFalse(scan(1.02, 1).enemy)
        self.assertTrue(scan(1.05, 1.05).enemy)
        self.assertFalse(scan(1.07, 1.07, 0.64).enemy)
        self.assertFalse(scan(1.14, 1).enemy)
        self.rules = replace(self.rules, navigation="four_way")
        self.init("Collect a resource")
        up = self.ctrl.plan(self.after(resource=(60, 20)))
        self.assertEqual(up.move.direction, "up")
        self.assertIsNone(
            self.ctrl.plan(self.after(resource=(60, 20), player=(60, 21)))
        )
        self.assertEqual(
            self.ctrl.plan(self.after(resource=(22, 50))).move.direction, "left"
        )

    def test_blocked_incoming_retreat_and_stop_hold(self):
        threat = self.after(enemy=(54, 50))
        evade = self.ctrl.plan(threat)
        self.assertEqual(evade.move.direction, "left")
        self.assertEqual(evade.move.button, "click")
        self.ctrl.applied(Applied(1, evade, threat, self.t + 0.25))
        self.assertIsNone(self.ctrl.plan(self.after(0.27)))
        self.assertEqual(self.ctrl.plan(self.after(0.41)).source, "Retreat")
        self.assertEqual(self.ctrl.plan(self.after(1.5)).move.direction, "right")
        self.assertNotEqual(
            self.ctrl.plan(self.after(2, enemy=(54, 50), wall="left")).move.direction,
            "left",
        )
        self.init("hold position")
        self.assertIsNone(self.ctrl.plan(threat))

    def test_failure_then_reversal_loop_guard(self):
        c = self.ctrl
        c.plan(self.start)
        for step, d in enumerate(("left", "right", "left", "right"), 1):
            dt = step * 1.15
            a = replace(
                self.action(
                    direction=d, resource=(73, 50) if d == "right" else (27, 50)
                ),
                step=step,
                sent=self.t + dt,
            )
            # Same scene and target after a round trip.
            a = replace(
                a,
                view=replace(
                    a.view, player=(44 if d == "right" else 56, 50), resource=(50, 50)
                ),
            )
            c.applied(a)
            later = self.after(dt + 0.21, resource=(50, 50))
            credit = c.evaluate(later)
            self.assertEqual(credit[1], "progress" if step < 4 else "loop")
        self.assertEqual(c.loops, 1)
        self.assertIsNone(c.plan(self.after(5)))
        c.applied(a)
        self.assertIsNone(c.evaluate(self.after(5)))

    def test_evidence_required_for_each_high_value_reward(self):
        rewards = dict(
            objective=100,
            kill=25,
            collect=15,
            explore=10,
            dodge=5,
            loop=-10,
            damage=-20,
            stuck=-25,
            death=-100,
        )
        self.assertEqual({k: REWARDS[k] for k in rewards}, rewards)
        for event, a in [
            ("objective", self.action()),
            ("kill", self.action("Threat", button="click", enemy=(54, 50))),
            ("collect", self.action(resource=(55, 50))),
            ("explore", self.action()),
        ]:
            cue = frozenset([event])
            v = self.after(signals=cue, scene="new")
            self.assertEqual(outcome(a, v)[0], event)
            self.assertNotEqual(
                (outcome(a, replace(v, signals=frozenset())) or [None])[0], event
            )
            self.assertNotEqual(
                (outcome(replace(a, view=replace(a.view, signals=cue)), v) or [None])[
                    0
                ],
                event,
            )
            self.assertEqual(outcome(a, replace(v, health=3))[0], "damage")
            self.assertIsNone(outcome(a, replace(v, unsafe=True)))
        t = Track("projectile", 2, (59, 50), (-30, 0), 0.95, self.t, 3, "color")
        a = self.action("Retreat", incoming=True, tracks=(t,))
        passed = replace(t, point=(32, 50))
        self.assertEqual(outcome(a, self.after(tracks=(passed,)))[0], "dodge")
        # Losing the projectile and seeing an unrelated one proves neither
        # a dodge nor a failed navigation attempt.
        self.assertIsNone(outcome(a, self.after(tracks=(replace(passed, uid=3),))))

    def test_visit_novelty_priority_and_journal(self):
        self.ctrl.applied(self.action())
        v = self.after(scene="novel", signals=frozenset(["explore"]))
        a, event, why = self.ctrl.evaluate(v)
        self.assertIsNone(self.ctrl.evaluate(v))
        self.db.save()
        loaded = Replay(self.memory, self.target.slug, self.r.goal, self.rules)
        self.assertFalse(loaded.novel("novel"))
        for _ in range(30):
            loaded.record("open", "right|none", "progress")
        loaded.record("open", "right|none", "death")
        sample = [r for i in range(50) for r in loaded.sample(25, i)]
        self.assertGreater(sum(row[-1] == "death" for row in sample), len(sample) / 20)
        self.assertEqual(len(loaded.samples), 32)
        c = coach.Coach("game", "go", "profile")
        try:
            c.executed(a.step, self.t, a.sent, a.intent.label, a.intent.move, "Route")
            self.assertTrue(c.transition(a, v, event, 10, why))
            self.assertFalse(c.transition(a, v, event, 10, why))
            row = c.db.execute(
                "select action,before_state,after_state,transitions.reward from transitions join actions using(session,step)"
            ).fetchone()
            self.assertEqual(
                (
                    row[0],
                    json.loads(row[1])["scene"],
                    json.loads(row[2])["scene"],
                    row[3],
                ),
                ("right|none", "initial", "novel", 10),
            )
        finally:
            c.db.close()

    def test_lease_renewal_and_invalidated_focus(self):
        r = self.r
        p = Pipeline(r, None, self.memory, None)
        r.win.set_keys.side_effect = lambda keys: setattr(r.win, "held", keys)
        r.win.release.side_effect = lambda: r.win.held.clear()
        a = self.action()
        p.latest = self.start
        p.execute(self.start, 0, a.intent, 0)
        self.assertEqual(r.win.held, {"d"})
        p.sent.get_nowait()
        r.held_until = time.monotonic() + 0.03
        p.latest = self.after(0)
        p.execute(p.latest, 0, a.intent, 0)
        self.assertEqual(r.sent, 2)
        r.win.release.assert_not_called()
        p.sent.get_nowait()
        r.held_until = time.monotonic() + 0.03
        p.latest = replace(self.start, frame=replace(self.start.frame, index=3))
        r.win.check.side_effect = lambda: setattr(p, "invalid", 1) or True
        p.execute(p.latest, 0, a.intent, 0)
        self.assertFalse(r.win.held)
        self.assertEqual(r.sent, 2)


class Models(Local):
    def checkpoint(self, path, *, bias=6.0, width=360, **values):
        arrays = [
            np.zeros(shape, dtype="f")
            for shape in [(9, width), (9, 3), (9,), (9,), (2, 3), (2,)]
        ]
        arrays[5][1] = bias
        params = dict(
            labels=np.array(["still|none", "right|jump"]), timing=["tap", "step"]
        )
        params.update({str(i): a for i, a in enumerate(arrays)})
        params.update(values)
        np.savez(path, **params)
        return path

    def test_gru_history_confidence_and_legacy_compatibility(self):
        for width in [324, 360]:
            path = self.checkpoint(self.tmp / "p.npz", width=width)
            m = temporal.Policy(path)
            for n in range(4):
                self.assertIsNone(m.predict(self.bgr, 1 + n / 30))
            self.assertEqual(m.predict(self.bgr, 1 + 4 / 30)[0], "right|jump")
            self.assertGreater(m.margin, 0.9)
            m.invalidate()
            self.assertIsNone(m.predict(self.bgr, 1.15))
            self.assertIsNone(m.predict(self.bgr, 1.8))
            self.assertEqual(len(m.history), 1)
            self.assertEqual(len(temporal.features(self.bgr, width == 360)), width)
        low = temporal.Policy(
            self.checkpoint(
                self.tmp / "p.npz", bias=0.01, center=np.zeros(360), scale=np.ones(360)
            )
        )
        for i in range(12):
            self.assertIsNone(low.predict(self.bgr, 1 + i / 30))
        self.assertLess(low.margin, 0.01)
        for kwargs in [
            dict(width=13),
            dict(labels=["same", "same"]),
            dict(threshold=0.25),
            dict(center=np.zeros(360), scale=np.zeros(360)),
            dict(bias=np.nan),
            dict(timing=["tap", "hour"]),
            {"2": np.zeros(3)},
        ]:
            with self.assertRaises(ValueError):
                temporal.Policy(self.checkpoint(self.tmp / "p.npz", **kwargs))

    def test_rollback_and_version_race(self):
        path = self.checkpoint(self.tmp / "x.npz")
        previous = self.checkpoint(self.tmp / "x.previous.npz", bias=-5)
        old = version(previous)
        a = self.action("GRU")
        trial = Trial(path, "goal")
        trial.result(self.action(), -20)
        trial.result(a, 0)
        self.assertFalse(trial.ratings)
        for _ in range(10):
            trial.result(a, -10)
        self.assertFalse(trial.finish())
        trial = Trial(path, "goal")
        for _ in range(2):
            trial.result(a, -10)
        self.assertTrue(trial.finish())
        self.assertEqual(version(path), old)
        self.assertTrue((self.tmp / "x.quarantined.npz").is_file())
        trial = Trial(path, "goal")
        trial.result(a, -10)
        self.checkpoint(path, bias=4)
        self.assertFalse(trial.finish())

    def test_sources_disjoint_and_video_unverified(self):
        p = self.tmp / "x.npz"
        for source in ["teach", "verified", "fixture", "inferred"]:
            db = temporal.Dataset(p, "goal", source)
            try:
                for i in range(7):
                    db.add(self.bgr, "still|none", i * 0.05, [5 * i, 6, 640, 480, 1])
            finally:
                db.close()
        path = p.with_suffix(".series.db")
        self.assertEqual(len(list(temporal.sequences(path, False))), 6)
        self.assertEqual(len(list(temporal.sequences(path, False, fixture=True))), 3)
        self.assertIn("buttons1", list(temporal.sequences(path, True))[0][2])
        self.checkpoint(path.with_suffix(".inverse.npz"))
        cap = Mock()
        cap.get.return_value = 30
        cap.read.side_effect = [(True, self.bgr)] * 7 + [(False, None)]
        with patch.object(cv2, "VideoCapture", return_value=cap):
            temporal.analyze(path, "local.avi")
            rows = next(self.tmp.glob("inferred-*.jsonl")).read_text().splitlines()
            self.assertEqual(len(rows), 3)
            self.assertFalse(json.loads(rows[0])["confirmed"])
            cap.release.assert_called_once()
            cap.isOpened.return_value = False
            with self.assertRaises(ValueError):
                temporal.analyze(path, "broken.avi")
            self.assertEqual(cap.release.call_count, 2)

    def test_locks(self):
        with storage.exclusive(), self.assertRaises(Stop):
            with storage.exclusive():
                pass
        with coordinator.strategy_slot(), self.assertRaises(BlockingIOError):
            with coordinator.strategy_slot():
                pass

    def test_future_policy_link_never_accepts_unsolicited_stale_or_duplicate(self):
        with self.assertRaises(ValueError):
            BackendConfig(max_age=0.7)
        client = Mock()
        config = BackendConfig(Mode.DEDICATED, ("gpu0", "gpu1"))
        with patch(
            "gamesight.policy_port.time.monotonic", return_value=self.t + 0.05
        ) as now:
            link = Link(client, config, "run")
            msg = Proposal("run", 0, self.start.frame.index, "right|none", 0.95)
            for proposal in [
                replace(msg, stream="other"),
                replace(msg, epoch=1),
                replace(msg, index=4000),
            ]:
                client.latest.return_value = proposal
                self.assertIsNone(link.exchange(self.start, self.layout.actions))
            client.latest.return_value = msg
            self.assertEqual(link.exchange(self.start, self.layout.actions), msg)
            self.assertAlmostEqual(link.latency, 0.05)
            self.assertEqual(client.submit.call_args.args[0].jpg, self.start.frame.jpg)
            self.assertIsNone(link.exchange(self.start, self.layout.actions))
            client.latest.return_value = replace(msg, index=2, confidence=0.65)
            self.assertIsNone(link.exchange(self.after(0), self.layout.actions))
            client.latest.return_value = replace(msg, index=3)
            now.return_value = self.t + 0.14
            self.assertIsNone(
                link.exchange(
                    replace(self.start, frame=replace(self.start.frame, index=3)),
                    self.layout.actions,
                )
            )
            self.assertIsNone(
                link.exchange(self.after(0.14, unsafe=True), self.layout.actions)
            )
            self.assertFalse(link.outstanding)
            now.return_value = self.t + 0.6
            with self.assertRaises(Stop):
                link.check()
        client.connected.return_value = False
        link = Link(client, config, "run")
        with self.assertRaises(Stop):
            link.exchange(self.start, self.layout.actions)
        with self.assertRaises(Stop):
            link.check()

    def test_release_on_disconnected_link(self):
        r = self.r
        client = Mock()
        r.policy_link = Link(client, BackendConfig(), "test")
        r.policy_link.disconnected = True
        r.win.request_help = False
        r.win.held = {"a"}
        r.guard = lambda: None
        p = Pipeline(r, None, self.memory, None)
        with patch.object(p, "capture", lambda: None), self.assertRaises(Stop):
            p.play()
        r.win.release.assert_called()
        client.close.assert_called_once()
        self.assertTrue(all(not t.is_alive() for t in p.workers))

    def test_monotonic_rate_statistics_and_real_fps_source(self):
        file = self.tmp / "fps.csv"
        file.write_text("fps,other\n54,0\n")
        with patch.dict(
            os.environ, GV_GAME_FPS_FILE=str(file), GV_GAME_FPS_BASELINE="60"
        ):
            fps, loss = performance.game_rate()
            self.assertEqual(fps, 54)
            self.assertAlmostEqual(loss, 10)
            os.utime(file, (2, 2))
            self.assertIsNone(performance.game_rate())
            file.write_text("nan")
            self.assertIsNone(performance.game_rate())
        t = performance.Timing()
        t.confidence = 0.9
        t.link_ms = 14
        for i in range(10):
            t.captures.append(i / 60)
            t.views.append(i / 30)
            t.predictions.append((i / 20, 0.001))
            t.gru.append(0.002)
            t.ages.append(0.008)
            t.add(
                "GRU", time.monotonic() - 0.012, 0.001, time.monotonic() - 0.003, True
            )
        t.outcome(100, 0)
        t.outcome(-20, 1)
        stats = t.counters()
        self.assertEqual(
            (stats["capture_fps"], stats["perception_hz"], stats["decisions_hz"]),
            (60, 30, 20),
        )
        self.assertEqual(
            (stats["reward"], stats["loops"], stats["frame_age_p95_ms"]), (80, 1, 8)
        )
        self.assertTrue(t.summary())

    def test_private_label_roundtrip_and_scoring(self):
        self.bgr[90:120, 110:136] = np.random.default_rng(5).integers(
            0, 250, (30, 26, 3), np.uint8
        )
        jpg = cv2.imencode(".jpg", self.bgr)[1].tobytes()
        c = coach.Coach(self.target.slug, "go", "key")
        try:
            for i in range(3):
                c.db.execute(
                    "insert into clips(session,step,jpg) values(?,?,?)", (c.id, i, jpg)
                )
            c.db.commit()
        finally:
            c.db.close()
        with self.assertRaises(ValueError):
            labels.export(50)
        with self.assertRaises(ValueError):
            labels.folder(-1)
        labels.main(["export", "1"])
        root = labels.export(1)
        labels.main("review 1 1 --box enemy 110 90 136 120".split())
        labels.main("review 1 2 --empty".split())
        with self.assertRaises(ValueError):
            labels.review(1, 3, [])
        with self.assertRaises(ValueError):
            labels.review(1, 3, [["enemy", 15, 0, 400, 30]])
        with self.assertRaises(ValueError):
            labels.Templates("different", [(1, 1)])
        with self.assertRaises(ValueError):
            labels.Templates(self.target.slug, [(1, 2)])
        t = labels.Templates(self.target.slug, [(1, 1)])
        results = labels.evaluate(1, t)
        self.assertEqual(
            (results["frames"], results["tp"], results["fp"], results["fn"]),
            (2, 1, 1, 0),
        )
        self.assertEqual(labels.evaluate(1, lambda image: [])["fn"], 1)
        storage.atomic(self.path, dict(kind="terraria", templates=[[1, 1]]))
        p = Pipeline(self.r, None, self.memory, None)
        self.assertTrue(p.detector.templates)
        frame = labels.image(root, 1)
        for i in range(2):
            self.tl.image(frame, started=self.t + i * 0.02)
            det = p.detector
            det.profile = replace(det.profile, kind="generic")
            view = det.inspect(frame, self.tl.latest(), "x", familiar=True)
        self.assertTrue(view.enemy)
        self.assertTrue(
            any(tr.confirmed and tr.source == "template" for tr in view.tracks)
        )
        (root / "labels/1.txt").write_text("1 1 0.2 0.12 0.11")
        with self.assertRaises(ValueError):
            list(labels.reviewed(root, 1))
        with self.assertRaises(Stop):
            Detector(Profile.load(self.target), self.target.slug)

    def test_managed_live_policy_keeps_model_off_critical_path(self):
        # Exercise startup, profile configuration, capture, perception, prediction,
        # the policy and input thread, and final session save, without X11.
        storage.atomic(
            self.path,
            dict(
                kind="platform",
                strategy=False,
                bindings={"sprint": "Shift_L"},
                combos=[["sprint", "jump"]],
                colors={"player": [200, 40, 80], "hud": [40, 200, 50]},
            ),
        )
        memory = self.layout.configured(self.target).memory(self.target)
        path = memory.path.with_suffix(".series.gru.npz")
        path.parent.mkdir(exist_ok=True, parents=True)
        self.checkpoint(path, labels=["still|none", "right|sprint+jump"])
        r = self.r
        r.temporal_enabled = True
        r.coach = None
        events = []
        owner = threading.get_ident()
        win = Mock(held=set(), pressed=False, request_help=False)

        def set_keys(keys):
            events.append((threading.get_ident(), set(keys)))
            win.held = set(keys)

        win.set_keys.side_effect = set_keys
        win.release.side_effect = lambda: win.held.clear()
        bgr = self.bgr
        bgr[95:110, 160:180] = (200, 40, 80)
        bgr[5:20, 20:35] = (40, 200, 50)

        def render():
            if events:
                r.stop.set()
            return bgr

        win.frame.side_effect = render
        r.seconds = 2
        with (
            patch.object(autoplay, "GameWindow", return_value=win),
            patch.object(
                autoplay,
                "warm",
                side_effect=AssertionError("unexpected language model"),
            ),
        ):
            r.run()
        self.assertEqual(events, [(owner, {"d", "Shift_L", "space"})])
        self.assertEqual(r.timing.rows[-1][0], "GRU")
        self.assertGreaterEqual(len(r.timing.gru), 6)
        self.assertFalse(win.held)
        self.assertTrue(all(not thread.is_alive() for thread in r.pipeline.workers))
        win.close.assert_called_once()
        self.assertEqual(coach.history(self.target.slug)[0][4], 1)

    def test_blocked_strategy_cannot_set_buttons_or_override_fresh_threat(self):
        a = self.action()
        c = self.ctrl
        c.plan(self.start)
        suggestion = Decision("try tool", "right", "attack", "hold")
        self.assertFalse(c.accept(suggestion, self.start, self.after()))
        self.assertEqual(c.plan(self.after()).move.button, "none")
        self.assertEqual(c.plan(self.after(enemy=(49, 48))).source, "Threat")
        for i in range(4):
            self.db.record("wall", "right|jump", "damage")
        wall = self.after(0.76, wall="right")
        attempt = c.plan(wall)
        self.assertEqual(attempt.move.button, "jump")
        c.applied(replace(a, view=wall, intent=attempt, sent=self.t + 0.76))
        self.assertIsNone(c.plan(self.after(1.8, wall="right")))
        self.assertTrue(c.stalled)

    def test_preview_review_never_sends_input_and_retries_expired_predictions(self):
        r = autoplay.Run(
            self.target,
            self.layout,
            "preview",
            "go",
            1,
            False,
            self.r.tell,
            threading.Event(),
            self.tl,
        )
        win = Mock(held=set(), pressed=False, request_help=False)
        win.frame.return_value = self.bgr
        r.seconds = 0.22
        move = Decision("saw target", "right", "none", "step")

        def decide(*args):
            time.sleep(0.012)
            return move

        with (
            patch.object(autoplay, "GameWindow", return_value=win),
            patch.object(autoplay, "warm", return_value=(Mock(), "demo")),
            patch.object(autoplay, "decide", side_effect=decide),
        ):
            r.run()
        self.assertGreater(r.confirmed, 0)
        self.assertFalse(r.sent)
        win.set_keys.assert_not_called()
        win.pointer.assert_not_called()
        self.assertTrue(r.timing.rows)
        self.assertEqual(r.finish_reason, "Session complete.")
        r.end = time.monotonic() + 3
        r.win = win
        r.retries = 1
        old = replace(self.start.frame, start=time.monotonic() - 10)
        with (
            patch.object(autoplay, "decide", return_value=move),
            self.assertRaises(autoplay.TransientView),
        ):
            r._review_frame(None, self.memory, "demo", self.bgr, old, None, "x")
        self.assertEqual(r.retry_checks, 1)
        self.assertGreaterEqual(r.timing.expired, 1)
        with patch.object(r, "tick"):
            r.recover("scene changed")
        self.assertIsNone(r.last_move)
        self.assertGreaterEqual(r.retries, 2)

    def test_preview_learned_step_check_and_error(self):
        from gamesight.learning import Outcomes

        r = self.r
        r.mode = "preview"
        r.live = False
        r.outcomes = Outcomes(self.memory, "goal")
        r.win.frame.return_value = self.bgr
        r.win.focused.return_value = (True, 1)
        r.observer = Mock()
        r.observer.hints.return_value = "nearby"
        move = Decision("jump", "left", "jump", "step")
        with (
            patch.object(self.memory, "predict", return_value=("left|jump", "step")),
            patch.object(autoplay, "verified_step", return_value=move),
        ):
            actual, _, _, learned = r._review_frame(
                None, self.memory, "test", self.bgr, self.start.frame, None, "test"
            )
        self.assertEqual(move, actual)
        self.assertTrue(learned)
        with (
            patch.object(autoplay, "decide", side_effect=RuntimeError("oom")),
            self.assertRaises(autoplay.TransientView),
        ):
            r._review_frame(
                None, self.memory, "test", self.bgr, self.start.frame, None, "test"
            )
        r.win.set_keys.assert_not_called()

    def test_late_death_is_a_session_penalty_not_an_invented_action(self):
        p = Pipeline(self.r, None, self.memory, None)
        self.r.coach = c = coach.Coach("test", "go", "key")
        ctrl = p.controller
        ctrl.environmental_loss(self.start, None)
        dead = self.after(2, unsafe=True, death=True, active=False)
        try:
            self.assertIsNone(ctrl.environmental_loss(dead, None))
            self.assertEqual(ctrl.environmental_loss(dead, None), "death")
            self.assertIsNone(ctrl.environmental_loss(dead, None))
            for _ in range(2):
                p.event(dead, "death", -100)
            self.assertEqual(self.r.reward_total, -100)
            self.assertEqual(
                c.db.execute("select count(*) from transitions").fetchone()[0], 0
            )
            self.assertEqual(
                c.db.execute("select count(*) from session_events").fetchone()[0], 1
            )
            self.assertFalse(p.replay.samples)
            ctrl.environmental_loss(self.after(3), None)
            self.assertEqual(
                ctrl.environmental_loss(self.after(3.1, lost_health=True), None),
                "damage",
            )
            self.assertIsNone(
                ctrl.environmental_loss(
                    self.after(3.2, lost_health=True), (None, "damage", "")
                )
            )
            self.r.timing.setback(-100)
            self.assertEqual(self.r.timing.counters()["unassigned_setbacks"], 1)
        finally:
            c.db.close()

    def test_quarantine_first_checkpoint_on_regression(self):
        path = self.checkpoint(self.tmp / "test.npz")
        t = Trial(path, "explore")
        for i in range(12):
            t.result(self.action("GRU"), -20)
        self.assertTrue(t.finish())
        self.assertFalse(path.exists())
        self.assertTrue(path.with_suffix(".quarantined.npz").exists())

    def test_occluded_marker_and_distinct_targets(self):
        from gamesight.profiles import locate

        img = np.zeros((374, 640, 3), np.uint8)
        # The label above the approaching player cuts across this small marker.
        gold = (32, 189, 255)
        img[187:193, 139:149] = gold
        img[199:211, 132:156] = gold
        self.assertIsNone(locate(img, gold))
        self.assertIsNotNone(locate(img, gold, fragmented=True))
        img[180:190, 179:194] = gold
        self.assertIsNone(locate(img, gold, fragmented=True))

    def test_motion_opposite_command_never_earns_progress(self):
        action = self.action(resource=(20, 50))
        result = outcome(action, self.after(player=(35, 50), resource=(20, 50)))
        self.assertNotEqual((result or (None,))[0], "progress")

    def test_wait_advice_cannot_mask_fresh_projectile(self):
        wait = Decision("pause", "still", "none", "tap")
        self.assertFalse(self.ctrl.accept(wait, self.start, self.start))
        self.assertEqual(self.ctrl.plan(self.start).move.direction, "right")
        self.assertEqual(self.ctrl.plan(self.after(incoming=True)).source, "Threat")

    def test_blocked_journal_timeout_does_not_race_close(self):
        p = Pipeline(self.r, None, self.memory, None)
        started = threading.Event()
        resume = threading.Event()
        closed = threading.Event()

        def blocked():
            started.set()
            resume.wait(2)

        self.r.coach = Mock()
        self.r.coach.db.close.side_effect = closed.set
        writer = p.worker(p.journal)
        p.record(blocked)
        self.assertTrue(started.wait(1))
        with self.assertRaisesRegex(Stop, "Journal timeout"):
            p.drain(writer, timeout=0.01)
        self.assertTrue(self.r.journal_pending)
        self.assertFalse(closed.is_set())
        resume.set()
        self.assertTrue(closed.wait(1))
        self.assertFalse(writer.is_alive())

    def test_prediction_expiry_and_action_allowlist(self):
        p = Pipeline(self.r, None, self.memory, None)
        p.latest = self.start
        a = self.action("Policy")
        p.execute(self.start, 0, replace(a.intent, deadline=self.t - 0.1), 0)
        self.assertEqual(self.r.timing.expired, 1)
        self.r.win.set_keys.assert_not_called()
        unknown = self.after(example=("left|unknown", "tap", "GRU"), confidence=0.98)
        self.assertEqual(self.ctrl.plan(unknown).move.direction, "right")
        self.init("collect")
        conflict = self.after(
            example=("left|none", "tap", "GRU"), confidence=0.98, resource=(70, 50)
        )
        self.assertEqual(self.ctrl.plan(conflict).move.direction, "right")
