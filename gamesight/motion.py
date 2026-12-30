"""Foreground controller. One X11 owner, independent scene and policy workers."""

import queue
import threading
import time
from collections import deque


from .backend.vision import Decision, HOLD, REWARDS, GameplayUncertain
from .controls import POINTER
from .observe import TransientView
from . import tracking


class History:
    def __init__(self):
        self.moves = deque(maxlen=24)
        self.failures = deque(maxlen=8)
        self.avoid = {}
        self.reversals = 0
        self.since = None
        self.cooldown = 0
        self.recoveries = self.successes = self.jumps = 0

    def progress(self, t):
        self.moves.clear()
        self.failures.clear()
        self.avoid.clear()
        self.since = t
        self.cooldown = 0

    def executed(self, label, t):
        if self.since is None:
            self.since = t
        direction = label.split("|")[0].split("_")[-1]
        if direction not in ("left", "right"):
            return
        if self.moves and self.moves[-1][1] != direction:
            self.reversals += 1
        self.moves.append((t, direction))

    def failed(self, label, t):
        self.failures.append(t)
        self.avoid[label] = t + 3

    def stuck(self, t):
        recent = [d for stamp, d in self.moves if t - stamp <= 9]
        return (
            sum(t - stamp <= 7 for stamp in self.failures) >= 2
            or sum(a != b for a, b in zip(recent, recent[1:])) >= 3
        )

    def alternative(self, choices, t):
        if t < self.cooldown:
            return None
        return next((item for item in choices if self.avoid.get(item[0], 0) <= t), None)


class Lane:
    """Only one pending image and one result. Reset by retiring the lane."""

    def __init__(self, fn):
        self.fn = fn
        self.jobs = queue.Queue(1)
        self.results = queue.Queue(1)
        self.dropped = 0
        self.done = False
        threading.Thread(target=self.loop, daemon=True, name="movement").start()

    def submit(self, item):
        if self.replace(self.jobs, item):
            self.dropped += 1

    @staticmethod
    def replace(q, item):
        try:
            q.get_nowait()
            replaced = True
        except queue.Empty:
            replaced = False
        q.put_nowait(item)
        return replaced

    def loop(self):
        while True:
            item = self.jobs.get()
            if item is None or self.done:
                return
            start = time.monotonic()
            try:
                output = self.fn(*item)
            except Exception as exc:
                output = exc
            if self.done:
                return
            self.replace(self.results, (item[1], output, time.monotonic() - start))

    def close(self):
        self.done = True
        self.submit(None)


def validated(layout, label, duration, evidence):
    if label not in layout.actions or duration not in HOLD:
        raise GameplayUncertain("Unmapped demonstration")
    return Decision(evidence, *label.split("|"), duration)


def resolve(r, frame, cap, memory):
    example = memory.predict(frame)
    if example and example[0] not in r.allowed.actions:
        example = None
    candidate = None
    if r.fast is not None:
        prediction = r.fast.predict(frame, cap.start)
        if prediction and prediction[0] in r.allowed.actions:
            label, confidence = prediction
            candidate = validated(
                r.allowed,
                label,
                r.fast.timing.get(label, "tap"),
                f"GRU {confidence:.0%}",
            )
    nearby = memory.nearby(frame) if hasattr(memory, "nearby") else []
    return candidate, example, nearby


def choose(r, h, move, source, key, nearby, now):
    """A pause always wins. Only try a locally demonstrated or proposed recovery."""
    label = r.layout.pack(move.direction, move.button)
    if move.label() == "wait":
        return move, source
    if h.stuck(now) or h.avoid.get(label, 0) > now or r.outcomes.blocked(key, label):
        choices = []
        if move.button not in ("none", *POINTER) and source == "Vision":
            choices.append((label, move.duration))
        for action, duration in nearby:
            if action not in r.allowed.actions or r.outcomes.blocked(key, action):
                continue
            direction, button = action.split("|")
            if button == "jump" or (
                button == "interact"
                and source == "Vision"
                and move.button == "interact"
            ):
                choices.append((action, duration))
            elif direction in ("up", "down") and button == "none":
                choices.append((action, duration))
        alt = h.alternative(
            [c for c in choices if not r.outcomes.blocked(key, c[0])], now
        )
        if not alt:
            return None, "Replan"
        return (
            validated(r.allowed, *alt, "Alternative after failed movement"),
            "Recovery",
        )
    return move, source


def assess(r, h, ticket, review, after, next_key):
    """The paired images describe a specific earlier command, even after replacement."""
    if ticket is None or ticket["scored"] or after.start <= ticket["sent"]:
        return
    ticket["scored"] = True
    step, label, scene = ticket["step"], ticket["label"], ticket["scene"]
    event = review.reward_event
    outcome = review.outcome
    if REWARDS.get(event, 0) < 0:
        outcome = "blocked"
    elif outcome == "blocked":
        event = "blocked"
    elif (
        event in ("collect", "craft", "kill", "dodge", "progress")
        or outcome == "progress"
    ):
        if after.start - ticket["sent"] < 0.07 or ticket["same"]:
            return
        outcome = "progress"
        if event == "unclear":
            event = "progress"
    else:
        return
    now = time.monotonic()
    if outcome == "blocked":
        h.failed(label, now)
    else:
        h.progress(now)
        if ticket["source"] == "Recovery":
            h.successes += 1
        if label.endswith("|jump"):
            h.jumps += 1
    if r.coach:
        r.coach.result(step, outcome, event, REWARDS.get(event, 0))
        r.coach.observed(step, after.index, "visual assessment")
        r.coach.feedback(scene, label, outcome, event, next_key)
    r.outcomes.record(scene, label, outcome)
    r.reward_total += r.rewards.record(
        r.reward_key or r.game or r.target.title, scene, label, event
    )


def play(r, ai, memory, model):
    from .autoplay import task, pop, decide, fresh, preview
    import cv2

    h = r.history
    route = None
    # A worker never writes to the live demonstration store or the X connection.
    policy = r.fast
    if policy is not None:
        policy.reset()
    lane = Lane(lambda frame, cap: resolve(r, frame, cap, memory))
    pending = ticket = paired = plan = reference = None
    sent_frame = review_key = None
    pending_invalid = False
    until = review_at = last_notice = 0
    errors = 0
    last_id = -1

    try:
        while True:
            r.guard()
            try:
                frame, cap = r.capture()
            except TransientView as exc:
                r.win.release()
                until = 0
                pending_invalid = True
                ticket = plan = None
                if policy is not None:
                    policy.invalidate()
                r.last_pause = str(exc)
                r.tick(time.monotonic() + 0.04)
                continue
            now = time.monotonic()
            if (
                ticket
                and not ticket.get("closed")
                and not r.win.held
                and not getattr(r.win, "pressed", False)
            ):
                if r.coach:
                    r.coach.ended(ticket["step"], now)
                ticket["closed"] = True
            if ticket and now - ticket["sent"] >= 0.15 and not ticket["measured"]:
                ticket["measured"] = True
                before = ticket["before"]
                evidence = tracking.response(
                    before,
                    cap,
                    ticket["decision"].direction,
                    (
                        ticket["decision"].player
                        if ticket["decision"].player != "none"
                        else None
                    ),
                    True,
                )
                ticket["same"] = cv2.absdiff(before.gray, cap.gray).mean() < 0.45
                if r.coach:
                    r.coach.observed(ticket["step"], cap.index, evidence or "unknown")
                r.terrain_shifts += int(evidence == "terrain")
                r.marker_moves += int(evidence == "marker")
                if evidence == "no match" or ticket["same"]:
                    if ticket["decision"].direction != "still":
                        h.failed(ticket["label"], now)
            if r.win.request_help:
                r.win.request_help = False
                r.lookup("general", True)
            r.poll_tips()
            key = r.outcomes.context(frame)
            if until and (now >= until or not fresh(reference, cap)):
                if not fresh(reference, cap) and now < until:
                    pending_invalid = True
                r.win.release()
                until = 0
                plan = ticket = None
                if policy is not None:
                    policy.invalidate()
                r.last_pause = "Gameplay verification expired or scene changed"
            if pending is not None and not pending.empty():
                r.inference = None
                try:
                    review = pop(pending)
                    if pending_invalid or not fresh(
                        sent_frame,
                        cap,
                        review.button in POINTER,
                        (review.x, review.y) if review.button == "click" else None,
                    ):
                        raise GameplayUncertain("Scene changed during review")
                except Exception as exc:
                    r.win.release()
                    until = 0
                    ticket = plan = None
                    if policy is not None:
                        policy.invalidate()
                    r.last_pause = str(exc)
                    if now - last_notice > 2:
                        r.tell("Input paused · " + str(exc)[:130])
                        last_notice = now
                    review_at = now + 0.3
                else:
                    assess(r, h, paired, review, sent_frame, review_key)
                    r.confirmed += 1
                    r.last_observation = review.evidence
                    if review.help_topic != "none":
                        r.lookup(review.help_topic)
                    reference = cap
                    review_at = now + 0.35
                    if review.label() == "wait":
                        until = 0
                        r.win.release()
                        r.wait_count += 1
                        r.tell("Vision · intentional wait · " + review.evidence)
                        ticket = plan = None
                        if policy is not None:
                            policy.invalidate()
                    else:
                        r.wait_count = 0
                        until = min(sent_frame.start + 4.8, now + 2.5)
                        plan = review
                        route = review.direction
                        if until <= now:
                            r.win.release()
                            plan = None
                            until = 0
                pending = None
            if pending is None and now >= review_at:
                sent_frame = cap
                review_key = key
                paired = ticket if ticket and not ticket["scored"] else None
                context = r.context(key)
                if h.stuck(now):
                    context += " Repeated reversals or collisions without progress. Inspect the route. Choose a jump, safe alternative or interaction."
                if r.observer:
                    context += r.observer.hints(cap)
                prior = preview(paired["before"].jpg, 320) if paired else None
                pending_invalid = False
                pending = task(
                    decide,
                    ai,
                    cap.jpg,
                    r.allowed,
                    r.prompt_goal,
                    r.mouse,
                    paired["decision"].label() if paired else "none",
                    None,
                    context,
                    prior,
                    model,
                )
                r.inference = pending
            if until <= now:
                r.tick(r.next_preview)
                continue
            # Wait only within the current capture period. A late worker cannot delay release.
            lane.submit((frame, cap))
            result = None
            deadline = min(r.next_preview, until, cap.start + 0.033)
            while time.monotonic() < deadline and (pending is None or pending.empty()):
                r.guard()
                try:
                    result = lane.results.get(timeout=0.002)
                    break
                except queue.Empty:
                    pass
            if pending is not None and not pending.empty():
                continue
            now = time.monotonic()
            if result is None:
                if pending is None:
                    review_at = now
                r.last_pause = "Movement worker late"
                if now >= until:
                    r.win.release()
                r.timing.misses += 1
                r.tick(r.next_preview)
                continue
            origin, output, cost = result
            if (
                origin.index <= last_id
                or now - origin.start > 0.04
                or origin.start < reference.start
                or now >= until
                or not fresh(origin, cap)
            ):
                r.timing.expired += 1
                r.tick(r.next_preview)
                continue
            last_id = origin.index
            if isinstance(output, Exception):
                r.win.release()
                errors += 1
                if errors >= 3:
                    raise TransientView(f"Repeated movement failure · {output}")
                r.tell("Movement retry · " + str(output)[:80])
                r.tick(r.next_preview)
                continue
            errors = 0
            candidate, example, nearby = output
            r.timing.predictions.append((time.monotonic(), cost))
            if plan is not None:
                move, source = plan, "Vision"
                plan = None
                if (
                    example
                    and move.direction == example[0].split("|")[0]
                    and move.button == "none"
                    and example[0].endswith("|jump")
                ):
                    move, source = (
                        validated(r.allowed, *example, "Matched jump"),
                        "Learned",
                    )
            elif candidate is not None:
                move, source = candidate, "GRU"
            elif example:
                move, source = (
                    validated(r.allowed, *example, "Matched full chord"),
                    "Learned",
                )
            else:
                r.last_pause = (
                    "Uncertain prediction" if policy else "No matching demonstration"
                )
                r.tick(r.next_preview)
                continue
            now = time.monotonic()
            intended = move.label()
            if source != "Vision" and (route, move.direction) in (
                ("left", "right"),
                ("right", "left"),
            ):
                # A near-identical scrolling view can match the opposite demonstration.
                # Require fresh high-level intent for a reversal; never flip it silently.
                review_at = min(review_at, now)
                r.last_pause = "Conflicting route · checking current scene"
                r.tick(r.next_preview)
                continue
            if (
                ticket
                and (r.win.held or getattr(r.win, "pressed", False))
                and source != "Vision"
            ):
                if (
                    ticket["source"] == "Recovery"
                    or ticket["decision"].button != "none"
                ):
                    r.tick(r.next_preview)
                    continue
            move, source = choose(r, h, move, source, key, nearby, now)
            if move is None:
                r.win.release()
                review_at = now
                if now - last_notice > 1:
                    r.tell("Route stalled · checking alternatives")
                    last_notice = now
                r.tick(r.next_preview)
                continue
            if move.label() == "wait":
                r.win.release()
                r.last_pause = "Learned wait"
                r.tick(r.next_preview)
                continue
            # Keep evaluating frames, but issue a chord only once per timed interval.
            if ticket:
                if (
                    r.win.held
                    and move.label() == ticket["decision"].label()
                    and move.button not in POINTER
                ):
                    r.tick(r.next_preview)
                    continue
            dispatch = time.monotonic()
            if dispatch - origin.start > 0.04 or dispatch >= until:
                r.timing.expired += 1
                r.tick(r.next_preview)
                continue
            if pending is not None and not pending.empty():
                continue
            if ticket and r.coach and not ticket.get("closed"):
                r.coach.ended(ticket["step"], dispatch)
            r.act(move, source)
            r.held_until = min(r.held_until, until)
            sent = time.monotonic()
            r.timing.add(source, origin.start, cost, dispatch, True)
            h.executed(r.last_move, sent)
            if source == "Recovery":
                h.cooldown = sent + 0.7
                h.recoveries += 1
            ticket = dict(
                step=r.sent,
                label=r.last_move,
                scene=key,
                before=origin,
                sent=sent,
                decision=move,
                scored=False,
                measured=False,
                same=False,
                source=source,
            )
            if r.coach:
                r.coach.executed(r.sent, origin.start, sent, r.last_move, move, source)
                r.coach.trace(
                    r.sent,
                    origin.index,
                    intended,
                    sorted(r.win.held),
                    move.button,
                    dispatch - origin.start,
                )
                r.coach.snapshot(r, cap, "unclear")
            r.tick(r.next_preview)
    finally:
        r.win.release()
        lane.close()
        if ticket and r.coach and not ticket.get("closed"):
            r.coach.ended(ticket["step"], time.monotonic())
        r.timing.dropped += lane.dropped
