"""Solis hybrid adapter and solis_modbus discovery."""

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.qilowatt.const import (
    CONF_DEVICE_ID,
    CONF_INVERTER_ID,
    CONF_INVERTER_MODEL,
    CONF_MQTT_PASSWORD,
    CONF_MQTT_USERNAME,
    DOMAIN,
)
from custom_components.qilowatt.inverter.solis import SolisInverter

VALIDATE = "custom_components.qilowatt.config_flow.async_validate_credentials"
PREFIX = "solis_s6"


def _add_solis_device(hass, name="Solis S6-EH3P30K-H"):
    registry = dr.async_get(hass)
    entry = MockConfigEntry(domain="solis_modbus", data={})
    entry.add_to_hass(hass)
    return registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("solis_modbus", "S6SERIAL")},
        name=name,
        manufacturer="Solis",
        model="S6-EH3P30K-H",
    )


def _register(hass, device_id, domain, object_id):
    registry = er.async_get(hass)
    registry.async_get_or_create(
        domain,
        "solis_modbus",
        object_id,
        suggested_object_id=object_id,
        device_id=device_id,
    )
    return f"{domain}.{object_id}"


def _sensor(hass, device_id, object_id, value):
    entity_id = _register(hass, device_id, "sensor", f"{PREFIX}_{object_id}")
    hass.states.async_set(entity_id, value)
    return entity_id


async def test_user_flow_discovers_solis_modbus(hass):
    device = _add_solis_device(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    with patch(VALIDATE, return_value=None):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_MQTT_USERNAME: "user",
                CONF_MQTT_PASSWORD: "secret",
                CONF_INVERTER_ID: "QW-SOLIS",
                CONF_DEVICE_ID: device.id,
            },
        )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Solis S6-EH3P30K-H"
    assert result["data"][CONF_INVERTER_MODEL] == "Solis"


async def test_solis_mapping_flips_grid_and_battery_signs(hass):
    device = _add_solis_device(hass)
    # Meter power is export-positive. Phase A exports 1000 W, B imports 500 W.
    _sensor(hass, device.id, "meter_active_power_a", "1000")
    _sensor(hass, device.id, "meter_active_power_b", "-500")
    _sensor(hass, device.id, "meter_active_power_c", "0")
    _sensor(hass, device.id, "meter_ac_voltage_a", "230.0")
    _sensor(hass, device.id, "meter_ac_voltage_b", "231.0")
    _sensor(hass, device.id, "meter_ac_voltage_c", "232.0")
    _sensor(hass, device.id, "meter_ac_current_a", "4.3")
    _sensor(hass, device.id, "meter_ac_current_b", "-2.2")
    _sensor(hass, device.id, "meter_ac_current_c", "0")
    _sensor(hass, device.id, "meter_grid_frequency", "50.01")
    _sensor(hass, device.id, "grid_frequency", "49.00")
    _sensor(hass, device.id, "today_energy_imported_from_grid", "4.5")
    _sensor(hass, device.id, "total_energy_imported_from_grid", "1200")
    # Decoys that share a suffix with the sensors we want.
    _sensor(hass, device.id, "battery_power", "9999")
    _sensor(hass, device.id, "battery_power_net", "2500")
    _sensor(hass, device.id, "battery_current", "10")
    _sensor(hass, device.id, "battery_voltage", "400")
    _sensor(hass, device.id, "battery_voltage_bms", "401")
    _sensor(hass, device.id, "battery_soc", "73")
    _sensor(hass, device.id, "battery_temperature_bms", "28")
    _sensor(hass, device.id, "lead_acid_battery_temperature", "99")
    _sensor(hass, device.id, "temperature", "41")
    _sensor(hass, device.id, "household_load_power", "3000")
    _sensor(hass, device.id, "pv_power_1", "1500")
    _sensor(hass, device.id, "pv_voltage_1", "420")
    _sensor(hass, device.id, "pv_current_1", "3.6")
    _sensor(hass, device.id, "pv_power_2", "1600")
    _sensor(hass, device.id, "pv_voltage_2", "410")
    _sensor(hass, device.id, "pv_current_2", "3.9")
    _sensor(hass, device.id, "pv_power_3", "100")
    _sensor(hass, device.id, "pv_voltage_3", "200")
    _sensor(hass, device.id, "pv_current_3", "0.5")
    _register(hass, device.id, "number", f"{PREFIX}_flexible_export_backflow_power")
    hass.states.async_set(f"number.{PREFIX}_flexible_export_backflow_power", "1")
    _register(hass, device.id, "number", f"{PREFIX}_backflow_power")
    hass.states.async_set(f"number.{PREFIX}_backflow_power", "8000")

    inverter = SolisInverter(hass, None, device_id=device.id)
    assert inverter.is_available()

    energy = inverter.get_energy_data()
    assert energy.Power == [-1000.0, 500.0, 0.0]
    assert energy.Voltage == [230.0, 231.0, 232.0]
    assert energy.Current == [-4.3, 2.2, 0.0]
    assert energy.Frequency == 50.01
    assert energy.Today == 4.5
    assert energy.Total == 1200.0

    metrics = inverter.get_metrics_data()
    assert metrics.BatteryPower == [-2500.0]
    assert metrics.BatteryCurrent == [-10.0]
    assert metrics.BatteryVoltage == [400.0]
    assert metrics.BatterySOC == [73]
    assert metrics.BatteryTemperature == [28.0]
    assert metrics.InverterTemperature == 41.0
    assert metrics.LoadPower == [3000.0, 0.0, 0.0]
    assert metrics.PvPower == [1500.0, 1600.0, 100.0]
    assert metrics.PvVoltage == [420.0, 410.0, 200.0]
    assert metrics.PvCurrent == [3.6, 3.9, 0.5]
    assert metrics.GridExportLimit == 8000.0
    assert metrics.InverterStatus == 2


async def test_solis_uses_grid_port_total_when_meter_phases_are_absent(hass):
    device = _add_solis_device(hass)
    _sensor(hass, device.id, "ac_grid_port_power", "750")
    _sensor(hass, device.id, "battery_soc", "40")
    _sensor(hass, device.id, "a_phase_voltage", "230")

    inverter = SolisInverter(hass, None, device_id=device.id)
    energy = inverter.get_energy_data()
    assert energy.Power == [-750.0, 0.0, 0.0]
    assert energy.Voltage == [0.0, 0.0, 0.0]
    assert energy.Current == [0.0, 0.0, 0.0]


async def test_solis_prefers_combined_battery_and_derives_current(hass):
    device = _add_solis_device(hass)
    _sensor(hass, device.id, "meter_ac_voltage_a", "230")
    _sensor(hass, device.id, "meter_active_power_a", "-100")
    _sensor(hass, device.id, "battery_soc", "55")
    _sensor(hass, device.id, "battery_combined_soc", "60.4")
    _sensor(hass, device.id, "battery_power_net", "100")
    _sensor(hass, device.id, "battery_combined_power", "-800")

    inverter = SolisInverter(hass, None, device_id=device.id)
    metrics = inverter.get_metrics_data()
    assert metrics.BatteryPower == [800.0]
    assert metrics.BatterySOC == [60]
    energy = inverter.get_energy_data()
    assert energy.Power == [100.0, 0.0, 0.0]
    assert energy.Current == [round(100.0 / 230.0, 2), 0.0, 0.0]


async def test_solis_unavailable_battery_soc_blocks_publishing(hass):
    device = _add_solis_device(hass)
    _sensor(hass, device.id, "meter_ac_voltage_a", "230")
    _sensor(hass, device.id, "battery_soc", "unavailable")
    inverter = SolisInverter(hass, None, device_id=device.id)
    assert not inverter.is_available()

    hass.states.async_set(f"sensor.{PREFIX}_battery_soc", "unknown")
    assert not inverter.is_available()

    hass.states.async_set(f"sensor.{PREFIX}_battery_soc", "10")
    assert inverter.is_available()
