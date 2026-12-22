# Changelog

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
