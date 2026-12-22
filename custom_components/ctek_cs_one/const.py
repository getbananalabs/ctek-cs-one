"""Constants for the CTEK CS ONE integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "ctek_cs_one"

CONF_PASSWORD_HASH: Final = "password_hash"  # noqa: S105

# The device list carries the online flag, so it is polled on its own schedule
# no matter how many live messages arrive in the meantime.
DEVICE_POLL_INTERVAL: Final = timedelta(minutes=5)
HISTORY_POLL_INTERVAL: Final = timedelta(hours=1)
HISTORY_WINDOW: Final = timedelta(days=30)

# A stream can go quiet while the connection stays open. Only a new connection
# brings it back.
STREAM_SILENCE_ACTIVE: Final = 60.0
STREAM_SILENCE_IDLE: Final = 600.0
STREAM_BACKOFF_MIN: Final = 5.0
STREAM_BACKOFF_MAX: Final = 300.0

# Age after which the last reading is no longer presented as current.
STALE_ACTIVE: Final = timedelta(minutes=5)
STALE_IDLE: Final = timedelta(minutes=25)
# A live message this recent outweighs an "offline" flag in the device list.
LIVE_PROOF: Final = timedelta(minutes=1)
# A reading from further in the future has a wrong time.
CLOCK_TOLERANCE: Final = timedelta(minutes=5)

HISTORY_LIMIT: Final = 500

# A single incomplete device list must not delete a device.
POLLS_BEFORE_REMOVAL: Final = 3

# Vehicles are config subentries, so renaming one keeps its history.
SUBENTRY_VEHICLE: Final = "vehicle"
VEHICLE_NAME_MAX: Final = 40
# Keys of the entities that each charger has only when there are vehicles.
VEHICLE_KEYS: Final = (
    "vehicle",
    "vehicle_unconfirmed",
    "charge_events",
    "confirm_vehicle",
)
SESSIONS_STORAGE_VERSION: Final = 1
# Minor version 2 (release 0.3.0) adds energy, voltages and the top phase.
# Minor version 3 (release 0.3.1) reads the time of a cloud record as its start.
SESSIONS_STORAGE_MINOR_VERSION: Final = 3
# Charges listed in one attribute, so that a state stays small.
CHARGES_LIMIT: Final = 100
SESSIONS_SAVE_DELAY: Final = 5.0

SERVICE_ASSIGN_VEHICLE: Final = "assign_vehicle"
ATTR_VEHICLE: Final = "vehicle"
ATTR_SESSION_ID: Final = "session_id"
ATTR_CONFIRMED: Final = "confirmed"
ATTR_VEHICLE_IDS: Final = "vehicle_ids"
ATTR_DISCARDED: Final = "discarded"
