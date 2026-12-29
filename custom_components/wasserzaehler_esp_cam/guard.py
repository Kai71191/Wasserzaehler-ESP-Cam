"""Absicherungen fuer den Zaehlerstand, ohne Zugriff auf Home Assistant."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .const import BACKWARDS, OK, TOO_FAST, UNSURE, WAITING


@dataclass
class Guard:
    """Entscheidet, ob ein gelesener Stand uebernommen wird."""

    max_flow: float  # Liter pro Minute
    confirm_liters: int
    min_confidence: float  # 0..1
    last_liters: int
    last_time: float  # Sekunden
    pending: tuple[int, float] | None = field(default=None)

    def _allowed(self, seconds: float) -> float:
        # ein Liter Spielraum, weil die Anzeige nur ganze Liter zeigt
        return self.max_flow * max(seconds, 1.0) / 60.0 + 1.0

    def check(self, liters: int, confidence: float, now: float) -> str:
        """Stand pruefen; bei OK ist er uebernommen."""
        if confidence < self.min_confidence:
            return UNSURE
        delta = liters - self.last_liters
        if delta < 0:
            self.pending = None
            return BACKWARDS
        if delta > self._allowed(now - self.last_time):
            self.pending = None
            return TOO_FAST
        if delta >= self.confirm_liters and self.confirm_liters > 0:
            pending = self.pending
            if pending is None or not (
                0 <= liters - pending[0] <= self._allowed(now - pending[1])
            ):
                self.pending = (liters, now)
                return WAITING
        self.set(liters, now)
        return OK

    def set(self, liters: int, now: float) -> None:
        """Stand ungeprueft setzen."""
        self.last_liters = liters
        self.last_time = now
        self.pending = None


class FlowMeter:
    """Durchfluss in Liter pro Minute ueber ein Zeitfenster."""

    def __init__(self, window: float) -> None:
        self.window = float(window)
        self._points: deque[tuple[float, int]] = deque()

    def reset(self) -> None:
        self._points.clear()

    def add(self, now: float, liters: int) -> None:
        self._points.append((now, liters))
        # einen Punkt vor dem Fenster behalten, um dazwischen zu rechnen
        while len(self._points) > 2 and self._points[1][0] <= now - self.window:
            self._points.popleft()

    def rate(self) -> float | None:
        if len(self._points) < 2:
            return None
        end_t, end_l = self._points[-1]
        start_t, start_l = self._points[0]
        want = end_t - self.window
        if start_t < want:
            next_t, next_l = self._points[1]
            part = (want - start_t) / (next_t - start_t)
            start_t, start_l = want, start_l + (next_l - start_l) * part
        if end_t - start_t < 1:
            return None
        return max(0.0, (end_l - start_l) * 60.0 / (end_t - start_t))
