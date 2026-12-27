"""Shared limits for search, reading and tool decisions in one chat turn."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class Limits:
    seconds: int
    searches: int
    reads: int
    steps: int
    replans: int
    planning_seconds: int
    renders: int

    @property
    def follows(self):
        return min(4, max(1, self.steps // 2))


_QUICK = {
    "none": Limits(15, 6, 6, 2, 1, 6, 1),
    "low": Limits(24, 7, 8, 3, 1, 9, 1),
    "medium": Limits(38, 9, 11, 5, 2, 13, 2),
    "high": Limits(55, 12, 15, 8, 3, 18, 3),
}
_DEEP = {
    "none": Limits(28, 7, 8, 3, 1, 8, 1),
    "low": Limits(42, 9, 12, 5, 2, 12, 2),
    "medium": Limits(65, 12, 17, 8, 3, 17, 2),
    "high": Limits(95, 16, 24, 12, 4, 23, 3),
}
_CURRENT = ContextVar("strata_research_budget", default=None)
_LABELS = {
    "time": "Tempo di ricerca esaurito. Uso i riscontri disponibili.",
    "planning": "Una decisione di ricerca ha superato il tempo disponibile. Uso i riscontri utilizzabili.",
    "searches": "Raggiunto il limite di ricerche per questo turno.",
    "reads": "Raggiunto il limite di letture per questo turno.",
    "steps": "Raggiunto il limite di azioni per questo turno.",
}


class Budget:
    def __init__(self, limits):
        self.limits = limits
        self.deadline = time.monotonic() + limits.seconds
        self.used = dict.fromkeys(("searches", "reads", "steps", "replans", "renders", "follows"), 0)
        self.hit = set()
        self.reported = set()

    @property
    def seconds_left(self):
        return max(0.0, self.deadline - time.monotonic())

    @property
    def expired(self):
        return not self.seconds_left

    def remaining(self, kind):
        return getattr(self.limits, kind) - self.used[kind]

    def take(self, kind, requested=1):
        if not requested:
            return 0
        if self.expired:
            self.hit.add("time")
            return 0
        granted = min(requested, self.remaining(kind))
        if granted < requested and kind in _LABELS:
            self.hit.add(kind)
        self.used[kind] += granted
        return granted

    def notes(self):
        if self.expired:
            self.hit.add("time")
        keys = ("time",) if "time" in self.hit else tuple(
            key for key in _LABELS if key in self.hit
        )
        return {key: _LABELS[key] for key in keys}

    async def report(self, emit):
        for key, label in self.notes().items():
            if key not in self.reported:
                await emit({"kind": "limit", "action": "research_budget", "reason": key, "label": label})
                self.reported.add(key)


def research_budgets():
    return {effort: {"quick": limits.seconds, "deep": _DEEP[effort].seconds}
            for effort, limits in _QUICK.items()}


def current():
    return _CURRENT.get()


@contextmanager
def turn(effort=None, *, deep=False):
    limits = _DEEP if deep else _QUICK
    budget = Budget(limits.get(effort, limits["medium"]))
    token = _CURRENT.set(budget)
    try:
        yield budget
    finally:
        _CURRENT.reset(token)


async def within(call, *, fallback=None, planning=False):
    """Bound a single operation while letting task cancellation propagate."""
    budget = current()
    if budget is None:
        return await call()
    seconds = budget.seconds_left
    if not seconds:
        budget.hit.add("time")
        return fallback
    delay = min(seconds, budget.limits.planning_seconds) if planning else seconds
    timeout = asyncio.timeout(delay)
    try:
        async with timeout:
            return await call()
    except TimeoutError:
        if not timeout.expired():
            raise
        budget.hit.add("time" if delay == seconds else "planning")
        return fallback
