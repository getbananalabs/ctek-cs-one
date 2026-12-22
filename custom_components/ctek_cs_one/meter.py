"""Charge delivered during a session, measured from the current."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from .api import CODE_OFFLINE, ChargerState

# The current changes slowly, so a shorter gap can be bridged. After a longer one
# the total would be a guess.
MAX_GAP: Final = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class MeterReading:
    """State of the meter that survives a restart."""

    amp_hours: float
    active: bool
    timestamp: datetime | None = None
    current: float | None = None


class ChargeMeter:
    """Add up the current of one session.

    The charger does not report the delivered charge until the session is over. The
    total is None when a part of the session is missing. After a session ends, its
    total stays until the next one starts.
    """

    def __init__(self) -> None:
        """Initialize the meter."""
        self.amp_hours: float | None = None
        self._active: bool | None = None
        self._last: tuple[datetime, float] | None = None

    @property
    def reading(self) -> MeterReading | None:
        """Return what is needed to continue after a restart."""
        if self.amp_hours is None or self._active is None:
            return None
        return MeterReading(self.amp_hours, self._active, *(self._last or ()))

    def update(self, state: ChargerState) -> None:
        """Process a new state."""
        if state.code == CODE_OFFLINE or state.session_active is None:
            # The charger may go on charging. The gap decides once it is back.
            return
        if not state.session_active:
            if (
                self._last is not None
                and state.timestamp is not None
                and state.timestamp - self._last[0] > MAX_GAP
            ):
                # The session ended somewhere in the gap.
                self.amp_hours = None
            self._active = False
            self._last = None
            return
        if not self._active:
            # Without having seen the start, the total cannot be known.
            self.amp_hours = None if self._active is None else 0.0
            self._active = True
        if state.timestamp is not None and state.current is not None:
            self._add(state.timestamp, max(state.current, 0.0))

    def restore(self, reading: MeterReading) -> None:
        """Continue from the state before a restart."""
        if self._active is None:
            self.amp_hours = reading.amp_hours
            if reading.active and reading.timestamp and reading.current is not None:
                self._active = True
                self._last = (reading.timestamp, reading.current)
            return
        if self.amp_hours is not None:
            return
        if not self._active:
            self.amp_hours = reading.amp_hours
        elif reading.active and reading.timestamp and reading.current is not None:
            # The first messages arrived before the restored state.
            latest, self._last = self._last, (reading.timestamp, reading.current)
            self.amp_hours = reading.amp_hours
            if latest is not None:
                self._add(*latest)

    def _add(self, timestamp: datetime, current: float) -> None:
        if self._last is not None:
            since, previous = self._last
            if timestamp <= since:
                # The service repeats the last message after a reconnect.
                return
            if timestamp - since > MAX_GAP:
                self.amp_hours = None
            elif self.amp_hours is not None:
                hours = (timestamp - since).total_seconds() / 3600
                self.amp_hours += (previous + current) / 2 * hours
        self._last = (timestamp, current)
