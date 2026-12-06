"""Tests for Evon Smart Home services."""

from __future__ import annotations

import pytest

from custom_components.evon.const import (
    HOME_STATE_MAP,
    SERVICE_ALL_BLINDS_CLOSE,
    SERVICE_ALL_BLINDS_OPEN,
    SERVICE_ALL_LIGHTS_OFF,
    SERVICE_RECONNECT_WEBSOCKET,
    SERVICE_REFRESH,
    SERVICE_SET_HOME_STATE,
    SERVICE_SET_SEASON_MODE,
)
from tests.conftest import requires_ha_test_framework


class TestServiceConstants:
    """Test service constants against production values."""

    def test_service_names(self):
        """Test service name constants have expected values."""
        assert SERVICE_REFRESH == "refresh"
        assert SERVICE_RECONNECT_WEBSOCKET == "reconnect_websocket"
        assert SERVICE_SET_HOME_STATE == "set_home_state"
        assert SERVICE_SET_SEASON_MODE == "set_season_mode"
        assert SERVICE_ALL_LIGHTS_OFF == "all_lights_off"
        assert SERVICE_ALL_BLINDS_CLOSE == "all_blinds_close"
        assert SERVICE_ALL_BLINDS_OPEN == "all_blinds_open"

    def test_home_state_map(self):
        """Test home state mapping."""
        assert HOME_STATE_MAP == {
            "at_home": "HomeStateAtHome",
            "night": "HomeStateNight",
            "work": "HomeStateWork",
            "holiday": "HomeStateHoliday",
        }

    def test_home_state_map_keys(self):
        """Test all expected home state keys exist."""
        expected_keys = {"at_home", "night", "work", "holiday"}
        assert set(HOME_STATE_MAP.keys()) == expected_keys

    def test_home_state_map_values(self):
        """Test home state values match Evon instance IDs."""
        for key, value in HOME_STATE_MAP.items():
            assert value.startswith("HomeState")
            assert key.replace("_", "").lower() in value.lower()


@requires_ha_test_framework
class TestServiceIntegration:
    """Integration tests for Evon services."""

    @pytest.mark.asyncio
    async def test_refresh_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the refresh service calls coordinator refresh."""
        from unittest.mock import AsyncMock, patch

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]

        with patch.object(coordinator, "async_refresh", new_callable=AsyncMock) as mock_refresh:
            await hass.services.async_call(
                "evon",
                "refresh",
                {},
                blocking=True,
            )

            assert mock_refresh.call_count >= 1

    @pytest.mark.asyncio
    async def test_set_home_state_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the set_home_state service."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Call set_home_state service
        await hass.services.async_call(
            "evon",
            "set_home_state",
            {"state": "night"},
            blocking=True,
        )

        # Verify the API was called with the correct Evon instance ID
        mock_evon_api_class.activate_home_state.assert_called_with("HomeStateNight")

    @pytest.mark.asyncio
    async def test_set_home_state_at_home(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test setting home state to at_home."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "evon",
            "set_home_state",
            {"state": "at_home"},
            blocking=True,
        )

        mock_evon_api_class.activate_home_state.assert_called_with("HomeStateAtHome")

    @pytest.mark.asyncio
    async def test_set_home_state_work(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test setting home state to work."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "evon",
            "set_home_state",
            {"state": "work"},
            blocking=True,
        )

        mock_evon_api_class.activate_home_state.assert_called_with("HomeStateWork")

    @pytest.mark.asyncio
    async def test_set_home_state_holiday(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test setting home state to holiday."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "evon",
            "set_home_state",
            {"state": "holiday"},
            blocking=True,
        )

        mock_evon_api_class.activate_home_state.assert_called_with("HomeStateHoliday")

    @pytest.mark.asyncio
    async def test_set_season_mode_cooling(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test setting season mode to cooling."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "evon",
            "set_season_mode",
            {"mode": "cooling"},
            blocking=True,
        )

        # cooling mode = True (is_cooling = True)
        mock_evon_api_class.set_season_mode.assert_called_with(True)

    @pytest.mark.asyncio
    async def test_set_season_mode_heating(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test setting season mode to heating."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            "evon",
            "set_season_mode",
            {"mode": "heating"},
            blocking=True,
        )

        # heating mode = False (is_cooling = False)
        mock_evon_api_class.set_season_mode.assert_called_with(False)

    @pytest.mark.asyncio
    async def test_all_lights_off_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the all_lights_off service turns off lights that are on."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Reset call count from setup
        mock_evon_api_class.turn_off_light.reset_mock()

        await hass.services.async_call(
            "evon",
            "all_lights_off",
            {},
            blocking=True,
        )

        # One controller group command (Base.ehLight.SwitchAllOff), no per-light calls
        mock_evon_api_class.all_lights_off.assert_awaited_once()
        mock_evon_api_class.turn_off_light.assert_not_called()

    @pytest.mark.asyncio
    async def test_all_lights_off_falls_back_to_per_light_calls(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """If the group command fails (no Base.ehLight on this controller, HTTP 404, ...)
        the service switches off the lights that are on one by one, as before."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        mock_evon_api_class.turn_off_light.reset_mock()
        mock_evon_api_class.all_lights_off.side_effect = Exception("404 Not Found")

        await hass.services.async_call("evon", "all_lights_off", {}, blocking=True)

        # Mock data has light_1, light_group_1, rgbw_light_1 with is_on=True
        assert mock_evon_api_class.turn_off_light.call_count == 3
        mock_evon_api_class.turn_off_light.assert_any_call("light_1")
        mock_evon_api_class.turn_off_light.assert_any_call("light_group_1")
        mock_evon_api_class.turn_off_light.assert_any_call("rgbw_light_1")

    @pytest.mark.asyncio
    async def test_all_blinds_close_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the all_blinds_close service closes all blinds."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Reset call count from setup
        mock_evon_api_class.close_blind.reset_mock()

        await hass.services.async_call(
            "evon",
            "all_blinds_close",
            {},
            blocking=True,
        )

        # Service iterates through all blinds and closes them
        # Mock data has blind_1 and blind_group_1
        assert mock_evon_api_class.close_blind.call_count == 2
        mock_evon_api_class.close_blind.assert_any_call("blind_1")
        mock_evon_api_class.close_blind.assert_any_call("blind_group_1")

    @pytest.mark.asyncio
    async def test_all_blinds_open_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the all_blinds_open service opens all blinds."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Reset call count from setup
        mock_evon_api_class.open_blind.reset_mock()

        await hass.services.async_call(
            "evon",
            "all_blinds_open",
            {},
            blocking=True,
        )

        # Service iterates through all blinds and opens them
        # Mock data has blind_1 and blind_group_1
        assert mock_evon_api_class.open_blind.call_count == 2
        mock_evon_api_class.open_blind.assert_any_call("blind_1")
        mock_evon_api_class.open_blind.assert_any_call("blind_group_1")

    @pytest.mark.asyncio
    async def test_reconnect_websocket_service(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test the reconnect_websocket service with http_only=True skips WS reconnect."""
        from unittest.mock import AsyncMock, patch

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]

        with patch.object(coordinator, "async_shutdown_websocket", new_callable=AsyncMock) as mock_shutdown:
            # Call reconnect service - should not raise
            await hass.services.async_call(
                "evon",
                "reconnect_websocket",
                {},
                blocking=True,
            )

            # Since test config has http_only=True, use_websocket is False,
            # so async_shutdown_websocket should NOT be called
            mock_shutdown.assert_not_called()

    @pytest.mark.asyncio
    async def test_services_registered_after_setup(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that all Evon services are registered after setup."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        expected_services = [
            SERVICE_REFRESH,
            SERVICE_RECONNECT_WEBSOCKET,
            SERVICE_SET_HOME_STATE,
            SERVICE_SET_SEASON_MODE,
            SERVICE_ALL_LIGHTS_OFF,
            SERVICE_ALL_BLINDS_CLOSE,
            SERVICE_ALL_BLINDS_OPEN,
            "all_climate_comfort",
            "all_climate_eco",
            "all_climate_away",
        ]
        for service_name in expected_services:
            assert hass.services.has_service("evon", service_name), f"Service evon.{service_name} not registered"

    @pytest.mark.asyncio
    async def test_services_unregistered_after_last_unload(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Test that services are unregistered when the last entry is unloaded."""
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Verify services exist before unload
        assert hass.services.has_service("evon", SERVICE_REFRESH)

        # Unload the entry
        await hass.config_entries.async_unload(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        # Services should be removed after last entry unloaded
        assert not hass.services.has_service("evon", SERVICE_REFRESH)
        assert not hass.services.has_service("evon", SERVICE_SET_HOME_STATE)

    @pytest.mark.asyncio
    async def test_failed_platform_unload_does_not_leave_zombie(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """If platform unload fails, the entry must not be left half-torn-down.

        Regression: the API/WS were shut down (credentials blanked) and
        unloading=True was set BEFORE async_unload_platforms. A failed unload
        then left a zombie entry: dead WS, wiped credentials, unloading flag
        stuck True so all services skip it permanently. Teardown must only
        happen after a successful platform unload.
        """
        from unittest.mock import AsyncMock, patch

        from homeassistant.exceptions import ConfigEntryError

        from custom_components.evon import async_unload_entry

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        entry_data = hass.data["evon"][mock_config_entry_v2.entry_id]

        with (
            patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)),
            pytest.raises(ConfigEntryError),
        ):
            await async_unload_entry(hass, mock_config_entry_v2)

        # Entry must still be present and usable.
        assert mock_config_entry_v2.entry_id in hass.data["evon"]
        # API/WS must NOT have been torn down (credentials intact for continued use).
        mock_evon_api_class.close.assert_not_called()
        # unloading flag must be reset so services don't skip the entry forever.
        assert entry_data.get("unloading") is False

    async def test_platform_unload_exception_does_not_leave_zombie(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """An exception other than ConfigEntryError from a platform unload must also roll back.

        The entry stays loaded, so the unloading flag must be reset and the API kept.
        """
        from unittest.mock import AsyncMock, patch

        from homeassistant.exceptions import HomeAssistantError

        from custom_components.evon import async_unload_entry

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        entry_data = hass.data["evon"][mock_config_entry_v2.entry_id]

        with (
            patch.object(
                hass.config_entries,
                "async_unload_platforms_or_raise",
                AsyncMock(side_effect=HomeAssistantError("boom")),
            ),
            pytest.raises(HomeAssistantError),
        ):
            await async_unload_entry(hass, mock_config_entry_v2)

        assert mock_config_entry_v2.entry_id in hass.data["evon"]
        mock_evon_api_class.close.assert_not_called()
        assert entry_data.get("unloading") is False

    @pytest.mark.asyncio
    async def test_setup_bad_credentials_triggers_reauth(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Setup-time auth failure must raise ConfigEntryAuthFailed (start reauth).

        Regression: test_connection() re-raises EvonAuthError which propagated
        as a generic setup error, so a password change while HA was down left a
        dead entry with no reauth prompt.
        """
        from unittest.mock import AsyncMock

        from homeassistant.exceptions import ConfigEntryAuthFailed

        from custom_components.evon import async_setup_entry
        from custom_components.evon.api import EvonAuthError

        mock_config_entry_v2.add_to_hass(hass)
        mock_evon_api_class.test_connection = AsyncMock(side_effect=EvonAuthError("Login failed: Invalid credentials"))

        with pytest.raises(ConfigEntryAuthFailed):
            await async_setup_entry(hass, mock_config_entry_v2)

    @pytest.mark.asyncio
    async def test_setup_rate_limit_is_retryable_not_reauth(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """A transient login rate-limit at setup must be retryable, not reauth.

        EvonRateLimitError (a subclass of EvonAuthError) must map to
        ConfigEntryNotReady so HA retries, rather than prompting the user to
        re-enter credentials that are actually fine.
        """
        from unittest.mock import AsyncMock

        from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

        from custom_components.evon import async_setup_entry
        from custom_components.evon.api import EvonRateLimitError

        mock_config_entry_v2.add_to_hass(hass)
        mock_evon_api_class.test_connection = AsyncMock(
            side_effect=EvonRateLimitError("Login rate limited: retry in 30s")
        )

        with pytest.raises(ConfigEntryNotReady):
            await async_setup_entry(hass, mock_config_entry_v2)
        # Must NOT be treated as an auth failure (ConfigEntryNotReady is a sibling,
        # not a subclass, of ConfigEntryAuthFailed).
        assert not issubclass(ConfigEntryNotReady, ConfigEntryAuthFailed)


@requires_ha_test_framework
class TestBulkServiceIdValidation:
    """Bulk services must apply the same instance-id validation as the API layer.

    The charset pattern alone admits dot-only ids ('..'), which form a path
    traversal segment at the HTTP layer. The API's _validate_instance_id
    rejects them; the bulk pre-check must agree with it instead of relying on
    the downstream layer to throw.
    """

    @pytest.mark.asyncio
    async def test_dot_only_id_skipped_in_bulk_call(self, hass, mock_config_entry_v2, mock_evon_api_class):
        from custom_components.evon.const import ENTITY_TYPE_LIGHTS

        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()

        coordinator = hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]

        # Inject a malicious/corrupt entity alongside the legit ones.
        coordinator.data[ENTITY_TYPE_LIGHTS].append({"id": "..", "name": "Evil", "is_on": True})

        mock_evon_api_class.turn_off_light.reset_mock()
        # Force the per-light path (the group command would skip the loop entirely)
        mock_evon_api_class.all_lights_off.side_effect = Exception("no group command")
        await hass.services.async_call("evon", "all_lights_off", {}, blocking=True)

        called_ids = [c.args[0] for c in mock_evon_api_class.turn_off_light.call_args_list]
        assert ".." not in called_ids
        # Legit lights were still processed (the filter didn't nuke everything).
        assert called_ids, "expected at least one legitimate light to be turned off"


@requires_ha_test_framework
class TestSetupRollback:
    """A failure late in async_setup_entry must not leave a half-set-up entry behind (SETUP-1)."""

    @pytest.fixture
    def ws_client(self):
        from unittest.mock import AsyncMock, MagicMock, patch

        client = MagicMock()
        client.start = AsyncMock()
        client.stop = AsyncMock()
        client.subscribe_instances = AsyncMock()
        client.is_connected = False
        with patch("custom_components.evon.ws_client.EvonWsClient", return_value=client):
            yield client

    @pytest.mark.asyncio
    @pytest.mark.parametrize("failing_step", ["recordings_dir", "stale_cleanup"])
    async def test_late_setup_failure_rolls_back(
        self, hass, mock_config_entry_v2, mock_evon_api_class, ws_client, failing_step
    ):
        from contextlib import ExitStack
        from unittest.mock import AsyncMock, patch

        from homeassistant.config_entries import ConfigEntryState
        from pytest_homeassistant.common import MockConfigEntry

        options = dict(mock_config_entry_v2.options)
        options["http_only"] = False  # the WebSocket is started before the failing step
        entry = MockConfigEntry(
            domain="evon",
            title=mock_config_entry_v2.title,
            data=dict(mock_config_entry_v2.data),
            options=options,
            entry_id=mock_config_entry_v2.entry_id,
        )
        entry.add_to_hass(hass)

        with ExitStack() as stack:
            if failing_step == "recordings_dir":
                stack.enter_context(
                    patch(
                        "custom_components.evon.recordings.prepare_recordings_dir",
                        side_effect=OSError("read-only file system"),
                    )
                )
            else:
                stack.enter_context(
                    patch(
                        "custom_components.evon._async_cleanup_stale_entities",
                        AsyncMock(side_effect=RuntimeError("registry error")),
                    )
                )
            assert not await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()

        assert entry.state is ConfigEntryState.SETUP_ERROR
        # The WebSocket that was started must have been stopped again ...
        ws_client.start.assert_awaited_once()
        ws_client.stop.assert_awaited()
        # ... and the services must not see a dead entry.
        assert entry.entry_id not in hass.data.get("evon", {})
        assert not hass.services.has_service("evon", SERVICE_REFRESH)
        # Platforms forwarded before the failure must not keep entities.
        for entity_id in hass.states.async_entity_ids("light"):
            state = hass.states.get(entity_id)
            assert state.state == "unavailable", entity_id
            assert state.attributes.get("restored") is True, entity_id


# Services whose result the WebSocket pushes (lights/blinds/climates/home states).
WS_PUSHED_SERVICES = [
    ("set_home_state", {"state": "night"}),
    ("all_lights_off", {}),
    ("all_blinds_close", {}),
    ("all_blinds_open", {}),
    ("all_climate_comfort", {}),
    ("all_climate_eco", {}),
    ("all_climate_away", {}),
]


@requires_ha_test_framework
class TestServiceRefreshAfterCommand:
    """SETUP-8: no forced full poll after a command while the WebSocket delivers the result.

    One safety-net poll saturates the controller for ~5 s (AGENTS.md Note #7) and
    queues behind the command it is meant to confirm (Note #6).
    """

    @pytest.fixture
    async def coordinator(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return hass.data["evon"][mock_config_entry_v2.entry_id]["coordinator"]

    @staticmethod
    def _patch_ws(coordinator, connected):
        from unittest.mock import PropertyMock, patch

        return patch.object(type(coordinator), "ws_connected", new_callable=PropertyMock, return_value=connected)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "data"), WS_PUSHED_SERVICES, ids=[s for s, _ in WS_PUSHED_SERVICES])
    async def test_no_forced_poll_while_ws_connected(self, hass, coordinator, service, data):
        from unittest.mock import AsyncMock, patch

        with self._patch_ws(coordinator, True), patch.object(coordinator, "async_refresh", AsyncMock()) as refresh:
            await hass.services.async_call("evon", service, data, blocking=True)

        refresh.assert_not_awaited()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("service", "data"), WS_PUSHED_SERVICES, ids=[s for s, _ in WS_PUSHED_SERVICES])
    async def test_forced_poll_without_ws(self, hass, coordinator, service, data):
        """HTTP-only mode (or WS down): the poll is the only way to see the result."""
        from unittest.mock import AsyncMock, patch

        with self._patch_ws(coordinator, False), patch.object(coordinator, "async_refresh", AsyncMock()) as refresh:
            await hass.services.async_call("evon", service, data, blocking=True)

        refresh.assert_awaited()

    @pytest.mark.asyncio
    async def test_season_mode_still_polls_with_ws(self, hass, coordinator):
        """The global season flag (Base.ehThermostat.IsCool) is poll-only, so keep the refresh."""
        from unittest.mock import AsyncMock, patch

        with self._patch_ws(coordinator, True), patch.object(coordinator, "async_refresh", AsyncMock()) as refresh:
            await hass.services.async_call("evon", "set_season_mode", {"mode": "cooling"}, blocking=True)

        refresh.assert_awaited_once()


def _ws_entry(entry_id="ws_entry", host=None):
    """A config entry with the WebSocket enabled (the client itself is mocked)."""
    from pytest_homeassistant.common import MockConfigEntry

    from tests.conftest import TEST_HOST, TEST_PASSWORD, TEST_USERNAME

    return MockConfigEntry(
        domain="evon",
        title=f"Evon ({host or TEST_HOST})",
        data={
            "connection_type": "local",
            "host": host or TEST_HOST,
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
        options={"scan_interval": 30, "sync_areas": False, "non_dimmable_lights": [], "http_only": False},
        entry_id=entry_id,
    )


@pytest.fixture
def mocked_ws_client():
    from unittest.mock import AsyncMock, MagicMock, patch

    client = MagicMock()
    client.start = AsyncMock()
    client.stop = AsyncMock()
    client.subscribe_instances = AsyncMock()
    client.is_connected = False
    with patch("custom_components.evon.ws_client.EvonWsClient", return_value=client) as cls:
        client.cls = cls
        yield client


@requires_ha_test_framework
class TestReconnectWebsocketService:
    """Service-level smoke test with the WebSocket enabled (audit gap 7).

    What the new client subscribes to is the coordinator's concern (COORD-1).
    """

    @pytest.mark.asyncio
    async def test_reconnect_restarts_the_client(self, hass, mock_evon_api_class, mocked_ws_client):
        from tests.conftest import TEST_HOST

        entry = _ws_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert mocked_ws_client.start.await_count == 1
        assert mocked_ws_client.cls.call_count == 1

        await hass.services.async_call("evon", "reconnect_websocket", {}, blocking=True)

        mocked_ws_client.stop.assert_awaited_once()
        assert mocked_ws_client.start.await_count == 2
        # A fresh client for the same local controller
        assert mocked_ws_client.cls.call_count == 2
        kwargs = mocked_ws_client.cls.call_args.kwargs
        assert kwargs["host"] == TEST_HOST
        assert kwargs["is_remote"] is False

    @pytest.mark.asyncio
    async def test_reconnect_failure_is_logged_not_raised(self, hass, mock_evon_api_class, mocked_ws_client, caplog):
        entry = _ws_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        mocked_ws_client.start.side_effect = RuntimeError("login refused")

        await hass.services.async_call("evon", "reconnect_websocket", {}, blocking=True)

        assert "Failed to reconnect WebSocket" in caplog.text


@requires_ha_test_framework
class TestSecondConfigEntry:
    """Two entries: services registered once, removed only with the last entry (audit gap 10)."""

    @pytest.mark.asyncio
    async def test_services_survive_until_last_entry_unloads(self, hass, mock_config_entry_v2, mock_evon_api_class):
        from pytest_homeassistant.common import MockConfigEntry

        from custom_components.evon.const import DOMAIN

        second = MockConfigEntry(
            domain=DOMAIN,
            title="Evon (second)",
            data={**mock_config_entry_v2.data, "host": "http://192.168.1.101"},
            options=dict(mock_config_entry_v2.options),
            entry_id="second_entry",
        )
        mock_config_entry_v2.add_to_hass(hass)
        second.add_to_hass(hass)
        from homeassistant.config_entries import ConfigEntryState

        # Setting up the integration sets up every entry of the domain
        assert await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        assert second.state is ConfigEntryState.LOADED
        assert set(hass.data[DOMAIN]) >= {mock_config_entry_v2.entry_id, second.entry_id}

        # A service acts on every loaded entry
        await hass.services.async_call(DOMAIN, "all_climate_eco", {}, blocking=True)
        assert mock_evon_api_class.all_climate_eco.await_count == 2

        await hass.config_entries.async_unload(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        assert hass.services.has_service(DOMAIN, SERVICE_REFRESH)
        assert mock_config_entry_v2.entry_id not in hass.data[DOMAIN]

        await hass.services.async_call(DOMAIN, "all_climate_eco", {}, blocking=True)
        assert mock_evon_api_class.all_climate_eco.await_count == 3

        await hass.config_entries.async_unload(second.entry_id)
        await hass.async_block_till_done()
        assert not hass.services.has_service(DOMAIN, SERVICE_REFRESH)


@requires_ha_test_framework
class TestAdminOnlyServices:
    """evon.refresh and evon.reconnect_websocket force a full poll / WS re-login (SETUP-15).

    Calling them in a loop keeps the controller saturated, so only admins may call them.
    The device services stay available to every user (they match the device control
    those users already have).
    """

    @pytest.fixture
    async def loaded_entry(self, hass, mock_config_entry_v2, mock_evon_api_class):
        mock_config_entry_v2.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
        await hass.async_block_till_done()
        return mock_config_entry_v2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("service", [SERVICE_REFRESH, SERVICE_RECONNECT_WEBSOCKET])
    async def test_non_admin_is_refused(self, hass, loaded_entry, hass_read_only_user, service):
        from unittest.mock import AsyncMock, patch

        from homeassistant.core import Context
        from homeassistant.exceptions import Unauthorized

        coordinator = hass.data["evon"][loaded_entry.entry_id]["coordinator"]
        with (
            patch.object(coordinator, "async_refresh", new_callable=AsyncMock) as mock_refresh,
            pytest.raises(Unauthorized),
        ):
            await hass.services.async_call(
                "evon", service, {}, blocking=True, context=Context(user_id=hass_read_only_user.id)
            )
        mock_refresh.assert_not_called()

    @pytest.mark.asyncio
    async def test_admin_may_refresh(self, hass, loaded_entry, hass_admin_user):
        from unittest.mock import AsyncMock, patch

        from homeassistant.core import Context

        coordinator = hass.data["evon"][loaded_entry.entry_id]["coordinator"]
        with patch.object(coordinator, "async_refresh", new_callable=AsyncMock) as mock_refresh:
            await hass.services.async_call(
                "evon", SERVICE_REFRESH, {}, blocking=True, context=Context(user_id=hass_admin_user.id)
            )
        mock_refresh.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_admin_may_reconnect_websocket(self, hass, loaded_entry, hass_admin_user):
        from homeassistant.core import Context

        # http_only entry: the handler runs and skips the reconnect without error.
        await hass.services.async_call(
            "evon", SERVICE_RECONNECT_WEBSOCKET, {}, blocking=True, context=Context(user_id=hass_admin_user.id)
        )

    @pytest.mark.asyncio
    async def test_device_services_stay_open_to_non_admins(
        self, hass, loaded_entry, mock_evon_api_class, hass_read_only_user
    ):
        from homeassistant.core import Context

        await hass.services.async_call(
            "evon", "all_climate_eco", {}, blocking=True, context=Context(user_id=hass_read_only_user.id)
        )
        mock_evon_api_class.all_climate_eco.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_admin_services_removed_on_unload(self, hass, loaded_entry):
        await hass.config_entries.async_unload(loaded_entry.entry_id)
        await hass.async_block_till_done()

        assert not hass.services.has_service("evon", SERVICE_REFRESH)
        assert not hass.services.has_service("evon", SERVICE_RECONNECT_WEBSOCKET)
