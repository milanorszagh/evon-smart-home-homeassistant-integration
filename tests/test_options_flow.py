"""Tests for _async_update_listener in __init__.py."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from tests.conftest import requires_ha_test_framework


@requires_ha_test_framework
class TestAsyncUpdateListener:
    """Integration tests for the options update listener."""

    @pytest.mark.asyncio
    async def test_options_change_triggers_reload(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that changing options triggers an integration reload."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Verify the integration is loaded
        assert mock_config_entry_v2.entry_id in hass.data["evon"]

        # Trigger an options update (simulates user changing options in UI)
        # The update listener should call async_reload
        with patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock) as mock_reload:
            hass.config_entries.async_update_entry(
                mock_config_entry_v2,
                options={**mock_config_entry_v2.options, "scan_interval": 60},
            )
            await hass.async_block_till_done()

            # The listener should have triggered a reload
            mock_reload.assert_called_once_with(mock_config_entry_v2.entry_id)

    @pytest.mark.asyncio
    async def test_debug_logging_applied_on_options_change(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that debug logging settings are applied immediately on options change."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        with (
            patch("custom_components.evon._apply_debug_logging") as mock_apply_debug,
            patch.object(hass.config_entries, "async_reload", new_callable=AsyncMock),
        ):
            hass.config_entries.async_update_entry(
                mock_config_entry_v2,
                options={**mock_config_entry_v2.options, "debug_api": True},
            )
            await hass.async_block_till_done()

            # Debug logging should be applied before reload
            mock_apply_debug.assert_called_once()


@requires_ha_test_framework
class TestSyncAreasOnExistingDevices:
    """SETUP-9: enabling "Sync areas" after setup must assign rooms to existing devices.

    HA applies a device's suggested_area only when the device is first created.
    """

    @pytest.mark.asyncio
    async def test_enabling_sync_areas_assigns_room_to_existing_devices(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        from homeassistant.helpers import area_registry as ar, device_registry as dr

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        dev_reg = dr.async_get(hass)
        entry_id = mock_config_entry_v2.entry_id
        light = dev_reg.async_get_device_by_identifier(("evon", "light_1"), entry_id)
        blind = dev_reg.async_get_device_by_identifier(("evon", "blind_1"), entry_id)
        assert light.area_id is None
        # The user placed the blind in an area of their own choice: never override it
        own_area = ar.async_get(hass).async_get_or_create("My Own Area")
        dev_reg.async_update_device(blind.id, area_id=own_area.id)

        hass.config_entries.async_update_entry(
            mock_config_entry_v2, options={**mock_config_entry_v2.options, "sync_areas": True}
        )
        await hass.async_block_till_done()

        coordinator = hass.data["evon"][entry_id]["coordinator"]
        room = next(x for x in coordinator.data["lights"] if x["id"] == "light_1")["room_name"]
        assert room  # the mock controller puts light_1 in a room
        light = dev_reg.async_get(light.id)
        assert light.area_id is not None
        assert ar.async_get(hass).async_get_area(light.area_id).name == room
        assert dev_reg.async_get(blind.id).area_id == own_area.id
