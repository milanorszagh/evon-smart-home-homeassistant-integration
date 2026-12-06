"""Integration tests for Evon config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import (
    TEST_HOST,
    TEST_PASSWORD,
    TEST_USERNAME,
    requires_ha_test_framework,
)

pytestmark = requires_ha_test_framework


@pytest.fixture
def no_websocket():
    """Stop the integration setup that follows a finished flow from opening a WebSocket.

    Entries created by a flow carry no options, so `http_only` cannot be set there.
    """
    ws_client = MagicMock()
    ws_client.start = AsyncMock()
    ws_client.stop = AsyncMock()
    ws_client.subscribe_instances = AsyncMock()
    ws_client.is_connected = False
    with patch("custom_components.evon.ws_client.EvonWsClient", return_value=ws_client):
        yield ws_client


@pytest.mark.asyncio
async def test_config_flow_user_success(hass, mock_evon_api_class, no_websocket):
    """Test successful config flow from user step."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    # Step 1: Select connection type
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})

    assert result["type"] == "form"
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    assert result["type"] == "form"
    assert result["step_id"] == "local"

    # Step 2: Enter credentials
    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(return_value=True)
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": "192.168.1.100",
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "create_entry"
    assert result["title"] == "Evon (http://192.168.1.100)"
    assert result["data"]["host"] == "http://192.168.1.100"
    assert result["data"]["username"] == TEST_USERNAME
    assert result["data"]["password"] == TEST_PASSWORD
    assert result["data"]["connection_type"] == CONNECTION_TYPE_LOCAL


@pytest.mark.asyncio
async def test_config_flow_remote_success(hass):
    """Test successful config flow with remote connection."""
    from custom_components.evon.const import CONNECTION_TYPE_REMOTE, DOMAIN

    # Step 1: Select connection type
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_REMOTE},
    )

    assert result["type"] == "form"
    assert result["step_id"] == "remote"

    # Step 2: Enter remote credentials
    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(return_value=True)
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "engine_id": "123456",
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "create_entry"
    assert result["title"] == "Evon (Remote: 123456)"
    assert result["data"]["engine_id"] == "123456"
    assert result["data"]["username"] == TEST_USERNAME
    assert result["data"]["password"] == TEST_PASSWORD
    assert result["data"]["connection_type"] == CONNECTION_TYPE_REMOTE


@pytest.mark.asyncio
async def test_config_flow_host_normalization(hass, mock_evon_api_class, no_websocket):
    """Test that host URL is normalized correctly."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(return_value=True)
        mock_api_class.return_value = mock_api

        # Test with trailing slash
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"connection_type": CONNECTION_TYPE_LOCAL},
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": "http://192.168.1.200/",
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "create_entry"
    # Trailing slash should be stripped
    assert result["data"]["host"] == "http://192.168.1.200"


@pytest.mark.asyncio
async def test_config_flow_cannot_connect(hass):
    """Test config flow handles connection error."""
    from custom_components.evon.api import EvonApiError
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(side_effect=EvonApiError("Connection failed"))
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": TEST_HOST,
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_config_flow_invalid_auth(hass):
    """Test config flow handles authentication error."""
    from custom_components.evon.api import EvonAuthError
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(side_effect=EvonAuthError("Invalid credentials"))
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": TEST_HOST,
                "username": TEST_USERNAME,
                "password": "wrongpassword",
            },
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
async def test_config_flow_unknown_error(hass):
    """Test config flow handles unknown errors."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(side_effect=Exception("Unexpected error"))
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": TEST_HOST,
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "unknown"}


@pytest.mark.asyncio
async def test_config_flow_test_connection_false(hass):
    """Test config flow handles test_connection returning False."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(return_value=False)
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": TEST_HOST,
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
            },
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_config_flow_already_configured(hass):
    """Test config flow aborts when already configured."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    # Create existing entry
    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": "http://192.168.1.100",
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
        unique_id="local_http://192.168.1.100",
    )
    existing_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(return_value=True)
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": "192.168.1.100",  # Same host, should be normalized and match
                "username": "newuser",
                "password": "newpass",
            },
        )

    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


@pytest.mark.asyncio
@pytest.mark.parametrize("new_host", ["evon.local", "HTTP://EVON.LOCAL:80/", "http://evon.local"])
async def test_config_flow_already_configured_other_spelling(hass, new_host):
    """The same controller under another spelling is a duplicate (SETUP-6).

    The existing entry keeps the unique_id it was created with (an older version
    stored the host verbatim); detection must not depend on rewriting it.
    """
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": "http://Evon.Local:80",
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
        unique_id="local_http://Evon.Local:80",
    )
    existing_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"connection_type": CONNECTION_TYPE_LOCAL}
    )
    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api_class.return_value = AsyncMock(test_connection=AsyncMock(return_value=True))
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": new_host, "username": TEST_USERNAME, "password": TEST_PASSWORD}
        )

    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"
    assert existing_entry.unique_id == "local_http://Evon.Local:80"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@pytest.mark.asyncio
async def test_config_flow_reconfigure(hass, mock_evon_api_class, no_websocket):
    """Test reconfiguration flow.

    Uses mock_evon_api_class fixture so the entry reload after reconfigure
    uses the mocked API instead of the real one.
    """
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    # Create existing entry (not set up - just for reconfigure flow test)
    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": "http://192.168.1.100",
            "username": "olduser",
            "password": "oldpass",
        },
        unique_id="local_http://192.168.1.100",
    )
    existing_entry.add_to_hass(hass)

    # Start reconfigure flow
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reconfigure", "entry_id": existing_entry.entry_id},
    )

    # First step: choose connection type
    assert result["type"] == "form"
    assert result["step_id"] == "reconfigure"

    # Select local connection type
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    assert result["type"] == "form"
    assert result["step_id"] == "reconfigure_local"

    # Patch the config flow's EvonApi for connection test
    # The mock_evon_api_class fixture handles the reload
    with patch("custom_components.evon.config_flow.EvonApi") as mock_flow_api_class:
        mock_flow_api = AsyncMock()
        mock_flow_api.test_connection = AsyncMock(return_value=True)
        mock_flow_api_class.return_value = mock_flow_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": "http://192.168.1.100",
                "username": "newuser",
                "password": "newpass",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reconfigure_successful"

    # Verify entry was updated
    assert existing_entry.data["username"] == "newuser"
    assert existing_entry.data["password"] == "newpass"


@pytest.mark.asyncio
async def test_config_flow_reconfigure_auth_error(hass):
    """Test reconfigure flow handles auth error."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.api import EvonAuthError
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": "http://192.168.1.100",
            "username": "olduser",
            "password": "oldpass",
        },
        unique_id="local_http://192.168.1.100",
    )
    existing_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reconfigure", "entry_id": existing_entry.entry_id},
    )

    # First step: choose connection type
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_api_class:
        mock_api = AsyncMock()
        mock_api.test_connection = AsyncMock(side_effect=EvonAuthError("Invalid"))
        mock_api_class.return_value = mock_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "host": "http://192.168.1.100",
                "username": "newuser",
                "password": "wrongpass",
            },
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_auth"}


@pytest.mark.asyncio
async def test_config_flow_invalid_host_empty(hass):
    """Test config flow handles empty host URL."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": "",
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_host"}


@pytest.mark.asyncio
async def test_config_flow_invalid_host_whitespace(hass):
    """Test config flow handles whitespace-only host URL."""
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": "   ",
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_host"}


@pytest.mark.asyncio
async def test_config_flow_reconfigure_invalid_host(hass):
    """Test reconfigure flow handles invalid host URL."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    existing_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": "http://192.168.1.100",
            "username": "olduser",
            "password": "oldpass",
        },
        unique_id="local_http://192.168.1.100",
    )
    existing_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reconfigure", "entry_id": existing_entry.entry_id},
    )

    # First step: choose connection type
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_LOCAL},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "host": "",
            "username": "newuser",
            "password": "newpass",
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_host"}


@pytest.mark.asyncio
async def test_config_flow_invalid_engine_id(hass):
    """Test config flow handles empty engine ID."""
    from custom_components.evon.const import CONNECTION_TYPE_REMOTE, DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"connection_type": CONNECTION_TYPE_REMOTE},
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "engine_id": "",
            "username": TEST_USERNAME,
            "password": TEST_PASSWORD,
        },
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_engine_id"}


@pytest.mark.asyncio
@pytest.mark.parametrize("expected_lingering_tasks", [True])
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_options_flow(
    hass, mock_config_entry_v2, mock_evon_api_class, expected_lingering_tasks, expected_lingering_timers
):
    """Test options flow."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Start options flow
    result = await hass.config_entries.options.async_init(mock_config_entry_v2.entry_id)

    assert result["type"] == "form"
    assert result["step_id"] == "init"

    # Submit options with section-grouped data
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "sync_areas": True,
            "buttons": {
                "button_double_click_delay": 0.8,
            },
            "doors": {
                "door_open_seconds": 2,
            },
            "connection": {
                "http_only": False,
                "scan_interval": 60,
            },
            "recording": {
                "max_recording_duration": 300,
                "recording_output_format": "mp4",
            },
            "debug": {
                "debug_api": False,
                "debug_websocket": False,
                "debug_coordinator": False,
            },
        },
    )

    assert result["type"] == "create_entry"
    # Data is flattened from sections before storage
    assert result["data"]["http_only"] is False
    assert result["data"]["scan_interval"] == 60
    assert result["data"]["sync_areas"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("expected_lingering_tasks", [True])
@pytest.mark.parametrize("expected_lingering_timers", [True])
async def test_options_flow_http_only(
    hass, mock_config_entry_v2, mock_evon_api_class, expected_lingering_tasks, expected_lingering_timers
):
    """Test options flow with HTTP only mode enabled."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Start options flow
    result = await hass.config_entries.options.async_init(mock_config_entry_v2.entry_id)

    assert result["type"] == "form"
    assert result["step_id"] == "init"

    # Submit options with HTTP only enabled (disables WebSocket)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "sync_areas": False,
            "buttons": {
                "button_double_click_delay": 0.8,
            },
            "doors": {
                "door_open_seconds": 2,
            },
            "connection": {
                "http_only": True,
                "scan_interval": 30,
            },
            "recording": {
                "max_recording_duration": 300,
                "recording_output_format": "mp4",
            },
            "debug": {
                "debug_api": False,
                "debug_websocket": False,
                "debug_coordinator": False,
            },
        },
    )

    assert result["type"] == "create_entry"
    # Data is flattened from sections before storage
    assert result["data"]["http_only"] is True
    assert result["data"]["scan_interval"] == 30
    assert result["data"]["sync_areas"] is False


@pytest.mark.asyncio
async def test_config_flow_reauth_local_success(hass, mock_evon_api_class):
    """Test reauth flow succeeds for a local connection entry."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": TEST_HOST,
            "username": TEST_USERNAME,
            "password": "oldpass",
        },
        options={"http_only": True},  # the reload after reauth must not open a real WebSocket
        unique_id=f"local_{TEST_HOST}",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
    )
    assert result["type"] == "form"
    assert result["step_id"] == "reauth_confirm"

    with patch("custom_components.evon.config_flow.EvonApi") as mock_flow_api_class:
        mock_flow_api = AsyncMock()
        mock_flow_api.test_connection = AsyncMock(return_value=True)
        mock_flow_api_class.return_value = mock_flow_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": "newuser", "password": "newpass"},
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"
    assert entry.data["username"] == "newuser"
    assert entry.data["password"] == "newpass"


@pytest.mark.asyncio
async def test_config_flow_reauth_remote_success(hass, mock_evon_api_class):
    """Test reauth flow succeeds for a remote connection entry."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.const import CONNECTION_TYPE_REMOTE, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_REMOTE,
            "engine_id": "ABCD1234",
            "username": TEST_USERNAME,
            "password": "oldpass",
        },
        unique_id="remote_ABCD1234",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
    )
    assert result["type"] == "form"
    assert result["step_id"] == "reauth_confirm"

    with patch("custom_components.evon.config_flow.EvonApi") as mock_flow_api_class:
        mock_flow_api = AsyncMock()
        mock_flow_api.test_connection = AsyncMock(return_value=True)
        mock_flow_api_class.return_value = mock_flow_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": "newuser", "password": "newpass"},
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"
    assert entry.data["username"] == "newuser"
    assert entry.data["password"] == "newpass"


@pytest.mark.asyncio
async def test_config_flow_reauth_invalid_auth(hass):
    """Test reauth flow shows invalid_auth error when credentials are rejected."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.api import EvonAuthError
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": TEST_HOST,
            "username": TEST_USERNAME,
            "password": "oldpass",
        },
        options={"http_only": True},  # the reload after reauth must not open a real WebSocket
        unique_id=f"local_{TEST_HOST}",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_flow_api_class:
        mock_flow_api = AsyncMock()
        mock_flow_api.test_connection = AsyncMock(side_effect=EvonAuthError("Invalid credentials"))
        mock_flow_api_class.return_value = mock_flow_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": TEST_USERNAME, "password": "wrongpass"},
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_auth"}
    # Entry credentials must not have changed
    assert entry.data["password"] == "oldpass"


@pytest.mark.asyncio
async def test_config_flow_reauth_cannot_connect(hass):
    """Test reauth flow shows cannot_connect error on API failure."""
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.api import EvonApiError
    from custom_components.evon.const import CONNECTION_TYPE_LOCAL, DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "connection_type": CONNECTION_TYPE_LOCAL,
            "host": TEST_HOST,
            "username": TEST_USERNAME,
            "password": "oldpass",
        },
        options={"http_only": True},  # the reload after reauth must not open a real WebSocket
        unique_id=f"local_{TEST_HOST}",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": "reauth", "entry_id": entry.entry_id},
    )

    with patch("custom_components.evon.config_flow.EvonApi") as mock_flow_api_class:
        mock_flow_api = AsyncMock()
        mock_flow_api.test_connection = AsyncMock(side_effect=EvonApiError("Timeout"))
        mock_flow_api_class.return_value = mock_flow_api

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": TEST_USERNAME, "password": "newpass"},
        )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.asyncio
async def test_config_flow_reconfigure_loaded_entry_reloads_via_listener(
    hass, mock_config_entry_v2, mock_evon_api_class, caplog
):
    """Reconfiguring a LOADED entry reloads it through the update listener.

    `async_update_reload_and_abort` on an entry that has an update listener makes HA
    log "has an update listener and should use it for scheduling a reload" (breaks in
    HA 2026.12). The flow must therefore only update the entry and let the listener
    reload — and the listener must react to `data` changes, not just options.
    """
    import logging

    from homeassistant.config_entries import ConfigEntryState

    from custom_components.evon.const import DOMAIN

    caplog.set_level(logging.WARNING)
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry_v2.update_listeners
    coordinator_before = hass.data[DOMAIN][mock_config_entry_v2.entry_id]["coordinator"]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reconfigure", "entry_id": mock_config_entry_v2.entry_id}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"connection_type": "local"})
    assert result["step_id"] == "reconfigure_local"
    with patch("custom_components.evon.config_flow.EvonApi") as api_cls:
        api_cls.return_value = AsyncMock(test_connection=AsyncMock(return_value=True))
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"host": mock_config_entry_v2.data["host"], "username": "newuser", "password": "newpass"},
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry_v2.data["username"] == "newuser"
    detected = [r.getMessage() for r in caplog.records if "Detected that custom integration 'evon'" in r.getMessage()]
    assert detected == []
    # The entry was actually reloaded with the new data
    assert mock_config_entry_v2.state is ConfigEntryState.LOADED
    assert hass.data[DOMAIN][mock_config_entry_v2.entry_id]["coordinator"] is not coordinator_before


@pytest.mark.asyncio
async def test_config_flow_reauth_loaded_entry_unchanged_data_still_reloads(
    hass, mock_config_entry_v2, mock_evon_api_class, caplog
):
    """Re-entering identical credentials must still reload the entry (listener won't fire)."""
    import logging

    from custom_components.evon.const import DOMAIN

    caplog.set_level(logging.WARNING)
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    coordinator_before = hass.data[DOMAIN][mock_config_entry_v2.entry_id]["coordinator"]

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "reauth", "entry_id": mock_config_entry_v2.entry_id}
    )
    assert result["step_id"] == "reauth_confirm"
    with patch("custom_components.evon.config_flow.EvonApi") as api_cls:
        api_cls.return_value = AsyncMock(test_connection=AsyncMock(return_value=True))
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": mock_config_entry_v2.data["username"], "password": mock_config_entry_v2.data["password"]},
        )
        await hass.async_block_till_done()

    assert result["type"] == "abort"
    assert result["reason"] == "reauth_successful"
    detected = [r.getMessage() for r in caplog.records if "Detected that custom integration 'evon'" in r.getMessage()]
    assert detected == []
    assert hass.data[DOMAIN][mock_config_entry_v2.entry_id]["coordinator"] is not coordinator_before


@pytest.mark.asyncio
async def test_entry_from_newer_version_is_refused_by_home_assistant(hass, mock_evon_api_class):
    """HA refuses an entry newer than the flow's VERSION before async_migrate_entry runs.

    That is why async_migrate_entry has no "newer version" branch (it was unreachable).
    """
    from homeassistant.config_entries import ConfigEntryState
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.evon.config_flow import EvonConfigFlow
    from custom_components.evon.const import DOMAIN

    entry = MockConfigEntry(
        domain=DOMAIN,
        version=EvonConfigFlow.VERSION + 1,
        data={"host": TEST_HOST, "username": TEST_USERNAME, "password": TEST_PASSWORD},
        options={"http_only": True},
    )
    entry.add_to_hass(hass)

    with patch("custom_components.evon.async_migrate_entry") as mock_migrate:
        assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    mock_migrate.assert_not_called()


@pytest.fixture
def count_setups():
    """Count calls of the integration's async_setup_entry (each reload is one setup)."""
    import custom_components.evon as evon_init

    calls: list[str] = []
    original = evon_init.async_setup_entry

    async def _counting(hass, entry):
        calls.append(entry.entry_id)
        return await original(hass, entry)

    with patch.object(evon_init, "async_setup_entry", _counting):
        yield calls


async def _run_flow_on_entry(hass, entry, source, steps, api_mock=None):
    from custom_components.evon.const import DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": source, "entry_id": entry.entry_id})
    with patch("custom_components.evon.config_flow.EvonApi") as api_cls:
        api_cls.return_value = api_mock or AsyncMock(test_connection=AsyncMock(return_value=True))
        for step in steps:
            result = await hass.config_entries.flow.async_configure(result["flow_id"], step)
        await hass.async_block_till_done()
    return result


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "steps", "reason"),
    [
        (
            "reconfigure",
            [{"connection_type": "local"}, {"host": TEST_HOST, "username": "newuser", "password": "newpass"}],
            "reconfigure_successful",
        ),
        ("reauth", [{"username": "newuser", "password": "newpass"}], "reauth_successful"),
        ("reauth", [{"username": TEST_USERNAME, "password": TEST_PASSWORD}], "reauth_successful"),
    ],
    ids=["reconfigure_changed", "reauth_changed", "reauth_unchanged"],
)
async def test_flow_on_loaded_entry_reloads_exactly_once(
    hass, mock_config_entry_v2, mock_evon_api_class, count_setups, source, steps, reason
):
    """Reconfigure / reauth of a loaded entry must reload it exactly once (SETUP-2).

    Each extra reload is another login, a full first poll and a WS reconnect.
    """
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()
    assert count_setups == [mock_config_entry_v2.entry_id]

    result = await _run_flow_on_entry(hass, mock_config_entry_v2, source, steps)

    assert result["type"] == "abort"
    assert result["reason"] == reason
    assert len(count_setups) == 2, f"expected one reload, got {len(count_setups) - 1}"


def _failing_api(exc):
    return AsyncMock(test_connection=AsyncMock(side_effect=exc))


LOCAL_INPUT = {"host": "192.168.1.100", "username": TEST_USERNAME, "password": TEST_PASSWORD}
REMOTE_INPUT = {"engine_id": "123456", "username": TEST_USERNAME, "password": TEST_PASSWORD}


async def _user_flow_errors(hass, connection_type, user_input, api_mock):
    from custom_components.evon.const import DOMAIN

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"connection_type": connection_type})
    with patch("custom_components.evon.config_flow.EvonApi", return_value=api_mock):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], user_input)
    assert result["type"] == "form"
    return result["errors"]


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["local", "remote", "reauth", "reconfigure_local", "reconfigure_remote"])
async def test_login_rate_limit_is_not_reported_as_invalid_auth(hass, mock_config_entry_v2, mock_evon_api_class, flow):
    """A throttled login says nothing about the credentials (NET-13): show rate_limited, not invalid_auth."""
    from custom_components.evon.api import EvonRateLimitError

    api_mock = _failing_api(EvonRateLimitError("Login rate limited: retry in 30s"))
    if flow in ("local", "remote"):
        errors = await _user_flow_errors(hass, flow, LOCAL_INPUT if flow == "local" else REMOTE_INPUT, api_mock)
    else:
        mock_config_entry_v2.add_to_hass(hass)
        if flow == "reauth":
            steps = [{"username": TEST_USERNAME, "password": "newpass"}]
        elif flow == "reconfigure_local":
            steps = [{"connection_type": "local"}, LOCAL_INPUT]
        else:
            steps = [{"connection_type": "remote"}, REMOTE_INPUT]
        source = "reauth" if flow == "reauth" else "reconfigure"
        result = await _run_flow_on_entry(hass, mock_config_entry_v2, source, steps, api_mock=api_mock)
        assert result["type"] == "form"
        errors = result["errors"]

    assert errors == {"base": "rate_limited"}


def _error_cases():
    from custom_components.evon.api import EvonApiError, EvonAuthError

    return [
        (AsyncMock(test_connection=AsyncMock(return_value=False)), "cannot_connect"),
        (_failing_api(EvonAuthError("Login failed")), "invalid_auth"),
        (_failing_api(EvonApiError("Timeout")), "cannot_connect"),
        (_failing_api(RuntimeError("boom")), "unknown"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", range(4), ids=["test_false", "auth", "api", "unexpected"])
async def test_remote_flow_errors(hass, case):
    """Remote user step maps each failure to its error key (audit gap 8)."""
    api_mock, expected = _error_cases()[case]

    errors = await _user_flow_errors(hass, "remote", REMOTE_INPUT, api_mock)

    assert errors == {"base": expected}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", range(4), ids=["test_false", "auth", "api", "unexpected"])
async def test_reconfigure_remote_errors(hass, mock_config_entry_v2, mock_evon_api_class, case):
    api_mock, expected = _error_cases()[case]
    mock_config_entry_v2.add_to_hass(hass)

    result = await _run_flow_on_entry(
        hass, mock_config_entry_v2, "reconfigure", [{"connection_type": "remote"}, REMOTE_INPUT], api_mock=api_mock
    )

    assert result["type"] == "form"
    assert result["step_id"] == "reconfigure_remote"
    assert result["errors"] == {"base": expected}
    assert mock_config_entry_v2.data["connection_type"] == "local"  # nothing written


@pytest.mark.asyncio
async def test_reconfigure_remote_invalid_engine_id(hass, mock_config_entry_v2, mock_evon_api_class):
    mock_config_entry_v2.add_to_hass(hass)

    result = await _run_flow_on_entry(
        hass,
        mock_config_entry_v2,
        "reconfigure",
        [{"connection_type": "remote"}, {**REMOTE_INPUT, "engine_id": "12/45"}],
    )

    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_engine_id"}


@pytest.mark.asyncio
async def test_reconfigure_local_to_remote(hass, mock_config_entry_v2, mock_evon_api_class, count_setups):
    """Switching a loaded local entry to remote writes the remote data, drops the host and reloads once."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    result = await _run_flow_on_entry(
        hass,
        mock_config_entry_v2,
        "reconfigure",
        [{"connection_type": "remote"}, {"engine_id": " 654321 ", "username": " remoteuser ", "password": "pw"}],
    )

    assert result["type"] == "abort"
    assert result["reason"] == "reconfigure_successful"
    assert dict(mock_config_entry_v2.data) == {
        "connection_type": "remote",
        "engine_id": "654321",
        "username": "remoteuser",
        "password": "pw",
    }
    assert len(count_setups) == 2
