"""Diagnostics for the CTEK CS ONE integration."""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import Charger, CtekConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: CtekConfigEntry
) -> dict[str, Any]:
    """Return diagnostics.

    The output lists only fields known to be harmless, instead of removing the
    sensitive ones. Names, identifiers and credentials never get in.
    """
    coordinator = entry.runtime_data
    return {
        "last_update_success": coordinator.last_update_success,
        "chargers": [_charger(charger) for charger in coordinator.data.values()],
    }


def _charger(charger: Charger) -> dict[str, Any]:
    device, state = charger.device, charger.state
    return {
        "model": device.model,
        "firmware_version": device.firmware_version,
        "available_firmware": device.available_firmware,
        "connected": charger.connected,
        "online": charger.online,
        "connector_status": device.connector_status,
        "stream_connected": charger.stream_connected,
        "received_at": charger.received_at and charger.received_at.isoformat(),
        "readings_current": charger.readings_current,
        "phase": charger.phase,
        "session_charge": charger.meter.amp_hours,
        "charges_in_history": (
            None if charger.history is None else len(charger.history)
        ),
        "state": state
        and {
            "code": state.code,
            "session_active": state.session_active,
            "program": state.program,
            "voltage": state.voltage,
            "current": state.current,
            "state_of_charge": state.state_of_charge,
            "time_remaining": state.time_remaining,
            "error_critical": state.error_critical,
            "error_recoverable": state.error_recoverable,
            "timestamp": state.timestamp and state.timestamp.isoformat(),
        },
    }
