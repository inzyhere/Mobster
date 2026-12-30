"""Bounded process-local admission for optional synchronous dependencies."""
from __future__ import annotations

import time
from threading import Lock


class CircuitUnavailable(RuntimeError):
    """No upstream call was admitted."""


class DependencyCircuit:
    """Limit concurrent work and open after consecutive completed failures.

    A generation fences late completions from older closed/open cycles.
    The half-open probe occupies a real slot until the call returns; there
    is no synthetic timeout, retry, or background request.
    """

    def __init__(self, *, threshold=3, cooldown=30, max_inflight=4, clock=time.monotonic):
        if threshold < 1 or cooldown <= 0 or max_inflight < 1:
            raise ValueError("invalid circuit configuration")
        self._threshold = threshold
        self._cooldown = cooldown
        self._max_inflight = max_inflight
        self._clock = clock
        self._lock = Lock()
        self._generation = 0
        self._failures = 0
        self._until = None
        self._probe = False
        self._inflight = 0

    def _admit(self):
        with self._lock:
            if self._inflight >= self._max_inflight:
                raise CircuitUnavailable("dependency is busy")
            if self._until is not None:
                if self._clock() < self._until or self._probe:
                    raise CircuitUnavailable("dependency cooling down")
                self._probe = True
            self._inflight += 1
            return self._generation, self._probe

    def _finish(self, ticket, outcome):
        generation, probe = ticket
        with self._lock:
            self._inflight -= 1
            if generation != self._generation:
                return
            if probe:
                self._probe = False
            if outcome is None:
                # Unexpected/cancelled operations do not count as provider
                # failures or evidence of recovery.
                return
            if outcome:
                self._failures = 0
                if probe:
                    self._until = None
                    self._generation += 1
                return
            self._failures += 1
            if probe or self._failures >= self._threshold:
                self._until = self._clock() + self._cooldown
                self._probe = False
                self._generation += 1

    def call(self, operation, *, failure):
        ticket = self._admit()
        outcome = None
        try:
            result = operation()
            outcome = True
            return result
        except failure:
            outcome = False
            raise
        finally:
            self._finish(ticket, outcome)
