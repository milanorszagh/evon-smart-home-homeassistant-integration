"""Light platform for Evon Smart Home integration."""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import EvonApi, EvonApiError
from .base_entity import EvonEntity
from .const import (
    CONF_NON_DIMMABLE_LIGHTS,
    DOMAIN,
    ENTITY_TYPE_LIGHTS,
    OPTIMISTIC_STATE_TOLERANCE,
    POST_COMMAND_QUIESCE_PERIOD,
)
from .coordinator import EvonDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


def _evon_to_ha_brightness(evon_brightness: float) -> int:
    """Convert an Evon brightness (0-100 %) to Home Assistant's 0-255 scale."""
    return round(evon_brightness * 255 / 100)


def _ha_to_evon_brightness(ha_brightness: float) -> int:
    """Convert an HA brightness (0-255) to Evon %, clamped to 1-100 (HA 1 must not become 0 %)."""
    return max(1, min(100, round(ha_brightness * 100 / 255)))


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Evon lights from a config entry."""
    coordinator: EvonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    api: EvonApi = hass.data[DOMAIN][entry.entry_id]["api"]

    entities = []
    if coordinator.data and ENTITY_TYPE_LIGHTS in coordinator.data:
        for light in coordinator.data[ENTITY_TYPE_LIGHTS]:
            entities.append(
                EvonLight(
                    coordinator,
                    light["id"],
                    light["name"],
                    light.get("room_name", ""),
                    entry,
                    api,
                )
            )

    if entities:
        async_add_entities(entities)


class EvonLight(EvonEntity, LightEntity):
    """Representation of an Evon light."""

    _attr_icon = "mdi:lightbulb"
    _entity_type = ENTITY_TYPE_LIGHTS

    def __init__(
        self,
        coordinator: EvonDataUpdateCoordinator,
        instance_id: str,
        name: str,
        room_name: str,
        entry: ConfigEntry,
        api: EvonApi,
    ) -> None:
        """Initialize the light."""
        super().__init__(coordinator, instance_id, name, room_name, entry, api)
        self._attr_name = None  # Use device name
        self._attr_unique_id = f"evon_light_{instance_id}"

        # Check if this light supports dimming (from coordinator data and options)
        data = self._get_data()
        supports_dimming = data.get("supports_dimming", True) if data else True
        non_dimmable_lights = entry.options.get(CONF_NON_DIMMABLE_LIGHTS, [])
        self._is_dimmable = supports_dimming and instance_id not in non_dimmable_lights

        # Check if this light supports color temperature from coordinator data
        self._supports_color_temp = data.get("supports_color_temp", False) if data else False

        if self._supports_color_temp:
            self._attr_color_mode = ColorMode.COLOR_TEMP
            self._attr_supported_color_modes = {ColorMode.COLOR_TEMP}
        elif self._is_dimmable:
            self._attr_color_mode = ColorMode.BRIGHTNESS
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
        else:
            self._attr_color_mode = ColorMode.ONOFF
            self._attr_supported_color_modes = {ColorMode.ONOFF}

        # Optimistic state to prevent UI flicker during updates
        self._optimistic_is_on: bool | None = None
        self._optimistic_brightness: int | None = None  # HA scale 0-255
        self._optimistic_color_temp_kelvin: int | None = None
        # Store last known brightness for optimistic turn_on (HA scale 0-255)
        self._last_brightness: int | None = None

    def _reset_optimistic_state(self) -> None:
        """Reset light-specific optimistic state fields."""
        self._optimistic_is_on = None
        self._optimistic_brightness = None
        self._optimistic_color_temp_kelvin = None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for this light."""
        if self._supports_color_temp:
            model = "RGBW Light"
        elif self._is_dimmable:
            model = "Dimmable Light"
        else:
            model = "Light"
        return self._build_device_info(model)

    @property
    def is_on(self) -> bool:
        """Return true if the light is on."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_is_on is not None:
            return self._optimistic_is_on

        data = self._get_data()
        if data:
            return data.get("is_on", False)
        return False

    @property
    def brightness(self) -> int | None:
        """Return the brightness of the light (0-255)."""
        # Non-dimmable lights don't report brightness
        if not self._is_dimmable and not self._supports_color_temp:
            return None

        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_brightness is not None:
            return self._optimistic_brightness

        data = self._get_data()
        if data:
            # Evon uses 0-100, Home Assistant uses 0-255
            evon_brightness = data.get("brightness", 0)
            return _evon_to_ha_brightness(evon_brightness)
        return None

    @property
    def color_temp_kelvin(self) -> int | None:
        """Return the color temperature in Kelvin."""
        if not self._supports_color_temp:
            return None

        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_color_temp_kelvin is not None:
            return self._optimistic_color_temp_kelvin

        data = self._get_data()
        if data and data.get("color_temp") is not None:
            kelvin = data["color_temp"]
            if kelvin > 0:
                return kelvin
        return None

    @property
    def min_color_temp_kelvin(self) -> int | None:  # type: ignore[override]
        """Return the minimum color temperature in Kelvin."""
        if not self._supports_color_temp:
            return None

        data = self._get_data()
        if data and data.get("min_color_temp") is not None:
            return data["min_color_temp"]
        return None

    @property
    def max_color_temp_kelvin(self) -> int | None:  # type: ignore[override]
        """Return the maximum color temperature in Kelvin."""
        if not self._supports_color_temp:
            return None

        data = self._get_data()
        if data and data.get("max_color_temp") is not None:
            return data["max_color_temp"]
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self._get_data()
        if data:
            is_on = self.is_on
            evon_brightness = data.get("brightness", 0)
            attrs["brightness_pct"] = evon_brightness if is_on else 0
            # When a dimmable light is off, override HA's brightness=None with 0.
            # Physical switches and the evon app turn off the relay without resetting
            # ScaledBrightness, so without this the HA frontend shows the stale
            # pre-off brightness level until the page is reloaded.
            if (self._is_dimmable or self._supports_color_temp) and not is_on:
                attrs[ATTR_BRIGHTNESS] = 0
        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on the light."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        # Check actual state from coordinator (before setting optimistic state)
        data = self._get_data()
        actual_is_on = data.get("is_on", False) if data else False
        device_reported_target = self._device_reports_turn_on_target(data, kwargs)

        # Set optimistic values immediately to prevent UI flicker
        self._optimistic_is_on = True
        if ATTR_BRIGHTNESS in kwargs and (self._is_dimmable or self._supports_color_temp):
            # User explicitly set brightness - use that value
            self._optimistic_brightness = kwargs[ATTR_BRIGHTNESS]
        elif self._last_brightness is not None and (self._is_dimmable or self._supports_color_temp):
            # Use last known brightness for smooth animation during turn-on
            # Note: _last_brightness is NOT updated during turn-off to avoid corruption
            # from Evon's turn-off animation (87% → 0%)
            self._optimistic_brightness = self._last_brightness
        if ATTR_COLOR_TEMP_KELVIN in kwargs and self._supports_color_temp:
            self._optimistic_color_temp_kelvin = kwargs[ATTR_COLOR_TEMP_KELVIN]
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        # For non-dimmable lights that are already on, skip the API call.
        # This handles combined lights (Evon relay + Govee) where:
        # - Evon controls power (on/off only)
        # - Another device (e.g., Govee) handles dimming
        # When user adjusts brightness on a light group, HA calls turn_on() on all
        # members. We skip the redundant call to Evon since the light is already on.
        if not self._is_dimmable and not self._supports_color_temp and actual_is_on:
            _LOGGER.debug("Skipping API call for non-dimmable light %s (already on)", self._instance_id)
            return

        try:
            # Handle color temperature change
            if ATTR_COLOR_TEMP_KELVIN in kwargs and self._supports_color_temp:
                kelvin = kwargs[ATTR_COLOR_TEMP_KELVIN]
                await self._api.set_light_color_temp(self._instance_id, kelvin)

            # Handle brightness change
            if ATTR_BRIGHTNESS in kwargs and (self._is_dimmable or self._supports_color_temp):
                # Convert from Home Assistant 0-255 to Evon 0-100 and clamp to valid range
                brightness = _ha_to_evon_brightness(kwargs[ATTR_BRIGHTNESS])
                await self._api.set_light_brightness(self._instance_id, brightness)
            elif ATTR_COLOR_TEMP_KELVIN not in kwargs or not actual_is_on:
                # Plain turn-on, or a colour-temperature-only turn_on of a light that
                # is off: light.turn_on must switch it on, SetColorTemp alone may not.
                await self._api.turn_on_light(self._instance_id)
        except EvonApiError as err:
            # Reset optimistic state so UI shows actual device state
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    def _device_reports_turn_on_target(self, data: dict[str, Any] | None, kwargs: dict[str, Any]) -> bool:
        """Return True if the device already reported the state turn_on would set.

        Reads the coordinator data (values the device reported), never the
        optimistic state or the last command sent. Colour-temperature changes
        always count as "not reported", so they keep the recheck.
        """
        if not data or data.get("is_on") is not True:
            return False
        if ATTR_COLOR_TEMP_KELVIN in kwargs and self._supports_color_temp:
            return False
        if ATTR_BRIGHTNESS in kwargs and (self._is_dimmable or self._supports_color_temp):
            reported = data.get("brightness")
            if not isinstance(reported, int | float):
                return False
            target = _ha_to_evon_brightness(kwargs[ATTR_BRIGHTNESS])
            return round(reported) == target
        return True

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the light."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        data = self._get_data()
        device_reported_target = bool(data) and data.get("is_on") is False
        # Set optimistic value immediately to prevent UI flicker
        self._optimistic_is_on = False
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        try:
            await self._api.turn_off_light(self._instance_id)
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._cancel_post_command_recheck_if_data_changed()

        # Clear optimistic state when coordinator data matches expected value.
        # Run this BEFORE the quiesce early-return so a WS event that confirms
        # the command (matching values) lifts the entity out of quiesce promptly
        # instead of waiting for the next update after the 5s window.
        data = self._get_data()
        if data:
            all_cleared = True

            # Save last known brightness when light is on (for optimistic turn_on)
            # BUT: Only save when NO optimistic state is active - this prevents
            # corruption from both turn-on and turn-off animations
            if (
                data.get("is_on", False)
                and (self._is_dimmable or self._supports_color_temp)
                and self._optimistic_state_set_at is None
            ):
                evon_brightness = data.get("brightness", 0)
                if evon_brightness > 0:
                    self._last_brightness = _evon_to_ha_brightness(evon_brightness)

            if self._optimistic_is_on is not None:
                actual_is_on = data.get("is_on", False)
                if actual_is_on == self._optimistic_is_on:
                    self._optimistic_is_on = None
                else:
                    all_cleared = False

            if self._optimistic_brightness is not None:
                evon_brightness = data.get("brightness", 0)
                actual_brightness = _evon_to_ha_brightness(evon_brightness)
                if abs(actual_brightness - self._optimistic_brightness) <= OPTIMISTIC_STATE_TOLERANCE:
                    self._optimistic_brightness = None
                else:
                    all_cleared = False

            if self._optimistic_color_temp_kelvin is not None:
                actual_kelvin = data.get("color_temp")
                if (
                    actual_kelvin
                    and actual_kelvin > 0
                    and abs(actual_kelvin - self._optimistic_color_temp_kelvin) <= OPTIMISTIC_STATE_TOLERANCE
                ):
                    self._optimistic_color_temp_kelvin = None
                else:
                    # No usable reading yet (color_temp None/0, e.g. a poll rebuild
                    # with the detail missing) or still mismatched: keep the
                    # optimistic value protected. Without this else the timestamp
                    # would be cleared while _optimistic_color_temp_kelvin stayed
                    # set, disabling the 30s backstop and sticking the UI on the
                    # commanded kelvin indefinitely.
                    all_cleared = False

            if all_cleared:
                self._optimistic_state_set_at = None

        # During quiesce window, skip async_write_ha_state to prevent attribute
        # flicker from intermediate WS frames during Evon's ~2.3s fade animation
        # (extra_state_attributes reads raw brightness from coordinator data).
        if (
            self._optimistic_state_set_at is not None
            and time.monotonic() - self._optimistic_state_set_at < POST_COMMAND_QUIESCE_PERIOD
        ):
            return

        super()._handle_coordinator_update()

    async def async_will_remove_from_hass(self) -> None:
        """Cancel any pending recheck when entity is removed."""
        self._cleanup_post_command_recheck()
        await super().async_will_remove_from_hass()
