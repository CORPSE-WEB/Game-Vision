"""Single-producer latest-value pipelines. Only the session owner can send input."""

import json
import math
import queue
import threading
import time
from dataclasses import replace
from contextlib import closing, nullcontext

import cv2

from . import tracking
from .backend.vision import HOLD
from .controls import GameWindow
from .motion import Lane
from .observe import FocusAway, Stop, TransientView
from .profiles import Detector, Profile
from .reflex import Applied, Controller, Replay

MAX_FRAME = 0.10
# A retiring session may still be in a bounded HTTP call. Never start a second one.
inference_slot = threading.Lock()


def advise(ai, model, summary):
    """Only compact, non-device objectives may cross the strategic boundary."""
    from . import models

    result = models.vision_chat(
        ai,
        model=model,
        messages=[
            {
                "role": "system",
                "content": "Choose one long-term game objective. No input commands.",
            },
            {"role": "user", "content": summary},
        ],
        format={
            "type": "object",
            "properties": {
                "objective": {"type": "string", "enum": ["explore", "gather"]}
            },
            "required": ["objective"],
            "additionalProperties": False,
        },
        options={"num_ctx": 1024, "num_predict": 24, "temperature": 0},
        keep_alive="15m",
    )
    data = json.loads(result["message"]["content"])
    if data not in ({"objective": "explore"}, {"objective": "gather"}):
        raise ValueError("Invalid strategic objective")
    return data["objective"]


class Strategy:
    """Optional background planning. No language-model call may authorize an action."""

    def __init__(self, r, ai, model):
        self.r, self.ai, self.model = r, ai, model
        self.pending = self.origin = None
        self.due = self.failures = 0
        self.disabled = not r.language_enabled

    def request(self, summary):
        from . import models
        from .coordinator import strategy_slot

        try:
            with strategy_slot():
                if self.model is None:
                    self.ai = models.client(10)
                    self.model = models.select(self.ai, "strategy")
                return advise(self.ai, self.model, summary)
        finally:
            inference_slot.release()

    def update(self, c, v):
        from .autoplay import task, pop

        r = self.r
        if self.disabled or not c.profile.strategy or not r.practice or not c.flexible:
            return
        now = time.monotonic()
        if self.pending is not None:
            if self.pending.empty():
                return
            pending, self.pending = self.pending, None
            r.timing.inference.append(now - self.started)
            try:
                suggestion = pop(pending)
                if not c.accept(suggestion, self.origin, v):
                    r.timing.expired += 1
                self.failures = 0
                self.due = now + 10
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
                    "Strategy unavailable · "
                    + type(exc).__name__
                    + " · local gameplay continues"
                )
        if (
            self.disabled
            or now < self.due
            or not v.active
            or v.unsafe
            or r.searching is not None
        ):
            return
        summary = json.dumps(
            dict(
                goal=r.goal[:240],
                notes=getattr(r, "guide_notes", "")[:120],
                resource=bool(v.resource),
                hazard=bool(v.enemy or v.incoming),
                score=r.timing.reward,
            )
        )
        if not inference_slot.acquire(False):
            return
        self.started = now
        self.origin = v
        try:
            self.pending = task(self.request, summary)
        except Exception:
            inference_slot.release()
            self.disabled = True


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
        self.last_check = 0
        self.last_frame = 0
        self.reason_at = self.idle_at = 0
        self.neural = None
        self.started = time.monotonic()
        self.last_capture_problem = ""
        self.next_diagnosis = self.started + 0.5

    def hold(self, reason, rejected=False):
        r = self.r
        r.timing.note(reason, rejected=rejected)
        now = time.monotonic()
        if not self.idle_at:
            self.idle_at = now
        if rejected or not self.current:
            r.timeline.detail = reason
        if now >= self.reason_at:
            self.reason_at = now + 2
            prefix = "Rejected" if rejected else "Waiting"
            r.tell(f"{prefix} · {reason} · {now-self.idle_at:.1f}s since pause")

    def expired(self, reason):
        self.r.timing.expired += 1
        self.hold(reason, True)
        self.release()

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
                    if src.private:
                        src.private.check(src.selected)
                    if not src.focused()[0]:
                        raise FocusAway()
                    src.check_visibility()

            period = 1 / max(15, min(60, r.capture_fps))
            while not self.done.is_set() and not r.stop.is_set():
                if r.paused.is_set():
                    self.done.wait(0.025)
                    continue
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
                    self.last_capture_problem = ""
                    self.publish(self.raw, (start, frame, self.invalid))
                except TransientView as exc:
                    self.invalid += 1
                    if not r.last_pause:
                        r.tell("Input paused · " + str(exc)[:100])
                    self.last_capture_problem = r.last_pause = str(exc)[:100]
                    self.publish(self.raw, (start, None, self.invalid))
                self.done.wait(max(0, period - (time.monotonic() - start)))

    def vision(self):
        r = self.r
        check_at = 0
        prediction = None
        remote = None
        example = None
        generation = 0
        unchanged_since = 0
        last_gray = None
        sequence = 0
        last_neural = None
        if r.fast is not None:
            r.timing.policy = "GRU"
            fast = r.fast
            last = [None]

            def predict(image, stamp, seq):
                if last[0] != seq:
                    fast.reset()
                    last[0] = seq
                result = fast.predict(image, stamp)
                return seq, result, fast.confidence

            self.neural = Lane(predict)
        while not self.done.is_set():
            try:
                start, image, gen = self.raw.get(timeout=0.05)
            except queue.Empty:
                continue
            if gen != generation:
                last_gray = None
                self.detector.reset()
                generation = gen
                sequence += 1
                prediction = remote = example = None
                check_at = 0
            if (
                image is None
                or time.monotonic() - start > MAX_FRAME
                or self.done.is_set()
            ):
                r.timing.expired += 1
                r.timing.note(
                    "capture unavailable" if image is None else "stale capture"
                )
                continue
            vision_start = time.monotonic()
            h, w = image.shape[:2]
            width = getattr(r, "capture_width", 640)
            if w > width:
                image = cv2.resize(
                    image,
                    (width, max(1, round(width * h / w))),
                    interpolation=cv2.INTER_AREA,
                )
            r.timeline.image(image, None, started=start)
            cap = r.timeline.latest()
            if r.observer:
                r.observer.hints(cap)
            stamp, boxes = getattr(r.timeline, "lab_overlay", (0, []))
            scene = r.outcomes.context(image)
            markers = tracking.objects(image) if self.controller.marker_goal else {}
            if self.detector.previous is not None and (
                start - self.detector.previous.start > 0.15
                or cv2.absdiff(self.detector.previous.gray, cap.gray).mean() > 40
            ):
                check_at = 0
                remote = prediction = None
                sequence += 1
            if start >= check_at and r.fast is None and self.link is None:
                check_at = start + 0.08
                match = self.memory.predict(image)
                example = (*match, "Learned") if match else None
            candidate = example if r.fast is None and self.link is None else None
            conf = 0.0
            neural_deadline = 0
            if r.fast is not None and self.link is None:
                last_neural = last_neural or start
                self.neural.submit((image, start, sequence))
                try:
                    origin, answer, elapsed = self.neural.results.get_nowait()
                except queue.Empty:
                    answer = None
                if start - last_neural > 0.35:
                    answer = TimeoutError()
                if isinstance(answer, Exception):
                    r.fast = None
                    self.neural.close()
                    r.timing.confidence = None
                    r.timing.policy = "Local rules"
                    r.tell(
                        "GRU failed · "
                        + type(answer).__name__
                        + " · local rules continue"
                    )
                elif answer is not None:
                    seq, result, confidence = answer
                    r.timing.gru.append(elapsed)
                    if seq != sequence or time.monotonic() - origin > MAX_FRAME:
                        prediction = None
                        r.timing.confidence = None
                        r.timing.note("expired GRU observation")
                    else:
                        last_neural = start
                        r.timing.confidence = confidence if confidence > 0 else None
                        if result:
                            name, conf = result
                            if conf >= 0.85 and prediction == name:
                                candidate = (name, fast.timing.get(name, "tap"), "GRU")
                                neural_deadline = origin + MAX_FRAME
                            prediction = name if conf >= 0.85 else None
                        else:
                            prediction = None
            # Gameplay recognition is entirely local. Never substitute a model
            # response for missing calibration or an unfamiliar scene.
            familiar = (
                self.profile.kind == "generic"
                and not self.profile.calibrated
                and not (r.first_person or r.target.browser)
                and self.memory.recognizes(image)
            )
            v = self.detector.inspect(
                image,
                cap,
                scene,
                boxes if 0 <= start - stamp < 0.1 else (),
                markers,
                candidate,
                stamp=stamp,
                confidence=conf,
                familiar=familiar,
            )
            if neural_deadline:
                v = replace(v, proposal_deadline=neural_deadline)
            if not v.active and self.profile.kind == "generic" and not r.last_pause:
                if v.unsafe:
                    r.last_pause = (
                        "Waiting for local gameplay cues · calibrate HUD or use Teach"
                    )
                    r.tell(r.last_pause)
            elif v.active and r.last_pause.startswith(
                "Waiting for local gameplay cues"
            ):
                r.last_pause = ""
                r.tell("Local gameplay confirmed. Resuming.")
            # Stationary play still has background animation. Suppress input
            # only on an identical stream after attempted movement.
            if last_gray is None or cv2.norm(last_gray, cap.gray, cv2.NORM_INF) > 1:
                unchanged_since = start
            last_gray = cap.gray
            if start - unchanged_since > 2 and r.sent and not v.unsafe:
                v = replace(
                    v, unsafe=True, active=False, reason="frozen frames after input"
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
                last_neural = None
                prediction = remote = example = None
                sequence += 1
                r.timing.confidence = None
            finished = time.monotonic()
            r.timing.views.append(finished)
            r.timing.perception.append(finished - vision_start)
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
                r.timing.note("stale perception")
                continue
            try:
                c.applied(self.sent.get_nowait())
            except queue.Empty:
                pass
            credit = c.evaluate(v)
            if credit:
                r.timing.evidence(credit[1])
                r.timing.outcome(self.profile.rewards[credit[1]], c.loops)
                self.record(self.feedback, *credit, v)
            unassigned = c.environmental_loss(v, credit)
            if unassigned:
                penalty = self.profile.rewards[unassigned]
                r.timing.evidence(unassigned)
                r.timing.setback(penalty)
                self.record(self.event, v, unassigned, penalty)
            intent = c.plan(v)
            chosen = bool(intent and not intent.maintain)
            if (
                chosen
                and c.last
                and intent.label == c.last.intent.label
                and (
                    now - c.last.sent < HOLD[c.last.intent.move.duration] - 0.045
                    and self.current is not None
                )
            ):
                r.timing.coalesced += 1
                chosen = False
            r.timing.selection(now, chosen)
            objective = c.objective or (
                "gather" if c.resource_goal else c.route or "local policy"
            )
            combat = ""
            if v.enemy:
                if not r.mouse and "attack" not in c.layout.buttons:
                    combat = "Avoidance only · mouse disabled and no mapped attack"
                elif v.player and math.dist(v.enemy, v.player) >= c.reach:
                    combat = "Outside configured weapon range"
                elif now < c.next_attack:
                    combat = "Attack cooling down"
            r.timing.observe(v, objective, combat)
            # Revalidating on a new local view cannot refresh an older model
            # observation. Carry its original deadline through the input check.
            if intent:
                deadlines = [v.frame.start + MAX_FRAME]
                if intent.source == "Policy" or (
                    intent.source == "GRU" and v.proposal_deadline
                ):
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
            # Advisory requests are optional and never precede publication.
            self.strategy.update(c, v)

    def release(self):
        r = self.r
        if self.current:
            action = self.current
            move = action.intent.move
            if (
                action.intent.source
                in ("Route", "Recovery", "Obstacle", "Detour", "GRU", "Learned")
                and move.direction != "still"
                and time.monotonic() - action.sent
                < min(0.16, HOLD[move.duration] * 0.5)
            ):
                action.interrupted.set()
                r.timing.interruptions += 1
        if (
            r.win.held
            or getattr(r.win, "pressed", False) is True
            or getattr(r.win, "auxiliary", False) is True
        ):
            r.win.release()
        if self.current and r.coach:
            self.record(r.coach.ended, self.current.step, time.monotonic())
        self.current = None

    def execute(self, v, gen, intent, cost):
        r = self.r
        start = v.frame.start
        now = time.monotonic()
        latest = self.latest
        self.last_check = now
        if v.unsafe:
            self.release()
            self.hold(v.reason or "unsafe scene")
            return
        if gen != self.invalid or latest is None or latest.epoch != v.epoch:
            return self.expired("scene invalidated")
        if latest.frame.index != v.frame.index or v.frame.index <= self.last_frame:
            return self.expired("superseded observation")
        if now - start > MAX_FRAME or (intent is not None and now > intent.deadline):
            return self.expired("proposal deadline missed")
        self.last_frame = v.frame.index
        self.last_command = start
        if not self.sent.empty():
            r.timing.note("awaiting dispatch acknowledgement")
            return
        continuing = False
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
                intent.label == old.label
                or (
                    intent.priority < old.priority
                    and not (
                        intent.source in ("Threat", "Retreat")
                        and (v.incoming or v.lost_health)
                        and intent.move.direction != old.move.direction
                    )
                )
            ):
                if intent.label != old.label:
                    self.hold("higher priority hold", True)
                return
        if self.current and intent is None and self.keep_jump(v, now):
            return
        if self.current:
            self.release()
        # A continuity hint may maintain a live hold, never re-arm a released one.
        if intent is None or intent.maintain:
            controller = self.controller
            self.hold(
                v.reason
                or (
                    "hold expired"
                    if intent
                    else (
                        "hold-position objective"
                        if controller.hold_position
                        else (
                            "objective reached"
                            if controller.goal_reached
                            else (
                                r.last_pause
                                if controller.stalled and r.last_pause
                                else (
                                    r.timing.combat or "no safe threat response"
                                    if v.enemy or v.danger or v.incoming
                                    else (
                                        "no mapped route or confident proposal"
                                        if not controller.route
                                        else "cooldown or blocked route"
                                    )
                                )
                            )
                        )
                    )
                )
            )
            return

        def valid():
            # Checking the X server can itself block long enough to retire this view.
            return (
                not self.done.is_set()
                and not r.stop.is_set()
                and not r.paused.is_set()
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

        try:
            if (
                not valid()
                or r.act(intent.move, intent.source, intent.extra, valid=valid) is False
            ):
                return self.expired("lost freshness at input check")
        except Exception as exc:
            self.hold(
                "input refused · "
                + (str(exc)[:90] if isinstance(exc, Stop) else type(exc).__name__),
                True,
            )
            self.release()
            raise
        if self.idle_at and now - self.idle_at > 0.5:
            r.tell("Action resumed · " + intent.source)
        self.idle_at = 0
        r.timing.renewals += int(continuing)
        sent = time.monotonic()
        r.timing.ages.append(now - start)
        r.timing.add(intent.source, start, cost, now, True, renewal=continuing)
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

    def keep_jump(self, view, now):
        """A disappearing target ends the click. Never extend or restart a jump."""
        r = self.r
        old = self.current.intent
        if not (
            view.active
            and not view.unsafe
            and now < r.held_until
            and old.source == "Threat"
            and old.move.button == "click"
            and "jump" in old.extra
            and r.win.held
            and not (view.lost_health or view.incoming or view.danger)
            and old.move.direction
            not in (view.drop, view.wall, self.controller.blocked_edge)
        ):
            return False
        if getattr(r.win, "pressed", False) is True:
            if not hasattr(r.win, "release_button"):
                return False  # Atomic adapters must release the whole chord.
            r.win.release_button()
            watch = getattr(r.win, "watch", None)
            if watch:
                watch.arm(r.held_until, [r.win.codes[k] for k in r.win.held], False)
        return True

    def diagnose(self, now):
        """Report missing work even if no proposal reaches execute()."""
        if now < self.next_diagnosis:
            return
        self.next_diagnosis = now + 0.5
        timing = self.r.timing
        if now - max(self.started, self.last_check) < 0.5:
            return
        if not timing.captures or now - timing.captures[-1] >= 0.5:
            reason = self.last_capture_problem or "capture worker not publishing"
        elif not timing.views or now - timing.views[-1] >= 0.5:
            reason = "perception worker not publishing"
        else:
            reason = "decision worker not publishing"
        self.release()
        timing.scene = "paused · " + reason
        self.hold(reason)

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
                    self.diagnose(time.monotonic())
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
                    if self.neural:
                        self.neural.close()
                        # Never reuse a policy whose worker may still be in predict().
                        self.neural.thread.join(timeout=0.025)
                        if self.r.fast is not None and self.neural.thread.is_alive():
                            self.r.fast = None
                            self.r.timing.policy = "Local rules"
                            self.r.timing.confidence = None
                    self.drain(writer)
                    if r.rewards:
                        r.rewards.db.commit()
                    self.replay.save()
                finally:
                    if self.link is not None:
                        self.link.backend.close()
