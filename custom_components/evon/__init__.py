"""The Evon Smart Home integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service import async_register_admin_service
import voluptuous as vol

from .api import EvonApi, EvonAuthError, EvonRateLimitError, validate_instance_id
from .const import (
    CONF_BUTTON_DOUBLE_CLICK_DELAY,
    CONF_CONNECTION_TYPE,
    CONF_DEBUG_API,
    CONF_DEBUG_COORDINATOR,
    CONF_DEBUG_WEBSOCKET,
    CONF_ENGINE_ID,
    CONF_HOST,
    CONF_HTTP_ONLY,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_SYNC_AREAS,
    CONF_USERNAME,
    CONNECTION_TYPE_LOCAL,
    CONNECTION_TYPE_REMOTE,
    DEFAULT_BUTTON_DOUBLE_CLICK_DELAY,
    DEFAULT_DEBUG_API,
    DEFAULT_DEBUG_COORDINATOR,
    DEFAULT_DEBUG_WEBSOCKET,
    DEFAULT_HTTP_ONLY,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SYNC_AREAS,
    DOMAIN,
    ENTITY_TYPE_AIR_QUALITY,
    ENTITY_TYPE_BATHROOM_RADIATORS,
    ENTITY_TYPE_BLINDS,
    ENTITY_TYPE_BUTTON_EVENTS,
    ENTITY_TYPE_CAMERAS,
    ENTITY_TYPE_CLIMATES,
    ENTITY_TYPE_INTERCOMS,
    ENTITY_TYPE_LIGHTS,
    ENTITY_TYPE_SCENES,
    ENTITY_TYPE_SECURITY_DOORS,
    ENTITY_TYPE_SMART_METERS,
    ENTITY_TYPE_SWITCHES,
    ENTITY_TYPE_VALVES,
    EVON_REMOTE_HOST,
    HOME_STATE_MAP,
    MAX_RECORDING_DURATION,
    MIN_RECORDING_DURATION,
    RECORDING_SHUTDOWN_TIMEOUT,
    REPAIR_CONNECTION_FAILED,
    REPAIR_RELAY_MIGRATED,
    REPAIR_STALE_ENTITIES_CLEANED,
    REPAIR_WEBSOCKET_DISCONNECTED,
    SERVICE_ALL_BLINDS_CLOSE,
    SERVICE_ALL_BLINDS_OPEN,
    SERVICE_ALL_CLIMATE_AWAY,
    SERVICE_ALL_CLIMATE_COMFORT,
    SERVICE_ALL_CLIMATE_ECO,
    SERVICE_ALL_LIGHTS_OFF,
    SERVICE_RECONNECT_WEBSOCKET,
    SERVICE_REFRESH,
    SERVICE_SET_HOME_STATE,
    SERVICE_SET_SEASON_MODE,
    SERVICE_START_RECORDING,
    SERVICE_STOP_RECORDING,
)
from .coordinator import EvonDataUpdateCoordinator

# Recording services are callable by every HA user (not only admins), so the
# duration range from services.yaml is enforced here as well: the selector only
# limits the UI, not direct service calls.
START_RECORDING_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_id,
        vol.Optional("duration"): vol.All(
            vol.Coerce(int), vol.Range(min=MIN_RECORDING_DURATION, max=MAX_RECORDING_DURATION)
        ),
    }
)
STOP_RECORDING_SCHEMA = vol.Schema({vol.Required("entity_id"): cv.entity_id})
# Invalid input fails the call (automations see the error) instead of being logged
# and reported as success.
SET_HOME_STATE_SCHEMA = vol.Schema({vol.Required("state"): vol.All(cv.string, vol.In(list(HOME_STATE_MAP)))})
SET_SEASON_MODE_SCHEMA = vol.Schema({vol.Required("mode"): vol.All(cv.string, vol.In(["heating", "cooling"]))})

_LOGGER = logging.getLogger(__name__)


class _ServiceOutcome:
    """Count the API calls a service attempted, to fail it when none succeeded (SETUP-7).

    Each failure is still logged as a warning where it happens. Partial failure
    (at least one call succeeded) keeps the service successful; a service that
    attempted nothing (no entries, no devices) is not a failure either.
    """

    def __init__(self, service_name: str) -> None:
        self.service_name = service_name
        self.succeeded = 0
        self.failed = 0
        self.last_error: Exception | None = None

    def success(self) -> None:
        self.succeeded += 1

    def failure(self, err: Exception) -> None:
        self.failed += 1
        self.last_error = err

    def raise_if_nothing_succeeded(self) -> None:
        """Raise HomeAssistantError when every attempted call failed.

        The message is translated (I18N-4); the English service display name is kept
        out of it (HA already shows which action failed) and only logged.
        """
        if self.failed and not self.succeeded:
            _LOGGER.debug("%s: every attempted call failed", self.service_name)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="service_failed",
                translation_placeholders={"error": str(self.last_error)},
            )


def _apply_debug_logging(entry: ConfigEntry) -> None:
    """Apply debug logging settings from config entry options.

    This sets the log level for specific evon loggers based on user preferences.
    Changes take effect immediately without requiring a restart.
    """
    debug_api = entry.options.get(CONF_DEBUG_API, DEFAULT_DEBUG_API)
    debug_ws = entry.options.get(CONF_DEBUG_WEBSOCKET, DEFAULT_DEBUG_WEBSOCKET)
    debug_coord = entry.options.get(CONF_DEBUG_COORDINATOR, DEFAULT_DEBUG_COORDINATOR)

    # API logger (custom_components.evon.api)
    api_logger = logging.getLogger("custom_components.evon.api")
    api_logger.setLevel(logging.DEBUG if debug_api else logging.INFO)

    # WebSocket logger (custom_components.evon.ws_client)
    ws_logger = logging.getLogger("custom_components.evon.ws_client")
    ws_logger.setLevel(logging.DEBUG if debug_ws else logging.INFO)

    # Coordinator logger (custom_components.evon.coordinator)
    coord_logger = logging.getLogger("custom_components.evon.coordinator")
    coord_logger.setLevel(logging.DEBUG if debug_coord else logging.INFO)

    _LOGGER.debug(
        "Debug logging: API=%s, WebSocket=%s, Coordinator=%s",
        "DEBUG" if debug_api else "INFO",
        "DEBUG" if debug_ws else "INFO",
        "DEBUG" if debug_coord else "INFO",
    )


def _get_service_lock(hass: HomeAssistant) -> asyncio.Lock:
    """Get or create the service lock for this hass instance.

    The lock is stored in hass.data to ensure it's properly bound to the
    event loop and isolated per HA instance.
    """
    lock_key = f"{DOMAIN}_service_lock"
    return hass.data.setdefault(lock_key, asyncio.Lock())


async def _async_refresh_unless_ws(coordinator: EvonDataUpdateCoordinator) -> None:
    """Poll after a service command unless the WebSocket delivers the result.

    Lights, blinds, climates and home states are pushed over the WebSocket. A
    forced full poll would saturate the controller for ~5 s (AGENTS.md Note #7)
    and queue behind the command it is meant to confirm (Note #6). In HTTP-only
    mode, or while the WebSocket is down, the poll is the only way to see it.
    """
    if coordinator.ws_connected:
        return
    await coordinator.async_refresh()


async def _async_setup_websocket(
    hass: HomeAssistant,
    coordinator: EvonDataUpdateCoordinator,
    config_entry: ConfigEntry,
) -> None:
    """Set up WebSocket connection for a coordinator based on config entry."""
    connection_type = config_entry.data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_LOCAL)
    if connection_type == CONNECTION_TYPE_LOCAL:
        await coordinator.async_setup_websocket(
            session=async_get_clientsession(hass),
            host=config_entry.data[CONF_HOST],
            username=config_entry.data[CONF_USERNAME],
            password=config_entry.data[CONF_PASSWORD],
        )
    else:
        await coordinator.async_setup_websocket(
            session=async_get_clientsession(hass),
            host=None,
            username=config_entry.data[CONF_USERNAME],
            password=config_entry.data[CONF_PASSWORD],
            is_remote=True,
            engine_id=config_entry.data[CONF_ENGINE_ID],
        )


PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.CAMERA,
    Platform.EVENT,
    Platform.IMAGE,
    Platform.LIGHT,
    Platform.COVER,
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.BINARY_SENSOR,
    Platform.SELECT,
]


def _find_camera_entity(hass: HomeAssistant, entity_id: str) -> Any:
    """Find an EvonCamera entity by entity_id from the shared camera registry."""
    for entry_data in hass.data.get(DOMAIN, {}).values():
        if not isinstance(entry_data, dict):
            continue
        for camera in entry_data.get("cameras", {}).values():
            if camera.entity_id == entity_id:
                return camera
    return None


def _get_camera_entity_or_raise(hass: HomeAssistant, entity_id: str) -> Any:
    """Return the Evon camera for a recording service, or fail the call (SETUP-7)."""
    camera = _find_camera_entity(hass, entity_id)
    if camera is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_evon_camera",
            translation_placeholders={"entity_id": entity_id},
        )
    return camera


async def _async_save_active_recordings(hass: HomeAssistant, entry_id: str) -> None:
    """Stop and save this entry's active camera recordings, time-boxed (MEDIA-6).

    HA does not unload config entries at shutdown, so the camera entities are
    never removed and a running recording would be lost. Waits at most
    RECORDING_SHUTDOWN_TIMEOUT so a slow encode cannot hold up the shutdown.
    """
    from .camera_recorder import RecordingState

    entry_data = hass.data.get(DOMAIN, {}).get(entry_id)
    if not isinstance(entry_data, dict):
        return
    active = [
        camera for camera in entry_data.get("cameras", {}).values() if camera.recorder.state != RecordingState.IDLE
    ]
    if not active:
        return
    try:
        async with asyncio.timeout(RECORDING_SHUTDOWN_TIMEOUT):
            results = await asyncio.gather(
                *(camera.recorder.async_shutdown() for camera in active), return_exceptions=True
            )
    except TimeoutError:
        _LOGGER.warning(
            "Gave up saving the camera recording of %s after %s s; Home Assistant is stopping",
            ", ".join(camera.entity_id for camera in active),
            RECORDING_SHUTDOWN_TIMEOUT,
        )
        return
    for camera, result in zip(active, results, strict=True):
        if isinstance(result, BaseException):
            _LOGGER.warning("Saving the camera recording of %s at shutdown failed: %s", camera.entity_id, result)


@callback
def _async_register_hass_stop(
    hass: HomeAssistant, entry_id: str, coordinator: EvonDataUpdateCoordinator
) -> CALLBACK_TYPE:
    """Save recordings, stop polling and the WebSocket when Home Assistant shuts down.

    Home Assistant does not unload config entries at shutdown, so neither the
    coordinator's ``async_shutdown`` (bound to entry unload) nor
    ``async_shutdown_websocket`` would run. The WebSocket loop would then keep
    reconnecting against the shared aiohttp session that HA closes at
    EVENT_HOMEASSISTANT_CLOSE, and the resulting "disconnect" would open a repair
    issue and schedule a full poll that delays the shutdown by one poll cycle.

    Returns an unsubscribe callback that is safe to call after the event fired
    (a once-listener removes itself when it fires; removing it again on a later
    unload would log "Unable to remove unknown job listener").
    """
    unsub: CALLBACK_TYPE | None = None

    async def _async_on_hass_stop(_: Event) -> None:
        nonlocal unsub
        unsub = None
        # Save active camera recordings first (time-boxed); HA has already
        # cancelled their capture loops, the frames are still buffered.
        await _async_save_active_recordings(hass, entry_id)
        # Block scheduled and requested refreshes first, then close the WebSocket
        # while HA's shared session is still open. async_shutdown_websocket flags
        # the teardown so the disconnect callback neither opens a repair issue
        # nor schedules a poll.
        await coordinator.async_shutdown()
        await coordinator.async_shutdown_websocket()

    unsub = hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_on_hass_stop)

    @callback
    def _async_unsub() -> None:
        if unsub is not None:
            unsub()

    return _async_unsub


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Set up Evon Smart Home from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    # Migrate WebSocket diagnostic sensor unique IDs from old format (no evon_ prefix)
    # to the consistent format used by all other entities.
    # Old: "{entry.entry_id}_websocket_status" / "{entry.entry_id}_websocket_latency"
    # New: "evon_websocket_status_{entry.entry_id}" / "evon_websocket_latency_{entry.entry_id}"
    entity_registry = er.async_get(hass)
    for suffix, new_prefix in (
        ("_websocket_status", "evon_websocket_status_"),
        ("_websocket_latency", "evon_websocket_latency_"),
    ):
        old_unique_id = f"{entry.entry_id}{suffix}"
        if entity_entry := entity_registry.async_get_entity_id("sensor", DOMAIN, old_unique_id):
            entity_registry.async_update_entity(
                entity_entry,
                new_unique_id=f"{new_prefix}{entry.entry_id}",
            )
            _LOGGER.debug(
                "Migrated WebSocket sensor unique_id: %s -> %s%s",
                old_unique_id,
                new_prefix,
                entry.entry_id,
            )

    # Determine connection type (default to local for backwards compatibility)
    connection_type = entry.data.get(CONF_CONNECTION_TYPE, CONNECTION_TYPE_LOCAL)

    # Create API client based on connection type
    # Pass get_session callback so the API can always get a fresh HA-managed session
    # instead of creating its own SSL session (which triggers blocking call warnings)
    get_session = lambda: async_get_clientsession(hass)  # noqa: E731
    if connection_type == CONNECTION_TYPE_REMOTE:
        api = EvonApi(
            engine_id=entry.data[CONF_ENGINE_ID],
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            get_session=get_session,
        )
        configuration_url = f"{EVON_REMOTE_HOST}/{entry.data[CONF_ENGINE_ID]}"
    else:
        api = EvonApi(
            host=entry.data[CONF_HOST],
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
            get_session=get_session,
        )
        configuration_url = entry.data[CONF_HOST]

    # Test connection. test_connection() returns False for transient
    # connection/API errors and re-raises EvonAuthError for auth problems.
    try:
        connected = await api.test_connection()
    except EvonRateLimitError as err:
        # Transient login throttle — retry later rather than prompting for
        # credentials the user hasn't necessarily changed.
        raise ConfigEntryNotReady(f"Evon login rate limited: {err}") from err
    except EvonAuthError as err:
        # Real credentials problem (e.g. password changed while HA was down):
        # start the reauth flow instead of leaving a dead entry.
        raise ConfigEntryAuthFailed(f"Evon authentication failed: {err}") from err
    if not connected:
        raise ConfigEntryNotReady("Failed to connect to Evon Smart Home")

    # Get options
    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    sync_areas = entry.options.get(CONF_SYNC_AREAS, DEFAULT_SYNC_AREAS)
    http_only = entry.options.get(CONF_HTTP_ONLY, DEFAULT_HTTP_ONLY)
    use_websocket = not http_only
    button_double_click_delay = entry.options.get(CONF_BUTTON_DOUBLE_CLICK_DELAY, DEFAULT_BUTTON_DOUBLE_CLICK_DELAY)

    # Create coordinator
    coordinator = EvonDataUpdateCoordinator(
        hass, api, entry, scan_interval, sync_areas, use_websocket, button_double_click_delay
    )

    # Fetch initial data
    await coordinator.async_config_entry_first_refresh()

    # Store coordinator and connection info for WebSocket
    hass.data[DOMAIN][entry.entry_id] = {
        "api": api,
        "coordinator": coordinator,
        "cameras": {},  # instance_id -> EvonCamera, populated by camera platform
        "last_options": dict(entry.options),
        "last_data": dict(entry.data),
    }

    try:
        await _async_finish_setup(hass, entry, coordinator, configuration_url, use_websocket)
    except Exception:
        # Roll back what is already running: HA only runs the entry's on-unload
        # callbacks after a failed setup, which neither stops the WebSocket nor
        # removes the hass.data entry the services iterate over.
        await _async_rollback_setup(hass, entry, coordinator, api)
        raise


async def _async_finish_setup(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: EvonDataUpdateCoordinator,
    configuration_url: str,
    use_websocket: bool,
) -> None:
    """Run the setup steps that follow the first refresh (see async_setup_entry)."""
    # Weather station: poll-only, read on its own short timer (see coordinator)
    coordinator.async_start_weather_polling()

    # Apply debug logging settings
    _apply_debug_logging(entry)

    # Set up WebSocket for real-time updates (both local and remote connections)
    if use_websocket:
        # Remote connection via my.evon-smarthome.com handled in helper
        await _async_setup_websocket(hass, coordinator, entry)

    # Create hub device that child devices reference via via_device_id
    device_registry = dr.async_get(hass)
    hub_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Evon Smart Home",
        manufacturer="Evon",
        model="Smart Home Controller",
        configuration_url=configuration_url,
    )
    coordinator.hub_device_id = hub_device.id

    # Set up platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # Register services (only once per domain)
    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH):

        async def handle_refresh(call: ServiceCall) -> None:
            """Handle the refresh service call."""
            _LOGGER.info("Refresh service called - forcing data update")
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).values())
                for entry_data in entries:
                    if not isinstance(entry_data, dict) or entry_data.get("unloading"):
                        continue
                    if "coordinator" in entry_data:
                        await entry_data["coordinator"].async_refresh()

        async def handle_reconnect_websocket(call: ServiceCall) -> None:
            """Handle the reconnect websocket service call."""
            _LOGGER.info("Reconnect WebSocket service called")
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).items())
                for entry_id, entry_data in entries:
                    if (
                        not isinstance(entry_data, dict)
                        or "coordinator" not in entry_data
                        or entry_data.get("unloading")
                    ):
                        continue
                    coordinator = entry_data["coordinator"]
                    config_entry = hass.config_entries.async_get_entry(entry_id)
                    if not config_entry:
                        _LOGGER.debug("Config entry %s not found, skipping WebSocket reconnect", entry_id)
                        continue
                    if not coordinator.use_websocket:
                        _LOGGER.debug("WebSocket disabled for %s, skipping reconnect", entry_id)
                        continue
                    try:
                        await coordinator.async_shutdown_websocket()
                        await _async_setup_websocket(hass, coordinator, config_entry)
                    except Exception as err:
                        _LOGGER.error("Failed to reconnect WebSocket for %s: %s", entry_id, err)

        async def handle_set_home_state(call: ServiceCall) -> None:
            """Handle the set home state service call."""
            state = call.data["state"]  # validated by SET_HOME_STATE_SCHEMA
            evon_state = HOME_STATE_MAP[state]
            _LOGGER.info("Set home state service called: %s -> %s", state, evon_state)
            outcome = _ServiceOutcome("Set home state")
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).values())
                for entry_data in entries:
                    if not isinstance(entry_data, dict) or entry_data.get("unloading"):
                        continue
                    if "api" in entry_data:
                        try:
                            await entry_data["api"].activate_home_state(evon_state)
                        except Exception as err:
                            _LOGGER.warning("Failed to set home state: %s", err)
                            outcome.failure(err)
                        else:
                            outcome.success()
                    if "coordinator" in entry_data:
                        await _async_refresh_unless_ws(entry_data["coordinator"])
            outcome.raise_if_nothing_succeeded()

        async def handle_set_season_mode(call: ServiceCall) -> None:
            """Handle the set season mode service call."""
            mode = call.data["mode"]  # validated by SET_SEASON_MODE_SCHEMA
            is_cooling = mode == "cooling"
            _LOGGER.info("Set season mode service called: %s", mode)
            outcome = _ServiceOutcome("Set season mode")
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).values())
                for entry_data in entries:
                    if not isinstance(entry_data, dict) or entry_data.get("unloading"):
                        continue
                    if "api" in entry_data:
                        try:
                            await entry_data["api"].set_season_mode(is_cooling)
                        except Exception as err:
                            _LOGGER.warning("Failed to set season mode: %s", err)
                            outcome.failure(err)
                        else:
                            outcome.success()
                    if "coordinator" in entry_data:
                        # Always poll: the global season flag (Base.ehThermostat.IsCool)
                        # is not pushed over the WebSocket.
                        await entry_data["coordinator"].async_refresh()
            outcome.raise_if_nothing_succeeded()

        async def _bulk_api_call(
            service_name: str,
            api_method: str,
        ) -> None:
            """Execute a bulk API method across all entries."""
            _LOGGER.info("%s service called", service_name)
            outcome = _ServiceOutcome(service_name)
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).items())
                for _entry_id, entry_data in entries:
                    if (
                        not isinstance(entry_data, dict)
                        or "coordinator" not in entry_data
                        or "api" not in entry_data
                        or entry_data.get("unloading")
                    ):
                        continue
                    coordinator = entry_data["coordinator"]
                    api = entry_data["api"]
                    try:
                        await getattr(api, api_method)()
                    except Exception as err:
                        _LOGGER.warning("Failed %s: %s", service_name, err)
                        outcome.failure(err)
                    else:
                        outcome.success()
                    await _async_refresh_unless_ws(coordinator)
            outcome.raise_if_nothing_succeeded()

        async def _bulk_entity_call(
            service_name: str,
            entity_type: str,
            api_method: str,
            filter_fn: Callable[[dict[str, Any]], bool] | None = None,
            group_method: str | None = None,
        ) -> None:
            """Execute a per-entity API method across all entries.

            With ``group_method`` the controller's own group command (one request) is
            tried first per entry; the per-entity loop is the fallback when it fails
            (older controller without the group object, HTTP 404, ...). A failed
            group command counts as a failed call; a fallback call that succeeds
            makes the service successful.
            """
            _LOGGER.info("%s service called", service_name)
            outcome = _ServiceOutcome(service_name)
            async with _get_service_lock(hass):
                entries = list(hass.data.get(DOMAIN, {}).items())
                for _entry_id, entry_data in entries:
                    if (
                        not isinstance(entry_data, dict)
                        or "coordinator" not in entry_data
                        or "api" not in entry_data
                        or entry_data.get("unloading")
                    ):
                        continue
                    coordinator = entry_data["coordinator"]
                    api = entry_data["api"]
                    if group_method is not None:
                        try:
                            await getattr(api, group_method)()
                        except Exception as err:
                            _LOGGER.warning(
                                "%s: group command %s failed (%s), falling back to per-device calls",
                                service_name,
                                group_method,
                                err,
                            )
                            outcome.failure(err)
                        else:
                            outcome.success()
                            await _async_refresh_unless_ws(coordinator)
                            continue
                    if coordinator.data and entity_type in coordinator.data:
                        for entity in list(coordinator.data[entity_type]):
                            entity_id = entity.get("id")
                            if not entity_id:
                                continue
                            try:
                                validate_instance_id(entity_id)
                            except ValueError:
                                _LOGGER.warning("Invalid instance ID in bulk call: %r", entity_id)
                                continue
                            if filter_fn and not filter_fn(entity):
                                continue
                            try:
                                await getattr(api, api_method)(entity_id)
                            except Exception as err:
                                _LOGGER.warning("Failed %s for %s: %s", service_name, entity_id, err)
                                outcome.failure(err)
                            else:
                                outcome.success()
                    await _async_refresh_unless_ws(coordinator)
            outcome.raise_if_nothing_succeeded()

        async def handle_all_lights_off(call: ServiceCall) -> None:
            await _bulk_entity_call(
                "All lights off",
                ENTITY_TYPE_LIGHTS,
                "turn_off_light",
                filter_fn=lambda light: light.get("is_on"),
                group_method="all_lights_off",
            )

        async def handle_all_blinds_close(call: ServiceCall) -> None:
            await _bulk_entity_call("All blinds close", ENTITY_TYPE_BLINDS, "close_blind")

        async def handle_all_blinds_open(call: ServiceCall) -> None:
            await _bulk_entity_call("All blinds open", ENTITY_TYPE_BLINDS, "open_blind")

        async def handle_all_climate_comfort(call: ServiceCall) -> None:
            await _bulk_api_call("All climate comfort", "all_climate_comfort")

        async def handle_all_climate_eco(call: ServiceCall) -> None:
            await _bulk_api_call("All climate eco", "all_climate_eco")

        async def handle_all_climate_away(call: ServiceCall) -> None:
            await _bulk_api_call("All climate away", "all_climate_away")

        async def handle_start_recording(call: ServiceCall) -> None:
            """Handle the start recording service call."""
            # entity_id and duration are validated by START_RECORDING_SCHEMA.
            entity_id = call.data["entity_id"]
            duration = call.data.get("duration")
            camera_entity = _get_camera_entity_or_raise(hass, entity_id)
            await camera_entity.async_start_recording(duration=duration)

        async def handle_stop_recording(call: ServiceCall) -> None:
            """Handle the stop recording service call."""
            entity_id = call.data["entity_id"]  # validated by STOP_RECORDING_SCHEMA
            camera_entity = _get_camera_entity_or_raise(hass, entity_id)
            await camera_entity.async_stop_recording()

        # Admin only (SETUP-15): each call forces a full poll or a WebSocket re-login;
        # in a loop that keeps the controller saturated (AGENTS.md Note #7).
        async_register_admin_service(hass, DOMAIN, SERVICE_REFRESH, handle_refresh)
        async_register_admin_service(hass, DOMAIN, SERVICE_RECONNECT_WEBSOCKET, handle_reconnect_websocket)
        hass.services.async_register(
            DOMAIN, SERVICE_SET_HOME_STATE, handle_set_home_state, schema=SET_HOME_STATE_SCHEMA
        )
        hass.services.async_register(
            DOMAIN, SERVICE_SET_SEASON_MODE, handle_set_season_mode, schema=SET_SEASON_MODE_SCHEMA
        )
        hass.services.async_register(DOMAIN, SERVICE_ALL_LIGHTS_OFF, handle_all_lights_off)
        hass.services.async_register(DOMAIN, SERVICE_ALL_BLINDS_CLOSE, handle_all_blinds_close)
        hass.services.async_register(DOMAIN, SERVICE_ALL_BLINDS_OPEN, handle_all_blinds_open)
        hass.services.async_register(DOMAIN, SERVICE_ALL_CLIMATE_COMFORT, handle_all_climate_comfort)
        hass.services.async_register(DOMAIN, SERVICE_ALL_CLIMATE_ECO, handle_all_climate_eco)
        hass.services.async_register(DOMAIN, SERVICE_ALL_CLIMATE_AWAY, handle_all_climate_away)
        hass.services.async_register(
            DOMAIN, SERVICE_START_RECORDING, handle_start_recording, schema=START_RECORDING_SCHEMA
        )
        hass.services.async_register(
            DOMAIN, SERVICE_STOP_RECORDING, handle_stop_recording, schema=STOP_RECORDING_SCHEMA
        )

    # Register frontend card static path + authenticated recordings view
    # (once per HA instance).
    frontend_key = f"{DOMAIN}_frontend_registered"
    if frontend_key not in hass.data:
        from homeassistant.components.http import StaticPathConfig

        from .recordings import prepare_recordings_dir
        from .recordings_view import EvonRecordingsView

        # Inside HA's local media dir (/media on HAOS) so the media browser finds
        # them; also migrates recordings from the pre-1.23.0 <config>/media location.
        recordings_dir = str(await hass.async_add_executor_job(prepare_recordings_dir, hass))

        # The card JS is public (no secrets); a static path is fine for it.
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    "/evon/evon-camera-recording-card.js",
                    hass.config.path("custom_components/evon/www/evon-camera-recording-card.js"),
                    cache_headers=False,
                ),
            ]
        )
        # Recordings are served through an authenticated view rather than a
        # static path: static paths bypass HA auth, which would expose camera
        # footage to anyone who can reach the HA port. The view accepts a bearer
        # token or an auth/sign_path signed URL (used by the card for inline
        # playback); footage also stays browsable via media_source (auth-gated).
        hass.http.register_view(EvonRecordingsView(recordings_dir))
        hass.data[frontend_key] = True

    # Clean up stale entities only on initial setup with successful, complete data.
    # Skip when the poll dropped instances via a transient fetch error, otherwise
    # those entities look "stale" and get deleted (losing their registry
    # customizations); cleanup runs on the next clean setup instead.
    if coordinator.last_update_success and coordinator.data is not None:
        if coordinator.last_poll_had_partial_failures:
            _LOGGER.info(
                "Skipping stale-entity cleanup: the setup poll had partial "
                "instance-fetch failures (entities could be transiently missing)"
            )
        else:
            await _async_cleanup_stale_entities(hass, entry, coordinator)

    # Register update listener for options changes
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Stop polling and the WebSocket on HA shutdown (entries are not unloaded then)
    entry.async_on_unload(_async_register_hass_stop(hass, entry.entry_id, coordinator))


async def _async_rollback_setup(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: EvonDataUpdateCoordinator,
    api: EvonApi,
) -> None:
    """Undo a setup that failed after the first refresh (SETUP-1).

    Each step is best-effort so the original exception is the one HA reports.
    """
    try:
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Unloading platforms after a failed setup failed", exc_info=True)
    try:
        await coordinator.async_shutdown()
        await coordinator.async_shutdown_websocket()
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Stopping the WebSocket after a failed setup failed", exc_info=True)
    try:
        await api.close()
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Closing the API after a failed setup failed", exc_info=True)
    domain_data = hass.data.get(DOMAIN, {})
    domain_data.pop(entry.entry_id, None)
    if not domain_data:
        _async_remove_services(hass)


@callback
def _async_remove_services(hass: HomeAssistant) -> None:
    """Unregister every Evon service (when no entry is left)."""
    for service_name in (
        SERVICE_REFRESH,
        SERVICE_RECONNECT_WEBSOCKET,
        SERVICE_SET_HOME_STATE,
        SERVICE_SET_SEASON_MODE,
        SERVICE_ALL_LIGHTS_OFF,
        SERVICE_ALL_BLINDS_CLOSE,
        SERVICE_ALL_BLINDS_OPEN,
        SERVICE_ALL_CLIMATE_COMFORT,
        SERVICE_ALL_CLIMATE_ECO,
        SERVICE_ALL_CLIMATE_AWAY,
        SERVICE_START_RECORDING,
        SERVICE_STOP_RECORDING,
    ):
        hass.services.async_remove(DOMAIN, service_name)


def _extract_instance_id_from_unique_id(unique_id: str, entry_id: str) -> str | None:
    """Extract the Evon instance ID from an entity's unique_id.

    Our entities use formats like:
    - evon_light_{instance_id}
    - evon_cover_{instance_id}
    - evon_climate_{instance_id}
    - evon_switch_{instance_id}
    - evon_radiator_{instance_id}
    - evon_valve_{instance_id}
    - evon_security_door_{instance_id}[_call]
    - evon_intercom_{instance_id}[_connection]
    - evon_scene_{instance_id}
    - evon_identify_{instance_id}
    - evon_open_door_{instance_id}
    - evon_camera_{instance_id}
    - evon_snapshot_{door_id}_{index}
    - evon_temp_{instance_id}
    - evon_meter_{key}_{instance_id}
    - evon_{key}_{instance_id} (air quality)
    - evon_home_state_{entry_id} (special)
    - evon_season_mode_{entry_id} (special)
    - evon_websocket_{entry_id} (special)

    Returns the instance_id or None if it can't be extracted.
    """
    if not unique_id or not unique_id.startswith("evon_"):
        return None

    # Special entities that use entry_id instead of instance_id - skip these.
    # websocket_status / websocket_latency are diagnostic entities keyed on the
    # entry_id (not an Evon instance); list them explicitly so they are never
    # treated as stale rather than relying on the entry_id happening to lack a dot.
    special_prefixes = (
        f"evon_home_state_{entry_id}",
        f"evon_season_mode_{entry_id}",
        f"evon_websocket_status_{entry_id}",
        f"evon_websocket_latency_{entry_id}",
        f"evon_websocket_{entry_id}",
    )
    if unique_id in special_prefixes or unique_id.startswith(special_prefixes):
        return None

    # Weather entities are never judged stale here: a proxy station lives on the
    # shared controller (read through the Home Connect proxy), not in this
    # controller's instance list, and a local Apps.WeatherStation is exempt by the
    # same prefix rule. Without this, a dotted station ID would reach the
    # air-quality fallback below and the entity would be removed.
    if unique_id.startswith("evon_weather_"):
        return None

    # Known type prefixes - order matters (longer prefixes first to avoid partial matches)
    type_prefixes = [
        "evon_energy_this_month_",
        "evon_energy_today_",
        "evon_security_door_",
        "evon_camera_recording_",
        "evon_open_door_",
        "evon_doorbell_",
        "evon_intercom_",
        "evon_snapshot_",
        "evon_radiator_",
        "evon_identify_",
        "evon_button_",
        "evon_climate_",
        "evon_camera_",
        "evon_switch_",
        "evon_cover_",
        "evon_light_",
        "evon_scene_",
        "evon_valve_",
        "evon_meter_",
        "evon_temp_",
    ]

    for prefix in type_prefixes:
        if unique_id.startswith(prefix):
            remainder = unique_id[len(prefix) :]
            # Handle suffixes like _call, _connection, _power, _energy, etc.
            # Instance IDs can contain dots (e.g., SC1_M01.Light1)
            # Strip known suffixes
            for suffix in (
                "_call",
                "_connection",
                "_power",
                "_energy",
                "_co2",
                "_humidity",
                "_temperature",
                "_pm25",
                "_pm10",
                "_voc",
            ):
                if remainder.endswith(suffix):
                    remainder = remainder[: -len(suffix)]
                    break
            # For meter sensors, the format is evon_meter_{key}_{instance_id}
            # Known meter sensor keys from SMART_METER_SENSORS (ordered longest first)
            if prefix == "evon_meter_":
                meter_keys = [
                    "feed_in_month_",
                    "feed_in_today_",
                    "feed_in_energy_",
                    "energy_month_",
                    "energy_today_",
                    "energy_24h_",
                    "voltage_l1_",
                    "voltage_l2_",
                    "voltage_l3_",
                    "current_l1_",
                    "current_l2_",
                    "current_l3_",
                    "frequency_",
                    "energy_",
                    "power_",
                ]
                for key in meter_keys:
                    if remainder.startswith(key):
                        return remainder[len(key) :]
                # Fallback: try to find a part with a dot (old format)
                parts = remainder.split("_")
                for i, part in enumerate(parts):
                    if "." in part:
                        return "_".join(parts[i:])
                # Can't reliably extract - return None to skip this entity
                _LOGGER.debug("Cannot extract instance_id from meter unique_id: %s", unique_id)
                return None
            # For snapshot, format is evon_snapshot_{door_id}_{index}
            if prefix == "evon_snapshot_":
                # Remove the trailing index (last underscore-separated number)
                parts = remainder.rsplit("_", 1)
                if len(parts) == 2 and parts[1].isdigit():
                    return parts[0]
                return remainder
            return remainder

    # Fallback for air quality sensors: evon_{key}_{instance_id}
    # These don't have a specific type prefix
    parts = unique_id.split("_")
    if len(parts) >= 3:
        # Try to find the instance_id (contains a dot)
        for i, part in enumerate(parts[1:], 1):
            if "." in part:
                return "_".join(parts[i:])

    return None


async def _async_cleanup_stale_entities(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: EvonDataUpdateCoordinator,
) -> None:
    """Remove entities that no longer exist in Evon."""
    if not coordinator.data:
        return

    # Collect all current device IDs from coordinator data
    current_device_ids: set[str] = set()
    for entity_type in [
        ENTITY_TYPE_LIGHTS,
        ENTITY_TYPE_BLINDS,
        ENTITY_TYPE_CLIMATES,
        ENTITY_TYPE_SWITCHES,
        ENTITY_TYPE_SMART_METERS,
        ENTITY_TYPE_AIR_QUALITY,
        ENTITY_TYPE_VALVES,
        ENTITY_TYPE_BATHROOM_RADIATORS,
        ENTITY_TYPE_SCENES,
        ENTITY_TYPE_SECURITY_DOORS,
        ENTITY_TYPE_INTERCOMS,
        ENTITY_TYPE_CAMERAS,
        ENTITY_TYPE_BUTTON_EVENTS,
    ]:
        if entity_type in coordinator.data:
            for device in coordinator.data[entity_type]:
                current_device_ids.add(device["id"])

    # Get entity registry
    entity_registry = er.async_get(hass)

    # Collect light instance IDs for relay migration detection
    light_device_ids: set[str] = set()
    if ENTITY_TYPE_LIGHTS in coordinator.data:
        for device in coordinator.data[ENTITY_TYPE_LIGHTS]:
            light_device_ids.add(device["id"])

    # Find entities belonging to this config entry
    entities_to_remove: list[str] = []
    migrated_relay_entities: list[str] = []
    for entity_entry in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        unique_id = entity_entry.unique_id
        if not unique_id:
            continue

        # Extract the instance_id from the unique_id
        instance_id = _extract_instance_id_from_unique_id(unique_id, entry.entry_id)
        if instance_id is None:
            # Special entity or unrecognized format - skip
            continue

        # v1.20.0 migration: relay outputs moved from switch to light platform
        # Detect old switch entities whose instance_id now exists as a light
        if unique_id.startswith("evon_switch_") and instance_id in light_device_ids:
            migrated_relay_entities.append(entity_entry.entity_id)
            _LOGGER.debug(
                "Marking migrated relay entity for removal: %s -> light platform (instance_id: %s)",
                entity_entry.entity_id,
                instance_id,
            )
            continue

        # Check if this device still exists
        if instance_id not in current_device_ids:
            entities_to_remove.append(entity_entry.entity_id)
            _LOGGER.debug("Marking stale entity for removal: %s (instance_id: %s)", entity_entry.entity_id, instance_id)

    # Remove stale entities
    for entity_id in entities_to_remove:
        _LOGGER.info("Removing stale entity: %s", entity_id)
        entity_registry.async_remove(entity_id)

    if entities_to_remove:
        _LOGGER.info("Cleaned up %d stale entities from Evon integration", len(entities_to_remove))
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"{REPAIR_STALE_ENTITIES_CLEANED}_{entry.entry_id}",
            config_entry_id=entry.entry_id,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="stale_entities_cleaned",
            translation_placeholders={
                "count": str(len(entities_to_remove)),
                "entities": ", ".join(entities_to_remove[:5]) + ("..." if len(entities_to_remove) > 5 else ""),
            },
        )

    # Remove migrated relay switch entities and notify user
    for entity_id in migrated_relay_entities:
        _LOGGER.info("Removing migrated relay entity: %s (now on light platform)", entity_id)
        entity_registry.async_remove(entity_id)

    if migrated_relay_entities:
        _LOGGER.info(
            "Migrated %d relay entities from switch to light platform",
            len(migrated_relay_entities),
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"{REPAIR_RELAY_MIGRATED}_{entry.entry_id}",
            config_entry_id=entry.entry_id,
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=REPAIR_RELAY_MIGRATED,
            translation_placeholders={
                "count": str(len(migrated_relay_entities)),
                "entities": ", ".join(migrated_relay_entities),
            },
        )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle config entry updates (options and data).

    Debug logging is applied instantly. All other option changes (scan interval,
    sync areas, WebSocket mode, non-dimmable lights) and any data change
    (reconfigure / reauth: host, credentials, connection type) are applied via a
    full reload to ensure consistent state. The reconfigure and reauth flows rely
    on this listener for the reload — they must not reload themselves, HA reports
    that as deprecated for integrations with an update listener (breaks 2026.12).
    """
    # Apply debug logging immediately (takes effect without reload)
    _apply_debug_logging(entry)

    # Skip reload if only debug logging options changed
    debug_keys = {CONF_DEBUG_API, CONF_DEBUG_WEBSOCKET, CONF_DEBUG_COORDINATOR}
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    old_options = entry_data.get("last_options", {})

    old_non_debug = {k: v for k, v in old_options.items() if k not in debug_keys}
    new_non_debug = {k: v for k, v in entry.options.items() if k not in debug_keys}
    data_changed = dict(entry.data) != entry_data.get("last_data", {})

    if old_non_debug != new_non_debug or data_changed:
        await hass.config_entries.async_reload(entry.entry_id)
    else:
        # Update stored options for next comparison
        if isinstance(entry_data, dict):
            entry_data["last_options"] = dict(entry.options)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unload a config entry."""
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)

    # Mark entry as unloading so services won't access partially-unloaded data
    # while platforms tear down. The WS/API stay up during this window so
    # entities keep a valid data source until they are removed.
    if entry_data is not None:
        entry_data["unloading"] = True

    try:
        await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    except Exception:
        # Any unload failure (ConfigEntryError for a platform that did not unload,
        # or an exception from a platform's own unload): HA logs the re-raised
        # exception and marks the entry FAILED_UNLOAD — it cannot be reloaded until
        # an HA restart, and platforms that did unload have lost their entities.
        # Keep the WS/API and credentials and clear the unloading flag, so the
        # entities that are still there keep getting updates and the services keep
        # working until that restart instead of a dead WS with wiped credentials.
        if entry_data is not None:
            entry_data["unloading"] = False
        raise

    # Platform unload succeeded — now it's safe to tear down the connection.
    if entry_data is not None:
        coordinator: EvonDataUpdateCoordinator | None = entry_data.get("coordinator")
        if coordinator:
            await coordinator.async_shutdown_websocket()
        api: EvonApi | None = entry_data.get("api")
        if api:
            await api.close()

        hass.data[DOMAIN].pop(entry.entry_id)

        # Unregister services when the last config entry is unloaded
        if not hass.data[DOMAIN]:
            _async_remove_services(hass)
            _LOGGER.debug("Unregistered all Evon services (last entry removed)")


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow deleting a device from the UI only when Evon no longer provides it (SETUP-10).

    Stale cleanup removes entities but leaves their device behind. A device may be
    deleted when the entry is loaded (so the controller's current data is known),
    it is not the hub, none of its identifiers is an instance the coordinator
    reports, and none of its entities is currently provided (live state).
    """
    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    coordinator: EvonDataUpdateCoordinator | None = (
        entry_data.get("coordinator") if isinstance(entry_data, dict) else None
    )
    if coordinator is None or not coordinator.data:
        return False

    identifiers = {value for domain, value in device_entry.identifiers if domain == DOMAIN}
    if entry.entry_id in identifiers:
        return False

    current_ids: set[str] = set()
    for value in coordinator.data.values():
        if isinstance(value, list):
            current_ids.update(item["id"] for item in value if isinstance(item, dict) and item.get("id"))
    if identifiers & current_ids:
        return False

    entity_registry = er.async_get(hass)
    for entity_entry in er.async_entries_for_device(entity_registry, device_entry.id, include_disabled_entities=True):
        state = hass.states.get(entity_entry.entity_id)
        if state is not None and not state.attributes.get("restored"):
            return False
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Handle removal of a config entry.

    This is called when the user removes the integration completely. Home
    Assistant itself clears the entry's devices and entities.
    """
    # Clean up any repair issues for this entry. Issues created since 1.25.0 carry
    # config_entry_id and HA deletes them itself; this also covers issues an older
    # version created without it.
    ir.async_delete_issue(hass, DOMAIN, f"{REPAIR_STALE_ENTITIES_CLEANED}_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, f"{REPAIR_RELAY_MIGRATED}_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, f"{REPAIR_CONNECTION_FAILED}_{entry.entry_id}")
    ir.async_delete_issue(hass, DOMAIN, f"{REPAIR_WEBSOCKET_DISCONNECTED}_{entry.entry_id}")


async def async_migrate_entry(hass: HomeAssistant, config_entry: ConfigEntry) -> None:
    """Migrate old config entry to new version.

    Home Assistant itself refuses an entry whose version is newer than
    `EvonConfigFlow.VERSION` (MIGRATION_ERROR) before calling this, so only
    older versions arrive here.
    """
    _LOGGER.debug("Migrating Evon config entry from version %s", config_entry.version)

    while config_entry.version < 3:
        if config_entry.version == 1:
            # Migration from v1 to v2
            # v2 adds non_dimmable_lights option (defaults to empty list, no action needed)
            _LOGGER.info("Migrating Evon config entry from version 1 to 2")
            hass.config_entries.async_update_entry(config_entry, version=2, minor_version=0)
            _LOGGER.info("Migration to version 2 successful")
        elif config_entry.version == 2:
            # Migration from v2 to v3
            # v3 adds connection_type (defaults to local for existing configs)
            _LOGGER.info("Migrating Evon config entry from version 2 to 3")
            new_data = dict(config_entry.data)
            new_data[CONF_CONNECTION_TYPE] = CONNECTION_TYPE_LOCAL
            hass.config_entries.async_update_entry(config_entry, data=new_data, version=3, minor_version=0)
            _LOGGER.info("Migration to version 3 successful")
        else:
            break
