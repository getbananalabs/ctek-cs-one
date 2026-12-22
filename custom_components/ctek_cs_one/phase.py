"""Charging phase derived from the charger state."""

from enum import StrEnum
from typing import Final

from .api import ChargerState

CODE_IDLE: Final = 1
CODE_STARTING: Final = 4
CODE_CHARGING: Final = 5
CODE_FLOAT: Final = 6

# The charger reports one code for the whole charge. These limits come from
# recorded charges of a single charger, see "How the phase is determined" in
# the README.
ABSORPTION_VOLTAGE: Final = 14.0
BULK_MIN_CURRENT: Final = 4.0


class Phase(StrEnum):
    """Charging phases."""

    IDLE = "idle"
    STARTING = "starting"
    BULK = "bulk"
    ABSORPTION = "absorption"
    FLOAT = "float"


_FIXED: Final = {
    CODE_IDLE: Phase.IDLE,
    CODE_STARTING: Phase.STARTING,
    CODE_FLOAT: Phase.FLOAT,
}


class PhaseTracker:
    """Follow the phase over time.

    Once a charge has reached the absorption voltage it stays in absorption, even
    while the charger pauses and the voltage drops.
    """

    def __init__(self) -> None:
        """Initialize the tracker."""
        self.phase: Phase | None = None
        self._reached_absorption = False

    def update(self, state: ChargerState) -> None:
        """Process a new state. An unknown code gives no phase."""
        if state.code != CODE_CHARGING or state.session_active is False:
            self._reached_absorption = False
        if state.code != CODE_CHARGING:
            self.phase = None if state.code is None else _FIXED.get(state.code)
            return
        if state.voltage is not None and state.voltage >= ABSORPTION_VOLTAGE:
            self._reached_absorption = True
        if self._reached_absorption:
            self.phase = Phase.ABSORPTION
        elif state.voltage is None or state.current is None:
            # Nothing to decide by. Keep the phase of a running charge.
            if self.phase not in (Phase.BULK, Phase.ABSORPTION):
                self.phase = None
        elif state.current >= BULK_MIN_CURRENT:
            self.phase = Phase.BULK
        else:
            self.phase = Phase.ABSORPTION
