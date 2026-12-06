"""Config flow for Evon Smart Home integration."""

from __future__ import annotations

import ipaddress
import logging
import re
from typing import Any
from urllib.parse import urlparse

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow, section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
import voluptuous as vol

from .api import EvonApi, EvonApiError, EvonAuthError, EvonRateLimitError
from .const import (
    CONF_BUTTON_DOUBLE_CLICK_DELAY,
    CONF_CONNECTION_TYPE,
    CONF_DEBUG_API,
    CONF_DEBUG_COORDINATOR,
    CONF_DEBUG_WEBSOCKET,
    CONF_DOOR_OPEN_SECONDS,
    CONF_ENGINE_ID,
    CONF_HOST,
    CONF_HTTP_ONLY,
    CONF_MAX_RECORDING_DURATION,
    CONF_NON_DIMMABLE_LIGHTS,
    CONF_PASSWORD,
    CONF_RECORDING_OUTPUT_FORMAT,
    CONF_SCAN_INTERVAL,
    CONF_SYNC_AREAS,
    CONF_USERNAME,
    CONF_WEATHER_HOME_CONNECT_ID,
    CONF_WEATHER_STATION_ID,
    CONNECTION_TYPE_LOCAL,
    CONNECTION_TYPE_REMOTE,
    DEFAULT_BUTTON_DOUBLE_CLICK_DELAY,
    DEFAULT_DEBUG_API,
    DEFAULT_DEBUG_COORDINATOR,
    DEFAULT_DEBUG_WEBSOCKET,
    DEFAULT_DOOR_OPEN_SECONDS,
    DEFAULT_HTTP_ONLY,
    DEFAULT_MAX_RECORDING_DURATION,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYNC_AREAS,
    DOMAIN,
    ENGINE_ID_MAX_LENGTH,
    ENGINE_ID_MIN_LENGTH,
    ENTITY_TYPE_BUTTON_EVENTS,
    ENTITY_TYPE_CAMERAS,
    ENTITY_TYPE_INTERCOMS,
    ENTITY_TYPE_LIGHTS,
    MAX_BUTTON_DOUBLE_CLICK_DELAY,
    MAX_DOOR_OPEN_SECONDS,
    MAX_POLL_INTERVAL,
    MAX_RECORDING_DURATION,
    MIN_BUTTON_DOUBLE_CLICK_DELAY,
    MIN_DOOR_OPEN_SECONDS,
    MIN_PASSWORD_LENGTH,
    MIN_POLL_INTERVAL,
    MIN_RECORDING_DURATION,
    RECORDING_OUTPUT_MP4,
    RECORDING_OUTPUT_MP4_AND_FRAMES,
)

# Validation constants
MAX_USERNAME_LENGTH = 64
MAX_PASSWORD_LENGTH = 128
MAX_HOST_LENGTH = 253  # Max DNS hostname length

_LOGGER = logging.getLogger(__name__)


class InvalidHostError(ValueError):
    """Exception raised when host URL is invalid."""


def normalize_host(host: str) -> str:
    """Normalize host input to a proper URL.

    Handles various input formats:
    - "192.168.1.100" -> "http://192.168.1.100"
    - "192.168.1.100:8080" -> "http://192.168.1.100:8080"
    - "http://192.168.1.100" -> "http://192.168.1.100"
    - "http://192.168.1.100/" -> "http://192.168.1.100"

    Raises:
        InvalidHostError: If the host URL is invalid (empty, no valid netloc, or invalid port)
    """
    host = host.strip()

    if not host:
        raise InvalidHostError("Host cannot be empty")

    # Check for maximum length before processing
    if len(host) > MAX_HOST_LENGTH + 10:  # Allow extra for scheme prefix
        raise InvalidHostError("Host URL is too long")

    # The scheme is case-insensitive; only http and https reach the controller.
    if "://" in host:
        scheme, rest = host.split("://", 1)
        scheme = scheme.lower()
        if scheme not in ("http", "https"):
            raise InvalidHostError("Only http:// and https:// are supported")
        host = f"{scheme}://{rest}"
    else:
        host = f"http://{host}"

    # Parse and reconstruct to normalize
    parsed = urlparse(host)

    # Validate that we have a valid netloc (host)
    if not parsed.netloc:
        raise InvalidHostError("Invalid host URL: No valid host found")

    # Credentials belong in the username/password fields. In the URL they would be
    # kept in the netloc and shown in the entry title and the device's
    # configuration URL.
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise InvalidHostError("Host must not contain a username or password")

    # Extract hostname without port (urlparse lower-cases it: host names are
    # case-insensitive, so one controller gets one unique_id)
    hostname = parsed.hostname or ""
    if not hostname:
        raise InvalidHostError("Invalid host URL: No valid host found")

    # Validate hostname length
    if len(hostname) > MAX_HOST_LENGTH:
        raise InvalidHostError("Hostname is too long")

    # Validate hostname format
    is_ipv6 = False
    try:
        is_ipv6 = ipaddress.ip_address(hostname).version == 6
    except ValueError:
        # Not an IP - validate as DNS labels (no empty label, no leading/trailing hyphen)
        if not re.match(r"^(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*$", hostname):
            raise InvalidHostError("Invalid hostname format") from None

    # Validate port if specified. urlparse itself raises ValueError for a
    # non-numeric port or one above 65535, so only 0 is left to reject here.
    try:
        port = parsed.port
    except ValueError as err:
        raise InvalidHostError("Invalid port number") from err
    if port == 0:
        raise InvalidHostError("Invalid port number: 0")
    if port is None and parsed.netloc.endswith(":"):
        raise InvalidHostError("Invalid port number: empty")

    # Reconstruct URL without path, trailing slash or the scheme's default port
    netloc = f"[{hostname}]" if is_ipv6 else hostname
    if port is not None and port != {"http": 80, "https": 443}[parsed.scheme]:
        netloc = f"{netloc}:{port}"
    return f"{parsed.scheme}://{netloc}"


def _canonical_local_host(host: str | None) -> str | None:
    """Canonical form of a stored local host, or None if it no longer validates."""
    if not host:
        return None
    try:
        return normalize_host(host)
    except InvalidHostError:
        return None


def validate_engine_id(engine_id: str) -> str | None:
    """Validate Engine ID format.

    Args:
        engine_id: The engine ID to validate

    Returns:
        Error key if invalid, None if valid
    """
    engine_id = engine_id.strip()

    if not engine_id:
        return "invalid_engine_id"

    # Check length constraints
    if len(engine_id) < ENGINE_ID_MIN_LENGTH or len(engine_id) > ENGINE_ID_MAX_LENGTH:
        return "invalid_engine_id"

    # Engine IDs are typically numeric (e.g., "123456")
    # Allow alphanumeric for flexibility but no special characters
    if not re.match(r"^[a-zA-Z0-9]+$", engine_id):
        return "invalid_engine_id"

    return None


def validate_password(password: str) -> str | None:
    """Validate password is not empty and not too long.

    Args:
        password: The password to validate

    Returns:
        Error key if invalid, None if valid
    """
    if not password or len(password.strip()) < MIN_PASSWORD_LENGTH:
        return "invalid_password"
    if len(password) > MAX_PASSWORD_LENGTH:
        return "invalid_password"
    return None


def validate_username(username: str) -> str | None:
    """Validate username is not empty, whitespace-only, or too long.

    Args:
        username: The username to validate

    Returns:
        Error key if invalid, None if valid
    """
    if not username or not username.strip():
        return "invalid_username"
    if len(username.strip()) > MAX_USERNAME_LENGTH:
        return "invalid_username"
    return None


CONNECTION_TYPE_OPTIONS = SelectSelector(
    SelectSelectorConfig(
        options=[
            SelectOptionDict(value=CONNECTION_TYPE_LOCAL, label="local"),
            SelectOptionDict(value=CONNECTION_TYPE_REMOTE, label="remote"),
        ],
        mode=SelectSelectorMode.DROPDOWN,
        translation_key="connection_type",
    )
)

STEP_CONNECTION_TYPE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CONNECTION_TYPE, default=CONNECTION_TYPE_LOCAL): CONNECTION_TYPE_OPTIONS,
    }
)

STEP_LOCAL_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)

STEP_REMOTE_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ENGINE_ID): str,
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


class EvonConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Evon Smart Home."""

    VERSION = 3
    MINOR_VERSION = 0

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._connection_type: str = CONNECTION_TYPE_LOCAL

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> EvonOptionsFlow:
        """Get the options flow for this handler."""
        return EvonOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the initial step - connection type selection."""
        if user_input is not None:
            self._connection_type = user_input[CONF_CONNECTION_TYPE]
            if self._connection_type == CONNECTION_TYPE_LOCAL:
                return await self.async_step_local()
            else:
                return await self.async_step_remote()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_CONNECTION_TYPE_SCHEMA,
        )

    async def async_step_local(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle local connection configuration."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Strip username
            username = user_input[CONF_USERNAME].strip()

            # Validate username first
            username_error = validate_username(username)
            if username_error:
                errors["base"] = username_error

            # Validate password
            if not errors:
                password_error = validate_password(user_input[CONF_PASSWORD])
                if password_error:
                    errors["base"] = password_error

            # Validate host
            if not errors:
                try:
                    # Normalize and validate the host URL
                    user_input[CONF_HOST] = normalize_host(user_input[CONF_HOST])
                except InvalidHostError:
                    errors["base"] = "invalid_host"

            if not errors:
                # Test connection
                session = async_get_clientsession(self.hass)
                api = EvonApi(
                    host=user_input[CONF_HOST],
                    username=username,
                    password=user_input[CONF_PASSWORD],
                    session=session,
                )

                try:
                    if await api.test_connection():
                        # Check if already configured
                        await self.async_set_unique_id(f"local_{user_input[CONF_HOST]}")
                        self._abort_if_unique_id_configured()
                        # Entries created before host normalisation keep their
                        # verbatim unique_id; compare their canonical host too.
                        for entry in self._async_current_entries(include_ignore=False):
                            if (
                                entry.data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_LOCAL) == CONNECTION_TYPE_LOCAL
                                and _canonical_local_host(entry.data.get(CONF_HOST)) == user_input[CONF_HOST]
                            ):
                                return self.async_abort(reason="already_configured")

                        return self.async_create_entry(
                            title=f"Evon ({user_input[CONF_HOST]})",
                            data={
                                CONF_CONNECTION_TYPE: CONNECTION_TYPE_LOCAL,
                                CONF_HOST: user_input[CONF_HOST],
                                CONF_USERNAME: username,
                                CONF_PASSWORD: user_input[CONF_PASSWORD],
                            },
                        )
                    else:
                        errors["base"] = "cannot_connect"
                except AbortFlow:
                    raise
                except EvonRateLimitError:
                    # Throttled login (subclass of EvonAuthError): says nothing about
                    # the credentials (NET-13).
                    errors["base"] = "rate_limited"
                except EvonAuthError:
                    errors["base"] = "invalid_auth"
                except EvonApiError:
                    errors["base"] = "cannot_connect"
                except Exception as ex:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception: %s", ex)
                    errors["base"] = "unknown"

        return self.async_show_form(
            step_id="local",
            data_schema=STEP_LOCAL_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_remote(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle remote connection configuration."""
        errors: dict[str, str] = {}

        if user_input is not None:
            engine_id = user_input[CONF_ENGINE_ID].strip()
            username = user_input[CONF_USERNAME].strip()

            # Validate username first
            username_error = validate_username(username)
            if username_error:
                errors["base"] = username_error

            # Validate password
            if not errors:
                password_error = validate_password(user_input[CONF_PASSWORD])
                if password_error:
                    errors["base"] = password_error

            # Validate engine ID format
            if not errors:
                engine_id_error = validate_engine_id(engine_id)
                if engine_id_error:
                    errors["base"] = engine_id_error

            if not errors:
                # Test connection
                session = async_get_clientsession(self.hass)
                api = EvonApi(
                    engine_id=engine_id,
                    username=username,
                    password=user_input[CONF_PASSWORD],
                    session=session,
                )

                try:
                    if await api.test_connection():
                        # Check if already configured
                        await self.async_set_unique_id(f"remote_{engine_id}")
                        self._abort_if_unique_id_configured()

                        return self.async_create_entry(
                            title=f"Evon (Remote: {engine_id})",
                            data={
                                CONF_CONNECTION_TYPE: CONNECTION_TYPE_REMOTE,
                                CONF_ENGINE_ID: engine_id,
                                CONF_USERNAME: username,
                                CONF_PASSWORD: user_input[CONF_PASSWORD],
                            },
                        )
                    else:
                        errors["base"] = "cannot_connect"
                except AbortFlow:
                    raise
                except EvonRateLimitError:
                    # Throttled login (subclass of EvonAuthError): says nothing about
                    # the credentials (NET-13).
                    errors["base"] = "rate_limited"
                except EvonAuthError:
                    errors["base"] = "invalid_auth"
                except EvonApiError:
                    errors["base"] = "cannot_connect"
                except Exception as ex:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception: %s", ex)
                    errors["base"] = "unknown"

        return self.async_show_form(
            step_id="remote",
            data_schema=STEP_REMOTE_DATA_SCHEMA,
            errors=errors,
        )

    @callback
    def _async_update_entry_and_abort(
        self, entry: ConfigEntry, *, data: dict[str, Any], reason: str
    ) -> ConfigFlowResult:
        """Persist new entry data and finish the flow, leaving the reload to the update listener.

        `async_update_reload_and_abort` reloads the entry itself, which HA reports
        as deprecated for integrations that register an update listener ("has an
        update listener and should use it for scheduling a reload", breaks in HA
        2026.12). `_async_update_listener` reloads on any data change; when nothing
        changed (same credentials re-entered) or the entry is not loaded (no
        listener yet, e.g. after an auth failure) schedule the reload here so the
        entry still retries with the confirmed credentials.
        """
        # Read the listener state BEFORE updating: the listener task starts eagerly
        # inside async_update_entry and its reload can unload the entry (removing
        # the listener) before control returns here, which made this check
        # schedule a second reload (SETUP-2).
        has_listener = bool(entry.update_listeners)
        changed = self.hass.config_entries.async_update_entry(entry, data=data)
        if not changed or not has_listener:
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=reason)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle reauth when credentials become invalid."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle reauth credential input."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        current_data = reauth_entry.data

        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()

            # Validate username
            username_error = validate_username(username)
            if username_error:
                errors["base"] = username_error

            # Validate password
            if not errors:
                password_error = validate_password(user_input[CONF_PASSWORD])
                if password_error:
                    errors["base"] = password_error

            if not errors:
                # Test connection with new credentials
                session = async_get_clientsession(self.hass)
                connection_type = current_data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_LOCAL)

                if connection_type == CONNECTION_TYPE_REMOTE:
                    api = EvonApi(
                        engine_id=current_data[CONF_ENGINE_ID],
                        username=username,
                        password=user_input[CONF_PASSWORD],
                        session=session,
                    )
                else:
                    api = EvonApi(
                        host=current_data[CONF_HOST],
                        username=username,
                        password=user_input[CONF_PASSWORD],
                        session=session,
                    )

                try:
                    if await api.test_connection():
                        return self._async_update_entry_and_abort(
                            reauth_entry,
                            data={
                                **current_data,
                                CONF_USERNAME: username,
                                CONF_PASSWORD: user_input[CONF_PASSWORD],
                            },
                            reason="reauth_successful",
                        )
                    else:
                        errors["base"] = "cannot_connect"
                except EvonRateLimitError:
                    # Throttled login (subclass of EvonAuthError): says nothing about
                    # the credentials (NET-13).
                    errors["base"] = "rate_limited"
                except EvonAuthError:
                    errors["base"] = "invalid_auth"
                except EvonApiError:
                    errors["base"] = "cannot_connect"
                except Exception as ex:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception during reauth: %s", ex)
                    errors["base"] = "unknown"

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default=current_data.get(CONF_USERNAME, "")): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle reconfiguration - allow changing connection type."""
        reconfigure_entry = self._get_reconfigure_entry()
        current_data = reconfigure_entry.data
        current_type = current_data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_LOCAL)

        if user_input is not None:
            self._connection_type = user_input[CONF_CONNECTION_TYPE]
            if self._connection_type == CONNECTION_TYPE_LOCAL:
                return await self.async_step_reconfigure_local()
            else:
                return await self.async_step_reconfigure_remote()

        # Show current connection type in description with details
        if current_type == CONNECTION_TYPE_LOCAL:
            host = current_data.get(CONF_HOST, "")
            current_type_label = f"Local network ({host})" if host else "Local network"
        else:
            engine_id = current_data.get(CONF_ENGINE_ID, "")
            current_type_label = f"Remote access ({engine_id})" if engine_id else "Remote access"

        # Show connection type selection with current type as default
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CONNECTION_TYPE, default=current_type): CONNECTION_TYPE_OPTIONS,
                }
            ),
            description_placeholders={"current_connection": current_type_label},
        )

    async def async_step_reconfigure_local(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle local reconfiguration."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()
        current_data = reconfigure_entry.data

        if user_input is not None:
            # Strip username
            username = user_input[CONF_USERNAME].strip()

            # Validate username first
            username_error = validate_username(username)
            if username_error:
                errors["base"] = username_error

            # Validate password
            if not errors:
                password_error = validate_password(user_input[CONF_PASSWORD])
                if password_error:
                    errors["base"] = password_error

            # Validate host
            if not errors:
                try:
                    # Normalize and validate the host URL
                    user_input[CONF_HOST] = normalize_host(user_input[CONF_HOST])
                except InvalidHostError:
                    errors["base"] = "invalid_host"

            if not errors:
                # Test connection with new credentials
                session = async_get_clientsession(self.hass)
                api = EvonApi(
                    host=user_input[CONF_HOST],
                    username=username,
                    password=user_input[CONF_PASSWORD],
                    session=session,
                )

                try:
                    if await api.test_connection():
                        # Update and reload the config entry
                        # Remove remote-specific fields when switching to local
                        new_data = {
                            CONF_CONNECTION_TYPE: CONNECTION_TYPE_LOCAL,
                            CONF_HOST: user_input[CONF_HOST],
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                        }
                        return self._async_update_entry_and_abort(
                            reconfigure_entry, data=new_data, reason="reconfigure_successful"
                        )
                    else:
                        errors["base"] = "cannot_connect"
                except EvonRateLimitError:
                    # Throttled login (subclass of EvonAuthError): says nothing about
                    # the credentials (NET-13).
                    errors["base"] = "rate_limited"
                except EvonAuthError:
                    errors["base"] = "invalid_auth"
                except EvonApiError:
                    errors["base"] = "cannot_connect"
                except Exception as ex:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception during reconfigure: %s", ex)
                    errors["base"] = "unknown"

        # Pre-fill with current values if available (may be empty when switching from remote)
        reconfigure_schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=current_data.get(CONF_HOST, "")): str,
                vol.Required(CONF_USERNAME, default=current_data.get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): str,  # Don't show current password
            }
        )

        return self.async_show_form(
            step_id="reconfigure_local",
            data_schema=reconfigure_schema,
            errors=errors,
        )

    async def async_step_reconfigure_remote(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle remote reconfiguration."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()
        current_data = reconfigure_entry.data

        if user_input is not None:
            engine_id = user_input[CONF_ENGINE_ID].strip()
            username = user_input[CONF_USERNAME].strip()

            # Validate username first
            username_error = validate_username(username)
            if username_error:
                errors["base"] = username_error

            # Validate password
            if not errors:
                password_error = validate_password(user_input[CONF_PASSWORD])
                if password_error:
                    errors["base"] = password_error

            # Validate engine ID format
            if not errors:
                engine_id_error = validate_engine_id(engine_id)
                if engine_id_error:
                    errors["base"] = engine_id_error

            if not errors:
                # Test connection with new credentials
                session = async_get_clientsession(self.hass)
                api = EvonApi(
                    engine_id=engine_id,
                    username=username,
                    password=user_input[CONF_PASSWORD],
                    session=session,
                )

                try:
                    if await api.test_connection():
                        # Update and reload the config entry
                        # Remove local-specific fields when switching to remote
                        new_data = {
                            CONF_CONNECTION_TYPE: CONNECTION_TYPE_REMOTE,
                            CONF_ENGINE_ID: engine_id,
                            CONF_USERNAME: username,
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                        }
                        return self._async_update_entry_and_abort(
                            reconfigure_entry, data=new_data, reason="reconfigure_successful"
                        )
                    else:
                        errors["base"] = "cannot_connect"
                except EvonRateLimitError:
                    # Throttled login (subclass of EvonAuthError): says nothing about
                    # the credentials (NET-13).
                    errors["base"] = "rate_limited"
                except EvonAuthError:
                    errors["base"] = "invalid_auth"
                except EvonApiError:
                    errors["base"] = "cannot_connect"
                except Exception as ex:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception during reconfigure: %s", ex)
                    errors["base"] = "unknown"

        reconfigure_schema = vol.Schema(
            {
                vol.Required(CONF_ENGINE_ID, default=current_data.get(CONF_ENGINE_ID, "")): str,
                vol.Required(CONF_USERNAME, default=current_data.get(CONF_USERNAME, "")): str,
                vol.Required(CONF_PASSWORD): str,  # Don't show current password
            }
        )

        return self.async_show_form(
            step_id="reconfigure_remote",
            data_schema=reconfigure_schema,
            errors=errors,
        )


class EvonOptionsFlow(config_entries.OptionsFlow):
    """Handle options flow for Evon Smart Home."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            # HA replaces entry.options wholesale, and sections are rendered only
            # when the controller currently reports the matching devices. Start
            # from the stored options so a section hidden right now (controller
            # offline, a device fetch failed) keeps its settings; drop only keys
            # the rendered form left empty (e.g. a cleared weather override).
            flat_data: dict[str, Any] = dict(self.config_entry.options)
            for key in getattr(self, "_rendered_option_keys", ()):
                flat_data.pop(key, None)
            # Flatten section data back to a flat dict for storage
            for key, value in user_input.items():
                if isinstance(value, dict):
                    flat_data.update(value)
                else:
                    flat_data[key] = value
            # Stored non-dimmable IDs the dropdown could not offer (light missing
            # from this poll, or now reported as on/off by hardware) are kept, like
            # the settings of a hidden section.
            hidden_non_dimmable = getattr(self, "_hidden_non_dimmable", [])
            if hidden_non_dimmable and CONF_NON_DIMMABLE_LIGHTS in flat_data:
                flat_data[CONF_NON_DIMMABLE_LIGHTS] = [
                    *flat_data[CONF_NON_DIMMABLE_LIGHTS],
                    *(i for i in hidden_non_dimmable if i not in flat_data[CONF_NON_DIMMABLE_LIGHTS]),
                ]
            return self.async_create_entry(title="", data=flat_data)

        current_interval = self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        current_sync_areas = self.config_entry.options.get(CONF_SYNC_AREAS, DEFAULT_SYNC_AREAS)
        current_http_only = self.config_entry.options.get(CONF_HTTP_ONLY, DEFAULT_HTTP_ONLY)
        current_non_dimmable = self.config_entry.options.get(CONF_NON_DIMMABLE_LIGHTS, [])
        current_debug_api = self.config_entry.options.get(CONF_DEBUG_API, DEFAULT_DEBUG_API)
        current_debug_ws = self.config_entry.options.get(CONF_DEBUG_WEBSOCKET, DEFAULT_DEBUG_WEBSOCKET)
        current_debug_coord = self.config_entry.options.get(CONF_DEBUG_COORDINATOR, DEFAULT_DEBUG_COORDINATOR)
        current_max_recording = self.config_entry.options.get(
            CONF_MAX_RECORDING_DURATION, DEFAULT_MAX_RECORDING_DURATION
        )
        current_recording_format = self.config_entry.options.get(CONF_RECORDING_OUTPUT_FORMAT, RECORDING_OUTPUT_MP4)
        current_double_click_delay = self.config_entry.options.get(
            CONF_BUTTON_DOUBLE_CLICK_DELAY, DEFAULT_BUTTON_DOUBLE_CLICK_DELAY
        )
        current_door_open_seconds = self.config_entry.options.get(CONF_DOOR_OPEN_SECONDS, DEFAULT_DOOR_OPEN_SECONDS)
        current_weather_hc = self.config_entry.options.get(CONF_WEATHER_HOME_CONNECT_ID, "")
        current_weather_station = self.config_entry.options.get(CONF_WEATHER_STATION_ID, "")

        # Get available lights from coordinator
        light_options: dict[str, str] = {}
        has_cameras = False
        has_buttons = False
        has_doors = False
        has_home_connect = False
        if self.config_entry.entry_id in self.hass.data.get(DOMAIN, {}):
            coordinator = self.hass.data[DOMAIN][self.config_entry.entry_id].get("coordinator")
            if coordinator and coordinator.data:
                if ENTITY_TYPE_LIGHTS in coordinator.data:
                    for light in coordinator.data[ENTITY_TYPE_LIGHTS]:
                        if not light.get("supports_dimming", True):
                            continue  # Already ONOFF by hardware — no need to offer override
                        light_id = light["id"]
                        light_name = light["name"]
                        light_options[light_id] = light_name
                if ENTITY_TYPE_CAMERAS in coordinator.data and coordinator.data[ENTITY_TYPE_CAMERAS]:
                    has_cameras = True
                if ENTITY_TYPE_BUTTON_EVENTS in coordinator.data and coordinator.data[ENTITY_TYPE_BUTTON_EVENTS]:
                    has_buttons = True
                if ENTITY_TYPE_INTERCOMS in coordinator.data and coordinator.data[ENTITY_TYPE_INTERCOMS]:
                    has_doors = True
            if coordinator and coordinator.has_home_connect_proxy:
                has_home_connect = True

        # Build schema with sections for better organization
        schema_dict: dict[Any, Any] = {
            vol.Required(CONF_SYNC_AREAS, default=current_sync_areas): bool,
        }

        # The selector rejects any value it does not offer, so a stale stored ID in
        # the default would make every submit fail validation (SETUP-4).
        self._hidden_non_dimmable = [i for i in current_non_dimmable if i not in light_options]
        if light_options:
            visible_non_dimmable = [i for i in current_non_dimmable if i in light_options]
            schema_dict[vol.Optional(CONF_NON_DIMMABLE_LIGHTS, default=visible_non_dimmable)] = SelectSelector(
                SelectSelectorConfig(
                    options=[{"value": k, "label": v} for k, v in light_options.items()],
                    multiple=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )

        # Button settings section: only shown when physical buttons are present
        if has_buttons:
            schema_dict[vol.Required("buttons")] = section(
                vol.Schema(
                    {
                        vol.Required(CONF_BUTTON_DOUBLE_CLICK_DELAY, default=current_double_click_delay): vol.All(
                            vol.Coerce(float),
                            vol.Range(
                                min=MIN_BUTTON_DOUBLE_CLICK_DELAY,
                                max=MAX_BUTTON_DOUBLE_CLICK_DELAY,
                            ),
                        ),
                    }
                ),
                {"collapsed": True},
            )

        # Door opener section: only shown when an intercom (door opener) is present
        if has_doors:
            schema_dict[vol.Required("doors")] = section(
                vol.Schema(
                    {
                        vol.Required(CONF_DOOR_OPEN_SECONDS, default=current_door_open_seconds): vol.All(
                            vol.Coerce(int),
                            vol.Range(min=MIN_DOOR_OPEN_SECONDS, max=MAX_DOOR_OPEN_SECONDS),
                        ),
                    }
                ),
                {"collapsed": True},
            )

        # Weather-station section: only shown when a Home Connect proxy exists
        # (a weather station is read through it). Both fields are optional manual
        # overrides — set them only when auto-discovery does not find the station.
        if has_home_connect:
            schema_dict[vol.Required("weather")] = section(
                vol.Schema(
                    {
                        # suggested_value, not default: a default is re-inserted when
                        # the field is emptied, so the override could never be cleared.
                        vol.Optional(
                            CONF_WEATHER_HOME_CONNECT_ID, description={"suggested_value": current_weather_hc}
                        ): str,
                        vol.Optional(
                            CONF_WEATHER_STATION_ID, description={"suggested_value": current_weather_station}
                        ): str,
                    }
                ),
                {"collapsed": True},
            )

        # Camera recording section: only shown when cameras are present
        if has_cameras:
            schema_dict[vol.Required("recording")] = section(
                vol.Schema(
                    {
                        vol.Required(CONF_MAX_RECORDING_DURATION, default=current_max_recording): vol.All(
                            vol.Coerce(int),
                            vol.Range(min=MIN_RECORDING_DURATION, max=MAX_RECORDING_DURATION),
                        ),
                        vol.Required(CONF_RECORDING_OUTPUT_FORMAT, default=current_recording_format): SelectSelector(
                            SelectSelectorConfig(
                                options=[
                                    SelectOptionDict(value=RECORDING_OUTPUT_MP4, label="mp4"),
                                    SelectOptionDict(value=RECORDING_OUTPUT_MP4_AND_FRAMES, label="mp4_and_frames"),
                                ],
                                mode=SelectSelectorMode.DROPDOWN,
                                translation_key="recording_output_format",
                            )
                        ),
                    }
                ),
                {"collapsed": True},
            )

        # Connection section: http_only + poll interval grouped together
        schema_dict[vol.Required("connection")] = section(
            vol.Schema(
                {
                    vol.Required(CONF_HTTP_ONLY, default=current_http_only): bool,
                    vol.Required(CONF_SCAN_INTERVAL, default=current_interval): vol.All(
                        vol.Coerce(int), vol.Range(min=MIN_POLL_INTERVAL, max=MAX_POLL_INTERVAL)
                    ),
                }
            ),
            {"collapsed": True},
        )

        # Debug logging section: collapsed by default
        schema_dict[vol.Required("debug")] = section(
            vol.Schema(
                {
                    vol.Required(CONF_DEBUG_API, default=current_debug_api): bool,
                    vol.Required(CONF_DEBUG_WEBSOCKET, default=current_debug_ws): bool,
                    vol.Required(CONF_DEBUG_COORDINATOR, default=current_debug_coord): bool,
                }
            ),
            {"collapsed": True},
        )

        # Remember which option keys this form renders (see the submit branch).
        rendered: set[str] = set()
        for key, value in schema_dict.items():
            if isinstance(value, section):
                rendered.update(str(k) for k in value.schema.schema)
            else:
                rendered.add(str(key))
        self._rendered_option_keys = rendered

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema_dict),
        )


# NOTE: The repair fix flow (EvonStaleEntitiesRepairFlow / async_create_fix_flow)
# lives in repairs.py — Home Assistant discovers fix flows only from the
# <domain>/repairs.py platform module, not from config_flow.py.
