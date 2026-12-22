<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.svg">
    <img src="docs/images/hero-light.svg" alt="CTEK CS ONE for Home Assistant. Live voltage, current and charging phase of a CTEK CS ONE Gen 2 charger." width="100%">
  </picture>
</p>

<p align="center">
  <img alt="Home Assistant 2026.10 or newer" src="https://img.shields.io/badge/Home%20Assistant-2026.10%2B-18bcf2">
  <img alt="Apache 2.0 license" src="https://img.shields.io/badge/license-Apache%202.0-0b8f6a">
  <img alt="Read only" src="https://img.shields.io/badge/access-read%20only-2f6fd6">
</p>

<p align="center">
  <a href="#what-you-get">What you get</a> |
  <a href="#a-charge-step-by-step">A charge</a> |
  <a href="#install">Install</a> |
  <a href="#how-it-works">How it works</a> |
  <a href="#use-it">Use it</a> |
  <a href="#ask-an-ai-assistant">AI assistant</a> |
  <a href="#troubleshooting">Troubleshooting</a>
</p>

Connect your **CTEK CS ONE Gen 2** battery charger to Home Assistant. Watch a charge in real time, get a message when the battery is full, and keep the history of every charge.

> [!IMPORTANT]
> This is an independent project. It is not affiliated with or supported by CTEK. It uses an interface that CTEK does not document and can change or close at any time.

## What you get

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
  <img src="docs/images/dashboard-light.png" alt="A Home Assistant dashboard with the phase, battery charge, voltage and current of the charger and a chart of the running charge">
</picture>
</p>

<sub>A real Home Assistant dashboard, fed with sample data.</sub>

| Entity | What it tells you |
|---|---|
| **Phase** | Idle, starting, bulk, absorption or float |
| **Voltage**, **Current** | What the charger measures right now |
| **Battery** | A rough estimate by the charger, in steps of 10%. It stays at 90% for the whole absorption phase |
| **Charge delivered this session** | Ah measured since the battery was connected. It keeps rising while **Battery** stands still |
| **Charging session** | On from connecting the battery until it is disconnected, including float |
| **Program** | APTO, RECOND, SUPPLY or WAKE UP |
| **Charge delivered in 30 days** | Total in Ah. The `charges` attribute lists every charge with its end, minutes and Ah |
| **Critical error**, **Recoverable error** | Problems reported by the charger |
| **Cloud connection** | Whether the charger is online |
| **Firmware** | The installed version and whether a newer one is waiting. Update it in the CTEK app |

<details>
<summary><b>Entities that are off by default</b></summary>
<br>

You can enable them on the device page.

| Entity | Why it is off |
|---|---|
| **Last reading** | Changes every 15 seconds and would fill the activity log |
| **State code** | The raw number behind the phase, useful for reporting unknown states |
| **Time remaining (raw value)** | Its unit is not known and it often differs from the CTEK app |
| **Connector status** | Sometimes says `Offline` while the charger is charging |
| **Live data** | Whether the live connection is open |

</details>

## A charge, step by step

What a whole charge looks like on a dashboard built from these entities. The card is an example of what you can build, it is not part of the integration.

<p align="center"><b>1. Connected.</b> The charger pushes full current and the voltage climbs.</p>
<p align="center"><img src="docs/images/charge-1-starting.png" width="100%" alt="Twenty-six minutes after connecting: 12.61 V, 3.9 A, 1.6 Ah added, battery at 60%, phase Charging"></p>

<p align="center"><b>2. Absorption.</b> The voltage holds at about 14.15 V while the current slowly falls.</p>
<p align="center"><img src="docs/images/charge-2-absorption.png" width="100%" alt="After two hours: 14.15 V, current down to 1.2 A, 7.1 Ah added, battery at 90%, phase Absorption"></p>

<p align="center"><b>3. Full.</b> In float the charger keeps the battery full at 13.3 V.</p>
<p align="center"><img src="docs/images/charge-3-float.png" width="100%" alt="The next morning: 13.3 V, 0.5 A, 18.9 Ah added, battery at 100%, phase Float"></p>

## Before you start

You need:

- a **CS ONE Gen 2** connected to Wi-Fi and added to your account in the CTEK app,
- Home Assistant **2026.10** or newer,
- the email address and password of your CTEK account,
- an **application key**, which consists of a client ID and a client secret.

| Charger | Works |
|---|---|
| CS ONE Gen 2 | Yes, tested with firmware 5.6.5 |
| CS ONE Gen 1 | No. It uses Bluetooth only and sends nothing to the cloud |

> [!NOTE]
> **About the application key.** The CTEK cloud accepts only requests that carry the key of the CTEK app. The key belongs to CTEK, so this project neither includes nor publishes it. The community integration [ctek-ha](https://github.com/dheidelberg/ctek-ha) has it in its code, and the same client ID and client secret work here. Use it at your own discretion: this project is not affiliated with or endorsed by CTEK.

## Install

### 1. Add the files

**With HACS**

1. In HACS, open the menu in the top right corner and choose **Custom repositories**.
2. Paste the address of this repository, choose the type **Integration** and select **Add**.
3. Find **CTEK CS ONE (unofficial)**, select **Download** and restart Home Assistant.

**Without HACS**

1. Copy the folder `custom_components/ctek_cs_one` to `custom_components` in your Home Assistant configuration folder.
2. Restart Home Assistant.

### 2. Connect your account

1. Go to **Settings > Devices & services** and select **Add integration**.
2. Search for **CTEK CS ONE**.
3. Fill in the form and select **Submit**.

| Field | What to enter |
|---|---|
| **Email** | Your CTEK account |
| **Password** | Your CTEK password. Home Assistant stores only its hash |
| **Client ID**, **Client secret** | The application key |

<p align="center">
  <img width="460" src="docs/images/setup.png" alt="The setup form with an email address, a password, a client ID and a client secret">
</p>

All Gen 2 chargers in the account appear at once. A charger that you add to the account later appears within five minutes, and one that you remove disappears within twenty.

## How it works

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-it-works-dark.svg">
  <img src="docs/images/how-it-works-light.svg" alt="The charger sends readings to the CTEK cloud over Wi-Fi. The integration receives live messages every 15 seconds and reads the device list every 5 minutes.">
</picture>
</p>

Live messages arrive over a WebSocket. The device list is read every 5 minutes and the charge history every hour and after each charge.

### How the phase is determined

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/phases-dark.svg">
  <img src="docs/images/phases-light.svg" alt="In bulk the voltage rises to 14 V at a high current. After a short pause, absorption holds about 14.15 V while the current falls. Float keeps the battery full.">
</picture>
</p>

- **Bulk**: under 14 V with a current of at least 4 A.
- **Absorption**: everything else under code 5. Once a charge reaches 14 V, it stays in absorption.
- An unknown code gives an **unknown** phase. The integration does not guess.

These limits come from charges recorded with a single charger. If yours behaves differently, please open an issue.

### What happens when the data stops

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/watchdog-dark.svg">
  <img src="docs/images/watchdog-light.svg" alt="After 60 seconds of silence during a charge, the integration opens a new connection and the data continues.">
</picture>
</p>

If there is no fresh reading for 5 minutes during a session, the live entities become **unavailable**. You never look at an old value that pretends to be current.

## Use it

<details open>
<summary><b>Tell me when the battery is full</b></summary>

```yaml
alias: Battery is full
triggers:
  - trigger: state
    entity_id: sensor.garage_charger_phase
    from: absorption
    to: float
actions:
  - action: notify.send_message
    target:
      entity_id: notify.my_phone
    data:
      message: The car battery is full. The charger now maintains it.
```

</details>

<details>
<summary><b>Warn me when the charger reports a problem</b></summary>

```yaml
alias: Charger problem
triggers:
  - trigger: state
    entity_id: binary_sensor.garage_charger_critical_error
    to: "on"
actions:
  - action: notify.send_message
    target:
      entity_id: notify.my_phone
    data:
      message: The battery charger reports a critical error.
```

</details>

<details>
<summary><b>The dashboard from the picture</b></summary>

```yaml
type: sections
title: Charger
max_columns: 2
sections:
  - type: grid
    cards:
      - type: heading
        heading: Garage charger
        icon: mdi:car-battery
      - type: tile
        entity: sensor.garage_charger_phase
        name: Phase
        color: teal
      - type: tile
        entity: sensor.garage_charger_battery
        name: Battery
        color: green
      - type: tile
        entity: sensor.garage_charger_voltage
        name: Voltage
        color: teal
      - type: tile
        entity: sensor.garage_charger_current
        name: Current
        color: orange
      - type: tile
        entity: binary_sensor.garage_charger_charging_session
        name: Session
        color: green
      - type: tile
        entity: sensor.garage_charger_charge_delivered_in_30_days
        name: Last 30 days
        color: blue
      - type: history-graph
        hours_to_show: 12
        entities:
          - entity: sensor.garage_charger_battery
            name: Battery
          - entity: sensor.garage_charger_phase
            name: Phase
  - type: grid
    cards:
      - type: heading
        heading: This charge
        icon: mdi:chart-line
      - type: history-graph
        hours_to_show: 12
        entities:
          - entity: sensor.garage_charger_voltage
            name: Voltage
          - entity: sensor.garage_charger_current
            name: Current
```

</details>

Replace `garage_charger` with the name of your charger.

## Ask an AI assistant

An AI assistant like Claude or ChatGPT can write automations and dashboards for this charger. Paste this into the chat first, so it knows how the integration works:

```text
I use the CTEK CS ONE integration for Home Assistant (https://github.com/getbananalabs/ctek-cs-one).
- It reads a CTEK CS ONE Gen 2 charger through the CTEK cloud. It is read only: it cannot start, stop or change a charge.
- My charger is called "CTEK CS ONE", so the entities start with sensor.ctek_cs_one_ and binary_sensor.ctek_cs_one_.
- Phase (sensor ..._phase): idle, starting, bulk, absorption, float. Float means the battery is full and kept full.
- Voltage and current update about every 15 seconds during a charge.
- Battery is a rough estimate in steps of 10%. It stays at 90% for the whole absorption phase, so do not use it to detect a full battery. Use the phase float instead.
- Charge delivered this session (Ah) keeps rising during a charge. It is unknown when Home Assistant started in the middle of a charge.
- Charging session (binary_sensor) is on from connecting the battery until it is disconnected, including float.
- Charge delivered in 30 days has a charges attribute: a list of ended (ISO time), minutes and amp_hours.
- When the readings are not current, for example when the charger is offline, phase, voltage and current are unavailable.
```

Replace the entity names if you renamed the charger. To work on the code itself, agents find their instructions in [AGENTS.md](AGENTS.md).

## Privacy and safety

- **Read only.** There is no code that could start, stop or change a charge.
- **One destination.** The integration talks only to `iot.ctek.com`, always over an encrypted connection.
- **Your password is not stored.** Home Assistant keeps the hash that the service expects, together with the application key. The hash still opens your CTEK account and a weak password can be guessed from it, so protect your backups and use a strong password.
- **Safe to share.** Diagnostics and the messages this integration writes to the log contain no email address, key, token, name or device number.

To report a vulnerability, please follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Troubleshooting

| What you see | What to do |
|---|---|
| **CTEK did not accept the email address or password** | Check that you can sign in to the CTEK app with the same credentials |
| **CTEK did not accept the application key** | The key is wrong or CTEK has replaced it. Entering the password again does not help |
| **There is no CS ONE Gen 2 charger in this account** | Add the charger in the CTEK app first. Gen 1 is not supported |
| **Battery stays at 90% for hours** | This is normal. Watch **Current**, which slowly falls, and **Charge delivered this session** |
| **Charge delivered this session is unknown** | The integration started in the middle of a charge or missed more than 30 minutes of it. The next charge is counted from its start |
| **Entities are unavailable** | Look at **Cloud connection**. If it is off, the charger has no power or no Wi-Fi |
| **Phase is unknown** | Enable **State code** and report the number together with what the CTEK app shows |

To report a problem, open the integration in **Settings > Devices & services**, choose **Download diagnostics** from the menu and attach the file to an issue.

To change the password or the key, choose **Reconfigure** from the same menu.

## Known limitations

- Without an internet connection there is no data. The integration does not use Bluetooth.
- The meaning of some state codes is unknown, and no real error has been observed yet.
- Voltage and current are recorded as the charger sends them, about every 15 seconds during a session.

## Remove

1. Go to **Settings > Devices & services** and open **CTEK CS ONE (unofficial)**.
2. Choose **Delete** from the menu of the account.
3. Remove the download in HACS, or delete the folder `custom_components/ctek_cs_one`, and restart Home Assistant.

## Contribute

Recordings from other chargers, bug reports and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to report a problem, run the tests and work with an AI agent.

## License

CTEK CS ONE is released under the [Apache License 2.0](LICENSE). The license covers the code and the documentation of this repository only. Home Assistant, HACS and the libraries the integration uses have licenses of their own.

**Trademarks:** CTEK, CS ONE and Home Assistant are trademarks of their owners. They are used here only to say which charger and platform the software works with. This project is not affiliated with or endorsed by CTEK.

<p align="center"><sub>© 2026 🍌 <a href="https://bananalabs.twogether.one">Banana Labs</a>, a <a href="https://www.twogether.one">Twogether.One</a> company.</sub></p>
