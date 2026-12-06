"""Service calls with invalid parameters are rejected by the service schema (SETUP-7)."""

from __future__ import annotations

import pytest
import voluptuous as vol

from tests.conftest import requires_ha_test_framework


@requires_ha_test_framework
class TestServiceInvalidParamsIntegration:
    """Invalid input must fail the call (so automations see it), not succeed silently."""

    @pytest.fixture
    async def loaded_entry(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return mock_config_entry_v2

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "data",
        [{"state": "nonexistent_state"}, {"state": ""}, {"state": "Night"}, {"state": []}, {}],
        ids=["unknown", "empty", "wrong_case", "unhashable", "missing"],
    )
    async def test_set_home_state_rejects_invalid_state(self, hass, loaded_entry, mock_evon_api_class, data):
        with pytest.raises(vol.Invalid):
            await hass.services.async_call("evon", "set_home_state", data, blocking=True)

        mock_evon_api_class.activate_home_state.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "data",
        [{"mode": "auto"}, {"mode": "cool"}, {"mode": None}, {"mode": ["cooling"]}, {}],
        ids=["unknown", "abbreviation", "none", "unhashable", "missing"],
    )
    async def test_set_season_mode_rejects_invalid_mode(self, hass, loaded_entry, mock_evon_api_class, data):
        with pytest.raises(vol.Invalid):
            await hass.services.async_call("evon", "set_season_mode", data, blocking=True)

        mock_evon_api_class.set_season_mode.assert_not_called()

    @pytest.mark.asyncio
    async def test_valid_values_still_accepted(self, hass, loaded_entry, mock_evon_api_class):
        await hass.services.async_call("evon", "set_home_state", {"state": "holiday"}, blocking=True)
        await hass.services.async_call("evon", "set_season_mode", {"mode": "cooling"}, blocking=True)

        mock_evon_api_class.activate_home_state.assert_awaited_once_with("HomeStateHoliday")
        mock_evon_api_class.set_season_mode.assert_awaited_once_with(True)
