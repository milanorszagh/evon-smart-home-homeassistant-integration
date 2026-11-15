"""Integration tests for Evon light platform."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework


@pytest.mark.asyncio
async def test_light_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test light platform setup creates entities."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Check that dimmable light entity was created
    state = hass.states.get("light.living_room_light")
    assert state is not None
    assert state.state == "on"
    assert state.attributes.get("brightness") == 191  # 75% of 255


@pytest.mark.asyncio
async def test_light_turn_on(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning on a light."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Turn on the light
    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light"},
        blocking=True,
    )

    mock_evon_api_class.turn_on_light.assert_called_once_with("light_1")


@pytest.mark.asyncio
async def test_light_turn_off(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning off a light."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Turn off the light
    await hass.services.async_call(
        "light",
        "turn_off",
        {"entity_id": "light.living_room_light"},
        blocking=True,
    )

    mock_evon_api_class.turn_off_light.assert_called_once_with("light_1")


@pytest.mark.asyncio
async def test_light_set_brightness(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting light brightness."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Set brightness to 50%
    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light", "brightness": 128},
        blocking=True,
    )

    # 128/255 * 100 = 50%
    mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 50)


@pytest.mark.asyncio
async def test_light_brightness_minimum_clamp(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that brightness=1 (HA min) maps to 1% on Evon, not 0%."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Set brightness to 1 (HA minimum non-zero brightness)
    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light", "brightness": 1},
        blocking=True,
    )

    # round(1 * 100 / 255) = round(0.392) = 0, but we clamp to min 1
    mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 1)


@pytest.mark.asyncio
async def test_light_optimistic_state(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that optimistic state updates are applied immediately."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Initial state is on
    state = hass.states.get("light.living_room_light")
    assert state.state == "on"

    # Turn off - optimistic state should update immediately
    await hass.services.async_call(
        "light",
        "turn_off",
        {"entity_id": "light.living_room_light"},
        blocking=True,
    )

    # State should reflect the optimistic update
    state = hass.states.get("light.living_room_light")
    assert state.state == "off"


@pytest.mark.asyncio
async def test_light_attributes(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test light entity attributes."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.living_room_light")
    assert state is not None

    # Check evon_id attribute
    assert state.attributes.get("evon_id") == "light_1"

    # Check color mode (brightness for dimmable lights)
    assert state.attributes.get("color_mode") == "brightness"
    assert "brightness" in state.attributes.get("supported_color_modes", [])


@pytest.mark.asyncio
async def test_rgbw_light_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that RGBW light entity is created with color_temp support."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.rgbw_light")
    assert state is not None
    assert state.state == "on"
    assert state.attributes.get("brightness") == 255  # 100% of 255
    assert state.attributes.get("color_mode") == "color_temp"


@pytest.mark.asyncio
async def test_rgbw_light_set_color_temp(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test setting color temperature on RGBW light."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.rgbw_light", "color_temp_kelvin": 3000},
        blocking=True,
    )

    mock_evon_api_class.set_light_color_temp.assert_called_once_with("rgbw_light_1", 3000)


@pytest.mark.asyncio
async def test_rgbw_light_color_temp_on_off_light_also_switches_it_on(hass, mock_config_entry_v2, mock_evon_api_class):
    """light.turn_on with only a colour temperature must turn an off light on (CTRL-7)."""
    import copy

    from tests.conftest import MOCK_INSTANCE_DETAILS

    details = copy.deepcopy(MOCK_INSTANCE_DETAILS)
    details["rgbw_light_1"]["IsOn"] = False
    mock_evon_api_class.get_instance.side_effect = lambda instance_id: copy.deepcopy(details.get(instance_id, {}))
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("light.rgbw_light").state == "off"

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.rgbw_light", "color_temp_kelvin": 3000},
        blocking=True,
    )

    mock_evon_api_class.set_light_color_temp.assert_called_once_with("rgbw_light_1", 3000)
    mock_evon_api_class.turn_on_light.assert_called_once_with("rgbw_light_1")


@pytest.mark.asyncio
async def test_rgbw_light_color_temp_on_lit_light_does_not_resend_switch_on(
    hass, mock_config_entry_v2, mock_evon_api_class
):
    """Changing only the colour temperature of a light that is on sends no SwitchOn."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.rgbw_light", "color_temp_kelvin": 3000},
        blocking=True,
    )

    mock_evon_api_class.turn_on_light.assert_not_called()


@pytest.mark.asyncio
async def test_rgbw_light_color_temp_value(hass, mock_config_entry_v2, mock_evon_api_class):
    """Check that the color_temp_kelvin attribute matches the mock data (4000K)."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.rgbw_light")
    assert state is not None
    assert state.attributes.get("color_temp_kelvin") == 4000


@pytest.mark.asyncio
async def test_rgbw_light_min_max_color_temp(hass, mock_config_entry_v2, mock_evon_api_class):
    """Check min/max color temp attributes from mock data."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.rgbw_light")
    assert state is not None
    assert state.attributes.get("min_color_temp_kelvin") == 2700
    assert state.attributes.get("max_color_temp_kelvin") == 6500


@pytest.mark.asyncio
async def test_light_group_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that light group entity is created."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.all_living_room_lights")
    assert state is not None
    assert state.state == "on"
    # 80% of 255 = 204
    assert state.attributes.get("brightness") == 204


@pytest.mark.asyncio
async def test_light_turn_on_with_brightness(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning on light with explicit brightness parameter."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light", "brightness": 200},
        blocking=True,
    )

    # 200/255 * 100 = 78%
    mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 78)


@pytest.mark.asyncio
async def test_light_optimistic_brightness(hass, mock_config_entry_v2, mock_evon_api_class):
    """After calling turn_on with brightness=128, state should show brightness=128 immediately."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light", "brightness": 128},
        blocking=True,
    )

    state = hass.states.get("light.living_room_light")
    assert state.state == "on"
    assert state.attributes.get("brightness") == 128


@pytest.mark.asyncio
async def test_light_api_error_resets_state(hass, mock_config_entry_v2, mock_evon_api_class):
    """A failing turn_off on a light the device reports as on must show "on" again.

    The optimistic value (off) differs from the device value (on), so this fails
    if the error branch does not roll back (TQ-CTRL-2)."""
    from custom_components.evon.api import EvonApiError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    mock_evon_api_class.turn_off_light = AsyncMock(side_effect=EvonApiError("API error"))

    with pytest.raises(EvonApiError):
        await hass.services.async_call(
            "light",
            "turn_off",
            {"entity_id": "light.living_room_light"},
            blocking=True,
        )

    state = hass.states.get("light.living_room_light")
    assert state.state == "on"  # Coordinator data has IsOn=True
    assert state.attributes.get("brightness") == 191


@pytest.mark.asyncio
async def test_light_api_error_is_translated(hass, mock_config_entry_v2, mock_evon_api_class):
    """A failed command surfaces as the translated command_failed error (I18N-4):
    still an EvonApiError (callers keep working), raw API text kept as {error},
    original exception chained."""
    from custom_components.evon.api import EvonConnectionError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    original = EvonConnectionError("controller unreachable")
    mock_evon_api_class.turn_off_light = AsyncMock(side_effect=original)

    with pytest.raises(EvonConnectionError) as exc_info:
        await hass.services.async_call(
            "light",
            "turn_off",
            {"entity_id": "light.living_room_light"},
            blocking=True,
        )

    err = exc_info.value
    assert err.translation_domain == "evon"
    assert err.translation_key == "command_failed"
    assert err.translation_placeholders == {"name": "Living Room Light", "error": "controller unreachable"}
    assert err.__cause__ is original
    assert str(err) == "Failed to control Living Room Light: controller unreachable"


@pytest.mark.asyncio
async def test_light_api_error_on_brightness(hass, mock_config_entry_v2, mock_evon_api_class):
    """When set_light_brightness raises EvonApiError during turn_on with brightness, all optimistic state should be cleared."""
    from custom_components.evon.api import EvonApiError

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Make set_light_brightness raise an error
    mock_evon_api_class.set_light_brightness = AsyncMock(side_effect=EvonApiError("API error"))

    with pytest.raises(EvonApiError):
        await hass.services.async_call(
            "light",
            "turn_on",
            {"entity_id": "light.living_room_light", "brightness": 200},
            blocking=True,
        )

    # After error, optimistic state should be cleared, reverting to coordinator data
    state = hass.states.get("light.living_room_light")
    assert state.state == "on"  # Coordinator data has IsOn=True
    # Brightness should revert to coordinator value: 75% of 255 = 191
    assert state.attributes.get("brightness") == 191


@pytest.mark.asyncio
async def test_light_turn_off_optimistic(hass, mock_config_entry_v2, mock_evon_api_class):
    """After turn_off the state shows 'off', and 'on' again after turn_on.

    The last-brightness restore is covered by
    test_brightness_edges.py::test_turn_on_restores_last_brightness_as_displayed.
    """
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Verify initial state is on
    state = hass.states.get("light.living_room_light")
    assert state.state == "on"

    # Turn off
    await hass.services.async_call(
        "light",
        "turn_off",
        {"entity_id": "light.living_room_light"},
        blocking=True,
    )

    state = hass.states.get("light.living_room_light")
    assert state.state == "off"

    # Turn back on
    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.living_room_light"},
        blocking=True,
    )

    state = hass.states.get("light.living_room_light")
    assert state.state == "on"


@pytest.mark.asyncio
async def test_dimmable_light_brightness_is_zero_when_off_via_physical_switch(
    hass, mock_config_entry_v2, mock_evon_api_class
):
    """When a dimmable light is turned off via physical switch or evon app, brightness
    should report 0, not the stale ScaledBrightness value.

    Physical switches and the evon app send IsOn=False via WS but do NOT reset
    ScaledBrightness. Without this fix the entity returns the stale brightness
    (e.g. 191 for 75%) while already reporting state=off.
    """
    from custom_components.evon.const import DOMAIN

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Precondition: light is on with 75% brightness
    state = hass.states.get("light.living_room_light")
    assert state.state == "on"
    assert state.attributes.get("brightness") == 191  # 75% of 255

    # Simulate physical switch turning off: WS sends IsOn=False
    # ScaledBrightness is NOT sent (physical switches don't reset it)
    coordinator = hass.data[DOMAIN][mock_config_entry_v2.entry_id]["coordinator"]
    coordinator._handle_ws_values_changed("light_1", {"IsOn": False})
    await hass.async_block_till_done()

    state = hass.states.get("light.living_room_light")
    assert state.state == "off"
    assert state.attributes.get("brightness") == 0


@pytest.mark.asyncio
async def test_light_brightness_pct_attribute(hass, mock_config_entry_v2, mock_evon_api_class):
    """Check the brightness_pct extra attribute matches the Evon native percentage."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.living_room_light")
    assert state is not None
    # light_1 has ScaledBrightness=75 in MOCK_INSTANCE_DETAILS
    assert state.attributes.get("brightness_pct") == 75


# =============================================================================
# On/Off Light (SmartCOM.Light.Light relay) Tests
# =============================================================================


@pytest.mark.asyncio
async def test_onoff_light_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that SmartCOM.Light.Light is created as a light entity with ColorMode.ONOFF."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.kitchen_relay")
    assert state is not None
    # IsOn=False in mock data → state should be "off"
    assert state.state == "off"
    assert state.attributes.get("color_mode") is None  # off lights don't report color_mode
    assert "onoff" in state.attributes.get("supported_color_modes", [])
    assert state.attributes.get("brightness") is None


@pytest.mark.asyncio
async def test_onoff_light_turn_on(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning on an on/off light uses turn_on_light API."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_on",
        {"entity_id": "light.kitchen_relay"},
        blocking=True,
    )

    mock_evon_api_class.turn_on_light.assert_any_call("light_2")


@pytest.mark.asyncio
async def test_onoff_light_turn_off(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning off an on/off light uses turn_off_light API."""
    from tests.conftest import MOCK_INSTANCE_DETAILS

    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["light_2"] = {"IsOn": True, "ScaledBrightness": 0}
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "light",
        "turn_off",
        {"entity_id": "light.kitchen_relay"},
        blocking=True,
    )

    mock_evon_api_class.turn_off_light.assert_any_call("light_2")


@pytest.mark.asyncio
async def test_onoff_light_no_brightness(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that on/off light does not report brightness even when on."""
    from tests.conftest import MOCK_INSTANCE_DETAILS

    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["light_2"] = {"IsOn": True, "ScaledBrightness": 0}
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.kitchen_relay")
    assert state is not None
    assert state.state == "on"
    assert state.attributes.get("brightness") is None
    assert state.attributes.get("color_mode") == "onoff"


@pytest.mark.asyncio
async def test_onoff_light_attributes(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test on/off light attributes include evon_id."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("light.kitchen_relay")
    assert state is not None
    assert state.attributes.get("evon_id") == "light_2"


# =============================================================================
# Post-Command Recheck Tests
# =============================================================================


class TestLightPostCommandRecheck:
    """Test that light commands schedule a deferred recheck instead of immediate refresh."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("service", ["turn_on", "turn_off"])
    async def test_command_schedules_recheck_not_immediate_refresh(
        self, hass, mock_config_entry_v2, mock_evon_api_class, service
    ):
        """turn_on/turn_off arm the deferred recheck; no immediate HTTP poll.

        The fixture entry is HTTP-only (no WebSocket), so the recheck is always armed."""
        from custom_components.evon.const import POST_COMMAND_QUIESCE_PERIOD

        coordinator = await self._setup(hass, mock_config_entry_v2, ws_connected=False)
        coordinator.async_request_refresh = AsyncMock()

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                service,
                {"entity_id": "light.living_room_light"},
                blocking=True,
            )

        coordinator.async_request_refresh.assert_not_called()
        mock_schedule.assert_called_once()
        assert mock_schedule.call_args[0][1] == POST_COMMAND_QUIESCE_PERIOD
        assert mock_schedule.call_args[0][2].__name__ == "_do_post_command_recheck"

    @staticmethod
    async def _setup(hass, entry, *, ws_connected):
        from custom_components.evon.const import DOMAIN

        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
        coordinator._ws_connected = ws_connected
        return coordinator

    @pytest.mark.asyncio
    async def test_reported_brightness_skips_recheck_but_still_sends(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """Device already reports 75%: the command is sent, but no recheck is armed
        (a no-op command produces no WS event, so the recheck would always fire)."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": "light.living_room_light", "brightness": 191},
                blocking=True,
            )

        mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 75)
        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_different_brightness_keeps_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """A brightness the device has not reported keeps the safety net."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": "light.living_room_light", "brightness": 128},
                blocking=True,
            )

        mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 50)
        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_reported_brightness_keeps_recheck_without_websocket(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """Without a connected WebSocket the reported value may be a poll interval
        old, so the recheck stays armed even when it matches."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=False)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                "turn_on",
                {"entity_id": "light.living_room_light", "brightness": 191},
                blocking=True,
            )

        mock_evon_api_class.set_light_brightness.assert_called_once_with("light_1", 75)
        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_turn_off_reported_off_skips_recheck_but_still_sends(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """turn_off on a light the device reports as off: sent, no recheck."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                "turn_off",
                {"entity_id": "light.kitchen_relay"},
                blocking=True,
            )

        mock_evon_api_class.turn_off_light.assert_called_once_with("light_2")
        mock_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_turn_off_reported_on_keeps_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """turn_off on a light the device reports as on keeps the recheck."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await hass.services.async_call(
                "light",
                "turn_off",
                {"entity_id": "light.living_room_light"},
                blocking=True,
            )

        mock_schedule.assert_called_once()

    @pytest.mark.asyncio
    async def test_optimistic_value_is_not_treated_as_reported(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Sending 50% twice before the device reports it must arm the recheck both
        times: only reported data counts, never the last value we sent."""
        await self._setup(hass, mock_config_entry_v2, ws_connected=True)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            for _ in range(2):
                await hass.services.async_call(
                    "light",
                    "turn_on",
                    {"entity_id": "light.living_room_light", "brightness": 128},
                    blocking=True,
                )

        assert mock_evon_api_class.set_light_brightness.call_count == 2
        assert mock_schedule.call_count == 2

    def test_matching_ws_during_quiesce_clears_optimistic(self):
        """If a WS event matches optimistic during the quiesce window, the comparison-clear
        runs before the early-return so the entity exits quiesce promptly instead of
        waiting for the next update outside the 5s window."""
        import time
        from unittest.mock import MagicMock

        from custom_components.evon.light import EvonLight

        coordinator = MagicMock()
        coordinator.last_update_success = True
        # Initial coordinator data: light off
        data_dict = {"id": "light_1", "is_on": False, "brightness": 0}
        coordinator.get_entity_data = MagicMock(return_value=data_dict)
        entry = MagicMock()
        entry.entry_id = "test_entry"

        light = EvonLight(coordinator, "light_1", "Test", "", entry, MagicMock())
        light.hass = MagicMock()
        light.async_write_ha_state = MagicMock()

        # Simulate the user turning the light ON: optimistic state set, timestamp recorded.
        light._optimistic_is_on = True
        light._optimistic_state_set_at = time.monotonic()  # well within quiesce window

        # Now a WS event arrives during quiesce with matching values (light actually on).
        coordinator.get_entity_data.return_value = {"id": "light_1", "is_on": True, "brightness": 50}

        light._handle_coordinator_update()

        # Fix #1: comparison-clear runs even during quiesce → optimistic cleared.
        assert light._optimistic_is_on is None
        assert light._optimistic_state_set_at is None

    def test_disagreeing_ws_during_quiesce_keeps_optimistic(self):
        """If a WS event disagrees with optimistic during quiesce, optimistic is preserved
        and `async_write_ha_state` is suppressed to prevent UI flicker."""
        import time
        from unittest.mock import MagicMock

        from custom_components.evon.light import EvonLight

        coordinator = MagicMock()
        coordinator.last_update_success = True
        data_dict = {"id": "light_1", "is_on": False, "brightness": 0}
        coordinator.get_entity_data = MagicMock(return_value=data_dict)
        entry = MagicMock()
        entry.entry_id = "test_entry"

        light = EvonLight(coordinator, "light_1", "Test", "", entry, MagicMock())
        light.hass = MagicMock()
        light.async_write_ha_state = MagicMock()

        # User turned light OFF; WS arrives mid-fade reporting still on, brightness=50.
        light._optimistic_is_on = False
        timestamp = time.monotonic()
        light._optimistic_state_set_at = timestamp
        coordinator.get_entity_data.return_value = {"id": "light_1", "is_on": True, "brightness": 50}

        light._handle_coordinator_update()

        # Optimistic preserved (Evon disagrees with user intent — keep the UI showing OFF).
        assert light._optimistic_is_on is False
        assert light._optimistic_state_set_at == timestamp
        # async_write_ha_state suppressed during quiesce to prevent attribute flicker.
        light.async_write_ha_state.assert_not_called()

    def test_color_temp_missing_reading_keeps_backstop_armed(self):
        """A coordinator update with color_temp missing (None/0) must NOT clear the
        optimistic timestamp while _optimistic_color_temp_kelvin is still pending.

        Regression: the color-temp comparison-clear had no `else: all_cleared=False`,
        so a poll rebuild lacking the ColorTemp detail cleared _optimistic_state_set_at
        while _optimistic_color_temp_kelvin stayed set — disabling the 30s backstop
        (which needs a non-None timestamp) and sticking the UI on the commanded
        kelvin indefinitely."""
        import time
        from unittest.mock import MagicMock

        from custom_components.evon.light import EvonLight

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.get_entity_data = MagicMock(return_value={"id": "light_1", "is_on": True, "brightness": 50})
        entry = MagicMock()
        entry.entry_id = "test_entry"

        light = EvonLight(coordinator, "light_1", "Test", "", entry, MagicMock())
        light.hass = MagicMock()
        light.async_write_ha_state = MagicMock()

        # User set a color temp; only the color_temp clause guards the clear.
        light._optimistic_color_temp_kelvin = 3000
        ts = time.monotonic()
        light._optimistic_state_set_at = ts

        # Coordinator update where color_temp is missing (poll rebuild w/o detail).
        coordinator.get_entity_data.return_value = {
            "id": "light_1",
            "is_on": True,
            "brightness": 50,
            "color_temp": None,
        }

        light._handle_coordinator_update()

        # Optimistic color temp still pending AND timestamp preserved so the
        # backstop can eventually fire.
        assert light._optimistic_color_temp_kelvin == 3000
        assert light._optimistic_state_set_at == ts


# =============================================================================
# Unit-style helpers (real EvonLight, MagicMock coordinator)
# =============================================================================


def _make_light(data, *, options=None, ws_connected=True):
    """Create an EvonLight backed by a MagicMock coordinator returning ``data``."""
    from unittest.mock import MagicMock

    from custom_components.evon.light import EvonLight

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.ws_connected = ws_connected
    coordinator.get_ws_update_timestamp = MagicMock(return_value=None)
    coordinator.get_entity_data = MagicMock(return_value=dict(data) if data is not None else None)
    entry = MagicMock()
    entry.entry_id = "test_entry"
    entry.options = options or {}
    api = MagicMock()
    api.turn_on_light = AsyncMock()
    api.turn_off_light = AsyncMock()
    api.set_light_brightness = AsyncMock()
    api.set_light_color_temp = AsyncMock()
    light = EvonLight(coordinator, "light_1", "Test", "", entry, api)
    light.hass = MagicMock()
    light.async_write_ha_state = MagicMock()
    return light


class TestLightErrorRollback:
    """A failed command must leave no optimistic field behind (CTRL-2)."""

    @pytest.mark.asyncio
    async def test_failed_turn_off_drops_earlier_unconfirmed_brightness(self):
        """turn_on(brightness) is still unconfirmed when a turn_off fails: the entity
        must show the device's brightness, not the stale optimistic value with no
        timestamp (which the 30 s backstop could never clear)."""
        from custom_components.evon.api import EvonApiError

        light = _make_light({"is_on": True, "brightness": 75})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await light.async_turn_on(brightness=26)
        light._api.turn_off_light.side_effect = EvonApiError("boom")

        with pytest.raises(EvonApiError):
            await light.async_turn_off()

        assert light._optimistic_is_on is None
        assert light._optimistic_brightness is None
        assert light._optimistic_state_set_at is None
        assert light.is_on is True
        assert light.brightness == 191  # device-reported 75 %
        light._handle_coordinator_update()
        assert light.brightness == 191

    @pytest.mark.asyncio
    async def test_failed_turn_off_shows_device_state(self):
        """turn_off fails on a light the device reports as on: state reverts to on
        (TQ-CTRL-2 — the optimistic value differs from the device value)."""
        from custom_components.evon.api import EvonApiError

        light = _make_light({"is_on": True, "brightness": 75})
        light._api.turn_off_light.side_effect = EvonApiError("boom")

        with pytest.raises(EvonApiError):
            await light.async_turn_off()

        assert light.is_on is True
        assert light._optimistic_is_on is None
        light.async_write_ha_state.assert_called()

    @pytest.mark.asyncio
    async def test_failed_turn_on_shows_device_state(self):
        """turn_on fails on a light the device reports as off: state reverts to off."""
        from custom_components.evon.api import EvonApiError

        light = _make_light({"is_on": False, "brightness": 0})
        light._api.turn_on_light.side_effect = EvonApiError("boom")

        with pytest.raises(EvonApiError):
            await light.async_turn_on()

        assert light.is_on is False
        assert light._optimistic_is_on is None
        assert light._optimistic_state_set_at is None


class TestLightOptimisticBrightness:
    """Optimistic brightness comparison-clear (light.py _handle_coordinator_update)."""

    @pytest.mark.asyncio
    async def test_report_within_tolerance_clears(self):
        light = _make_light({"is_on": True, "brightness": 20})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await light.async_turn_on(brightness=128)

        light.coordinator.get_entity_data.return_value = {"is_on": True, "brightness": 50}
        light._handle_coordinator_update()

        assert light._optimistic_brightness is None
        assert light._optimistic_state_set_at is None
        assert light.brightness == 128

    @pytest.mark.asyncio
    async def test_intermediate_fade_value_keeps_optimistic_and_suppresses_write(self):
        light = _make_light({"is_on": True, "brightness": 20})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await light.async_turn_on(brightness=128)
        light.async_write_ha_state.reset_mock()

        light.coordinator.get_entity_data.return_value = {"is_on": True, "brightness": 35}
        light._handle_coordinator_update()

        assert light.brightness == 128
        assert light._optimistic_state_set_at is not None
        light.async_write_ha_state.assert_not_called()


class TestNonDimmableAlreadyOn:
    """AGENTS.md TRAP #5: a non-dimmable light that is already on gets no command."""

    @pytest.mark.asyncio
    async def test_turn_on_with_brightness_skips_api_and_recheck(self):
        light = _make_light({"is_on": True, "brightness": 100}, options={"non_dimmable_lights": ["light_1"]})
        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await light.async_turn_on(brightness=40)

        light._api.turn_on_light.assert_not_called()
        light._api.set_light_brightness.assert_not_called()
        mock_schedule.assert_not_called()
        assert light.is_on is True
        assert light.brightness is None  # on/off only
        # The next update confirms the optimistic on.
        light._handle_coordinator_update()
        assert light._optimistic_is_on is None
        assert light._optimistic_state_set_at is None

    @pytest.mark.asyncio
    async def test_turn_on_when_off_sends_switch_on(self):
        light = _make_light({"is_on": False, "brightness": 0}, options={"non_dimmable_lights": ["light_1"]})
        with patch("custom_components.evon.base_entity.async_call_later"):
            await light.async_turn_on(brightness=40)

        light._api.turn_on_light.assert_awaited_once_with("light_1")
        light._api.set_light_brightness.assert_not_called()
