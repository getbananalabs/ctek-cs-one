# How the CTEK CS ONE Gen 2 talks to the cloud

This is an unofficial description of the interface as it behaved in December 2026 with firmware 5.6.5. CTEK does not document it and can change it at any time.

Each fact is marked by its source:

- **Observed**: seen in the operation of a real charger.
- **Reported**: described publicly by another user, not verified here.
- **Unknown**: nobody knows yet. The code has to cope with anything.

## Sign-in

| | |
|---|---|
| Host | `https://iot.ctek.com`, no other |
| Sign in | `POST /oauth/token` with a JSON body: `grant_type=password`, `client_id`, `client_secret`, `username` (email), `password` (SHA-256 of the password, lowercase hex) |
| Refresh | `POST /oauth/token` with a **form** body: `grant_type=refresh_token`, `refresh_token`, `client_id`, `client_secret` |
| Answer | `access_token`, `refresh_token` (can be missing, then the old one stays valid), `expires_in` (about 24 hours) |
| Wrong password or unknown account | HTTP 400, `error` is `invalid_grant` (reported) |
| Wrong application key | HTTP 401, `error` is `invalid_client` (reported) |

All other requests carry `Authorization: Bearer <access_token>`. After a 401, renew the token once and repeat the request.

The client ID and secret identify the CTEK mobile app. They are not part of this repository.

## REST

Answers are wrapped in `data`, `status_code`, `status_message` and `timestamp`. An error can also be reported by the `status_code` inside the body.

| Request | Returns |
|---|---|
| `GET /api/v3/device/list` | The devices, as a list or under `devices` |
| `GET /api/v3/device/history/month?deviceId=&fromDate=` | Finished charges of a month. `fromDate` is `YYYY-MM-DD`, the first day of the month |
| `GET /api/v3/device/status?deviceId=` | The state of the connection, no measurements. Not used by the integration |
| `GET /api/v3/device/configurations?deviceId=` | Settings as pairs of `key` and `value`. Not used by the integration |

### Device

`device_id`, `device_alias`, `device_type` (`CS_ONE_GEN_1` or `CS_ONE_GEN_2`), `model`, `standardized_model`, `hardware_id`, `firmware_id`, `firmware_version`, `owner`, `device_status`, `firmware_update`, `device_info`.

- `device_status.connected` is a boolean. Gen 1 has no `device_status`: it uses Bluetooth only and sends nothing to the cloud.
- `device_status.connectors` is a list of objects with `id` and `current_status`. Only `Available` and `Offline` have been observed. `Offline` was also reported for a charger that was connected and charging, so nothing should depend on it.
- `firmware_update` has `update_available` and, when an update is waiting, `firmware_version`.
- `device_info` contains `passkey`, the Bluetooth PIN. **Never log or store it.**

### Charge history

`data.charging_history_records` is a list. It can be missing or `null`.

| Field | Meaning |
|---|---|
| `time` | **Start** of the charge, ISO 8601 in UTC **without a zone suffix**, variable number of decimals. The end is `time` plus `duration` |
| `duration` | Whole minutes, can be 0 |
| `energy_used` | Charge delivered in Ah |

A charge in progress is not listed. Several records of zero length and almost no charge were observed within seconds of each other. Read with `time` as the start, they most likely come from connecting or touching the clamps, not from disconnecting. The integration never matches such a record to a charge.

That `time` is the start was observed on 6 finished charges of one charger: it matched the moment the battery was connected within seconds to minutes, while the end of each charge was hours later. Releases up to 0.3.0 read it as the end.

## Live data

`wss://iot.ctek.com/api/v1/socket/devices/transaction/{device_id}` with the Bearer header. There is no subscription message. The last state arrives right after connecting, then a message about every 15 seconds during a session, including the float phase.

Each message is a flat JSON object:

| Field | Type | Notes |
|---|---|---|
| `type` | text | `lvAppDeviceState` |
| `device_id` | text | |
| `session_started` | boolean | Stays `true` during float |
| `program` | text | `APTO`, `RECOND`, `SUPPLY`, `WAKE UP` |
| `charger_state` | integer | See below |
| `sampled_voltage` | integer | mV |
| `sampled_current` | integer | mA |
| `state_of_charge` | integer | %, in steps of 10, see below |
| `time_remaining` | integer | Unit unknown. `65535` means that it is not known |
| `error_critical`, `error_recoverable` | boolean | Only `false` observed. What a real error looks like is unknown |
| `timestamp` | text | ISO 8601 in UTC with `Z` |

Any value can be `null`. While the charger is idle or offline the measurements are `null` and `session_started` is `false`.

### State codes

| Code | Meaning | Certainty |
|---|---|---|
| -1 | The charger is offline | Observed |
| 1 | Idle | Observed |
| 4 | The first 30 seconds after connecting, probably a battery check | Observed twice |
| 5 | Charging, both bulk and absorption | Observed |
| 6 | Float | Observed |
| other | | Unknown |

## Lessons from operation

1. **The stream goes quiet.** After 25 to 50 minutes the messages can stop while the connection stays open. Reading REST does not wake it up, a new connection does. Protocol pings do not reveal the problem. Reconnecting after 60 seconds of silence during a session, and after 600 seconds otherwise, has worked well.
2. **Requests can hang.** A request without a time limit once blocked updates for an hour and a half. Every request needs a limit, 30 seconds is enough.
3. **Live messages must not postpone the poll of the device list.** Otherwise the charger can look offline for a whole charge.
4. **Bulk and absorption share a code.** Up to 14 V the charger delivers a constant power of about 100 W. Within two minutes of reaching 14 V it turns the current off for about 45 seconds, then holds 14.1 to 14.2 V while the current falls. All 5 recorded transitions looked the same. They come from one charger, and the limit has not been compared with the CTEK app.
5. **`time_remaining` is unreliable.** During absorption it roughly matched the hours shown in the app (3 against 4 hours). During bulk it did not (26 against 8 hours).
6. **`state_of_charge` follows the voltage, not the battery.** During bulk it rises in steps of 10 at almost the same voltages every time: 60 at 13.05 V, 70 at 13.28 V, 80 at 13.6 V and 90 at 14.0 V. It stays at 90 for the whole absorption phase and changes to 100 when that phase ends.
7. **The end of absorption cannot be predicted.** Three recorded charges ended at about 0.26 A, after 0.2, 0.9 and 2 hours. Two others ended at 0.96 A after 2.9 hours and at 1.2 A after more than 3 hours. When it ends, the current drops to almost zero and `state_of_charge` changes to 100 at once, but the code stayed at 5 for another three minutes before it changed to 6. This was measured once.
8. **The delivered charge can be measured.** The service reports it only after a session. Adding up `sampled_current` over time gave results within 5% of the history for sessions without missing data.
