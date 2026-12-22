"""Sensors for the CTEK CS ONE integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .api import CODE_OFFLINE, ChargeRecord, ChargerState
from .const import HISTORY_WINDOW
from .coordinator import Charger, CtekConfigEntry
from .entity import CtekEntity, add_charger_entities
from .meter import MeterReading
from .phase import Phase

PARALLEL_UPDATES = 0

PROGRAMS: Final = {
    "APTO": "apto",
    "RECOND": "recond",
    "SUPPLY": "supply",
    "WAKE UP": "wake_up",
}


def _recent(charger: Charger) -> list[ChargeRecord] | None:
    if charger.history is None:
        return None
    start = dt_util.utcnow() - HISTORY_WINDOW
    return [record for record in charger.history if record.ended >= start]


def _history_total(charger: Charger) -> float | None:
    if (records := _recent(charger)) is None:
        return None
    return round(sum(record.amp_hours for record in records), 3)


def _history_attributes(charger: Charger) -> dict[str, Any]:
    return {
        "charges": [
            {
                "ended": record.ended.isoformat(),
                "minutes": record.minutes,
                "amp_hours": record.amp_hours,
            }
            for record in _recent(charger) or []
        ]
    }


def _code_available(charger: Charger) -> bool:
    return charger.readings_current or (
        charger.state is not None and charger.state.code == CODE_OFFLINE
    )


@dataclass(frozen=True, kw_only=True)
class CtekSensorDescription(SensorEntityDescription):
    """Sensor that describes the charger as a whole."""

    value_fn: Callable[[Charger], StateType | datetime]
    attributes_fn: Callable[[Charger], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class CtekLiveSensorDescription(SensorEntityDescription):
    """Sensor that comes from the live data stream."""

    value_fn: Callable[[Charger, ChargerState], StateType]
    available_fn: Callable[[Charger], bool] = lambda charger: charger.readings_current


LIVE_SENSORS: Final = (
    CtekLiveSensorDescription(
        key="voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=2,
        value_fn=lambda _, state: state.voltage,
    ),
    CtekLiveSensorDescription(
        key="current",
        device_class=SensorDeviceClass.CURRENT,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricCurrent.AMPERE,
        suggested_display_precision=2,
        value_fn=lambda _, state: state.current,
    ),
    CtekLiveSensorDescription(
        key="state_of_charge",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda _, state: state.state_of_charge,
    ),
    CtekLiveSensorDescription(
        key="phase",
        translation_key="phase",
        device_class=SensorDeviceClass.ENUM,
        options=list(Phase),
        value_fn=lambda charger, _: charger.phase,
    ),
    CtekLiveSensorDescription(
        key="program",
        translation_key="program",
        device_class=SensorDeviceClass.ENUM,
        options=list(PROGRAMS.values()),
        value_fn=lambda _, state: PROGRAMS.get((state.program or "").upper()),
    ),
    CtekLiveSensorDescription(
        # The unit is not documented and the value does not always match the app.
        key="time_remaining",
        translation_key="time_remaining",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda _, state: state.time_remaining,
    ),
    CtekLiveSensorDescription(
        key="state_code",
        translation_key="state_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda _, state: state.code,
        available_fn=_code_available,
    ),
)

SESSION_CHARGE: Final = CtekLiveSensorDescription(
    key="session_charge",
    translation_key="session_charge",
    native_unit_of_measurement="Ah",
    state_class=SensorStateClass.TOTAL_INCREASING,
    suggested_display_precision=1,
    value_fn=lambda charger, _: (
        None if charger.meter.amp_hours is None else round(charger.meter.amp_hours, 2)
    ),
)

SENSORS: Final = (
    CtekSensorDescription(
        # Changes with every message, which would flood the activity log.
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda charger: charger.last_reading,
    ),
    CtekSensorDescription(
        # Seen as "Offline" while the charger was charging, so nothing relies on it.
        key="connector_status",
        translation_key="connector_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda charger: charger.device.connector_status,
    ),
    CtekSensorDescription(
        key="charge_history",
        translation_key="charge_history",
        native_unit_of_measurement="Ah",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_history_total,
        attributes_fn=_history_attributes,
    ),
)


@dataclass(frozen=True)
class MeterStoredData(ExtraStoredData):
    """State of the meter as Home Assistant stores it."""

    reading: MeterReading | None

    def as_dict(self) -> dict[str, Any]:
        """Return a form that can be saved as JSON."""
        if (reading := self.reading) is None:
            return {}
        return {
            "amp_hours": reading.amp_hours,
            "active": reading.active,
            "timestamp": reading.timestamp and reading.timestamp.isoformat(),
            "current": reading.current,
        }

    @staticmethod
    def parse(data: dict[str, Any]) -> MeterReading | None:
        """Read the saved form. Return None if there is nothing to continue from."""
        try:
            return MeterReading(
                float(data["amp_hours"]),
                data["active"] is True,
                data["timestamp"] and datetime.fromisoformat(data["timestamp"]),
                None if data["current"] is None else float(data["current"]),
            )
        except KeyError, TypeError, ValueError:
            return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CtekConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    add_charger_entities(
        entry,
        async_add_entities,
        lambda coordinator, device_id: [
            *(
                CtekLiveSensor(coordinator, device_id, description)
                for description in LIVE_SENSORS
            ),
            *(
                CtekSensor(coordinator, device_id, description)
                for description in SENSORS
            ),
            CtekSessionChargeSensor(coordinator, device_id, SESSION_CHARGE),
        ],
    )


class CtekSensor(CtekEntity, SensorEntity):
    """Sensor that describes the charger as a whole."""

    entity_description: CtekSensorDescription
    _unrecorded_attributes = frozenset({"charges"})

    @property
    def native_value(self) -> StateType | datetime:
        """Return the value."""
        charger = self.charger
        return None if charger is None else self.entity_description.value_fn(charger)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes."""
        charger = self.charger
        if charger is None or self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(charger)


class CtekLiveSensor(CtekEntity, SensorEntity):
    """Sensor that comes from the live data stream."""

    entity_description: CtekLiveSensorDescription

    @property
    def available(self) -> bool:
        """Return whether the reading is current, even if the last poll failed."""
        charger = self.charger
        return charger is not None and self.entity_description.available_fn(charger)

    @property
    def native_value(self) -> StateType:
        """Return the value."""
        charger = self.charger
        if charger is None or charger.state is None:
            return None
        return self.entity_description.value_fn(charger, charger.state)


class CtekSessionChargeSensor(CtekLiveSensor, RestoreEntity):
    """Charge delivered during a session, which has to survive a restart."""

    async def async_added_to_hass(self) -> None:
        """Continue from the state before a restart."""
        if (
            (extra := await self.async_get_last_extra_data()) is not None
            and (reading := MeterStoredData.parse(extra.as_dict())) is not None
            and (charger := self.charger) is not None
        ):
            charger.meter.restore(reading)
        await super().async_added_to_hass()

    @property
    def extra_restore_state_data(self) -> MeterStoredData:
        """Return the state of the meter."""
        charger = self.charger
        return MeterStoredData(None if charger is None else charger.meter.reading)
