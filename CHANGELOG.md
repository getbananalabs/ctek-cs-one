# Changelog

## 0.3.0

Facts of each charge, kept in Home Assistant, so that a dashboard does not have to work them out from the recorder.

- Each charge keeps the energy delivered in kWh, the battery voltage when connected and when disconnected, and the furthest phase it reached
- The energy is measured as voltage times current. When the CTEK history replaces the charge, a measured energy that agrees with it is scaled to it. Otherwise it is estimated at 13.6 V, and `energy_estimated` says so
- The charges of a vehicle and the `session_ended` event carry these facts. Both charge events carry the start of the charge
- With vehicles, each charge of a charger also has its charge ID, vehicle and facts
- The energy of a running charge survives a restart like its charge
- With vehicles, each `charges` attribute lists the latest 100 charges
- Charges recorded by 0.2.0 keep their figures and have no voltages or phase. Their energy stays unknown unless the CTEK history replaces their charge later, then as an estimate. The saved data moves to a new minor version, which 0.2.0 can still read
- The CTEK history gives the start of a charge that Home Assistant joined while it was running
- Without vehicles nothing changes

## 0.2.0

Vehicles. One charger can be moved between several vehicles.

- Vehicles of an account are added, renamed and removed in the user interface. Renaming keeps the history
- Vehicle select per charger: the vehicle on the charger, or the one for the next charge
- A new charge takes the vehicle chosen in advance, otherwise the vehicle of the previous charge, and asks for confirmation
- Vehicle needs confirmation binary sensor, Confirm vehicle button and Charge events event entity
- Per vehicle: charge delivered in 30 days with the list of charges, and the time of the last charge
- The charge of a session is measured and then replaced by the figure from the CTEK history
- Action ctek_cs_one.assign_vehicle to correct the vehicle of an earlier charge
- Blueprint that asks on the phone which vehicle is charging. It keeps nothing while it waits, so an answer works hours later and after a restart
- A charge whose end Home Assistant did not see keeps an unknown duration and charge until the CTEK history tells them. A cloud record that ended before a charge started, or started clearly before it, is never taken for it
- Sessions are kept in Home Assistant and survive a restart during a charge
- Without vehicles nothing changes

## 0.1.0

First version.

- Live voltage, current, battery charge, phase and program of the CS ONE Gen 2
- Charge delivered during the running session
- Charge history for the last 30 days
- Charging session, errors, cloud connection and firmware
- Sign-in, renewed sign-in and a change of credentials in the user interface
- English and Czech
