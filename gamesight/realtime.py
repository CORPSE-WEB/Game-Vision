"""Single-producer latest-value pipelines. Only the session owner can send input."""

import queue
import threading
import time
from dataclasses import replace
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
            from .coordinator import strategy_slot

            with strategy_slot():
                return self.infer(v, notes, warm)
        finally:
            inference_slot.release()

    def infer(self, v, notes, warm):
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
            or (
                v.active
                and (c.route or c.resource_goal and v.resource)
                and not c.stalled
                and not r.practice
            )
        ):
            return
        if (
            v.active
            and v.example
            and v.example[2] == "GRU"
            and not c.stalled
            and not r.practice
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
        self.link = getattr(r, "policy_link", None)
        if self.link and (r.first_person or r.target.browser or r.background):
            raise Stop("Dedicated policy requires an approved foreground profile")
        self.profile = Profile.load(r.target)
        self.detector = Detector(self.profile, r.target.slug)
        self.replay = Replay(memory, r.target.slug, r.goal, self.profile)
        self.controller = Controller(r, self.profile, self.replay)
        self.strategy = Strategy(r, ai, model)
        self.raw, self.views, self.commands, self.sent = (
            queue.Queue(1) for _ in range(4)
        )
        self.events = queue.Queue(128)
        self.draining = threading.Event()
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
                    r.timing.captures.append(start)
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
        prediction = None
        remote = None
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
                prediction = remote = example = None
                check_at = 0
            if (
                image is None
                or time.monotonic() - start > MAX_FRAME
                or self.done.is_set()
            ):
                r.timing.expired += 1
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
            if self.detector.previous is not None and (
                start - self.detector.previous.start > 0.15
                or cv2.absdiff(self.detector.previous.gray, cap.gray).mean() > 40
            ):
                check_at = 0
                remote = prediction = None
                if r.fast is not None:
                    r.fast.reset()
            if start >= check_at and r.fast is None and self.link is None:
                check_at = start + 0.08
                match = self.memory.predict(image)
                example = (*match, "Learned") if match else None
            candidate = example if r.fast is None and self.link is None else None
            conf = 0.0
            if r.fast is not None and self.link is None:
                try:
                    pred_start = time.monotonic()
                    result = r.fast.predict(image, start)
                    r.timing.gru.append(time.monotonic() - pred_start)
                    r.timing.confidence = r.fast.confidence
                    if result:
                        name, conf = result
                        if conf >= 0.85 and prediction == name:
                            candidate = (name, r.fast.timing.get(name, "tap"), "GRU")
                        prediction = name if conf >= 0.85 else None
                    else:
                        prediction = None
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
                stamp=stamp,
                confidence=conf,
            )
            if self.link is not None:
                proposed = self.link.exchange(v, self.controller.actions)
                if self.link.latency is not None:
                    r.timing.link_ms = self.link.latency * 1000
                if proposed and proposed.action == remote:
                    v = replace(
                        v,
                        example=(proposed.action, "tap", "Policy"),
                        confidence=proposed.confidence,
                        proposal_deadline=self.link.deadline,
                    )
                remote = proposed.action if proposed else None
            if v.unsafe:
                prediction = remote = example = None
                if r.fast is not None:
                    r.fast.reset()
            r.timing.views.append(time.monotonic())
            verified = sum(t.confirmed for t in v.tracks)
            r.timing.tracks = verified, len(v.tracks) - verified
            self.latest = v
            self.publish(self.views, (v, gen))

    def record(self, fn, *args):
        try:
            self.events.put_nowait((fn, args))
        except queue.Full:
            raise Stop("Recording stalled. Controls released.")

    def journal(self):
        # Exclusive ownership from worker startup until join, then hand back for close.
        while not self.draining.is_set() or not self.events.empty():
            try:
                fn, args = self.events.get(timeout=0.05)
            except queue.Empty:
                continue
            fn(*args)

    def drain(self, writer, timeout=3):
        # No sentinel can get stuck behind a full queue. Stop issuing input first.
        self.draining.set()
        writer.join(timeout=timeout)
        if writer.is_alive():
            # Never close SQLite handles in the owner while a worker is inside
            # a transaction. Retire these handles only when it has finished.
            r = self.r
            r.journal_pending = True

            def retire():
                writer.join()
                for record in (r.coach, r.rewards):
                    if record:
                        record.db.close()

            threading.Thread(
                target=retire, daemon=True, name="game journal cleanup"
            ).start()
            raise Stop(
                "Journal timeout after input release. Recent data may be incomplete."
            )

    def feedback(self, a, event, evidence, v):
        r = self.r
        reward = self.profile.rewards[event]
        result = "progress" if reward > 0 else "blocked"
        label = a.intent.label
        if r.coach:
            if not r.coach.transition(a, v, event, reward, evidence):
                return
            r.coach.result(a.step, result, event, reward)
            r.coach.observed(a.step, v.frame.index, evidence)
            r.coach.feedback(a.view.scene, label, result, event, v.scene)
        r.rewards.record(r.target.slug, a.view.scene, label, event, reward)
        r.reward_total += reward
        if r.trial:
            r.trial.result(a, reward)
        r.outcomes.moves.add(label)
        r.outcomes.record(a.view.scene, label, result)
        r.terrain_shifts += int(evidence == "terrain")
        r.marker_moves += int(evidence in ("marker", "distance"))
        if r.coach:
            r.coach.snapshot(r, v.frame, event, a.step)

    def event(self, view, event, reward):
        r = self.r
        if r.coach and not r.coach.session_event(view, event, reward):
            return
        r.reward_total += reward

    def policy(self):
        c = self.controller
        r = self.r
        while not self.done.is_set():
            try:
                v, gen = self.views.get(timeout=0.05)
            except queue.Empty:
                continue
            now = time.monotonic()
            if self.done.is_set():
                return
            if now - v.frame.start > MAX_FRAME or gen != self.invalid:
                r.timing.expired += 1
                continue
            try:
                c.applied(self.sent.get_nowait())
            except queue.Empty:
                pass
            credit = c.evaluate(v)
            if credit:
                r.timing.outcome(self.profile.rewards[credit[1]], c.loops)
                self.record(self.feedback, *credit, v)
            unassigned = c.environmental_loss(v, credit)
            if unassigned:
                penalty = self.profile.rewards[unassigned]
                r.timing.setback(penalty)
                self.record(self.event, v, unassigned, penalty)
            self.strategy.update(c, v)
            intent = c.plan(v)
            # Revalidating on a new local view cannot refresh an older model
            # observation. Carry its original deadline through the input check.
            if intent:
                deadlines = [v.frame.start + MAX_FRAME]
                if intent.source == "Policy":
                    deadlines.append(v.proposal_deadline)
                deadlines.extend(
                    t.stamp + MAX_FRAME
                    for t in v.tracks
                    if t.confirmed and t.source == "detector"
                )
                intent = replace(intent, deadline=min(deadlines))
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
            or (intent is not None and now > intent.deadline)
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
            continuing = (
                intent is not None
                and not intent.maintain
                and intent.label == old.label
                and intent.move.button == "none"
                and not intent.extra
                and 0 < r.held_until - now < 0.045
                and not r.background
            )
            if continuing:
                # Renew a validated movement lease without a release/repress gap.
                if r.coach:
                    self.record(r.coach.ended, self.current.step, now)
                self.current = None
            elif intent is not None and (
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
                and time.monotonic() <= intent.deadline
                and self.latest is v
                and (
                    self.link is None
                    or not self.link.disconnected
                    and time.monotonic() <= self.link.until
                )
            )

        if (
            not valid()
            or r.act(intent.move, intent.source, intent.extra, valid=valid) is False
        ):
            r.timing.expired += 1
            self.release()
            return
        sent = time.monotonic()
        r.timing.ages.append(now - start)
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
            self.record(r.coach.snapshot, r, v.frame, "unclear", a.step)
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
                if self.link is not None:
                    self.link.check()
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
                try:
                    self.drain(writer)
                    if r.rewards:
                        r.rewards.db.commit()
                    self.replay.save()
                finally:
                    if self.link is not None:
                        self.link.backend.close()
