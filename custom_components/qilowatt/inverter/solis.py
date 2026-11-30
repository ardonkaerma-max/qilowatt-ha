import logging
import math

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from qilowatt import EnergyData, MetricsData

from .base_inverter import BaseInverter

_LOGGER = logging.getLogger(__name__)

# Pho3niX90/solis_modbus names, slugified into the entity_id. The device name is
# prefixed, so matching is by suffix. Up to four MPPTs; S6-EH3P hybrids use four.
_PV_STRINGS = (1, 2, 3, 4)
_PHASES = ("a", "b", "c")


class SolisInverter(BaseInverter):
    """Read a Solis hybrid from the Pho3niX90/solis_modbus integration.

    solis_modbus meter power is positive while exporting, and Battery Power Net
    is positive while discharging. Qilowatt follows the Deye adapters: grid
    power is positive while importing, battery power is positive while charging.
    Both signs are flipped here. Nothing is written to the inverter.
    """

    AVAILABILITY_ENTITIES = ("meter_ac_voltage_a", "battery_soc")

    def __init__(self, hass: HomeAssistant, config_entry, device_id=None):
        super().__init__(hass, config_entry, device_id)
        self.hass = hass
        self.device_id = device_id or config_entry.data["device_id"]
        self.entity_registry = er.async_get(hass)
        self.inverter_entities = {}
        for entity in self.entity_registry.entities.values():
            if entity.device_id == self.device_id:
                self.inverter_entities[entity.entity_id] = entity.name
        self._warned_missing_grid = False

    def find_entity_id(self, suffix):
        """Return the entity_id whose object id ends with this sensor name.

        The shortest match wins, so ``backflow_power`` is the export limit and
        not ``flexible_export_backflow_power``, and ``temperature`` is the
        inverter temperature rather than ``lead_acid_battery_temperature``.
        """
        needle = suffix if suffix.startswith("_") else f"_{suffix}"
        bare = suffix.lstrip("_")
        matches = [
            entity_id
            for entity_id in self.inverter_entities
            if entity_id.split(".", 1)[-1] == bare or entity_id.endswith(needle)
        ]
        if not matches:
            return None
        matches.sort(key=lambda entity_id: (len(entity_id), entity_id))
        return matches[0]

    def find_entity_state(self, entity_id):
        """Helper method to find a state by entity_id suffix."""
        matched = self.find_entity_id(entity_id)
        if matched is None:
            return None
        return self.hass.states.get(matched)

    def get_optional_float(self, entity_id):
        """Return a sensor state as float, or None if it is missing or unavailable."""
        state = self.find_entity_state(entity_id)
        if state is None or state.state in ("unknown", "unavailable", ""):
            return None
        try:
            return float(state.state)
        except ValueError:
            _LOGGER.warning("Could not convert state of %s to float", entity_id)
            return None

    def get_state_int(self, entity_id, default=0):
        """Helper method to get a sensor state as int."""
        state = self.find_entity_state(entity_id)
        if state and state.state not in ("unknown", "unavailable", ""):
            try:
                return int(float(state.state))
            except ValueError:
                _LOGGER.warning("Could not convert state of %s to int", entity_id)
        return default

    def _signed_grid_power(self):
        """Per-phase grid power in watts, positive while importing.

        Meter Active Power A/B/C (registers 33257-33262) are positive while
        exporting. A single-phase or essential-only install may only expose the
        total AC grid port power; that total is reported on phase 1.
        """
        phases = [self.get_optional_float(f"meter_active_power_{phase}") for phase in _PHASES]
        if all(value is None for value in phases):
            total = self.get_optional_float("ac_grid_port_power")
            phases = [total, None, None]
            if total is None and not self._warned_missing_grid:
                _LOGGER.warning(
                    "Solis device %s has no meter phase power or AC grid port power entity",
                    self.device_id,
                )
                self._warned_missing_grid = True
        return [-(value if value is not None else 0.0) for value in phases]

    def _signed_grid_current(self, power, voltage):
        """Per-phase grid current, same sign as grid power.

        Meter current is a magnitude on some firmware and export-positive on
        others. Take the magnitude and apply the import-positive power sign.
        Fall back to power / voltage when that sensor is absent.
        """
        current = []
        for phase, watts, volts in zip(_PHASES, power, voltage):
            raw = self.get_optional_float(f"meter_ac_current_{phase}")
            if raw is None:
                current.append(round(watts / volts, 2) if volts else 0.0)
                continue
            if not watts:
                current.append(0.0)
                continue
            current.append(round(math.copysign(abs(raw), watts), 2))
        return current

    def _pv_strings(self):
        """PV strings that this install actually created, in MPPT order."""
        power, voltage, current = [], [], []
        for index in _PV_STRINGS:
            pv_power = self.get_optional_float(f"pv_power_{index}")
            pv_voltage = self.get_optional_float(f"pv_voltage_{index}")
            pv_current = self.get_optional_float(f"pv_current_{index}")
            if pv_power is None and pv_voltage is None and pv_current is None:
                continue
            power.append(0.0 if pv_power is None else pv_power)
            voltage.append(0.0 if pv_voltage is None else pv_voltage)
            current.append(0.0 if pv_current is None else pv_current)
        if not power:
            return [0.0], [0.0], [0.0]
        return power, voltage, current

    def _battery_power(self):
        """Battery power in watts, positive while charging.

        Battery Power Net (and Battery Combined Power, when a second pack is
        enabled) is negative while charging. The raw Battery Power word is only
        a fallback: on some S6 firmware it is a signed value, on others a
        magnitude. Prefer the derived net sensor.
        """
        power = self.get_optional_float("battery_combined_power")
        if power is None:
            power = self.get_optional_float("battery_power_net")
        if power is None:
            power = self.get_optional_float("battery_power")
        return 0.0 if power is None else -power

    def _battery_soc(self):
        # Combined SOC exists only when a second battery is enabled. If that
        # entity is present but not reporting, keep the primary pack's SOC.
        if self.get_optional_float("battery_combined_soc") is not None:
            return self.get_state_int("battery_combined_soc")
        return self.get_state_int("battery_soc")

    def get_energy_data(self):
        """Retrieve ENERGY data."""
        power = self._signed_grid_power()
        voltage = [
            self.get_optional_float(f"meter_ac_voltage_{phase}") or 0.0 for phase in _PHASES
        ]
        frequency = self.get_optional_float("meter_grid_frequency")
        if frequency is None:
            frequency = self.get_optional_float("grid_frequency") or 0.0

        return EnergyData(
            Power=power,
            Today=self.get_optional_float("today_energy_imported_from_grid") or 0.0,
            Total=self.get_optional_float("total_energy_imported_from_grid") or 0.0,
            Current=self._signed_grid_current(power, voltage),
            Voltage=voltage,
            Frequency=frequency,
        )

    def get_metrics_data(self):
        """Retrieve METRICS data."""
        pv_power, pv_voltage, pv_current = self._pv_strings()
        # Household load is one total. Qilowatt sums the phases, so the whole
        # house load is reported on phase 1. Backup-port power is not included.
        household = self.get_optional_float("household_load_power") or 0.0
        battery_current = self.get_optional_float("battery_current")

        return MetricsData(
            PvPower=pv_power,
            PvVoltage=pv_voltage,
            PvCurrent=pv_current,
            LoadPower=[household, 0.0, 0.0],
            AlarmCodes=[0, 0, 0, 0, 0, 0],
            BatterySOC=[self._battery_soc()],
            LoadCurrent=[0.0, 0.0, 0.0],
            BatteryPower=[self._battery_power()],
            # Battery current follows Battery Power Net: positive while discharging.
            BatteryCurrent=[0.0 if battery_current is None else -battery_current],
            BatteryVoltage=[self.get_optional_float("battery_voltage") or 0.0],
            InverterStatus=2,
            GridExportLimit=self.get_optional_float("backflow_power") or 0.0,
            BatteryTemperature=[self.get_optional_float("battery_temperature_bms") or 0.0],
            InverterTemperature=self.get_optional_float("temperature") or 0.0,
        )
