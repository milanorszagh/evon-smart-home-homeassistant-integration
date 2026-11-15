"""Climate platform for Evon Smart Home integration."""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import EvonApi, EvonApiError
from .base_entity import EntityData, EvonEntity
from .const import (
    CLIMATE_PRESET_AWAY,
    CLIMATE_PRESET_COMFORT,
    CLIMATE_PRESET_ECO,
    DEFAULT_MAX_TEMP,
    DEFAULT_MIN_TEMP,
    DOMAIN,
    ENTITY_TYPE_CLIMATES,
    EVON_PRESET_COOLING,
    EVON_PRESET_HEATING,
    POST_COMMAND_QUIESCE_PERIOD,
)
from .coordinator import EvonDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# Preset modes list
PRESET_MODES = [CLIMATE_PRESET_COMFORT, CLIMATE_PRESET_ECO, CLIMATE_PRESET_AWAY]

# Half the 0.1 °C step the API sends: a reported target within this distance of
# the commanded value confirms it (absorbs float noise in the controller's reply).
TEMPERATURE_CONFIRM_TOLERANCE = 0.05


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Evon climate entities from a config entry."""
    coordinator: EvonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    api: EvonApi = hass.data[DOMAIN][entry.entry_id]["api"]

    entities = []
    if coordinator.data and ENTITY_TYPE_CLIMATES in coordinator.data:
        for climate in coordinator.data[ENTITY_TYPE_CLIMATES]:
            entities.append(
                EvonClimate(
                    coordinator,
                    climate["id"],
                    climate["name"],
                    climate.get("room_name", ""),
                    entry,
                    api,
                )
            )

    if entities:
        async_add_entities(entities)


class EvonClimate(EvonEntity, ClimateEntity):
    """Representation of an Evon climate control."""

    _attr_icon = "mdi:thermostat"
    _entity_type = ENTITY_TYPE_CLIMATES
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    native_current_temperature = EntityData("current_temperature")
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    _attr_preset_modes = PRESET_MODES
    # TURN_ON/TURN_OFF flags intentionally omitted — Evon climate cannot be turned
    # on/off directly. The system controls heating/cooling automatically based on
    # target vs current temperature. HVACMode.OFF maps to freeze protection mode
    # (a low target temp), not a real power off. Without the flags, HA correctly
    # won't offer climate.turn_on/turn_off/toggle services for this entity.

    def __init__(
        self,
        coordinator: EvonDataUpdateCoordinator,
        instance_id: str,
        name: str,
        room_name: str,
        entry: ConfigEntry,
        api: EvonApi,
    ) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator, instance_id, name, room_name, entry, api)
        self._attr_name = None  # Use device name
        self._attr_unique_id = f"evon_climate_{instance_id}"
        # Optimistic state to prevent UI flicker during updates
        self._optimistic_preset: str | None = None
        self._optimistic_target_temp: float | None = None
        self._optimistic_hvac_mode: HVACMode | None = None

    def _reset_optimistic_state(self) -> None:
        """Reset climate-specific optimistic state fields."""
        self._optimistic_preset = None
        self._optimistic_target_temp = None
        self._optimistic_hvac_mode = None

    @property
    def hvac_modes(self) -> list[HVACMode]:
        """Return the list of available HVAC modes."""
        data = self._get_data()
        # COOL is also listed while the room reports CoolingMode (it mirrors the
        # global season), so the hvac_mode the entity reports is always offered.
        if data and (data.get("cooling_enabled") or data.get("is_cooling")):
            return [HVACMode.HEAT, HVACMode.COOL, HVACMode.OFF]
        return [HVACMode.HEAT, HVACMode.OFF]

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for this climate control."""
        return self._build_device_info("Climate Control")

    @property
    def hvac_mode(self) -> HVACMode:
        """Return current HVAC mode."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_hvac_mode is not None:
            return self._optimistic_hvac_mode

        data = self._get_data()
        if not data:
            return HVACMode.OFF

        # Check if climate is actively running
        is_on = data.get("is_on", False)
        if not is_on:
            return HVACMode.OFF

        # Check if in cooling or heating mode
        is_cooling = data.get("is_cooling", False)
        if is_cooling:
            return HVACMode.COOL
        return HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return the current running hvac action (heating, cooling, off).

        This indicates whether the climate system is actively heating/cooling
        or off. Based on Evon's IsOn and CoolingMode properties.
        """
        data = self._get_data()
        if not data:
            return None

        is_on = data.get("is_on", False)
        if not is_on:
            return HVACAction.OFF

        # Actively heating or cooling based on per-device mode
        is_cooling = data.get("is_cooling", False)
        return HVACAction.COOLING if is_cooling else HVACAction.HEATING

    current_humidity = EntityData("humidity", transform=lambda v: int(v) if v is not None else None)

    @property
    def min_temp(self) -> float:
        """Return the minimum settable temperature.

        Never None: HA's range check and the clamp in async_set_temperature compare
        against it, so a climate whose data is missing falls back to the default.
        """
        data = self._get_data()
        value = data.get("min_temp") if data else None
        return DEFAULT_MIN_TEMP if value is None else value

    @property
    def max_temp(self) -> float:
        """Return the maximum settable temperature (never None, see min_temp)."""
        data = self._get_data()
        value = data.get("max_temp") if data else None
        return DEFAULT_MAX_TEMP if value is None else value

    @property
    def native_target_temperature(self) -> float | None:
        """Return the target temperature.

        Note: Evon may store temperatures outside the device's min/max range
        (e.g., freeze protection at 15°C when min_temp is 18°C). We clamp
        the displayed value to the allowed range to show the effective target.
        """
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_target_temp is not None:
            return self._optimistic_target_temp

        data = self._get_data()
        if data:
            temp = data.get("target_temperature")
            if temp is not None:
                # Clamp to min/max range - Evon may store values outside allowed range
                min_t = data.get("min_temp", DEFAULT_MIN_TEMP)
                max_t = data.get("max_temp", DEFAULT_MAX_TEMP)
                return max(min_t, min(max_t, temp))
        return None

    @property
    def preset_mode(self) -> str | None:
        """Return the current preset mode based on Evon's ModeSaved property.

        Note: ModeSaved values differ based on Season Mode:
        - HEATING (winter): 2=away, 3=eco, 4=comfort
        - COOLING (summer): 5=away, 6=eco, 7=comfort
        """
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_preset is not None:
            return self._optimistic_preset

        data = self._get_data()
        if not data:
            return CLIMATE_PRESET_COMFORT

        mode_saved = data.get("mode_saved", 4)

        # Use per-device is_cooling (from CoolingMode property) for consistency
        # with hvac_mode/hvac_action which also use per-device state
        is_cooling = data.get("is_cooling", False)
        if is_cooling:
            return EVON_PRESET_COOLING.get(mode_saved, CLIMATE_PRESET_COMFORT)
        return EVON_PRESET_HEATING.get(mode_saved, CLIMATE_PRESET_COMFORT)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self._get_data()
        if data:
            is_cooling = data.get("is_cooling", False)
            attrs["comfort_temperature"] = data.get("comfort_temp")
            attrs["eco_temperature"] = data.get("eco_temp")
            attrs["protection_temperature"] = data.get("protection_temp")
            attrs["evon_mode_saved"] = data.get("mode_saved")
            attrs["season_mode"] = "cooling" if is_cooling else "heating"
            attrs["cooling_enabled"] = data.get("cooling_enabled")
        return attrs

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set new target HVAC mode."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        device_reported_target = self._device_reports_preset(
            CLIMATE_PRESET_AWAY if hvac_mode == HVACMode.OFF else CLIMATE_PRESET_COMFORT
        )
        # Set optimistic value immediately to prevent UI flicker
        self._optimistic_hvac_mode = hvac_mode
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        try:
            if hvac_mode == HVACMode.OFF:
                await self._api.set_climate_freeze_protection_mode(self._instance_id)
            else:
                # Both HEAT and COOL map to comfort mode because the heating/cooling
                # distinction is controlled by the global Season Mode (per-system),
                # not per-room HVAC mode. Setting to non-OFF restores comfort preset.
                await self._api.set_climate_comfort_mode(self._instance_id)
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        # WS normally pushes the state change within ~0.8s.
        # Schedule a fallback recheck — if WS doesn't push, the recheck fires
        # after POST_COMMAND_QUIESCE_PERIOD as a self-healing safety net.
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature (and the HVAC mode first, if one is passed)."""
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            # climate.set_temperature forwards an optional hvac_mode; HA applies the
            # mode before the temperature.
            await self.async_set_hvac_mode(hvac_mode)
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        if ATTR_TEMPERATURE in kwargs:
            temperature = kwargs[ATTR_TEMPERATURE]
            # Clamp temperature to device min/max range
            temperature = max(self.min_temp, min(self.max_temp, float(temperature)))
            # The API sends the value rounded to 0.1 °C; keep the optimistic value
            # identical so the device's report can confirm it.
            temperature = round(temperature, 1)
            # Set optimistic value immediately to prevent UI flicker
            self._optimistic_target_temp = temperature
            self._set_optimistic_timestamp()
            self.async_write_ha_state()

            try:
                await self._api.set_climate_temperature(self._instance_id, temperature)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err
            # WS normally pushes the state change within ~0.8s.
            # Schedule a fallback recheck — if WS doesn't push, the recheck fires
            # after POST_COMMAND_QUIESCE_PERIOD as a self-healing safety net.
            self._schedule_post_command_recheck(recheck_snapshot)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        device_reported_target = self._device_reports_preset(preset_mode)
        # Set optimistic preset immediately to prevent UI flicker
        # Don't set optimistic target temp - let WebSocket push the actual value
        # (Evon may clamp the temp to device min/max limits)
        self._optimistic_preset = preset_mode
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        try:
            if preset_mode == CLIMATE_PRESET_COMFORT:
                await self._api.set_climate_comfort_mode(self._instance_id)
            elif preset_mode == CLIMATE_PRESET_ECO:
                await self._api.set_climate_energy_saving_mode(self._instance_id)
            elif preset_mode == CLIMATE_PRESET_AWAY:
                await self._api.set_climate_freeze_protection_mode(self._instance_id)
            else:
                _LOGGER.warning("Unrecognized preset mode %r for %s", preset_mode, self._instance_id)
                self._optimistic_preset = None
                self._optimistic_state_set_at = None
                self.async_write_ha_state()
                return
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        # WS normally pushes the state change within ~0.8s.
        # Schedule a fallback recheck — if WS doesn't push, the recheck fires
        # after POST_COMMAND_QUIESCE_PERIOD as a self-healing safety net.
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    def _device_reports_preset(self, preset: str) -> bool:
        """Return True if the device already reported ``preset`` as its mode.

        Reads the coordinator data (device-reported ModeSaved/MainState and
        CoolingMode), never the optimistic state; an unknown mode_saved value
        counts as "not reported".
        """
        data = self._get_data()
        if not data or not isinstance(data.get("is_cooling"), bool):
            return False
        preset_map = EVON_PRESET_COOLING if data["is_cooling"] else EVON_PRESET_HEATING
        return preset_map.get(data.get("mode_saved")) == preset

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._cancel_post_command_recheck_if_data_changed()

        # Clear optimistic state when coordinator data matches expected value.
        # Run BEFORE the quiesce early-return so a confirming WS event lifts
        # the entity out of quiesce promptly.
        data = self._get_data()
        if data:
            all_cleared = True

            if self._optimistic_preset is not None:
                mode_saved = data.get("mode_saved", 4)
                # Use per-device is_cooling for consistency
                is_cooling = data.get("is_cooling", False)
                if is_cooling:
                    actual_preset = EVON_PRESET_COOLING.get(mode_saved, CLIMATE_PRESET_COMFORT)
                else:
                    actual_preset = EVON_PRESET_HEATING.get(mode_saved, CLIMATE_PRESET_COMFORT)
                if actual_preset == self._optimistic_preset:
                    self._optimistic_preset = None
                else:
                    all_cleared = False

            if self._optimistic_target_temp is not None:
                actual_temp = data.get("target_temperature")
                if (
                    isinstance(actual_temp, int | float)
                    and abs(actual_temp - self._optimistic_target_temp) < TEMPERATURE_CONFIRM_TOLERANCE
                ):
                    self._optimistic_target_temp = None
                else:
                    all_cleared = False

            if self._optimistic_hvac_mode is not None:
                # Determine actual HVAC mode from coordinator data
                is_on = data.get("is_on", False)
                if not is_on:
                    actual_hvac_mode = HVACMode.OFF
                elif data.get("is_cooling", False):
                    actual_hvac_mode = HVACMode.COOL
                else:
                    actual_hvac_mode = HVACMode.HEAT

                if actual_hvac_mode == self._optimistic_hvac_mode:
                    self._optimistic_hvac_mode = None
                else:
                    all_cleared = False

            # Clear timestamp if all optimistic state has been confirmed
            if all_cleared:
                self._optimistic_state_set_at = None

        # During quiesce window, skip async_write_ha_state to prevent UI flicker
        # from stale HTTP polls or intermediate WS states.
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
