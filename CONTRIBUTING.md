# Contributing

Thank you for helping. This is a small project, so a short, focused issue or pull request gets the fastest answer.

## What helps the most

- **Recordings from other chargers**, especially state codes that the integration does not know yet and real errors. Turn on **State code** and **Last reading** on the device page, then attach a diagnostics file to an issue. The integration puts no names, device identifiers or credentials into it. It does contain the times of the current charge, and Home Assistant adds your time zone, details of your system and the list of your custom integrations.
- **Translations.** `translations/en.json` is the source. Add a file with the same keys for your language.
- **Bug reports** with the version of the integration and of Home Assistant, what happened and what you expected.

## Never share

Your CTEK password, the application key, a token, a serial number or an email address. Not in an issue, a test, a commit or a screenshot. Report security problems privately as described in [SECURITY.md](SECURITY.md).

## Pull requests

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest --cov
```

All checks must pass and new code needs tests. The integration stays read only: changes that send commands to a charger will not be merged.

## Work with an AI agent

If you use Claude Code, Codex, Copilot or another coding agent, it finds its instructions in [AGENTS.md](AGENTS.md): what each file does, the checks to run and the rules that keep the integration read only. You are responsible for the change you submit, whoever wrote it.

To have an AI assistant write automations for your own home, paste the text from [Ask an AI assistant](README.md#ask-an-ai-assistant) into the chat.

## Try it without a charger

The tests run against a fake cloud, so you need neither a charger nor an account. To try the integration in a real Home Assistant with sample data, run `python dev/run_demo.py CONFIG_DIR`. The interface is described in [docs/protocol.md](docs/protocol.md).

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).
