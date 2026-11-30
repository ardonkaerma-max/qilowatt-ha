# UNVERIFIED: Solis WORKMODE example for solis_modbus

This is a community sketch, not a tested setup. Nobody has confirmed it on a Solis
inverter. Do not treat the entity ids, select options, or mode mapping as correct
until you have checked them on your own Home Assistant.

The Qilowatt integration never writes to the inverter. It only publishes
`sensor.qw_mode`, `sensor.qw_powerlimit` and the other command sensors. Anything
below is an automation you install yourself.

Target this was written against, on paper only:

- Inverter: Solis S6-EH3P30K-H (three-phase hybrid, battery)
- Stick: Solis S2-WL-ST, LAN Modbus
- Integration: [Pho3niX90/solis_modbus](https://github.com/Pho3niX90/solis_modbus)

## Pattern

Same desired-state idea as [`../deye-workmode-control/`](../deye-workmode-control/):

1. A change of `sensor.qw_mode` or `sensor.qw_powerlimit` writes helpers only.
2. A second automation compares those helpers with the Solis entities and repeats
   the service call until the inverter reports the same value.

`desired-state.yaml` is one package with both automations. It is a starting point.

## Before you enable it

1. In Developer Tools → States, search for your Solis device and replace every
   `solis_*` entity id. solis_modbus puts the device name in front, so a real id
   looks like `select.solis_s6_eh3p30k_h_storage_mode`, not `select.solis_storage_mode`.
2. Open `select.solis_storage_mode` and copy the option strings exactly. The names
   below are the ones documented by solis_modbus (`Self-Use`, `Feed-in Priority`,
   `Peak Shaving`, …). Your firmware list can differ.
3. Confirm which current limits your hybrid exposes. High-voltage S6 models usually
   use **Battery Max Charge/Discharge Current** (registers 43117 / 43118). Older
   maps use **Max Charge/Discharge Current** (43012 / 43013). The package assumes
   the battery pair.
4. **Backflow Power** is the export cap in watts. Confirm the unit on the number
   entity before writing `PowerLimit` into it.
5. Set `SOLIS_MAX_CHARGE_CURRENT`, `SOLIS_MAX_DISCHARGE_CURRENT` and
   `SOLIS_MAX_EXPORT_W` in the helpers to this inverter's ratings. A 30 kW hybrid
   is not a reason to copy the placeholder amps.
6. Remote dispatch (`solis_modbus.solis_dispatch`) is not used here. It may be a
   better fit for `frrup` / `frrdown` on firmware that supports it. This example
   does not try it.

## Mode sketch

| `sensor.qw_mode` | Intended Solis state (unverified) |
| --- | --- |
| `normal` | Storage mode Self-Use, grid charge off, export cap at the helper maximum |
| `savebattery` | Self-Use, discharge current 0, grid charge off |
| `pvsell` | Feed-in Priority, discharge current 0 |
| `sell`, `frrup` | Feed-in Priority, discharge current at max, backflow power = `qw_powerlimit` |
| `buy`, `frrdown` | Self-Use, grid charge on, charge current at max |
| `limitexport` | Self-Use, backflow power 0 |
| `nobattery` | Self-Use, charge current 0 and discharge current 0 |

`sensor.qw_powerlimit` is always a positive number of watts. `frrup` / `frrdown`
are mapped like `sell` / `buy` only so the file is complete. That is a guess.
Check the inverter screen after each mode before using it on the mFRR market.

## Install

Copy `desired-state.yaml` under your Home Assistant config and include it as a
package, or paste the two automations into the UI editor. Create the helpers
from the top of that file (or let the package define them). Leave the automations
off until the entity ids match your install.
