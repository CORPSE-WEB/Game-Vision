"""Exercise optional worker boundaries with offline data and isolated model doubles."""

import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, MagicMock, patch
from contextlib import redirect_stdout

import cv2
import numpy as np

from gamesight import models, research, storage, autoplay, portal, voice
from gamesight.controls import Mapping, Target
from gamesight.frames import Timeline
from gamesight.backend import lab, yolox, vision
from gamesight.observe import Stop


class Offline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(storage, "DATA", self.tmp))
        self.enterContext(patch.object(models, "ROOT", self.tmp))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.tmp)))
        self.stop = threading.Event()
        self.frame = np.full((240, 320, 3), 80, np.uint8)
        self.jpg = cv2.imencode(".jpg", self.frame)[1].tobytes()
        self.timeline = Timeline()
        self.timeline.image(self.frame)
        self.layout = Mapping.preset("WASD")
        self.target = Target(1, 2, "test", "fixture", "game", "test")
        self.mem = self.layout.memory(self.target)
        self.messages = []

    def test_coordinator_no_cloud_no_redirects(self):
        available = set(models.DEFAULTS.values())
        ai = Mock()
        ai.list.return_value = NS(models=[NS(model=k) for k in available])
        storage.atomic(self.tmp / "config.json", {"models": {"vision": "unavailable"}})
        with (
            patch.object(models, "client", return_value=ai),
            patch.object(models.httpx, "post") as post,
        ):
            post.return_value.json.return_value = {"capabilities": ["vision"]}
            self.assertEqual(models.apply_local_defaults(), models.DEFAULTS)
            self.assertTrue((self.tmp / "config.before-gemma.json").exists())
            self.assertTrue(
                all(
                    c.kwargs["trust_env"] is False and not c.kwargs["follow_redirects"]
                    for c in post.call_args_list
                )
            )
            for info in [
                {"remote_host": "example.invalid"},
                {"capabilities": ["embedding"]},
            ]:
                post.return_value.json.return_value = info
                self.assertFalse(
                    models.supports(ai, models.DEFAULTS["vision"], "vision")
                )
                with self.assertRaises(RuntimeError):
                    models.apply_local_defaults()
            ai.list.return_value = NS(models=[])
            with self.assertRaises(RuntimeError):
                models.apply_local_defaults()
            self.assertFalse(models.supports(ai, "a-cloud", "vision"))
            storage.atomic(self.tmp / "config.json", {"local_only": False})
            with self.assertRaises(ValueError):
                models.config()

    def test_real_lesson_sampling_keeps_button_intent_private(self):
        r = autoplay.Run(
            self.target,
            self.layout,
            "teach",
            "Collect",
            2,
            True,
            self.messages.append,
            self.stop,
            self.timeline,
        )
        r.win = Mock()
        r.win.movement.return_value = [False, True] + [False] * 6
        r.win.pointer_sample.side_effect = [
            (125, 66, 640, 480, 1),
            (128, 60, 640, 480, 0),
        ]
        r.win.frame.return_value = self.frame
        r.guard = Mock()
        r.tick = Mock(side_effect=[None, Stop("stop")])
        with self.assertRaises(Stop):
            r.lesson(self.mem)
        from sqlite3 import connect
        from contextlib import closing

        with closing(connect(self.mem.path.with_suffix(".series.db"))) as db:
            rows = list(
                db.execute("SELECT source,action,result from samples order by id")
            )
        self.assertEqual(
            [(a, b) for a, b, c in rows],
            [("teach", "right|aim_attack"), ("teach", "right|none")],
        )
        self.assertEqual(json.loads(rows[-1][2])["dx"], 3)
        r.win.set_keys.assert_not_called()
        r.mode = "predict"
        with self.assertRaisesRegex(Stop, "five"):
            r.lesson(self.mem)
        for _ in range(6):
            self.mem.add(self.mem.x[0], "right|none")
        r.tick = Mock(side_effect=Stop("predict once"))
        with self.assertRaises(Stop):
            r.lesson(self.mem)
        self.assertIn("Prediction", self.timeline.detail)
        r.win.set_keys.assert_not_called()

    def test_local_observer_handshake_and_cancel(self):
        proc = MagicMock()
        proc.poll.return_value = None
        proc.stdout = io.BytesIO(b'GV [["enemy",0.4,0.3,0.6,0.4,0.91]]\n')
        proc.stdin = io.BytesIO()
        with patch.object(lab.subprocess, "Popen", return_value=proc):
            obs = lab.Observer("yolox:local.onnx", self.timeline, self.messages.append)
            try:
                f = self.timeline.latest()
                obs.hints(f)
                until = time.monotonic() + 1
                while (
                    not getattr(self.timeline, "lab_overlay", (0, []))[1]
                    and time.monotonic() < until
                ):
                    self.stop.wait(0.003)
                self.assertIn("enemy near 50%", obs.hints(f))
                self.assertEqual(base64.b64decode(proc.stdin.getvalue()), f.jpg)
            finally:
                obs.close()
            self.assertFalse(obs.thread.is_alive())
            self.assertEqual(self.timeline.lab_overlay, (0, []))
            self.assertTrue(proc.stdin.closed)
            proc.kill.assert_called()

    def test_optional_yolox_and_benchmark_cleanup(self):
        r = NS(
            lab_enabled=True,
            demo_controller=False,
            target=self.target,
            prompt_goal="Test",
            manual_memory=self.mem,
            tell=self.messages.append,
            timeline=self.timeline,
        )
        path = self.mem.path.with_suffix(".yolox.onnx")
        path.parent.mkdir(exist_ok=True)
        path.touch()
        storage.atomic(path.with_suffix(".json"), ["enemy"])
        with patch.object(lab, "Observer") as backend:
            self.assertIs(lab.open_observer(r), backend.return_value)
            self.assertIn("yolox:", backend.call_args.args[0])
            backend.side_effect = OSError()
            self.assertIsNone(lab.open_observer(r))
        ai = Mock()
        ai.list.return_value = NS(models=[NS(model=models.DEFAULTS["vision"])])
        with (
            patch.object(models, "client", return_value=ai),
            patch.object(models, "supports", return_value=True),
            patch.object(
                vision,
                "decide",
                side_effect=[
                    vision.Decision("walk", "left", "none", "tap"),
                    RuntimeError("oom"),
                ],
            ),
        ):
            for _ in range(2):
                lab.benchmark(
                    self.timeline.latest(),
                    self.layout,
                    "go",
                    self.messages.append,
                    self.stop,
                )
                self.assertEqual(ai.generate.call_args.kwargs["keep_alive"], 0)
        self.assertIn("RuntimeError", self.messages[-1])
        self.assertEqual(ai.generate.call_count, 4)

    def test_decoded_yolox_runtime_nms_and_canvas_reuse(self):
        path = self.tmp / "item.onnx"
        storage.atomic(path.with_suffix(".json"), ["enemy", "projectile"])
        raw = np.asarray(
            [
                [
                    [208, 156, 104, 104, 1, 0.95, 0.1],
                    [208, 156, 104, 104, 1, 0.94, 0.1],
                    [208, 156, 104, 104, 0.9, 0.1, 0.96],
                    [211, 157, 100, 102, 2, 0.1, 0.45],
                    [211, 157, 100, 102, np.nan, 0.95, 0.1],
                ]
            ],
            np.float32,
        )
        ort = Mock()
        runtime = ort.InferenceSession.return_value
        runtime.get_inputs.return_value = [NS(name="image")]
        runtime.run.return_value = [raw]
        with (
            patch.dict(os.environ, GV_ONNX_RUNTIME="1"),
            patch.dict(sys.modules, onnxruntime=ort),
        ):
            detector = yolox.Detector(path)
            boxes = detector(self.frame)
            self.assertEqual([v[0] for v in boxes], ["enemy", "projectile"])
            self.assertAlmostEqual(boxes[0][-1], 0.95)
            canvas = detector.canvas
            detector(self.frame[:50])
            self.assertIs(canvas, detector.canvas)
            self.assertTrue(np.all(canvas[100:] == 114))
            self.assertEqual(
                ort.InferenceSession.call_args.kwargs["providers"],
                ["CPUExecutionProvider"],
            )
            ort.InferenceSession.side_effect = RuntimeError("unsupported")
            with patch.object(cv2.dnn, "readNetFromONNX") as opencv:
                opencv.return_value.forward.return_value = raw
                self.assertEqual(yolox.Detector(path)(self.frame), boxes)
            storage.atomic(path.with_suffix(".json"), ["invalid/class"])
            with self.assertRaises(ValueError):
                yolox.Detector(path)
        many = np.repeat(raw[:, 0:1], 600, axis=1)
        self.assertEqual(len(yolox.decode(many, ["one", "two"], self.frame.shape)), 1)

    def test_observer_filters_ocr_and_disables_extra_work(self):
        from gamesight.backend import lab_worker as worker

        sample = base64.b64encode(self.jpg).decode() + "\n"
        engine = Mock()
        engine.return_value = NS(
            txts=["inventory", "private", "settings"],
            boxes=[np.array([[20, 10], [30, 20]])] * 3,
            scores=[0.85, 1, 0.2],
        )
        rc = NS(RapidOCR=Mock(return_value=engine))
        with (
            patch.dict(sys.modules, rapidocr=rc),
            patch.object(sys, "stdin", io.StringIO(sample * 2)),
            redirect_stdout(io.StringIO()) as out,
        ):
            worker.observe("hud")
            self.assertEqual(out.getvalue().count("inventory"), 2)
            self.assertNotIn("private", out.getvalue())
            self.assertNotIn("settings", out.getvalue())
        with (
            patch.dict(os.environ, GV_DETECTOR_OCR="0"),
            patch.object(sys, "stdin", io.StringIO(sample * 2)),
            patch.object(yolox, "Detector") as model,
            redirect_stdout(io.StringIO()) as out,
        ):
            model.return_value.side_effect = [
                [["enemy", 0.1, 0.2, 0.3, 0.4, 0.8]],
                RuntimeError("test failure"),
            ]
            worker.observe("yolox:trusted.onnx")
            self.assertIn("enemy", out.getvalue())
            self.assertIn("disabled", out.getvalue())

    def test_mlp_validation_and_same_score_retains_checkpoint(self):
        from gamesight.backend import lab_worker as worker

        samples = np.arange(200) % 2
        data = np.repeat((samples * 255)[:, None], 160, 1)
        source = self.tmp / "lesson.npz"
        # Deterministic linear separator emulating the two trained layers.
        net = Mock()
        net.coefs_ = [np.ones((160, 48)), np.ones((48, 1))]
        net.intercepts_ = [np.zeros(48), np.zeros(1)]
        net.classes_ = np.array([0, 1])
        net.predict.side_effect = lambda x: (x[:, 0] > 0).astype(int)
        fake = NS(MLPClassifier=Mock(return_value=net))
        with (
            patch.dict(sys.modules, {"sklearn.neural_network": fake}),
            patch.object(worker, "DATA", self.tmp),
            redirect_stdout(io.StringIO()) as out,
        ):
            np.savez(source, features=data[:4], actions=samples[:4])
            worker.train(source)
            net.fit.assert_not_called()
            np.savez(source, features=data, actions=samples)
            worker.train(source)
            checkpoint = self.tmp / "policies/lesson.npz"
            self.assertTrue(checkpoint.is_file())
            worker.train(source)
            self.assertIn("Keeping previous", out.getvalue())
            net.predict.side_effect = lambda x: np.zeros(len(x))
            worker.train(source)
            self.assertIn("Rejected", out.getvalue())

    def test_local_commentary_index_and_search(self):
        from gamesight.backend import lab_worker as worker

        model = Mock()
        model.transcribe.return_value = {
            "segments": [{"start": 70, "text": "Jump here"}]
        }
        encoder = Mock()
        encoder.encode.return_value = np.ones((1, 4))
        faiss = Mock()
        faiss.read_index.return_value.search.return_value = ([[0.9]], [[0]])
        deps = dict(
            whisper=NS(load_model=lambda *a, **k: model),
            scenedetect=NS(detect=lambda *a: [], ContentDetector=Mock()),
            faiss=faiss,
            sentence_transformers=NS(SentenceTransformer=lambda *a, **k: encoder),
        )
        with (
            patch.dict(sys.modules, deps),
            patch.object(worker, "DATA", self.tmp),
            redirect_stdout(io.StringIO()) as out,
        ):
            worker.index_video("demo.avi", "game")
            worker.search("game", "where?")
            self.assertIn("1m10s · 0.90 · Jump here", out.getvalue())
            self.assertTrue(faiss.write_index.called)

    def test_guides_video_preview_and_cancel(self):
        r = research
        with patch.object(r.httpx, "stream") as http:
            response = http.return_value.__enter__.return_value
            response.iter_bytes.return_value = [b"first", b"second"]
            self.assertEqual(r.fetch("https://en.wikipedia.org/"), b"firstsecond")
            response.iter_bytes.return_value = [bytes(4000001)]
            with self.assertRaises(ValueError):
                r.fetch("https://example.invalid")

        def source(url):
            if "appdetails" in url:
                return b'{"2":{"data":{"about_the_game":"<b>Play</b>"}}}'
            if "sharedfiles/" in url:
                return b'<div class="subSectionDesc">Collect gems</div>'
            if "community" in url:
                return b"sharedfiles/filedetails/?id=3"
            if "/wiki/" in url:
                return b'<h2 id="Gameplay">Game</h2>Drive</section>'
            if "summary" in url:
                return b'{"extract":"A game"}'
            if "ytimg" in url:
                return self.jpg
            return b'{"events":[{"segs":[{"utf8":"Jump"}]}]}'

        with (
            patch.object(r.tips, "catalog", return_value=[("Grid", "2", "")]),
            patch.object(r, "fetch", side_effect=source),
        ):
            sources = [v for k, v in r.guides("Grid", self.stop)]
            self.assertEqual(
                sources, ["Play", "Collect gems", "Collect gems", "Drive", "A game"]
            )
            fmt = dict(
                protocol="mhtml",
                fragments=[dict(url="https://i.ytimg.com/one")],
                width=160,
                height=90,
            )
            info = dict(
                formats=[fmt],
                subtitles=dict(
                    en=[dict(ext="json3", url="https://www.youtube.com/sub")]
                ),
            )
            self.assertEqual(len(list(r.frames(info))), 2)
            self.assertIn("Jump", r.captions(info))
        with patch.object(r.subprocess, "Popen") as factory:
            job = factory.return_value.__enter__.return_value
            job.communicate.side_effect = [
                subprocess.TimeoutExpired("fixture", 0.4),
                (b'{"id":"1"}', None),
            ]
            self.assertEqual(r.youtube("x", self.stop, True), {"id": "1"})
            self.stop.set()
            job.poll.return_value = None
            self.assertEqual(r.youtube("x", self.stop), {})
            job.kill.assert_called_once()

    def test_guide_update_keeps_controls_and_local_sources(self):
        r = research

        def fake(query, stop, flat=False):
            entries = [
                dict(id=str(i), channel=str(i), title="Grid Expert Keyboard Controls")
                for i in range(3)
            ]
            return dict(entries=entries) if flat else entries[int(query[-1])]

        reply = {
            "goal": "Collect gems",
            "skills": ["Jump at a wall"],
            "comparison": "Both jump.",
        }
        ai = Mock()
        ai.chat.return_value = NS(message=NS(content=json.dumps(reply)))
        storage.atomic(
            r.path("Grid"),
            dict(
                control_version=2,
                keys=list(self.layout.keys),
                labels=list(self.layout.labels),
            ),
        )
        with (
            patch.object(r, "guides", return_value=[("offline", "Jump")]),
            patch.object(r, "youtube", side_effect=fake),
            patch.object(r, "frames", return_value=[self.jpg]),
            patch.object(models, "client", return_value=ai),
            patch.object(models, "select", return_value="local"),
        ):
            result = r.study("Grid", "", self.stop, self.messages.append, live=True)
            self.assertEqual(result["keys"], list(self.layout.keys))
            self.assertEqual(result["frames"], 3)
            self.assertEqual(result["comparison"], "Both jump.")
            self.assertEqual(r.load("Grid")["skills"], reply["skills"])
            self.stop.set()
            self.assertFalse(r.study("Grid", "", self.stop, self.messages.append))
            ai.chat.assert_called_once()
        with self.assertRaises(ValueError):
            r.study("Grid", "x", self.stop, self.messages.append)

    def test_portal_fd_closes_on_startup_failure_or_stop(self):
        # Only the window-source portal may pass these checks. No real IPC.
        dbus = MagicMock()
        dbus.mainloop.glib = MagicMock()
        bus = dbus.SessionBus.return_value
        bus.get_unique_name.return_value = ":3"

        def connect(done, *args, **kw):
            bus.done = done
            return Mock()

        bus.add_signal_receiver.side_effect = connect
        cast = dbus.Interface.return_value
        source = {"source_type": 2}
        cast.CreateSession.side_effect = lambda *args: bus.done(
            0, {"session_handle": "/test"}
        )
        cast.SelectSources.side_effect = lambda *args: bus.done(0, {})
        cast.Start.side_effect = lambda *args: bus.done(0, {"streams": [(11, source)]})
        cast.OpenPipeWireRemote.return_value.take.return_value = 41
        gst = MagicMock(SECOND=100)
        pipe = gst.parse_launch.return_value
        frame = Mock()
        frame.get_buffer.return_value.extract_dup.return_value = bytes(800 * 450 * 3)
        pipe.get_by_name.return_value.emit.side_effect = [frame, None]
        deps = {
            "dbus": dbus,
            "dbus.mainloop": dbus.mainloop,
            "dbus.mainloop.glib": dbus.mainloop.glib,
            "gi": MagicMock(),
            "gi.repository": NS(GLib=MagicMock(), Gst=gst),
        }
        with (
            patch.dict(sys.modules, deps),
            patch.object(portal.os, "close") as close,
            patch.object(sys, "stdout", NS(buffer=io.BytesIO())),
        ):
            with self.assertRaisesRegex(RuntimeError, "No PipeWire"):
                portal.stream()
            self.assertEqual(sys.stdout.buffer.tell(), 800 * 450 * 3)
            close.assert_called_once_with(41)
            self.assertIn("drop=true max-buffers=1", gst.parse_launch.call_args.args[0])
            pipe.set_state.assert_called_with(gst.State.NULL)
            gst.parse_launch.side_effect = ValueError()
            with self.assertRaises(ValueError):
                portal.stream()
            self.assertEqual(close.call_count, 2)
            source["source_type"] = 1
            with self.assertRaisesRegex(RuntimeError, "one window"):
                portal.stream()
            self.assertEqual(close.call_count, 2)
            cast.CreateSession.side_effect = lambda *args: bus.done(1, {})
            with self.assertRaisesRegex(RuntimeError, "denied"):
                portal.stream()

    def test_portal_observe_no_input_during_model_and_end_of_pipe(self):
        proc = MagicMock()
        child = proc.__enter__.return_value
        packet = bytes(800 * 450 * 3)
        child.stdout.read.side_effect = [packet, packet, b""]
        child.stderr.read.return_value = b"disconnected"
        ai = Mock()
        ai.chat.return_value = NS(message=NS(content="world"))
        import queue

        def completed(fn, *args):
            q = queue.Queue()
            q.put(fn(*args))
            return q

        with (
            patch.object(portal.subprocess, "Popen", return_value=proc),
            patch.object(models, "client", return_value=ai),
            patch.object(models, "select", return_value="gemma4"),
            patch.object(autoplay, "task", side_effect=completed),
        ):
            with self.assertRaisesRegex(RuntimeError, "disconnected"):
                portal.watch(self.stop, self.timeline, self.messages.append, "collect")
        child.terminate.assert_called_once()
        ai.chat.assert_called_once()
        self.assertIn("world", self.messages)

    def test_voice_cannot_request_unapproved_play(self):
        response = NS(stdout=b'{"t":"play"}')
        with patch.object(voice.subprocess, "run", return_value=response):
            self.assertEqual(voice.listen(), "")
            response.stdout = b'{"t":"stop"}'
            self.assertEqual(voice.decode(b"test"), "stop")
        import queue

        app = Mock(listening=False, worker=None)
        for word in voice.COMMANDS:
            q = queue.Queue()
            q.put(word)
            with (
                patch.object(autoplay, "task", return_value=q),
                patch.object(voice, "speak"),
                patch("gamesight.studio.studio"),
            ):
                voice.microphone(app)
                self.assertFalse(app.listening)
        app.stop_run.assert_called_once()
        app.performance.assert_called_once()
        app.start.assert_not_called()
