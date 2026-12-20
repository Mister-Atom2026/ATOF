"""Wanted-level, fine and bribe mechanics used by :mod:`engine`.

The game engine keeps ``WantedLevel`` as the public type used by saves and the
game loop.  That class simply subclasses :class:`WantedState` from this module,
so the mechanics can be built and tested without importing pygame or the rest
of the engine.
"""

from __future__ import annotations

#: Highest achievable wanted level (number of "stars").
MAX_WANTED_LEVEL = 7
#: Price (₭) added for each wanted star when bribing.
BRIBE_COST_PER_LEVEL = 500
#: Smallest administrative payment accepted for a bribe.
MIN_BRIBE_COST = 300
#: One wanted star fades after twelve seconds out of police sight at 60 FPS.
STAR_DECAY_FRAMES = 12 * 60
# The city scanner uses simulated 60 Hz frames, independently of display FPS.
SCANNER_DECAY_FRAMES = 30 * 60
#: Hard cap for a single outstanding fine (keeps saves sane).
MAX_FINE = 50_000


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


class WantedState:
    """Track police attention, accumulated fines and bribe payments.

    ``level`` and ``escape_timer`` keep their original meaning from the old
    ``WantedLevel`` implementation.  ``fines`` is the total amount (₭) the
    player owes for crimes such as theft or property damage; it is paid off
    together with a bribe or separately via :meth:`pay_fine`.
    """

    MAX_LEVEL = MAX_WANTED_LEVEL
    BRIBE_COST_PER_LEVEL = BRIBE_COST_PER_LEVEL
    MAX_FINE = MAX_FINE

    def __init__(self, level=0, escape_timer=0, fines=0):
        self.level = self._clamp_level(level)
        self.escape_timer = max(0.0, float(escape_timer))
        self.fines = self._clamp_fine(fines)
        self.fine_reasons: list[str] = []
        self.vehicle_switch_decay = False
        self.speeding_cooldown = 0.0
        self._scanner_alert_enabled = False
        self.last_known_pos = None

    @property
    def alert_level(self):
        return self.level

    @alert_level.setter
    def alert_level(self, value):
        self.level = self._clamp_level(value)

    def enable_scanner_alert(self, *, restore_remaining=False) -> None:
        """Use the scanner cooldown for the city alert indicator."""
        if self._scanner_alert_enabled:
            return
        self._scanner_alert_enabled = True
        if self.level and not (
            restore_remaining and 0 < self.escape_timer <= SCANNER_DECAY_FRAMES
        ):
            self.escape_timer = float(SCANNER_DECAY_FRAMES)

    @property
    def scanner_alert_enabled(self) -> bool:
        return self._scanner_alert_enabled

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @classmethod
    def _clamp_level(cls, value) -> int:
        return max(0, min(cls.MAX_LEVEL, _as_int(value)))

    @classmethod
    def _clamp_fine(cls, value) -> int:
        return max(0, min(cls.MAX_FINE, _as_int(value)))

    @staticmethod
    def _timer_for_level(level: int) -> float:
        """Time (in simulated frames) needed to lose one star."""
        return STAR_DECAY_FRAMES if level else 0.0

    # ------------------------------------------------------------------
    # Crimes and fines
    # ------------------------------------------------------------------
    def add_fine(self, amount, reason: str = "") -> int:
        """Add a fine and return the amount actually added (never negative)."""
        added = self._clamp_fine(amount)
        if not added:
            return 0
        self.fines = self._clamp_fine(self.fines + added)
        if reason:
            self.fine_reasons.append(str(reason))
            self.fine_reasons[:] = self.fine_reasons[-5:]
        return added

    def report_administrative_fine(
        self, amount, reason: str = "", *, witnessed: bool = False
    ) -> int:
        """Record a minor violation only when police or a witness observed it."""
        if not witnessed:
            return 0
        return self.add_fine(amount, reason)

    def report_speeding(self, speed_kmh, *, witnessed: bool = False) -> int:
        """Issue at most one witnessed speeding fine every ten seconds."""
        if speed_kmh < 120.0 or not witnessed or self.speeding_cooldown > 0.0:
            return 0
        added = self.report_administrative_fine(200, "speeding", witnessed=True)
        if added:
            self.speeding_cooldown = 10.0 * 60.0
        return added

    @property
    def total_fine(self) -> int:
        return self.fines

    def raise_level(self, amount: int = 1, fine=0, reason: str = "") -> int:
        """Raise the wanted level, optionally issuing a fine for the crime."""
        self.level = min(self.MAX_LEVEL, self.level + max(1, _as_int(amount, 1)))
        duration = SCANNER_DECAY_FRAMES if self._scanner_alert_enabled else self._timer_for_level(self.level)
        self.escape_timer = max(self.escape_timer, duration)
        if fine:
            self.add_fine(fine, reason)
        return self.level

    # ------------------------------------------------------------------
    # Costs and payments
    # ------------------------------------------------------------------
    def bribe_cost(self) -> int:
        """Cost (₭) to clear the full wanted state and all unpaid fines."""
        return max(
            MIN_BRIBE_COST,
            self.BRIBE_COST_PER_LEVEL * self.level + self.fines,
        )

    def bribe(self, money) -> tuple[bool, int]:
        """Try to bribe the police.

        On success all wanted stars and fines are cleared.
        Returns ``(success, amount_spent)``; no money is spent on failure.
        """
        cost = self.bribe_cost()
        if _as_int(money) < cost:
            return False, 0
        self.clear()
        return True, cost

    def pay_fine(self, money) -> tuple[bool, int]:
        """Pay only the outstanding fine, keeping the wanted level.

        Returns ``(success, amount_spent)``.
        """
        cost = self.fines
        if cost <= 0 or _as_int(money) < cost:
            return False, 0
        self.fines = 0
        self.fine_reasons.clear()
        return True, cost

    # ------------------------------------------------------------------
    # Time / reset
    # ------------------------------------------------------------------
    def mark_vehicle_switch(self) -> None:
        """Accelerate wanted decay after changing cars outside police sight."""
        if self.level:
            self.vehicle_switch_decay = True

    def update(
        self,
        frame_scale: float,
        nearby_police: bool = False,
        *,
        visible_police: bool | None = None,
        scanner_visible: bool | None = None,
    ) -> None:
        self.speeding_cooldown = max(
            0.0, self.speeding_cooldown - max(0.0, frame_scale)
        )
        if scanner_visible is not None:
            self.enable_scanner_alert()
            if not self.level:
                return
            if scanner_visible:
                self.escape_timer = float(SCANNER_DECAY_FRAMES)
                return
            remaining = max(0.0, frame_scale)
            if self.escape_timer <= 0:
                self.escape_timer = float(SCANNER_DECAY_FRAMES)
            while self.level and remaining >= self.escape_timer:
                remaining -= self.escape_timer
                self.level -= 1
                self.escape_timer = float(SCANNER_DECAY_FRAMES) if self.level else 0.0
            if self.level:
                self.escape_timer -= remaining
            return
        if visible_police is None:
            visible_police = nearby_police
        if self.level == 0 or visible_police:
            return
        decay_rate = 2.0 if self.vehicle_switch_decay else 1.0
        self.escape_timer = max(0.0, self.escape_timer - frame_scale * decay_rate)
        if self.escape_timer == 0:
            self.level -= 1
            if self.level:
                self.escape_timer = self._timer_for_level(self.level)
            # Outstanding fines survive cooling off - they still have to be paid.

    def clear(self) -> None:
        """Fully reset wanted level, timer and fines (e.g. after being busted)."""
        self.level = 0
        self.last_known_pos = None
        self.escape_timer = 0.0
        self.fines = 0
        self.fine_reasons.clear()
        self.vehicle_switch_decay = False
