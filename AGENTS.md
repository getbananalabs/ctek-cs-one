# Notes for coding agents

This file is for AI coding agents (Claude Code, GitHub Copilot, Cursor and others) that work on this repository. People are welcome to read it too. To help a user set up the charger in their own home, see [Ask an AI assistant](README.md#ask-an-ai-assistant) in the README instead.

## What this is

A custom Home Assistant integration for the **CTEK CS ONE Gen 2** charger. It reads the charger through the CTEK cloud: a websocket stream for live readings and a device list every five minutes. The domain is `ctek_cs_one`. The interface is described in [docs/protocol.md](docs/protocol.md).

| File | Role |
| --- | --- |
| `custom_components/ctek_cs_one/api.py` | Read-only client for the CTEK cloud: sign-in, device list, history |
| `custom_components/ctek_cs_one/stream.py` | Live data stream with a watchdog for connections that go quiet |
| `custom_components/ctek_cs_one/coordinator.py` | Polls the device list, joins it with the stream, adds and removes chargers |
| `custom_components/ctek_cs_one/phase.py` | Charging phase derived from the state code and voltage |
| `custom_components/ctek_cs_one/meter.py` | Ah and kWh delivered during a session, measured from the current and voltage |
| `custom_components/ctek_cs_one/sessions.py` | Charging sessions and their vehicles: guess, confirmation, history, cloud figures, and the facts of each charge (energy, voltages, furthest phase) |
| `custom_components/ctek_cs_one/storage.py` | Storage of the sessions and the upgrade of data saved by older releases |
| `custom_components/ctek_cs_one/select.py`, `event.py`, `services.py` | Vehicle on a charger, session events and the `assign_vehicle` action |
| `custom_components/ctek_cs_one/config_flow.py` | Setup, reauthentication, reconfiguration and vehicles (config subentries) |
| `custom_components/ctek_cs_one/translations/` | `en.json` is the source, `cs.json` is the Czech translation |
| `blueprints/automation/ctek_cs_one/` | Blueprint that asks on the phone which vehicle is charging |
| `tests/` | pytest with `pytest-homeassistant-custom-component` and a fake cloud in `tests/fake_cloud.py` |

## Set up and check

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest --cov
```

All five must pass. Coverage stays at or above its current level: a new branch in the code gets a test.

## Rules

- **Read only.** The integration never sends a command to a charger: no start, stop, program change or firmware update. Do not add one, not even behind an option.
- **No CTEK application key in the repository.** Not in code, tests, fixtures, docs, issues or commit history. The user enters it in the setup form. Tests use the fake cloud in `tests/fake_cloud.py` with made-up values.
- **No personal data.** No real email addresses, serial numbers, device IDs, tokens or recordings that identify a person or a charger. Anonymize recordings before you add them to tests or docs.
- **Write your own code.** Do not copy code or text from other CTEK integrations or from the CTEK apps. Facts about the interface go into `docs/protocol.md` with how they were observed.
- **Do not guess the interface.** A state code, field or unit that has not been observed stays unknown in the code and in the docs. Say "measured once" when it was measured once.

## How the code is written

- Follow the patterns of the best core integrations: `DataUpdateCoordinator`, entity descriptions, `has_entity_name`, translations for every name and error, `diagnostics.py` that lists only fields known to be harmless (an allowlist, not redaction). The target is the Home Assistant quality scale, tracked in `quality_scale.yaml`; update it when a rule changes.
- All I/O is async. Network failures back off and recover without a restart; the user never needs to reload the integration after an outage.
- An entity that does not know its value is `unknown` or unavailable. It never shows an old value as if it were current.
- Vehicles are referred to by their subentry ID, never by name, so renaming keeps the history. Without vehicles, no vehicle entity exists and no session is followed. A session still running when the last vehicle is removed is closed then, as is one without data for a day when Home Assistant starts.
- An end that Home Assistant did not see is never guessed. `ended` is then the last message and `ended_before` the latest possible end; duration and charge stay unknown until the CTEK history tells them.
- Session logic stays in `sessions.py` without Home Assistant objects, like `meter.py` and `phase.py`, so it can be tested on its own.
- The saved form of a session is written and read in `sessions.py` (`_dump`, `_parse`, `FACTS`). The store and the upgrade of data saved by older releases are in `storage.py`: a new field of a saved session raises `SESSIONS_STORAGE_MINOR_VERSION` and gets a step in `storage.migrate`. Saved sessions of an older version get `None`, never a guess. A field is never renamed: a new name is saved next to the old one, so that the previous release keeps reading it. Minor version 3 corrects what 0.3.0 took from the CTEK history: a record that cannot belong to its charge is released, and the next look at the history matches the right one. A minor version keeps the data readable for the previous release; a change that it cannot read needs a new major version.
- The `charges` attributes are excluded from the recorder. With vehicles, they are limited to `CHARGES_LIMIT` items; without vehicles, the list of a charger stays as in 0.2.0. A new field goes into every list of charges and into the `session_ended` event under the same name.
- Every user-visible string is in `translations/en.json`, with the same keys in every other language file. `tests/test_translations.py` checks this.

## Texts

- American English for code, comments, docs and the English translation.
- Plain, professional sentences that name what happens. No jokes, no metaphors, no marketing words.
- Use the en dash "–" where a dash is needed, never the em dash. No "·" as a separator.

## Releases

Semantic versioning. A release changes `version` in `manifest.json`, adds an entry to [CHANGELOG.md](CHANGELOG.md) and gets a GitHub release with the same tag (`v0.1.0`). HACS installs from those releases.

## Security

Report a vulnerability privately as described in [SECURITY.md](SECURITY.md), never in a public issue or pull request. Never put a password, an application key or a token in an issue, a test or a commit, not even as an example.
