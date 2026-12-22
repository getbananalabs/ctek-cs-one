"""Charge and energy delivered during a session, measured from the readings."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, NamedTuple

from .api import CODE_OFFLINE, ChargerState

# The current changes slowly, so a shorter gap can be bridged. After a longer one
# the total would be a guess.
MAX_GAP: Final = timedelta(minutes=30)
# A lower reading means that no battery is measured. A higher one is not a
# reading of a 12 V battery.
MIN_VOLTAGE: Final = 1.0
MAX_VOLTAGE: Final = 20.0


def valid_voltage(voltage: float | None) -> float | None:
    """Return the voltage if it is a battery voltage, otherwise None."""
    if voltage is None or not MIN_VOLTAGE <= voltage <= MAX_VOLTAGE:
        return None
    return voltage


@dataclass(frozen=True, slots=True)
class MeterReading:
    """State of the meter that survives a restart."""

    amp_hours: float
    active: bool
    timestamp: datetime | None = None
    current: float | None = None
    # None when the energy of the session is not known, for example after an
    # update from a version that did not measure it.
    kilowatt_hours: float | None = None
    voltage: float | None = None


class _Sample(NamedTuple):
    timestamp: datetime
    current: float
    # The latest battery voltage of the session, if there was one.
    voltage: float | None


class ChargeMeter:
    """Add up the current, and voltage times current, of one session.

    The charger does not report the delivered charge until the session is over. A
    total is None when a part of the session is missing. After a session ends, its
    totals stay until the next one starts.
    """

    def __init__(self) -> None:
        """Initialize the meter."""
        self.amp_hours: float | None = None
        self.kilowatt_hours: float | None = None
        # Whether this meter saw the charger go from idle to charging. A total
        # restored after a restart does not show that.
        self.start_seen = False
        self._active: bool | None = None
        self._last: _Sample | None = None

    @property
    def reading(self) -> MeterReading | None:
        """Return what is needed to continue after a restart."""
        if self.amp_hours is None or self._active is None:
            return None
        if (last := self._last) is None:
            return MeterReading(
                self.amp_hours, self._active, kilowatt_hours=self.kilowatt_hours
            )
        return MeterReading(
            self.amp_hours,
            self._active,
            last.timestamp,
            last.current,
            self.kilowatt_hours,
            last.voltage,
        )

    def update(self, state: ChargerState) -> None:
        """Process a new state."""
        if state.code == CODE_OFFLINE or state.session_active is None:
            # The charger may go on charging. The gap decides once it is back.
            return
        if not state.session_active:
            if (
                self._last is not None
                and state.timestamp is not None
                and state.timestamp - self._last.timestamp > MAX_GAP
            ):
                # The session ended somewhere in the gap.
                self._forget_totals()
            self._active = False
            self._last = None
            return
        if not self._active:
            # Without having seen the start, the totals cannot be known.
            self.start_seen = self._active is False
            self.amp_hours = self.kilowatt_hours = 0.0 if self.start_seen else None
            self._active = True
        if state.timestamp is not None and state.current is not None:
            self._add(
                _Sample(
                    state.timestamp,
                    max(state.current, 0.0),
                    valid_voltage(state.voltage),
                )
            )

    def restore(self, reading: MeterReading) -> None:
        """Continue from the state before a restart."""
        saved = None
        if reading.active and reading.timestamp and reading.current is not None:
            saved = _Sample(
                reading.timestamp, reading.current, valid_voltage(reading.voltage)
            )
        if self._active is None:
            self._restore_totals(reading)
            if saved is not None:
                self._active = True
                self._last = saved
                self.start_seen = False
            return
        if self.amp_hours is not None:
            return
        if not self._active:
            self._restore_totals(reading)
        elif saved is not None:
            # The first messages arrived before the restored state.
            latest, self._last = self._last, saved
            self._restore_totals(reading)
            if latest is not None:
                self._add(latest)

    def _restore_totals(self, reading: MeterReading) -> None:
        self.amp_hours = reading.amp_hours
        self.kilowatt_hours = reading.kilowatt_hours

    def _forget_totals(self) -> None:
        """Give up the totals of a session of which a part is missing."""
        self.amp_hours = self.kilowatt_hours = None
        self.start_seen = False

    def _add(self, sample: _Sample) -> None:
        if (last := self._last) is not None:
            if sample.timestamp <= last.timestamp:
                # The service repeats the last message after a reconnect.
                return
            if sample.timestamp - last.timestamp > MAX_GAP:
                self._forget_totals()
            else:
                hours = (sample.timestamp - last.timestamp).total_seconds() / 3600
                if self.amp_hours is not None:
                    self.amp_hours += (last.current + sample.current) / 2 * hours
                if self.kilowatt_hours is not None:
                    self.kilowatt_hours = _add_energy(
                        self.kilowatt_hours, last, sample, hours
                    )
            if sample.voltage is None:
                # The voltage changes slowly, so the last one stands in.
                sample = sample._replace(voltage=last.voltage)
        self._last = sample


def _add_energy(
    total: float, last: _Sample, sample: _Sample, hours: float
) -> float | None:
    """Add the energy between two samples, or return None if it is not known."""
    before = last.voltage if last.voltage is not None else sample.voltage
    after = sample.voltage if sample.voltage is not None else before
    if before is None or after is None:
        # Without any voltage, only a step without current is known.
        return total if last.current == sample.current == 0 else None
    return total + (before * last.current + after * sample.current) / 2 * hours / 1000
