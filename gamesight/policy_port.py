"""Policy interface. Standalone runs stay in process. No sockets or network discovery."""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from collections import deque
import math
import time

from .observe import Stop


class Mode(Enum):
    STANDALONE = "standalone"
    DEDICATED = "dedicated"


@dataclass(frozen=True)
class BackendConfig:
    mode: Mode = Mode.STANDALONE
    devices: tuple[str, ...] = ("cpu",)
    max_age: float = 0.100
    timeout: float = 0.250

    def __post_init__(self):
        if (
            not self.devices
            or not 0 < self.max_age <= 0.100
            or not self.max_age <= self.timeout <= 0.5
        ):
            raise ValueError("Invalid policy device or deadlines")


@dataclass(frozen=True)
class FramePacket:
    stream: str
    epoch: int
    index: int
    captured: float
    jpg: bytes


@dataclass(frozen=True)
class Proposal:
    stream: str
    epoch: int
    index: int
    action: str
    confidence: float


class PolicyBackend(Protocol):
    """A nonblocking latest-only transport. Never expose game input to this adapter."""

    def submit(self, frame: FramePacket) -> None: ...
    def latest(self) -> Proposal | None: ...
    def connected(self) -> bool: ...
    def close(self) -> None: ...


class TrainingBackend(Protocol):
    """An offline job returns a candidate. Only the local evaluator can promote it."""

    def candidate(self, profile: str, devices: tuple[str, ...]) -> str: ...


class Link:
    """Latency is measured by the owner's clock, including the return trip."""

    def __init__(self, backend: PolicyBackend, config: BackendConfig, stream: str):
        self.backend, self.config, self.stream = backend, config, stream
        self.outstanding = deque(maxlen=8)
        self.until = time.monotonic() + config.timeout
        self.last = -1
        self.latency = None
        self.deadline = 0.0
        self.disconnected = False

    def check(self):
        if self.disconnected or time.monotonic() > self.until:
            raise Stop("Policy connection lost. Inputs released.")

    def exchange(self, view, actions):
        self.check()
        if not self.backend.connected():
            self.disconnected = True
            raise Stop("Policy connection lost. Inputs released.")
        f = view.frame
        if view.unsafe or not view.active:
            self.outstanding.clear()
            self.until = time.monotonic() + self.config.timeout
            return None
        self.outstanding.append((view.epoch, f.index, f.start))
        self.backend.submit(
            FramePacket(self.stream, view.epoch, f.index, f.start, f.jpg)
        )
        p = self.backend.latest()
        if (
            not p
            or p.stream != self.stream
            or p.epoch != view.epoch
            or p.index <= self.last
        ):
            return None
        now = time.monotonic()
        start = next(
            (t for e, i, t in self.outstanding if e == p.epoch and p.index == i), None
        )
        if start is None or not 0 <= now - start <= self.config.max_age:
            return None
        self.latency = now - start
        self.deadline = start + self.config.max_age
        self.last = p.index
        self.until = now + self.config.timeout
        if (
            p.action in actions
            and math.isfinite(p.confidence)
            and 0.85 <= p.confidence <= 1
        ):
            return p
        return None
