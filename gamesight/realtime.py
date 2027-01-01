"""Single-producer latest-value pipelines. Only the session owner can send input."""

import queue
import threading
import time
from contextlib import closing, nullcontext

import cv2

from . import tracking
from .backend.vision import GameplayUncertain, RouteNotes
from .controls import GameWindow
from .frames import preview
from .motion import Lane
from .observe import FocusAway, Stop, TransientView
from .profiles import Detector, Profile
from .reflex import Applied, Controller, Replay

MAX_FRAME = 0.10
# A retiring session may still be in a bounded HTTP call. Never start a second one.
inference_slot = threading.Lock()


def advise(ai, model, jpg, layout, goal, mouse, previous, notes, fps):
    from .autoplay import decide

    return decide(
        ai,
        preview(jpg, 512 if fps else 384),
        layout,
        goal,
        mouse,
        previous,
        None,
        RouteNotes(notes[:320]),
        None,
        model,
    )


class Strategy:
    """At most one local request. Only the policy worker reads results."""

    def __init__(self, r, ai, model):
        self.r = r
        self.ai, self.model = ai, model
        self.pending = self.origin = None
        self.due = self.failures = 0
        self.disabled = False

    def request(self, v, notes):
        from .autoplay import warm

        try:
            if self.model is None:
                self.ai, self.model = warm()
            if (
                self.r.background
                and v.example
                and not self.r.first_person
                and not self.r.target.browser
                and self.previous is not None
            ):
                from .autoplay import verified_step

                name = v.example[0].split("|")[0]
                if name in ("left", "right", "up", "down"):
                    return verified_step(
                        self.ai, self.model, self.previous.jpg, v.frame.jpg, name
                    )
            return advise(
                self.ai,
                self.model,
                v.frame.jpg,
                self.r.allowed,
                self.r.prompt_goal,
                self.r.mouse,
                self.r.previous,
                notes,
                self.r.first_person,
            )
        finally:
            inference_slot.release()

    def update(self, c, v):
        from .autoplay import task, pop

        r = self.r
        now = time.monotonic()
        if c.replan:
            c.replan = False
            self.due = min(self.due, now)
        if self.pending is not None:
            if self.pending.empty():
                return
            pending, self.pending = self.pending, None
            r.timing.inference.append(now - self.started)
            try:
                review = pop(pending)
                self.failures = 0
                if self.ai is not None:
                    r.manual_ai, r.manual_model = self.ai, self.model
                if c.accept(review, self.origin, v):
                    if r.last_pause and not c.stalled:
                        r.tell("Gameplay confirmed. Resuming.")
                        r.last_pause = ""
                    r.last_observation = review.evidence
                    self.due = now + (
                        5
                        if v.active
                        else 0.65 if r.first_person or r.target.browser else 1.5
                    )
                else:
                    r.timing.expired += 1
                    self.due = now + 0.25
            except GameplayUncertain as exc:
                if self.origin.epoch == v.epoch and now - self.origin.frame.start <= 3:
                    c.advice = None
                    if not r.last_pause:
                        r.tell("Input paused · " + str(exc)[:100])
                    r.last_pause = str(exc)
                self.due = now + 1
            except Exception as exc:
                self.failures += 1
                self.disabled = any(
                    x in str(exc).lower()
                    for x in (
                        "out of memory",
                        "allocation failed",
                        "insufficient memory",
                        "oom",
                    )
                )
                self.due = now + min(60, 2 ** min(6, self.failures))
                r.tell(
                    "Local strategy unavailable · "
                    + type(exc).__name__
                    + (
                        " · GPU memory limit, using vision rules"
                        if self.disabled
                        else " · retry scheduled"
                    )
                )
        if (
            v.unsafe
            or (c.profile.kind != "generic" and not v.active)
            or now < self.due
            or self.disabled
            or not c.profile.strategy
            or (c.stalled and (c.recovery >= 2 or c.blocked_reviews >= 2))
            or r.searching is not None
            or (v.active and c.route and not c.stalled and not r.practice)
        ):
            return
        if not inference_slot.acquire(False):
            return
        if c.stalled:
            c.blocked_reviews += 1
        self.started = now
        self.previous = None
        if r.background and v.example:
            frames = r.timeline.snapshot()
            self.previous = next(
                (f for f in reversed(frames) if 0 < v.frame.start - f.start <= 0.1),
                None,
            )
        self.origin = v
        self.pending = task(
            self.request,
            v,
            " ".join(
                [
                    getattr(r, "guide_notes", "")[:150],
                    r.advice[:100],
                    "Route blocked" if c.stalled else "",
                ]
            ),
        )


class Pipeline:
    def __init__(self, r, ai, memory, model):
        self.r = r
        self.memory = memory
        self.profile = Profile.load(r.target)
        self.detector = Detector(self.profile)
        self.replay = Replay(memory, r.target.slug, r.goal, self.profile)
        self.controller = Controller(r, self.profile, self.replay)
        self.strategy = Strategy(r, ai, model)
        self.raw, self.views, self.commands, self.sent = (
            queue.Queue(1) for _ in range(4)
        )
        self.events = queue.Queue(128)
        self.errors = queue.SimpleQueue()
        self.done = threading.Event()
        self.workers = []
        self.latest = None
        self.invalid = 0
        self.current = None
        self.last_command = 0
        self.last_frame = 0

    def worker(self, fn):
        def run():
            try:
                fn()
            except Exception as exc:
                self.errors.put(exc)
                self.done.set()

        thread = threading.Thread(target=run, name="game " + fn.__name__, daemon=True)
        thread.start()
        self.workers.append(thread)
        return thread

    def publish(self, channel, item):
        if Lane.replace(channel, item):
            self.r.timing.dropped += 1

    def capture(self):
        r = self.r
        # The Xlib socket and key state of the input worker never cross threads.
        native = isinstance(r.win, GameWindow)
        reader = (
            closing(GameWindow(r.target, r.allowed)) if native else nullcontext(r.win)
        )
        with reader as src:
            if native:
                src.win = src.client

                def validate():
                    if not src.focused()[0]:
                        raise FocusAway()

            period = 1 / max(15, min(60, r.capture_fps))
            while not self.done.is_set() and not r.stop.is_set():
                start = time.monotonic()
                try:
                    if native:
                        validate()
                        frame = src.read_frame(validate)
                    else:
                        frame = src.frame()
                    if time.monotonic() - start > MAX_FRAME:
                        raise TransientView("Capture deadline missed")
                    self.publish(self.raw, (start, frame, self.invalid))
                except TransientView as exc:
                    self.invalid += 1
                    if not r.last_pause:
                        r.tell("Input paused · " + str(exc)[:100])
                    r.last_pause = str(exc)
                    self.publish(self.raw, (start, None, self.invalid))
                self.done.wait(max(0, period - (time.monotonic() - start)))

    def vision(self):
        r = self.r
        check_at = 0
        example = None
        generation = 0
        if r.fast is not None:
            r.fast.reset()
        while not self.done.is_set():
            try:
                start, image, gen = self.raw.get(timeout=0.05)
            except queue.Empty:
                continue
            if gen != generation:
                self.detector.reset()
                generation = gen
                if r.fast is not None:
                    r.fast.reset()
                example = None
                check_at = 0
            if image is None or time.monotonic() - start > MAX_FRAME:
                continue
            h, w = image.shape[:2]
            if w > 640:
                image = cv2.resize(
                    image,
                    (640, max(1, round(640 * h / w))),
                    interpolation=cv2.INTER_AREA,
                )
            r.timeline.image(image, r.timeline.detail, started=start)
            cap = r.timeline.latest()
            if r.observer:
                r.observer.hints(cap)
            stamp, boxes = getattr(r.timeline, "lab_overlay", (0, []))
            scene = r.outcomes.context(image)
            markers = (
                tracking.objects(image)
                if self.profile.kind == "generic" and len(r.allowed.moves) == 9
                else {}
            )
            if (
                self.detector.previous is not None
                and cv2.absdiff(self.detector.previous.gray, cap.gray).mean() > 40
            ):
                check_at = 0
                if r.fast is not None:
                    r.fast.reset()
            if start >= check_at:
                check_at = start + 0.08
                match = self.memory.predict(image)
                example = (*match, "Learned") if match else None
            candidate = example
            if r.fast is not None:
                try:
                    result = r.fast.predict(image, start)
                    if result:
                        name, conf = result
                        if conf >= 0.8:
                            candidate = (name, r.fast.timing.get(name, "tap"), "GRU")
                except Exception as exc:
                    r.fast = None
                    r.tell("Temporal model disabled · " + type(exc).__name__)
            v = self.detector.inspect(
                image,
                cap,
                scene,
                boxes if 0 <= start - stamp < 0.1 else (),
                markers,
                candidate,
            )
            self.latest = v
            self.publish(self.views, (v, gen))

    def record(self, fn, *args):
        try:
            self.events.put_nowait((fn, args))
        except queue.Full:
            raise Stop("Recording stalled. Controls released.")

    def journal(self):
        # Exclusive ownership from worker startup until join, then hand back for close.
        while True:
            item = self.events.get()
            if item is None:
                return
            fn, args = item
            fn(*args)

    def feedback(self, a, event, evidence, v):
        r = self.r
        reward = self.profile.rewards[event]
        result = "progress" if reward > 0 else "blocked"
        label = a.intent.label
        if r.coach:
            r.coach.result(a.step, result, event, reward)
            r.coach.observed(a.step, v.frame.index, evidence)
            r.coach.feedback(a.view.scene, label, result, event, v.scene)
        r.rewards.record(r.target.slug, a.view.scene, label, event, reward)
        r.reward_total += reward
        r.outcomes.moves.add(label)
        r.outcomes.record(a.view.scene, label, result)
        r.terrain_shifts += int(evidence == "terrain")
        r.marker_moves += int(evidence in ("marker", "distance"))
        if r.coach:
            r.coach.snapshot(r, v.frame, event)

    def policy(self):
        c = self.controller
        r = self.r
        while not self.done.is_set():
            try:
                v, gen = self.views.get(timeout=0.05)
            except queue.Empty:
                continue
            now = time.monotonic()
            if now - v.frame.start > MAX_FRAME or gen != self.invalid:
                r.timing.expired += 1
                continue
            try:
                c.applied(self.sent.get_nowait())
            except queue.Empty:
                pass
            credit = c.evaluate(v)
            if credit:
                self.record(self.feedback, *credit, v)
            self.strategy.update(c, v)
            intent = c.plan(v)
            cost = time.monotonic() - now
            r.timing.predictions.append((now, cost))
            self.publish(self.commands, (v, gen, intent, cost))

    def release(self):
        r = self.r
        if r.win.held or getattr(r.win, "pressed", False) is True:
            r.win.release()
        if self.current and r.coach:
            self.record(r.coach.ended, self.current.step, time.monotonic())
        self.current = None

    def execute(self, v, gen, intent, cost):
        r = self.r
        start = v.frame.start
        now = time.monotonic()
        latest = self.latest
        if v.unsafe:
            self.release()
            return
        if (
            gen != self.invalid
            or latest is None
            or latest.epoch != v.epoch
            or latest.frame.index != v.frame.index
            or v.frame.index <= self.last_frame
            or now - start > MAX_FRAME
        ):
            r.timing.expired += 1
            self.release()
            return
        self.last_frame = v.frame.index
        self.last_command = start
        if not self.sent.empty():
            return
        if self.current and now < r.held_until:
            old = self.current.intent
            if intent is not None and (
                intent.label == old.label or intent.priority < old.priority
            ):
                return
        if self.current:
            self.release()
        # A continuity hint may maintain a live hold, never re-arm a released one.
        if intent is None or intent.maintain:
            return

        def valid():
            # Checking the X server can itself block long enough to retire this view.
            return (
                not self.done.is_set()
                and not r.stop.is_set()
                and gen == self.invalid
                and time.monotonic() - start <= MAX_FRAME
                and self.latest is v
            )

        if (
            not valid()
            or r.act(intent.move, intent.source, intent.extra, valid=valid) is False
        ):
            r.timing.expired += 1
            return
        sent = time.monotonic()
        r.timing.add(intent.source, start, cost, now, True)
        a = Applied(r.sent, intent, v, sent)
        self.current = a
        if r.coach:
            self.record(
                r.coach.executed,
                a.step,
                start,
                sent,
                intent.label,
                intent.move,
                intent.source,
            )
            self.record(
                r.coach.trace,
                a.step,
                v.frame.index,
                intent.label,
                sorted(r.win.held),
                intent.move.button,
                sent - start,
            )
            self.record(r.coach.snapshot, r, v.frame, "unclear")
        self.sent.put_nowait(a)

    def play(self):
        r = self.r
        # Avoid oversubscribing the game with an 18-thread OpenCV pool.
        cv2.setNumThreads(1)
        writer = self.worker(self.journal)
        try:
            for fn in (self.capture, self.vision, self.policy):
                self.worker(fn)
            while True:
                if not self.errors.empty():
                    raise self.errors.get()
                r.guard()
                if r.win.request_help:
                    r.win.request_help = False
                    r.lookup("general", True)
                r.poll_tips()
                now = time.monotonic()
                if self.current and (
                    now - self.last_command > MAX_FRAME
                    or now >= r.held_until
                    or self.invalid != self.current_generation
                    or self.latest.unsafe
                ):
                    self.release()
                try:
                    cmd = self.commands.get(timeout=0.008)
                except queue.Empty:
                    continue
                self.current_generation = cmd[1]
                self.execute(*cmd)
        finally:
            self.done.set()
            try:
                r.win.release()
                self.release()
            finally:
                for t in self.workers[1:]:
                    t.join(timeout=0.25)
                if writer.is_alive():
                    self.events.put(None, timeout=1)
                    writer.join()
                self.replay.save()
