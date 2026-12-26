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
  <a href="#vehicles">Vehicles</a> |
  <a href="#how-it-works">How it works</a> |
  <a href="#use-it">Use it</a> |
  <a href="#ask-an-ai-assistant">AI assistant</a> |
  <a href="#troubleshooting">Troubleshooting</a>
</p>

Connect your **CTEK CS ONE Gen 2** battery charger to Home Assistant. Watch a charge in real time, get a message when the battery is full, and keep the history of every charge, also for each of your vehicles.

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
| **Charge delivered in 30 days** | Total in Ah. The `charges` attribute lists every charge with its end, minutes and Ah. With vehicles, also the [facts of each charge](#what-each-charge-tells-you) |
| **Critical error**, **Recoverable error** | Problems reported by the charger |
| **Cloud connection** | Whether the charger is online |
| **Firmware** | The installed version and whether a newer one is waiting. Update it in the CTEK app |

Once you add your vehicles, each charger tells you which vehicle it is charging and each vehicle keeps its own history. See [Vehicles](#vehicles).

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

What a whole charge looks like on a dashboard built from these entities. The card is an example of what you can build, not part of the integration. Some figures on it are not entities. The card works them out itself from the recorded voltage and current, such as the battery voltage when connected, the charge added in each phase, the rating of the voltage, the battery level estimated from the voltage, the power and the energy in kWh.

<p align="center"><b>1. Connected.</b> The charger pushes full current and the voltage climbs. The integration guesses the vehicle from the last charge and asks you to confirm it.</p>
<p align="center"><img src="docs/images/charge-1-starting.png" width="100%" alt="Twenty-six minutes after connecting: 12.61 V, 3.9 A, 1.6 Ah added, battery at 60%, phase Charging"></p>

<p align="center"><b>2. Absorption.</b> The voltage holds at about 14.15 V while the current slowly falls.</p>
<p align="center"><img src="docs/images/charge-2-absorption.png" width="100%" alt="After two hours: 14.15 V, current down to 1.2 A, 7.1 Ah added, battery at 90%, phase Absorption"></p>

<p align="center"><b>3. Full.</b> In float the charger keeps the battery full at 13.3 V.</p>
<p align="center"><img src="docs/images/charge-3-float.png" width="100%" alt="The next morning: 13.3 V, 0.5 A, 18.9 Ah added, battery at 100%, phase Float"></p>

<p align="center"><b>4. History.</b> Every charge is kept with its vehicle, so you can see what each car or camper took. A charge you did not confirm can be confirmed or moved later.</p>
<p align="center"><img src="docs/images/charge-4-history.png" width="100%" alt="Past charges of three vehicles with date, duration, Ah and the battery voltage when connected; one guest charge waits for confirmation"></p>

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
> **About the application key.** The CTEK cloud accepts only requests that carry the key of the CTEK app. The key belongs to CTEK. This project does not include it, publish it or help with getting it. Whether you may use it is between you and CTEK: this project is not affiliated with or endorsed by CTEK.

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

## Vehicles

One charger often moves between vehicles: the family car, a camper over the winter, a guest's car. Add your vehicles, and the integration guesses which one is on the charger when a charge starts, lets you confirm or correct it, and keeps the charge history of each.

Without vehicles the integration works as before and adds none of the entities below.

### Add your vehicles

1. Go to **Settings > Devices & services** and open **CTEK CS ONE (unofficial)**.
2. Select **Add vehicle**, enter a name such as *Family car* or *Camper* and select **Submit**.
3. Repeat this for each vehicle. For guests, add a vehicle called *Guest car*.

To rename a vehicle, select the gear icon (**Rename**) next to it. Its history stays with it. To remove a vehicle, choose **Delete** in its menu. Its past charges stay in the history of the charger.

### Which vehicle is charging

When a charge starts, the integration takes the vehicle you chose in advance. Without one, it takes the vehicle of the previous charge and turns on **Vehicle needs confirmation** until someone confirms it.

- **Confirm** a correct guess with **Confirm vehicle** while the charger charges. Choosing the vehicle that **Vehicle** already shows does not confirm it, because Home Assistant does not pass on a choice that changes nothing.
- **Correct** the guess by choosing another vehicle in **Vehicle**. That confirms it too.
- **Choose in advance** by choosing the vehicle in **Vehicle** while the charger is idle. The choice applies to the next charge only.
- With **a single vehicle** there is nothing to confirm.
- If no data arrives for more than 30 minutes during a charge, the vehicle may have been swapped in the meantime, so the integration asks again. If the charge ended during that time, its end, duration and charge stay unknown until the charge appears in the CTEK history.

### Ask on your phone

The blueprint sends a notification to your phone two minutes after a charge starts, when the vehicle is not yet confirmed. The guess is the first button. Choose the vehicle in the notification and the charge is saved with it, even if it has ended in the meantime or Home Assistant has restarted. When someone confirms the vehicle on a dashboard first, the notification disappears.

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fgetbananalabs%2Fctek-cs-one%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fctek_cs_one%2Fask_for_vehicle.yaml"><img src="https://my.home-assistant.io/badges/blueprint_import.svg" alt="Import the Ask which vehicle is on the CTEK charger blueprint into Home Assistant" height="48"></a>

Select the button, choose the **Vehicle** entity of your charger and your phone, and save. The title and the message can be changed, for example to your language. Android shows up to three vehicles as buttons. Choose any other vehicle in **Vehicle** on a dashboard while it charges, or afterwards with the action **Assign a vehicle to a charge**.

### History per vehicle

Each vehicle appears as a device of its own, which you can assign to an area.

| Entity | What it tells you |
|---|---|
| **Charge delivered in 30 days** | Total of the finished charges in Ah. The `charges` attribute lists each charge, see [What each charge tells you](#what-each-charge-tells-you). A charge without a known `amp_hours` adds nothing to the total, and `unmeasured_charges` counts them |
| **Last charge** | When the latest charge of the vehicle ended |

Each charger gets four more entities:

| Entity | What it tells you |
|---|---|
| **Vehicle** | The vehicle on the charger, or while it is idle, the one for the next charge. The attributes `session_id` and `confirmed` describe the running charge. `vehicle_ids` gives the ID of each vehicle by name |
| **Vehicle needs confirmation** | On while the vehicle of the running charge is only a guess |
| **Confirm vehicle** | Confirms the guess. Available only while a charge waits for confirmation. It changes only what Home Assistant keeps, never the charger |
| **Charge events** | `session_started` and `session_ended`, with `session_id`, `vehicle`, `confirmed` and `started`. At the end also `ended`, `minutes`, `amp_hours`, `kilowatt_hours`, `energy_estimated`, `connect_voltage`, `disconnect_voltage`, `top_phase` and `discarded`. A discarded charge was too short to keep, a few seconds of touching the clamps, and its `session_id` leads nowhere |

The charge is measured from the current while it runs. Once the charge appears in the CTEK history, the charger's own figure replaces the measurement. That also covers a charge whose start Home Assistant missed, and a charge whose end it missed: then the history also gives the end and the duration. A charge that has sent no data for a day when Home Assistant starts, or that is running when the last vehicle is removed, is closed the same way. The last 500 charges are kept in Home Assistant.

To correct the vehicle of an earlier charge, use the action **Assign a vehicle to a charge**. Without `session_id` it changes the running charge, or the latest one when none is running. `vehicle` is the name of the vehicle or its ID from `vehicle_ids`, which stays the same when the vehicle is renamed.

```yaml
action: ctek_cs_one.assign_vehicle
target:
  entity_id: select.garage_charger_vehicle
data:
  vehicle: Camper
  # Optional. From the charges attribute of a vehicle or from the charge events.
  session_id: 01KCZ0Q8V3M5TB2W4D6F8H0J2K
```

### What each charge tells you

Each charge keeps these facts in Home Assistant, so a dashboard can show them long after the recorder has dropped the readings. Each item of the `charges` attribute of a vehicle and the `session_ended` event carry the same fields:

| Field | Unit | What it is |
|---|---|---|
| `session_id` | | Stable ID of the charge, for the action **Assign a vehicle to a charge** |
| `started`, `ended` | ISO 8601 time in UTC | When the battery was connected and disconnected. If Home Assistant joined a charge that was already running, `started` is when it first saw it, until the CTEK history tells the real start |
| `minutes` | min | Duration |
| `amp_hours` | Ah | Charge delivered |
| `kilowatt_hours` | kWh | Energy delivered, measured as voltage times current over time |
| `energy_estimated` | | `false` when `kilowatt_hours` rests on measured voltages, `true` when it is estimated at 13.6 V |
| `connect_voltage` | V | Resting voltage of the battery: the lowest reading in the first 2 minutes, before the charger lifts the voltage |
| `disconnect_voltage` | V | The last reading before the battery was disconnected |
| `top_phase` | | The furthest phase reached: `idle`, `starting`, `bulk`, `absorption` or `float`. A charge that reached `float` is complete |
| `confirmed` | | Whether a person confirmed the vehicle |

Any field except `session_id`, `started` and `confirmed` can be `null` when it is not known:

- `connect_voltage` is taken only while the charger checks the battery: in the phase `idle` or `starting`, or below 0.5 A. It is `null` when Home Assistant started while a charge was already running, when the first vehicle was added during the charge, or when it saw no such reading in the first 2 minutes.
- `amp_hours` and `kilowatt_hours` are `null` when Home Assistant did not see the whole charge: it joined a running charge or missed more than 30 minutes. `kilowatt_hours` alone is `null` when the charger sent no voltage, or when Home Assistant restarted during the charge right after the update from version 0.2.0. The CTEK history fills in the charge later, and the energy then as an estimate.
- When Home Assistant missed the end, `minutes` and `disconnect_voltage` are `null` too, and `top_phase` is the furthest phase it saw. The CTEK history gives the end and the duration later.
- Charges recorded by version 0.2.0 or earlier have no voltages or phase. Their energy is `null`, unless the CTEK history replaces their charge after the update. Then it is an estimate.

Without vehicles, Home Assistant does not follow the charges, so these facts are not kept. The **Charge delivered in 30 days** of a charger then lists only `ended`, `minutes` and `amp_hours`. With vehicles, each item there also has the fields above and `vehicle`, the name of the vehicle. A charge from the CTEK history that Home Assistant did not follow has `null` in them. The CTEK history reports the start of a charge and its duration in whole minutes, so `ended` in this list can be up to a minute early. With vehicles, each `charges` attribute lists the latest 100 charges.

The energy is measured together with the charge. When the CTEK history replaces the charge, a measured energy is scaled to the new figure, which keeps the measured average voltage. That needs at least 0.1 Ah measured, a CTEK figure between half and twice the measurement, and an average between 10 and 16 V. Otherwise the energy is an estimate of 13.6 V times the charge, and `energy_estimated` is `true`.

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
<summary><b>Remind me when the camper has not been charged for a month</b></summary>

```yaml
alias: Camper needs a charge
triggers:
  - trigger: time
    at: "18:00:00"
conditions:
  - condition: template
    value_template: >-
      {% set last = states('sensor.camper_last_charge') | as_datetime(none) %}
      {{ last is not none and now() - last > timedelta(days=30) }}
actions:
  - action: notify.send_message
    target:
      entity_id: notify.my_phone
    data:
      message: The camper has not been charged for a month.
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
- Charge delivered in 30 days has a charges attribute: a list of ended (ISO time), minutes and amp_hours. With vehicles, each item also has the fields of a vehicle's charges below and vehicle (name); a charge Home Assistant did not follow has null in them.
- When the readings are not current, for example when the charger is offline, phase, voltage and current are unavailable.
- Optional vehicles: select ..._vehicle is the vehicle on the charger, or the one for the next charge while idle. Choosing a different option confirms the running charge; choosing the shown option does nothing. Its attributes session_id and confirmed describe the running charge, vehicle_ids maps each vehicle name to its ID.
- button ..._confirm_vehicle confirms the guessed vehicle. It is available only while the running charge is unconfirmed.
- binary_sensor ..._vehicle_needs_confirmation is on while the vehicle of the running charge is a guess.
- event ..._charge_events has the event types session_started and session_ended with session_id, vehicle, confirmed and started, and at the end ended, minutes, amp_hours, kilowatt_hours, energy_estimated, connect_voltage, disconnect_voltage, top_phase and discarded (true for a charge too short to keep).
- Each vehicle is a device with sensor <vehicle>_charge_delivered_in_30_days (charges and unmeasured_charges attributes) and sensor <vehicle>_last_charge (timestamp). Each item of charges has session_id, started and ended (ISO times in UTC), minutes, amp_hours (Ah), kilowatt_hours (kWh), energy_estimated (true when kWh is 13.6 V times Ah, not measured), connect_voltage (V, resting voltage while the charger checks the battery in the first 2 minutes), disconnect_voltage (V, last reading), top_phase (furthest phase: idle, starting, bulk, absorption or float; float means the charge completed) and confirmed. Any of them except session_id, started and confirmed can be null. The latest 100 charges are listed.
- The action ctek_cs_one.assign_vehicle targets the Vehicle select and takes vehicle (name or ID) and optionally session_id. Without session_id it changes the running or latest charge.
```

Replace the entity names if you renamed the charger. To work on the code itself, agents find their instructions in [AGENTS.md](AGENTS.md).

## Privacy and safety

- **Read only.** There is no code that could start, stop or change a charge.
- **One destination.** The integration talks only to `iot.ctek.com`, always over an encrypted connection.
- **Your password is not stored.** Home Assistant keeps the hash that the service expects, together with the application key. The hash still opens your CTEK account and a weak password can be guessed from it, so protect your backups and use a strong password.
- **Vehicles stay at home.** Vehicle names and the charge history per vehicle are stored only in Home Assistant.
- **No names or credentials in diagnostics.** Diagnostics and the messages this integration writes to the log contain no email address, key, token, name of a charger or vehicle, or device number.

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
| **The phone does not ask which vehicle** | The blueprint asks only with two or more vehicles and only while the vehicle is unconfirmed. It does not ask when Home Assistant restarted in the first minutes of the charge. Check the automation's traces and that the app may show notifications |
| **A charge has the wrong vehicle** | Choose the right one in **Vehicle** while it charges, or use the action **Assign a vehicle to a charge** afterwards |
| **The right vehicle is shown but still needs confirmation** | Select **Confirm vehicle**. Choosing the vehicle that is already shown does not reach Home Assistant |
| **A charge has no duration or Ah** | Home Assistant did not see its end, for example during an outage. They are filled in once the charge appears in the CTEK history |
| **A charge has no voltage when connected** | Home Assistant joined the charge while it was running or saw no reading while the charger checked the battery, or the charge was recorded by version 0.2.0 or earlier |
| **`energy_estimated` is `true`** | Home Assistant did not measure the energy of the charge, or its measurement did not agree with the CTEK history: less than 0.1 Ah, a CTEK figure outside half to twice the measurement, or an average outside 10 to 16 V. The energy is then the charge from the CTEK history times 13.6 V |

To report a problem, open the integration in **Settings > Devices & services**, choose **Download diagnostics** from the menu and attach the file to an issue. The integration puts no names, device identifiers or credentials into the file. It does contain the readings and the times of the current charge, and Home Assistant adds your time zone, details of your system and the list of your custom integrations. Look through it before you attach it to a public issue.

To change the password or the key, choose **Reconfigure** from the same menu.

## Known limitations

- Without an internet connection there is no data. The integration does not use Bluetooth.
- The meaning of some state codes is unknown, and no real error has been observed yet.
- Voltage and current are recorded as the charger sends them, about every 15 seconds during a session.
- If Home Assistant restarts, or the integration is reloaded, during the first minutes of a charge, before the blueprint has asked, the phone is not asked for that charge. **Vehicle needs confirmation** stays on, so confirm the vehicle with **Confirm vehicle** or choose it in **Vehicle**.
- If Home Assistant misses the end of one charge and the start of the next, for example during an outage of a few hours, the two count as one charge of one vehicle.

## Remove

1. Go to **Settings > Devices & services** and open **CTEK CS ONE (unofficial)**.
2. Choose **Delete** from the menu of the account.
3. Remove the download in HACS, or delete the folder `custom_components/ctek_cs_one`, and restart Home Assistant.

## Contribute

Recordings from other chargers, bug reports and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to report a problem, run the tests and work with an AI agent.

## License

CTEK CS ONE is released under the [Apache License 2.0](LICENSE). The license covers the code and the documentation of this repository only. Home Assistant, HACS and the libraries the integration uses have licenses of their own.

**Trademarks:** CTEK, CS ONE and Home Assistant are trademarks of their owners. They are used here only to say which charger and platform the software works with. This project is not affiliated with or endorsed by CTEK.

<p align="center"><sub>© 2026 🍌 <a href="https://bananalabs.twogether.one">Banana Labs</a>.</sub></p>
