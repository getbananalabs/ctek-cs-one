"""Diagnostics for the CTEK CS ONE integration."""

from collections import Counter
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import Charger, CtekConfigEntry
from .sessions import SessionBook, Source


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
        "vehicles": len(coordinator.vehicles),
        "chargers": [
            _charger(charger, coordinator.book) for charger in coordinator.data.values()
        ],
    }


def _sessions(book: SessionBook, device_id: str) -> dict[str, Any]:
    """Describe the sessions of a charger without vehicle names or IDs."""
    sessions = [session for session in book.sessions if session.charger == device_id]
    running = book.running(device_id)
    return {
        "stored": len(sessions),
        "confirmed": sum(session.confirmed for session in sessions),
        "from_cloud": sum(session.source is Source.CLOUD for session in sessions),
        "end_unknown": sum(session.ended_before is not None for session in sessions),
        "energy_measured": sum(
            session.energy_estimated is False for session in sessions
        ),
        "energy_estimated": sum(
            session.energy_estimated is True for session in sessions
        ),
        "connect_voltage_known": sum(
            session.connect_voltage is not None for session in sessions
        ),
        "top_phase": dict(
            Counter(str(session.top_phase) for session in sessions if session.top_phase)
        ),
        "preselected": device_id in book.preselected,
        "running": running
        and {
            "started": running.started.isoformat(),
            "last_seen": running.last_seen.isoformat(),
            "confirmed": running.confirmed,
            "vehicle_known": running.vehicle in book.vehicles,
            "start_seen": running.start_seen,
            "connect_voltage": running.connect_voltage,
            "top_phase": running.top_phase,
        },
    }


def _charger(charger: Charger, book: SessionBook | None) -> dict[str, Any]:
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
        "sessions": book and _sessions(book, device.device_id),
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
