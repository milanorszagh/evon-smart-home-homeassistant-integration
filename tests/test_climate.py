"""Integration tests for Evon climate platform."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework


def _override_details(mock_api, instance_id, **props):
    """Serve ``instance_id`` with ``props`` applied, without touching the shared
    MOCK_INSTANCE_DETAILS (every get_instance call returns a fresh deep copy)."""
    import copy

    from tests.conftest import MOCK_INSTANCE_DETAILS

    details = copy.deepcopy(MOCK_INSTANCE_DETAILS)
    details[instance_id].update(props)
    mock_api.get_instance = AsyncMock(side_effect=lambda iid: copy.deepcopy(details.get(iid, {})))


@pytest.mark.asyncio
async def test_climate_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate platform setup creates entities."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Check that climate entity was created
    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    assert state.attributes.get("current_temperature") == 21.5
    assert state.attributes.get("temperature") == 22.0


@pytest.mark.asyncio
async def test_climate_set_temperature(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting climate target temperature."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.living_room_climate", "temperature": 23.0},
        blocking=True,
    )

    mock_evon_api_class.set_climate_temperature.assert_called_once_with("climate_1", 23.0)


@pytest.mark.asyncio
async def test_climate_set_preset_comfort(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting comfort preset mode."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.living_room_climate", "preset_mode": "comfort"},
        blocking=True,
    )

    mock_evon_api_class.set_climate_comfort_mode.assert_called_once_with("climate_1")


@pytest.mark.asyncio
async def test_climate_set_preset_eco(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting eco preset mode."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.living_room_climate", "preset_mode": "eco"},
        blocking=True,
    )

    mock_evon_api_class.set_climate_energy_saving_mode.assert_called_once_with("climate_1")


@pytest.mark.asyncio
async def test_climate_set_preset_away(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting away preset mode."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.living_room_climate", "preset_mode": "away"},
        blocking=True,
    )

    mock_evon_api_class.set_climate_freeze_protection_mode.assert_called_once_with("climate_1")


@pytest.mark.asyncio
async def test_climate_hvac_action(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate hvac_action shows heating when IsOn is true."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    # IsOn is True in mock data, season mode is heating
    assert state.attributes.get("hvac_action") == "heating"


@pytest.mark.asyncio
async def test_climate_preset_mode(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate preset_mode is read correctly from ModeSaved."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    # ModeSaved is 4 in mock data = comfort in heating mode
    assert state.attributes.get("preset_mode") == "comfort"


@pytest.mark.asyncio
async def test_climate_min_max_temp(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate min/max temperature limits."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    assert state.attributes.get("min_temp") == 15
    assert state.attributes.get("max_temp") == 25


@pytest.mark.asyncio
async def test_climate_attributes(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate extra state attributes."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None

    # Check evon_id attribute
    assert state.attributes.get("evon_id") == "climate_1"

    # Check preset temperatures in attributes
    assert state.attributes.get("comfort_temperature") == 22
    assert state.attributes.get("eco_temperature") == 20
    assert state.attributes.get("protection_temperature") == 15

    # Check season mode
    assert state.attributes.get("season_mode") == "heating"


@pytest.mark.asyncio
async def test_climate_optimistic_temperature(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that optimistic temperature updates are applied immediately."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial temperature
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("temperature") == 22.0

    # Set new temperature - optimistic update
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": "climate.living_room_climate", "temperature": 24.0},
        blocking=True,
    )

    # State should reflect the optimistic update
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("temperature") == 24.0


@pytest.mark.asyncio
async def test_climate_cooling_mode_preset(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test climate preset_mode is correct in cooling mode (regression test).

    This tests the fix for issue where ModeSaved 7 in cooling mode was not
    correctly mapped to "comfort" preset. In cooling mode, the mapping is:
    5=away, 6=eco, 7=comfort (vs heating: 2=away, 3=eco, 4=comfort).
    """
    # ModeSaved 7 = comfort in cooling mode
    _override_details(mock_evon_api_class, "climate_1", ModeSaved=7, CoolingMode=True)

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None

    # ModeSaved 7 in cooling mode should map to "comfort"
    assert state.attributes.get("preset_mode") == "comfort"
    # Season mode should be cooling
    assert state.attributes.get("season_mode") == "cooling"
    # When IsOn is True and in cooling mode, hvac_action should be "cooling"
    assert state.attributes.get("hvac_action") == "cooling"


@pytest.mark.asyncio
async def test_climate_set_hvac_mode_off(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting HVAC mode to off calls freeze protection mode."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.living_room_climate", "hvac_mode": "off"},
        blocking=True,
    )

    mock_evon_api_class.set_climate_freeze_protection_mode.assert_called_once_with("climate_1")


@pytest.mark.asyncio
async def test_climate_set_hvac_mode_heat(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting HVAC mode to heat calls comfort mode."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": "climate.living_room_climate", "hvac_mode": "heat"},
        blocking=True,
    )

    mock_evon_api_class.set_climate_comfort_mode.assert_called_once_with("climate_1")


@pytest.mark.asyncio
async def test_climate_temperature_clamping(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that setting temperature above max_temp is rejected by HA validation."""
    from homeassistant.exceptions import ServiceValidationError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # max_temp is 25 in mock data; HA validates and rejects out-of-range temperatures
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": "climate.living_room_climate", "temperature": 30},
            blocking=True,
        )

    mock_evon_api_class.set_climate_temperature.assert_not_called()


@pytest.mark.asyncio
async def test_climate_temperature_clamping_below_min(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that setting temperature below min_temp is rejected by HA validation."""
    from homeassistant.exceptions import ServiceValidationError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # min_temp is 15 in mock data; HA validates and rejects out-of-range temperatures
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": "climate.living_room_climate", "temperature": 10},
            blocking=True,
        )

    mock_evon_api_class.set_climate_temperature.assert_not_called()


@pytest.mark.asyncio
async def test_climate_hvac_modes_heating(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that hvac_modes returns [heat, off] when cooling is not enabled."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    # Default mock data has DisableCooling not set (defaults to True), so cooling_enabled=False
    hvac_modes = state.attributes.get("hvac_modes")
    assert "heat" in hvac_modes
    assert "off" in hvac_modes
    assert "cool" not in hvac_modes


@pytest.mark.asyncio
async def test_climate_hvac_modes_cooling_enabled(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that hvac_modes returns [heat, cool, off] when cooling is enabled."""
    # DisableCooling=False → cooling_enabled=True; CoolingMode=True → is_cooling=True
    _override_details(mock_evon_api_class, "climate_1", DisableCooling=False, CoolingMode=True)

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    hvac_modes = state.attributes.get("hvac_modes")
    assert "heat" in hvac_modes
    assert "cool" in hvac_modes
    assert "off" in hvac_modes


@pytest.mark.asyncio
async def test_climate_humidity(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that current_humidity returns the humidity value from mock data."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("climate.living_room_climate")
    assert state is not None
    # Humidity is 45.0 in mock data, returned as int
    assert state.attributes.get("current_humidity") == 45


@pytest.mark.asyncio
async def test_climate_hvac_mode_heat_and_idle_when_not_on(hass, mock_config_entry_v2, mock_evon_api_class):
    """IsOn=False only means the valve is closed: an eco room is still in HEAT, idle (CTRL-5)."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # sensor_temp_1 (Bedroom Climate) has IsOn=False and ModeSaved 3 (eco) in mock data
    state = hass.states.get("climate.bedroom_climate")
    assert state is not None
    assert state.state == "heat"
    assert state.attributes.get("hvac_action") == "idle"


@pytest.mark.asyncio
async def test_climate_api_error_resets_optimistic_preset(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that EvonApiError during set_preset_mode resets optimistic preset."""
    from custom_components.evon.api import EvonApiError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial preset should be "comfort" (ModeSaved=4 in heating mode)
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "comfort"

    # Make the API call raise EvonApiError
    mock_evon_api_class.set_climate_comfort_mode.side_effect = EvonApiError("API error")

    with pytest.raises(EvonApiError):
        await hass.services.async_call(
            "climate",
            "set_preset_mode",
            {"entity_id": "climate.living_room_climate", "preset_mode": "comfort"},
            blocking=True,
        )

    # After error, optimistic preset should be cleared, reverting to coordinator data
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "comfort"

    # Reset side effect
    mock_evon_api_class.set_climate_comfort_mode.side_effect = None


@pytest.mark.asyncio
async def test_climate_api_error_resets_optimistic_temperature(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that EvonApiError during set_temperature resets optimistic temperature."""
    from custom_components.evon.api import EvonApiError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial temperature
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("temperature") == 22.0

    # Make the API call raise EvonApiError
    mock_evon_api_class.set_climate_temperature.side_effect = EvonApiError("API error")

    with pytest.raises(EvonApiError):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": "climate.living_room_climate", "temperature": 24.0},
            blocking=True,
        )

    # After error, optimistic temp should be cleared, reverting to coordinator data (22.0)
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("temperature") == 22.0

    # Reset side effect
    mock_evon_api_class.set_climate_temperature.side_effect = None


@pytest.mark.asyncio
async def test_climate_optimistic_preset(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that set_preset_mode immediately shows the new preset optimistically."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial preset is "comfort" (ModeSaved=4 in heating mode)
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "comfort"

    # Set preset to "eco" - should be reflected immediately (optimistic update)
    await hass.services.async_call(
        "climate",
        "set_preset_mode",
        {"entity_id": "climate.living_room_climate", "preset_mode": "eco"},
        blocking=True,
    )

    # State should reflect the optimistic preset update
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "eco"


@pytest.mark.asyncio
async def test_climate_unrecognized_preset_mode_rejected_by_ha(hass, mock_config_entry_v2, mock_evon_api_class):
    """HA itself rejects a preset outside preset_modes; the integration is never called."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial preset is "comfort"
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "comfort"

    # Try setting an invalid preset mode - HA validates preset modes at the
    # service layer before reaching integration code, raising ServiceValidationError
    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "climate",
            "set_preset_mode",
            {"entity_id": "climate.living_room_climate", "preset_mode": "invalid_mode"},
            blocking=True,
        )

    # State should still be "comfort" (HA rejected the call before it reached our code)
    state = hass.states.get("climate.living_room_climate")
    assert state.attributes.get("preset_mode") == "comfort"


class TestClimatePostCommandRecheck:
    """Climate commands arm the deferred recheck instead of an immediate refresh.

    WS is connected and no WS event arrives; every command targets a state the
    device has NOT reported (heating comfort is reported, so HVAC OFF / eco / a
    new temperature), otherwise the recheck would be skipped by design.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("method", "args", "kwargs"),
        [
            ("async_set_hvac_mode", ("off",), {}),
            ("async_set_temperature", (), {"temperature": 23.0}),
            ("async_set_preset_mode", ("eco",), {}),
        ],
    )
    async def test_command_schedules_recheck(self, method, args, kwargs):
        from custom_components.evon.const import POST_COMMAND_QUIESCE_PERIOD

        climate = _make_climate(ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await getattr(climate, method)(*args, **kwargs)

        climate.coordinator.async_request_refresh.assert_not_called()
        mock_schedule.assert_called_once()
        assert mock_schedule.call_args[0][1] == POST_COMMAND_QUIESCE_PERIOD
        assert mock_schedule.call_args[0][2] == climate._do_post_command_recheck


class TestClimateReportedTargetRecheck:
    """No-op preset commands (mode already reported) are sent but arm no recheck.

    Fixture climate_1 reports ModeSaved 4 (comfort) in heating mode.
    """

    async def _setup(self, hass, entry, *, ws_connected=True):
        from custom_components.evon.const import DOMAIN

        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        hass.data[DOMAIN][entry.entry_id]["coordinator"]._ws_connected = ws_connected

    async def _call(self, hass, service, data):
        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "climate", service, {"entity_id": "climate.living_room_climate", **data}, blocking=True
            )
        return mock_schedule

    @pytest.mark.asyncio
    async def test_reported_preset_skips_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        await self._setup(hass, mock_config_entry_v2)

        mock_schedule = await self._call(hass, "set_preset_mode", {"preset_mode": "comfort"})

        mock_evon_api_class.set_climate_comfort_mode.assert_called_once_with("climate_1")
        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_new_preset_keeps_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        await self._setup(hass, mock_config_entry_v2)

        mock_schedule = await self._call(hass, "set_preset_mode", {"preset_mode": "away"})

        mock_evon_api_class.set_climate_freeze_protection_mode.assert_called_once_with("climate_1")
        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_hvac_heat_while_comfort_skips_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        await self._setup(hass, mock_config_entry_v2)

        mock_schedule = await self._call(hass, "set_hvac_mode", {"hvac_mode": "heat"})

        mock_evon_api_class.set_climate_comfort_mode.assert_called_once_with("climate_1")
        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_hvac_off_while_comfort_keeps_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        await self._setup(hass, mock_config_entry_v2)

        mock_schedule = await self._call(hass, "set_hvac_mode", {"hvac_mode": "off"})

        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_reported_preset_keeps_recheck_without_websocket(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        await self._setup(hass, mock_config_entry_v2, ws_connected=False)

        mock_schedule = await self._call(hass, "set_preset_mode", {"preset_mode": "comfort"})

        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_temperature_change_keeps_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Temperature commands are not covered by the shortcut."""
        await self._setup(hass, mock_config_entry_v2)

        mock_schedule = await self._call(hass, "set_temperature", {"temperature": 22.0})

        mock_schedule.assert_called_once()


# =============================================================================
# Unit-style helpers (real EvonClimate, MagicMock coordinator)
# =============================================================================

_CLIMATE_DATA = {
    "id": "climate_1",
    "current_temperature": 21.5,
    "target_temperature": 22.0,
    "min_temp": 15.0,
    "max_temp": 25.0,
    "is_on": True,
    "is_cooling": False,
    "mode_saved": 4,
    "cooling_enabled": False,
}


def _make_climate(data=None, *, ws_connected=True):
    """Create an EvonClimate backed by a MagicMock coordinator (data is copied)."""
    from custom_components.evon.climate import EvonClimate

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.ws_connected = ws_connected
    coordinator.get_ws_update_timestamp = MagicMock(return_value=None)
    coordinator.async_request_refresh = AsyncMock()
    payload = dict(_CLIMATE_DATA if data is None else data)
    coordinator.get_entity_data = MagicMock(return_value=payload)
    entry = MagicMock()
    entry.entry_id = "test_entry"
    api = MagicMock()
    api.set_climate_comfort_mode = AsyncMock()
    api.set_climate_energy_saving_mode = AsyncMock()
    api.set_climate_freeze_protection_mode = AsyncMock()
    api.set_climate_temperature = AsyncMock()
    climate = EvonClimate(coordinator, "climate_1", "Test", "", entry, api)
    climate.hass = MagicMock()
    climate.entity_id = "climate.test"
    climate.async_write_ha_state = MagicMock()
    return climate


def _report(entity, **changes):
    """Make the coordinator report the entity's current data with ``changes`` applied."""
    current = dict(entity.coordinator.get_entity_data.return_value)
    current.update(changes)
    entity.coordinator.get_entity_data.return_value = current


class TestClimateErrorRollback:
    """A failed command must leave no optimistic field behind (CTRL-2)."""

    @pytest.mark.asyncio
    async def test_failed_temperature_drops_earlier_unconfirmed_preset(self):
        from custom_components.evon.api import EvonApiError

        climate = _make_climate()
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_preset_mode("eco")
        climate._api.set_climate_temperature.side_effect = EvonApiError("boom")

        with pytest.raises(EvonApiError):
            await climate.async_set_temperature(temperature=23.0)

        assert climate._optimistic_preset is None
        assert climate._optimistic_target_temp is None
        assert climate._optimistic_state_set_at is None
        assert climate.preset_mode == "comfort"  # device reports ModeSaved 4
        assert climate.target_temperature == 22.0

    @pytest.mark.asyncio
    async def test_failed_hvac_mode_shows_device_state(self):
        from homeassistant.components.climate import HVACMode

        from custom_components.evon.api import EvonApiError

        climate = _make_climate()
        climate._api.set_climate_freeze_protection_mode.side_effect = EvonApiError("boom")

        with pytest.raises(EvonApiError):
            await climate.async_set_hvac_mode(HVACMode.OFF)

        assert climate.hvac_mode == HVACMode.HEAT
        assert climate._optimistic_state_set_at is None


class TestClimateWithoutData:
    """A climate whose instance vanished from the coordinator data (CTRL-10)."""

    def test_min_max_temp_fall_back_to_defaults(self):
        from custom_components.evon.const import DEFAULT_MAX_TEMP, DEFAULT_MIN_TEMP

        climate = _make_climate()
        climate.coordinator.get_entity_data.return_value = None

        assert climate.min_temp == DEFAULT_MIN_TEMP
        assert climate.max_temp == DEFAULT_MAX_TEMP

    @pytest.mark.asyncio
    async def test_set_temperature_does_not_raise_type_error(self):
        climate = _make_climate()
        climate.coordinator.get_entity_data.return_value = None

        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_temperature(temperature=30.0)

        climate._api.set_climate_temperature.assert_awaited_once_with("climate_1", 25.0)


class TestClimateTemperatureConfirmation:
    """The API sends the temperature rounded to 0.1 °C (CTRL-11)."""

    @pytest.mark.asyncio
    async def test_unrounded_command_is_confirmed_by_rounded_report(self):
        climate = _make_climate()
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_temperature(temperature=21.26)

        assert climate.target_temperature == 21.3
        _report(climate, target_temperature=21.3)
        climate._handle_coordinator_update()

        assert climate._optimistic_target_temp is None
        assert climate._optimistic_state_set_at is None

    @pytest.mark.asyncio
    async def test_float_noise_in_report_still_confirms(self):
        climate = _make_climate()
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_temperature(temperature=21.3)

        _report(climate, target_temperature=21.300000001)
        climate._handle_coordinator_update()

        assert climate._optimistic_target_temp is None

    @pytest.mark.asyncio
    async def test_different_report_keeps_optimistic(self):
        climate = _make_climate()
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_temperature(temperature=23.0)

        _report(climate, target_temperature=22.9)
        climate._handle_coordinator_update()

        assert climate._optimistic_target_temp == 23.0
        assert climate._optimistic_state_set_at is not None


@pytest.mark.asyncio
async def test_set_temperature_with_hvac_mode_sets_the_mode_first():
    """climate.set_temperature passes hvac_mode through; it must not be ignored (CTRL-9)."""
    from homeassistant.components.climate import HVACMode

    climate = _make_climate()
    calls = []
    climate._api.set_climate_freeze_protection_mode.side_effect = lambda *_: calls.append("mode")
    climate._api.set_climate_temperature.side_effect = lambda *_: calls.append("temperature")

    with patch("custom_components.evon.base_entity.async_call_later"):
        await climate.async_set_temperature(temperature=21.0, hvac_mode=HVACMode.OFF)

    assert calls == ["mode", "temperature"]
    assert climate.hvac_mode == HVACMode.OFF
    assert climate.target_temperature == 21.0


@pytest.mark.parametrize(
    ("is_on", "is_cooling", "cooling_enabled"),
    [
        (True, True, False),  # cooling season, room has cooling disabled
        (True, True, True),
        (True, False, False),
        (True, False, True),
        (False, True, False),
        (False, False, False),
    ],
)
def test_hvac_mode_is_always_one_of_hvac_modes(is_on, is_cooling, cooling_enabled):
    """HA requires the state to be in hvac_modes (CTRL-12)."""
    climate = _make_climate(
        {**_CLIMATE_DATA, "is_on": is_on, "is_cooling": is_cooling, "cooling_enabled": cooling_enabled}
    )

    assert climate.hvac_mode in climate.hvac_modes


_HEATING_PRESETS = [(2, "away"), (3, "eco"), (4, "comfort")]
_COOLING_PRESETS = [(5, "away"), (6, "eco"), (7, "comfort")]


@pytest.mark.parametrize(
    ("is_cooling", "mode_saved", "preset"),
    [(False, m, p) for m, p in _HEATING_PRESETS] + [(True, m, p) for m, p in _COOLING_PRESETS],
)
def test_preset_mode_reads_mode_saved_for_the_season(is_cooling, mode_saved, preset):
    """ModeSaved means different presets per season (AGENTS.md preset table; MUT-23)."""
    climate = _make_climate({**_CLIMATE_DATA, "is_cooling": is_cooling, "mode_saved": mode_saved})

    assert climate.preset_mode == preset


class TestClimatePresetComparisonClear:
    """Optimistic preset is confirmed only by the season's own ModeSaved value."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("is_cooling", "mode_saved", "preset"),
        [(False, m, p) for m, p in _HEATING_PRESETS] + [(True, m, p) for m, p in _COOLING_PRESETS],
    )
    async def test_matching_report_clears(self, is_cooling, mode_saved, preset):
        start = 3 if not is_cooling else 6  # eco
        if mode_saved == start:
            start = 2 if not is_cooling else 5  # away
        climate = _make_climate({**_CLIMATE_DATA, "is_cooling": is_cooling, "mode_saved": start})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_preset_mode(preset)

        _report(climate, mode_saved=mode_saved)
        climate._handle_coordinator_update()

        assert climate._optimistic_preset is None
        assert climate._optimistic_state_set_at is None
        assert climate.preset_mode == preset
        climate.async_write_ha_state.assert_called()

    @pytest.mark.asyncio
    async def test_mismatching_report_keeps_optimistic_and_suppresses_write(self):
        climate = _make_climate()  # heating, comfort
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_preset_mode("eco")
        climate.async_write_ha_state.reset_mock()

        climate._handle_coordinator_update()  # still ModeSaved 4

        assert climate.preset_mode == "eco"
        assert climate._optimistic_state_set_at is not None
        climate.async_write_ha_state.assert_not_called()

    @pytest.mark.asyncio
    async def test_heating_value_does_not_confirm_after_season_switch(self):
        """After a switch to cooling, ModeSaved 3 (heating eco) is not 'eco'; 6 is."""
        climate = _make_climate({**_CLIMATE_DATA, "is_cooling": True, "mode_saved": 7})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_preset_mode("eco")

        _report(climate, mode_saved=3)
        climate._handle_coordinator_update()
        assert climate._optimistic_preset == "eco"

        _report(climate, mode_saved=6)
        climate._handle_coordinator_update()
        assert climate._optimistic_preset is None
        assert climate.preset_mode == "eco"


class TestClimateHvacModeFollowsPreset:
    """HVAC mode is what the integration writes (a preset); IsOn is only the valve (CTRL-5).

    The controller opens the valve by itself when the room is ~1 °C (HysteresisHeat /
    HysteresisCool) off the preset's target, so IsOn is False most of the time — verified
    on the reference system (2026-11-15: 0 of 15 139 states in two weeks had IsOn true).
    """

    @pytest.mark.parametrize(
        ("is_cooling", "mode_saved", "is_on", "mode", "action"),
        [
            (False, 4, False, "heat", "idle"),
            (False, 3, False, "heat", "idle"),
            (False, 4, True, "heat", "heating"),
            (False, 2, False, "off", "off"),
            (False, 2, True, "off", "heating"),  # freeze protection is heating
            (True, 7, False, "cool", "idle"),
            (True, 6, True, "cool", "cooling"),
            (True, 5, False, "off", "off"),
            (True, 5, True, "off", "cooling"),  # heat protection is cooling
        ],
    )
    def test_mode_from_preset_action_from_is_on(self, is_cooling, mode_saved, is_on, mode, action):
        climate = _make_climate({**_CLIMATE_DATA, "is_cooling": is_cooling, "mode_saved": mode_saved, "is_on": is_on})

        assert climate.hvac_mode == mode
        assert climate.hvac_action == action
        assert climate.hvac_mode in climate.hvac_modes

    @pytest.mark.asyncio
    async def test_off_is_confirmed_by_away_preset_while_valve_stays_open(self):
        from homeassistant.components.climate import HVACMode

        climate = _make_climate({**_CLIMATE_DATA, "mode_saved": 4, "is_on": True})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_hvac_mode(HVACMode.OFF)

        _report(climate, mode_saved=2, is_on=True)
        climate._handle_coordinator_update()

        assert climate._optimistic_hvac_mode is None
        assert climate._optimistic_state_set_at is None
        assert climate.hvac_mode == HVACMode.OFF

    @pytest.mark.asyncio
    async def test_heat_is_confirmed_by_comfort_preset_while_valve_stays_closed(self):
        from homeassistant.components.climate import HVACMode

        climate = _make_climate({**_CLIMATE_DATA, "mode_saved": 2, "is_on": False})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_hvac_mode(HVACMode.HEAT)

        _report(climate, mode_saved=4, is_on=False)
        climate._handle_coordinator_update()

        assert climate._optimistic_hvac_mode is None
        assert climate._optimistic_state_set_at is None
        assert climate.hvac_mode == HVACMode.HEAT

    @pytest.mark.asyncio
    async def test_cool_in_heating_season_is_confirmed_by_comfort(self):
        """HEAT and COOL both write comfort; the season decides which one is shown."""
        from homeassistant.components.climate import HVACMode

        climate = _make_climate({**_CLIMATE_DATA, "mode_saved": 2, "cooling_enabled": True})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_hvac_mode(HVACMode.COOL)

        _report(climate, mode_saved=4)
        climate._handle_coordinator_update()

        assert climate._optimistic_hvac_mode is None
        assert climate.hvac_mode == HVACMode.HEAT

    @pytest.mark.asyncio
    async def test_off_not_confirmed_while_preset_is_still_comfort(self):
        from homeassistant.components.climate import HVACMode

        climate = _make_climate({**_CLIMATE_DATA, "mode_saved": 4, "is_on": False})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await climate.async_set_hvac_mode(HVACMode.OFF)

        _report(climate, mode_saved=4, is_on=False)
        climate._handle_coordinator_update()

        assert climate._optimistic_hvac_mode == HVACMode.OFF
        assert climate.hvac_mode == HVACMode.OFF
