"""Bulk services through the real service handlers: partial failures, skipped entries (TQ-SETUP-1).

Every test calls the registered service via ``hass.services.async_call`` with the
mocked API from conftest, so changes to ``_bulk_api_call`` / ``_bulk_entity_call``
in ``__init__.py`` are exercised directly (an earlier version of this file
re-implemented the loop and asserted against its own copy).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from homeassistant.exceptions import HomeAssistantError
import pytest

from custom_components.evon.const import DOMAIN, ENTITY_TYPE_BLINDS, ENTITY_TYPE_LIGHTS
from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework

CLIMATE_SERVICES = [
    ("all_climate_comfort", "all_climate_comfort"),
    ("all_climate_eco", "all_climate_eco"),
    ("all_climate_away", "all_climate_away"),
]


@pytest.fixture
async def loaded_entry(hass, mock_config_entry_v2, mock_evon_api_class):
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry_v2


def _add_fake_entry(hass, entry_id, *, data=None, unloading=False):
    """Register a second entry's runtime data the way async_setup_entry stores it."""
    api = AsyncMock()
    coordinator = MagicMock()
    coordinator.data = data if data is not None else {}
    coordinator.async_refresh = AsyncMock()
    coordinator.async_request_refresh = AsyncMock()
    coordinator.ws_connected = False
    entry_data = {"api": api, "coordinator": coordinator}
    if unloading:
        entry_data["unloading"] = True
    hass.data[DOMAIN][entry_id] = entry_data
    return api, coordinator


class TestClimateBulkServices:
    """all_climate_* use _bulk_api_call: one controller-wide API call per entry."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "api_method"), CLIMATE_SERVICES)
    async def test_calls_api_once_per_entry(self, hass, loaded_entry, mock_evon_api_class, service, api_method):
        await hass.services.async_call(DOMAIN, service, {}, blocking=True)

        getattr(mock_evon_api_class, api_method).assert_awaited_once_with()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "api_method"), CLIMATE_SERVICES)
    async def test_unloading_entry_is_skipped(self, hass, loaded_entry, mock_evon_api_class, service, api_method):
        other_api, _ = _add_fake_entry(hass, "unloading_entry", unloading=True)

        await hass.services.async_call(DOMAIN, service, {}, blocking=True)

        getattr(mock_evon_api_class, api_method).assert_awaited_once_with()
        getattr(other_api, api_method).assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "api_method"), CLIMATE_SERVICES)
    async def test_failing_entry_does_not_stop_the_next(
        self, hass, loaded_entry, mock_evon_api_class, service, api_method
    ):
        getattr(mock_evon_api_class, api_method).side_effect = Exception("controller unreachable")
        other_api, _ = _add_fake_entry(hass, "second_entry")

        await hass.services.async_call(DOMAIN, service, {}, blocking=True)

        getattr(mock_evon_api_class, api_method).assert_awaited_once_with()
        getattr(other_api, api_method).assert_awaited_once_with()


class TestEntityBulkServices:
    """all_blinds_* / all_lights_off use _bulk_entity_call: one call per device."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("service", "api_method"), [("all_blinds_close", "close_blind"), ("all_blinds_open", "open_blind")]
    )
    async def test_one_failing_device_does_not_stop_the_others(
        self, hass, loaded_entry, mock_evon_api_class, service, api_method
    ):
        async def _fail_first(instance_id):
            if instance_id == "blind_1":
                raise Exception("device unreachable")

        getattr(mock_evon_api_class, api_method).side_effect = _fail_first

        await hass.services.async_call(DOMAIN, service, {}, blocking=True)

        called = [c.args[0] for c in getattr(mock_evon_api_class, api_method).await_args_list]
        assert called == ["blind_1", "blind_group_1"]

    @pytest.mark.asyncio
    async def test_unloading_entry_is_skipped(self, hass, loaded_entry, mock_evon_api_class):
        other_api, _ = _add_fake_entry(
            hass, "unloading_entry", data={ENTITY_TYPE_BLINDS: [{"id": "other_blind"}]}, unloading=True
        )

        await hass.services.async_call(DOMAIN, "all_blinds_close", {}, blocking=True)

        other_api.close_blind.assert_not_awaited()
        assert mock_evon_api_class.close_blind.await_count == 2

    @pytest.mark.asyncio
    async def test_second_entry_is_processed_after_first_fails(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.close_blind.side_effect = Exception("controller unreachable")
        other_api, _ = _add_fake_entry(hass, "second_entry", data={ENTITY_TYPE_BLINDS: [{"id": "other_blind"}]})

        await hass.services.async_call(DOMAIN, "all_blinds_close", {}, blocking=True)

        other_api.close_blind.assert_awaited_once_with("other_blind")

    @pytest.mark.asyncio
    async def test_entities_without_or_with_invalid_id_are_skipped(self, hass, loaded_entry, mock_evon_api_class):
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_BLINDS] = [
            {"name": "no id"},
            {"id": ""},
            {"id": "../etc"},
            {"id": "blind_1"},
        ]

        await hass.services.async_call(DOMAIN, "all_blinds_open", {}, blocking=True)

        mock_evon_api_class.open_blind.assert_awaited_once_with("blind_1")

    @pytest.mark.asyncio
    async def test_all_lights_off_fallback_only_switches_lights_that_are_on(
        self, hass, loaded_entry, mock_evon_api_class
    ):
        mock_evon_api_class.all_lights_off.side_effect = Exception("no Base.ehLight")
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_LIGHTS] = [
            {"id": "light_on", "is_on": True},
            {"id": "light_off", "is_on": False},
        ]

        await hass.services.async_call(DOMAIN, "all_lights_off", {}, blocking=True)

        mock_evon_api_class.turn_off_light.assert_awaited_once_with("light_on")

    @pytest.mark.asyncio
    async def test_all_lights_off_group_command_per_entry(self, hass, loaded_entry, mock_evon_api_class):
        """With a working group command, each entry gets exactly one SwitchAllOff and no per-light loop."""
        other_api, _ = _add_fake_entry(hass, "second_entry", data={ENTITY_TYPE_LIGHTS: [{"id": "x", "is_on": True}]})

        await hass.services.async_call(DOMAIN, "all_lights_off", {}, blocking=True)

        mock_evon_api_class.all_lights_off.assert_awaited_once_with()
        other_api.all_lights_off.assert_awaited_once_with()
        mock_evon_api_class.turn_off_light.assert_not_called()
        other_api.turn_off_light.assert_not_called()


class TestServicesRaiseWhenNothingSucceeded:
    """SETUP-7: a service whose every attempted call failed raises, so automations notice.

    Partial failure keeps the warning and succeeds; nothing to do is not a failure.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "api_method"), CLIMATE_SERVICES)
    async def test_climate_bulk_raises_when_every_entry_fails(
        self, hass, loaded_entry, mock_evon_api_class, service, api_method
    ):
        getattr(mock_evon_api_class, api_method).side_effect = Exception("controller unreachable")
        other_api, _ = _add_fake_entry(hass, "second_entry")
        getattr(other_api, api_method).side_effect = Exception("relay down")

        with pytest.raises(HomeAssistantError, match="relay down|controller unreachable") as exc_info:
            await hass.services.async_call(DOMAIN, service, {}, blocking=True)
        # Translated (I18N-4): the raw error is the {error} placeholder.
        assert exc_info.value.translation_key == "service_failed"
        assert exc_info.value.translation_placeholders["error"] in ("relay down", "controller unreachable")

        # Every entry was still attempted.
        getattr(other_api, api_method).assert_awaited_once_with()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "api_method"), CLIMATE_SERVICES)
    async def test_climate_bulk_partial_failure_succeeds(
        self, hass, loaded_entry, mock_evon_api_class, service, api_method
    ):
        getattr(mock_evon_api_class, api_method).side_effect = Exception("controller unreachable")
        _add_fake_entry(hass, "second_entry")

        await hass.services.async_call(DOMAIN, service, {}, blocking=True)

    @pytest.mark.asyncio
    async def test_blinds_bulk_raises_when_every_device_fails(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.close_blind.side_effect = Exception("controller unreachable")

        with pytest.raises(HomeAssistantError, match="controller unreachable"):
            await hass.services.async_call(DOMAIN, "all_blinds_close", {}, blocking=True)

        assert mock_evon_api_class.close_blind.await_count == 2

    @pytest.mark.asyncio
    async def test_blinds_bulk_without_devices_is_not_a_failure(self, hass, loaded_entry, mock_evon_api_class):
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_BLINDS] = []

        await hass.services.async_call(DOMAIN, "all_blinds_open", {}, blocking=True)

        mock_evon_api_class.open_blind.assert_not_called()

    @pytest.mark.asyncio
    async def test_all_lights_off_raises_when_group_and_fallback_fail(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.all_lights_off.side_effect = Exception("no Base.ehLight")
        mock_evon_api_class.turn_off_light.side_effect = Exception("controller unreachable")
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_LIGHTS] = [{"id": "light_on", "is_on": True}]

        with pytest.raises(HomeAssistantError, match="controller unreachable"):
            await hass.services.async_call(DOMAIN, "all_lights_off", {}, blocking=True)

    @pytest.mark.asyncio
    async def test_all_lights_off_raises_when_group_fails_and_nothing_to_fall_back_to(
        self, hass, loaded_entry, mock_evon_api_class
    ):
        """The group command was the only attempted call; it failed, so the service failed."""
        mock_evon_api_class.all_lights_off.side_effect = Exception("controller unreachable")
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_LIGHTS] = [{"id": "light_off", "is_on": False}]

        with pytest.raises(HomeAssistantError, match="controller unreachable"):
            await hass.services.async_call(DOMAIN, "all_lights_off", {}, blocking=True)

    @pytest.mark.asyncio
    async def test_all_lights_off_fallback_success_is_not_a_failure(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.all_lights_off.side_effect = Exception("no Base.ehLight")
        coordinator = hass.data[DOMAIN][loaded_entry.entry_id]["coordinator"]
        coordinator.data[ENTITY_TYPE_LIGHTS] = [{"id": "light_on", "is_on": True}]

        await hass.services.async_call(DOMAIN, "all_lights_off", {}, blocking=True)

        mock_evon_api_class.turn_off_light.assert_awaited_once_with("light_on")

    @pytest.mark.asyncio
    async def test_set_home_state_raises_when_every_entry_fails(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.activate_home_state.side_effect = Exception("controller unreachable")

        with pytest.raises(HomeAssistantError, match="controller unreachable"):
            await hass.services.async_call(DOMAIN, "set_home_state", {"state": "night"}, blocking=True)

    @pytest.mark.asyncio
    async def test_set_home_state_partial_failure_succeeds(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.activate_home_state.side_effect = Exception("controller unreachable")
        other_api, _ = _add_fake_entry(hass, "second_entry")

        await hass.services.async_call(DOMAIN, "set_home_state", {"state": "night"}, blocking=True)

        other_api.activate_home_state.assert_awaited_once_with("HomeStateNight")

    @pytest.mark.asyncio
    async def test_set_season_mode_raises_when_every_entry_fails(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.set_season_mode.side_effect = Exception("controller unreachable")

        with pytest.raises(HomeAssistantError, match="controller unreachable"):
            await hass.services.async_call(DOMAIN, "set_season_mode", {"mode": "cooling"}, blocking=True)

    @pytest.mark.asyncio
    async def test_set_season_mode_partial_failure_succeeds(self, hass, loaded_entry, mock_evon_api_class):
        mock_evon_api_class.set_season_mode.side_effect = Exception("controller unreachable")
        other_api, _ = _add_fake_entry(hass, "second_entry")

        await hass.services.async_call(DOMAIN, "set_season_mode", {"mode": "heating"}, blocking=True)

        other_api.set_season_mode.assert_awaited_once_with(False)
