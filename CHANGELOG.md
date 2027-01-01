# Changelog

## 0.3.4

Smaller and simpler. The integration works the same, and the saved data and entities do not change.

- The icons are about 60% smaller, with the same pixels
- Storing the charges and upgrading data saved by older releases moved to its own module
- One place renews an expired sign-in for every request, and one place builds the connection to CTEK
- New tests: data saved by 0.3.3 stays as it is after an upgrade, and a record from the CTEK history that belongs to one charge is never given to another

## 0.3.3

Replaces 0.3.2. The integration works the same.

## 0.3.2

Texts only. The integration works the same as 0.3.1.

- The README, SECURITY.md and CONTRIBUTING.md say what a diagnostics file contains, including what Home Assistant adds to it
- SECURITY.md says who can see a private report
- The README says that the application key belongs to CTEK and that the project does not help with getting it
- The setup form no longer refers to the documentation for the application key
- Updated images

## 0.3.1

The time of a record in the CTEK history is the start of the charge, not its end.

- A charge from the CTEK history starts at its time and ends after its duration. Earlier releases took the start for the end, so a charge could take the record of the charge after it, and the history showed shifted starts and ends
- A charge that Home Assistant followed from its start takes the record that started with it. A charge it joined while it was running takes the record that ended with it and started before Home Assistant saw it, or up to 10 minutes after
- Records of no length and almost no charge, left by touching the clamps, never replace a charge
- An end taken from the CTEK history is never earlier than the last data Home Assistant received
- A charge shows the same end in the list of its charger and of its vehicle
- A charge from the CTEK history that Home Assistant did not follow shows its real `started`
- Saved charges of 0.2.0 and 0.3.0 are corrected. A record that cannot belong to its charge is released, with the charge, energy, start and end it brought, and the next look at the CTEK history matches the records again. A charge older than the 30 days of history the integration reads keeps its charge unknown. Where the record is right, an end taken from it moves to the real end, and a start moved to it comes back
- Known limitation: where 0.3.0 moved the start of a charge that Home Assistant joined while it was running, the time Home Assistant first saw it is lost. The ID of the charge tells it to within 5 minutes, and the start becomes the latest time it can have been. A record of another charge that started within 10 minutes of that time cannot be told from the charge's own and stays
- 0.3.0 can still read the saved data and keeps the link between each charge and its record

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
