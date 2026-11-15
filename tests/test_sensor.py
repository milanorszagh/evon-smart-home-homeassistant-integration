"""Integration tests for Evon sensor platform."""

from __future__ import annotations

import pytest

from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework


@pytest.mark.asyncio
async def test_temperature_sensor_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test temperature sensor is created from climate device."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Temperature sensor from climate device
    state = hass.states.get("sensor.living_room_climate_temperature")
    assert state is not None
    assert float(state.state) == 21.5
    assert state.attributes.get("unit_of_measurement") == "°C"
    assert state.attributes.get("device_class") == "temperature"


@pytest.mark.asyncio
async def test_smart_meter_power_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter power sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.smart_meter_power")
    assert state is not None
    assert float(state.state) == 1500.0
    assert state.attributes.get("unit_of_measurement") == "W"
    assert state.attributes.get("device_class") == "power"
    assert state.attributes.get("state_class") == "measurement"


@pytest.mark.asyncio
async def test_smart_meter_energy_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter energy sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.smart_meter_energy_total")
    assert state is not None
    assert float(state.state) == 12345.67
    assert state.attributes.get("unit_of_measurement") == "kWh"
    assert state.attributes.get("device_class") == "energy"
    # The Energy Dashboard needs a monotonic counter (AGENTS.md: use energy_total).
    assert state.attributes.get("state_class") == "total_increasing"


@pytest.mark.asyncio
async def test_smart_meter_daily_energy_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter rolling 24h energy sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Note: Entity ID derived from name "Energy (24h Rolling)"
    state = hass.states.get("sensor.smart_meter_energy_24h_rolling")
    assert state is not None
    assert float(state.state) == 45.5
    assert state.attributes.get("unit_of_measurement") == "kWh"
    # Rolling window that can decrease: never an energy/total sensor (AGENTS.md).
    assert state.attributes.get("state_class") == "measurement"
    assert state.attributes.get("device_class") is None


@pytest.mark.asyncio
async def test_smart_meter_voltage_sensors(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter voltage sensors for all phases."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Check voltage L1
    state = hass.states.get("sensor.smart_meter_voltage_l1")
    assert state is not None
    assert float(state.state) == 230.1
    assert state.attributes.get("unit_of_measurement") == "V"
    assert state.attributes.get("device_class") == "voltage"

    # Check voltage L2
    state = hass.states.get("sensor.smart_meter_voltage_l2")
    assert state is not None
    assert float(state.state) == 229.8

    # Check voltage L3
    state = hass.states.get("sensor.smart_meter_voltage_l3")
    assert state is not None
    assert float(state.state) == 230.5


@pytest.mark.asyncio
async def test_smart_meter_current_sensors(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter current sensors for all phases."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Check current L1
    state = hass.states.get("sensor.smart_meter_current_l1")
    assert state is not None
    assert float(state.state) == 2.5
    assert state.attributes.get("unit_of_measurement") == "A"
    assert state.attributes.get("device_class") == "current"

    # Check current L2
    state = hass.states.get("sensor.smart_meter_current_l2")
    assert state is not None
    assert float(state.state) == 1.8

    # Check current L3
    state = hass.states.get("sensor.smart_meter_current_l3")
    assert state is not None
    assert float(state.state) == 2.1


@pytest.mark.asyncio
async def test_smart_meter_frequency_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter frequency sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.smart_meter_frequency")
    assert state is not None
    assert float(state.state) == 50.0
    assert state.attributes.get("unit_of_measurement") == "Hz"
    assert state.attributes.get("device_class") == "frequency"


@pytest.mark.asyncio
async def test_smart_meter_feed_in_energy_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test smart meter feed-in energy sensor for solar/grid export."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.smart_meter_feed_in_energy_total")
    assert state is not None
    assert float(state.state) == 100.5
    assert state.attributes.get("unit_of_measurement") == "kWh"
    assert state.attributes.get("device_class") == "energy"
    assert state.attributes.get("state_class") == "total_increasing"


@pytest.mark.asyncio
async def test_air_quality_co2_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test air quality CO2 sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.air_quality_co2")
    assert state is not None
    assert float(state.state) == 650
    assert state.attributes.get("unit_of_measurement") == "ppm"
    assert state.attributes.get("device_class") == "carbon_dioxide"


@pytest.mark.asyncio
async def test_air_quality_humidity_sensor(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test air quality humidity sensor."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("sensor.air_quality_humidity")
    assert state is not None
    assert float(state.state) == 45.5
    assert state.attributes.get("unit_of_measurement") == "%"
    assert state.attributes.get("device_class") == "humidity"


@pytest.mark.asyncio
async def test_websocket_status_sensor_is_enum_with_translatable_states(
    hass, mock_config_entry_v2, mock_evon_api_class
):
    """The status sensor must be an enum so its states go through translations."""
    from homeassistant.helpers import entity_registry as er

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", "evon", f"evon_websocket_status_{mock_config_entry_v2.entry_id}"
    )
    assert entity_id
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.attributes.get("device_class") == "enum"
    assert state.attributes.get("options") == ["connected", "disconnected", "disabled"]
    assert state.state in state.attributes["options"]


@pytest.mark.parametrize(
    ("key", "device_class", "state_class", "unit"),
    [
        ("temperature", "temperature", "measurement", "°C"),
        ("wind_speed", "wind_speed", "measurement", "km/h"),
        ("brightness", "illuminance", "measurement", "lx"),
        ("sun_north", None, "measurement", "kLx"),
        ("sun_east", None, "measurement", "kLx"),
        ("sun_south", None, "measurement", "kLx"),
        ("sun_west", None, "measurement", "kLx"),
        ("temp_min_today", "temperature", "measurement", "°C"),
        ("temp_max_today", "temperature", "measurement", "°C"),
        ("wind_max_today", "wind_speed", "measurement", "km/h"),
        # Lifetime extremes are not live measurements: no statistics.
        ("temp_min", "temperature", None, "°C"),
        ("temp_max", "temperature", None, "°C"),
        ("wind_max", "wind_speed", None, "km/h"),
        ("last_rain", "timestamp", None, None),
        ("last_rain_in_days", None, "measurement", "d"),
    ],
)
def test_weather_sensor_classes(key, device_class, state_class, unit):
    """Weather sensors carry the device/state class and unit HA needs for history."""
    from custom_components.evon.sensor import WEATHER_SENSORS

    desc = next(d for d in WEATHER_SENSORS if d.key == key)
    assert desc.device_class == device_class
    assert desc.state_class == state_class
    assert desc.native_unit_of_measurement == unit
