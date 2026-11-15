"""Cover platform for Evon Smart Home integration.

POSITION AND TILT CONVENTIONS
=============================

Position:
- Home Assistant: 0 = closed, 100 = open
- Evon: 0 = open, 100 = closed
- Conversion: ha_position = 100 - evon_position

Tilt (Angle):
- Home Assistant: 0 = closed (blocking light), 100 = open (horizontal)
- Evon: 0 = open (horizontal), 100 = closed (blocking light)
- Conversion: ha_tilt = 100 - evon_angle

EVON BLIND TILT BEHAVIOR - IMPORTANT NOTES
==========================================

Evon blinds have a hardware quirk where the tilt/slat orientation depends on
the last movement direction of the blind:

- After moving DOWN: angle 0 = slats OPEN (horizontal), angle 100 = slats CLOSED
- After moving UP: angle 0 = slats CLOSED, angle 100 = slats OPEN (inverted!)

This means the same angle value can produce opposite physical results depending
on whether the blind last moved up or down. This behavior is inherent to how
the blind motor controls the slats and cannot be changed.

The Evon API only provides a `SetAngle` method with values 0-100. There are no
dedicated "open tilt" or "close tilt" commands that would handle direction
automatically.

This integration converts between Evon and HA conventions (inverting the value),
but the hardware quirk means physical behavior may not always match the UI when
the blind's last movement direction was UP.

ALTERNATIVES CONSIDERED
-----------------------
A "normalization" approach was tested where the blind would automatically move
down slightly before setting tilt to ensure consistent orientation. This was
rejected because:
1. Large blinds (e.g., 3m) take significant time to move
2. The delay would negatively impact user experience
3. It would cause unexpected position changes
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import EvonApi, EvonApiError
from .base_entity import EvonEntity
from .const import (
    COVER_STOP_DELAY,
    DOMAIN,
    ENTITY_TYPE_BLINDS,
    OPTIMISTIC_STATE_TOLERANCE,
    POST_COMMAND_QUIESCE_PERIOD,
)
from .coordinator import EvonDataUpdateCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Evon covers from a config entry."""
    coordinator: EvonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    api: EvonApi = hass.data[DOMAIN][entry.entry_id]["api"]

    entities = []
    if coordinator.data and ENTITY_TYPE_BLINDS in coordinator.data:
        for blind in coordinator.data[ENTITY_TYPE_BLINDS]:
            entities.append(
                EvonCover(
                    coordinator,
                    blind["id"],
                    blind["name"],
                    blind.get("room_name", ""),
                    entry,
                    api,
                )
            )

    if entities:
        async_add_entities(entities)


class EvonCover(EvonEntity, CoverEntity):
    """Representation of an Evon blind/cover."""

    _attr_icon = "mdi:blinds"
    _entity_type = ENTITY_TYPE_BLINDS
    _attr_device_class = CoverDeviceClass.BLIND
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
        | CoverEntityFeature.OPEN_TILT
        | CoverEntityFeature.CLOSE_TILT
        | CoverEntityFeature.SET_TILT_POSITION
    )

    def __init__(
        self,
        coordinator: EvonDataUpdateCoordinator,
        instance_id: str,
        name: str,
        room_name: str,
        entry: ConfigEntry,
        api: EvonApi,
    ) -> None:
        """Initialize the cover."""
        super().__init__(coordinator, instance_id, name, room_name, entry, api)
        self._attr_name = None  # Use device name
        self._attr_unique_id = f"evon_cover_{instance_id}"
        # Optimistic state to prevent UI flicker during updates (HA scale: 0=closed, 100=open)
        self._optimistic_position: int | None = None
        self._optimistic_tilt: int | None = None
        self._optimistic_is_moving: bool | None = None
        self._optimistic_direction: str | None = None  # "opening" or "closing"

        # Check if this is a blind group (requires different API calls)
        data = self._get_data()
        self._is_group = data.get("is_group", False) if data else False

        # Initialize API caches for WebSocket control
        if data:
            api.update_blind_position(instance_id, data.get("position"))
            api.update_blind_angle(instance_id, data.get("angle", 0))

    def _reset_optimistic_state(self) -> None:
        """Reset cover-specific optimistic state fields."""
        self._optimistic_position = None
        self._optimistic_tilt = None
        self._optimistic_is_moving = None
        self._optimistic_direction = None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for this cover."""
        return self._build_device_info("Blind")

    @property
    def current_cover_position(self) -> int | None:
        """Return current position of cover (0=closed, 100=open in HA)."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_position is not None:
            return self._optimistic_position

        data = self._get_data()
        if data:
            # Evon: 0=open, 100=closed
            # Home Assistant: 0=closed, 100=open
            # A missing position is unknown (None); is_closed is then None too.
            position = data.get("position")
            if position is not None:
                return 100 - position
        return None

    @property
    def current_cover_tilt_position(self) -> int | None:
        """Return current tilt position of cover (0=closed, 100=open in HA)."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Return optimistic value if set (prevents UI flicker during updates)
        if self._optimistic_tilt is not None:
            return self._optimistic_tilt

        data = self._get_data()
        if data:
            # Evon: 0=open (horizontal), 100=closed (blocking)
            # Home Assistant: 0=closed, 100=open
            return 100 - data.get("angle", 0)
        return None

    @property
    def is_closed(self) -> bool | None:
        """Return if the cover is closed."""
        position = self.current_cover_position
        if position is not None:
            return position == 0
        return None

    @property
    def is_opening(self) -> bool:
        """Return if the cover is opening."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Use optimistic direction if set
        if self._optimistic_is_moving is not None and self._optimistic_direction is not None:
            return self._optimistic_is_moving and self._optimistic_direction == "opening"
        # Fallback: Evon API doesn't provide direction, so we can't know from coordinator data
        # Return False when not using optimistic state (HA will show as idle)
        return False

    @property
    def is_closing(self) -> bool:
        """Return if the cover is closing."""
        # Clear expired optimistic state to prevent stale UI on network recovery
        self._clear_optimistic_state_if_expired()

        # Use optimistic direction if set
        if self._optimistic_is_moving is not None and self._optimistic_direction is not None:
            return self._optimistic_is_moving and self._optimistic_direction == "closing"
        # Fallback: Evon API doesn't provide direction, so we can't know from coordinator data
        # Return False when not using optimistic state (HA will show as idle)
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self._get_data()
        if data:
            # Evon native values (for debugging)
            attrs["evon_position"] = data.get("position")  # 0=open, 100=closed; None=unknown
            attrs["evon_angle"] = data.get("angle", 0)  # 0=open, 100=closed
        return attrs

    async def async_open_cover(self, **kwargs: Any) -> None:
        """Open the cover."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        data = self._get_data()
        coordinator_is_moving = data.get("is_moving", False) if data else False
        # Check both coordinator data AND optimistic state (in case coordinator hasn't refreshed yet)
        is_moving = coordinator_is_moving or self._optimistic_is_moving is True

        if is_moving:
            # Blind is moving - this command will stop it (toggle behavior)
            # Clear optimistic values since we don't know final position
            self._optimistic_position = None
            self._optimistic_tilt = None
            # Optimistically set is_moving to False (same as stop)
            self._optimistic_is_moving = False
            self._optimistic_direction = None
            # Reset timestamp so the quiesce check doesn't drop subsequent updates
            # (position/tilt optimistic flags are gone — nothing to "protect").
            # Same as async_stop_cover (Fix #3): this toggle-stop is functionally
            # a stop, so leaving a stale timestamp would keep quiesce suppressing
            # updates for state that no longer exists. The remaining optimistic
            # is_moving=False (no direction) has no timestamp, so the 30 s backstop
            # does not cover it; it is inert for the UI (is_opening/is_closing need
            # a direction) and is cleared by the next update reporting the blind
            # stopped.
            self._optimistic_state_set_at = None
            self.async_write_ha_state()

            try:
                if self._is_group:
                    await self._api.open_all_blinds()
                else:
                    await self._api.open_blind(self._instance_id)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err

            # Small delay then update state again to ensure UI reflects stopped state
            await asyncio.sleep(COVER_STOP_DELAY)
            # Check entity is still available before updating state
            if self.hass is not None:
                self.async_write_ha_state()
                # RV-D3: this toggle acted as a stop — schedule a recheck so the
                # resting position is fetched within the quiesce window if no WS
                # event arrives (cancelled by the WS position update when WS is live).
                self._schedule_post_command_recheck(recheck_snapshot)
        else:
            # Blind is stopped - this will start opening
            device_reported_target = self._device_reports_blind_target(data, position=0)
            self._optimistic_position = 100
            if not device_reported_target:
                # Mark as moving so the next click knows to stop. Not when the blind
                # already reports fully open: it will not move, nothing would confirm
                # "opening", and a following close would be mistaken for a stop.
                self._optimistic_is_moving = True
                self._optimistic_direction = "opening"
            self._set_optimistic_timestamp()
            self.async_write_ha_state()
            try:
                if self._is_group:
                    await self._api.open_all_blinds()
                else:
                    await self._api.open_blind(self._instance_id)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err
            self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_close_cover(self, **kwargs: Any) -> None:
        """Close the cover."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        data = self._get_data()
        coordinator_is_moving = data.get("is_moving", False) if data else False
        # Check both coordinator data AND optimistic state (in case coordinator hasn't refreshed yet)
        is_moving = coordinator_is_moving or self._optimistic_is_moving is True

        if is_moving:
            # Blind is moving - this command will stop it (toggle behavior)
            # Clear optimistic values since we don't know final position
            self._optimistic_position = None
            self._optimistic_tilt = None
            # Optimistically set is_moving to False (same as stop)
            self._optimistic_is_moving = False
            self._optimistic_direction = None
            # Reset timestamp so the quiesce check doesn't drop subsequent updates
            # (position/tilt optimistic flags are gone — nothing to "protect").
            # Same as async_stop_cover (Fix #3): this toggle-stop is functionally
            # a stop, so leaving a stale timestamp would keep quiesce suppressing
            # updates for state that no longer exists. The remaining optimistic
            # is_moving=False (no direction) has no timestamp, so the 30 s backstop
            # does not cover it; it is inert for the UI (is_opening/is_closing need
            # a direction) and is cleared by the next update reporting the blind
            # stopped.
            self._optimistic_state_set_at = None
            self.async_write_ha_state()

            try:
                if self._is_group:
                    await self._api.close_all_blinds()
                else:
                    await self._api.close_blind(self._instance_id)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err

            # Small delay then update state again to ensure UI reflects stopped state
            await asyncio.sleep(COVER_STOP_DELAY)
            # Check entity is still available before updating state
            if self.hass is not None:
                self.async_write_ha_state()
                # RV-D3: this toggle acted as a stop — schedule a recheck so the
                # resting position is fetched within the quiesce window if no WS
                # event arrives (cancelled by the WS position update when WS is live).
                self._schedule_post_command_recheck(recheck_snapshot)
        else:
            # Blind is stopped - this will start closing
            device_reported_target = self._device_reports_blind_target(data, position=100)
            self._optimistic_position = 0
            if not device_reported_target:
                # See async_open_cover: no phantom "closing" at the end stop.
                self._optimistic_is_moving = True
                self._optimistic_direction = "closing"
            self._set_optimistic_timestamp()
            self.async_write_ha_state()
            try:
                if self._is_group:
                    await self._api.close_all_blinds()
                else:
                    await self._api.close_blind(self._instance_id)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err
            self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        """Stop the cover."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        # Clear optimistic values since we don't know where it will stop
        self._optimistic_position = None
        self._optimistic_tilt = None
        # Optimistically set is_moving to False immediately
        # This fixes the issue where group stop actions leave arrows inactive
        self._optimistic_is_moving = False
        self._optimistic_direction = None
        # Reset timestamp so the quiesce check doesn't drop subsequent updates
        # (position/tilt optimistic flags are gone — nothing to "protect").
        self._optimistic_state_set_at = None
        self.async_write_ha_state()

        try:
            if self._is_group:
                await self._api.stop_all_blinds()
            else:
                await self._api.stop_blind(self._instance_id)
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err

        # Small delay then update state again to ensure UI reflects stopped state
        # This helps when multiple blinds are stopped via group action
        await asyncio.sleep(COVER_STOP_DELAY)
        # Check entity is still available before updating state
        if self.hass is not None:
            self.async_write_ha_state()
            # RV-D3: stop has no target position to verify, but the resting
            # position is unknown — schedule a recheck so it is fetched within the
            # quiesce window if no WS event arrives (cancelled if WS pushes it).
            self._schedule_post_command_recheck(recheck_snapshot)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Set the cover position."""
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        if ATTR_POSITION in kwargs:
            # Clamp to valid range 0-100
            ha_position = max(0, min(100, int(kwargs[ATTR_POSITION])))
            device_reported_target = self._device_reports_blind_target(
                self._get_data(), position=100 - ha_position, angle=self._api.get_blind_angle(self._instance_id)
            )
            # Set optimistic value immediately
            self._optimistic_position = ha_position
            self._set_optimistic_timestamp()
            self.async_write_ha_state()

            # Convert from HA (0=closed, 100=open) to Evon (0=open, 100=closed)
            evon_position = 100 - ha_position
            try:
                await self._api.set_blind_position(self._instance_id, evon_position)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err
            self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_open_cover_tilt(self, **kwargs: Any) -> None:
        """Open the cover tilt (slats horizontal, letting light through).

        Note: Due to Evon hardware behavior, tilt orientation depends on the
        blind's last movement direction. See module docstring for details.
        """
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        device_reported_target = self._device_reports_blind_target(
            self._get_data(), angle=0, position=self._api.get_blind_position(self._instance_id)
        )
        # HA tilt 100 = open (horizontal), Evon angle 0 = open
        self._optimistic_tilt = 100
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        try:
            await self._api.set_blind_tilt(self._instance_id, 0)
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_close_cover_tilt(self, **kwargs: Any) -> None:
        """Close the cover tilt (slats angled to block light).

        Note: Due to Evon hardware behavior, tilt orientation depends on the
        blind's last movement direction. See module docstring for details.
        """
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        device_reported_target = self._device_reports_blind_target(
            self._get_data(), angle=100, position=self._api.get_blind_position(self._instance_id)
        )
        # HA tilt 0 = closed (blocking), Evon angle 100 = closed
        self._optimistic_tilt = 0
        self._set_optimistic_timestamp()
        self.async_write_ha_state()

        try:
            await self._api.set_blind_tilt(self._instance_id, 100)
        except EvonApiError as err:
            self._rollback_optimistic_state()
            raise self._command_error(err) from err
        self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        """Set the cover tilt position.

        Home Assistant convention:
        - Tilt 0 = slats CLOSED (blocking light)
        - Tilt 100 = slats OPEN (horizontal, letting light through)

        Note: Due to Evon hardware behavior, tilt orientation depends on the
        blind's last movement direction. See module docstring for details.
        """
        # Capture WS-liveness BEFORE the command await: a confirmation can
        # land mid-flight, and the snapshot comparison in
        # _schedule_post_command_recheck must not mistake it for silence.
        recheck_snapshot = self._recheck_snapshot()
        if ATTR_TILT_POSITION in kwargs:
            # Clamp to valid range 0-100
            ha_tilt = max(0, min(100, int(kwargs[ATTR_TILT_POSITION])))
            device_reported_target = self._device_reports_blind_target(
                self._get_data(), angle=100 - ha_tilt, position=self._api.get_blind_position(self._instance_id)
            )
            self._optimistic_tilt = ha_tilt
            self._set_optimistic_timestamp()
            self.async_write_ha_state()

            # Convert from HA (0=closed, 100=open) to Evon (0=open, 100=closed)
            evon_angle = 100 - ha_tilt
            try:
                await self._api.set_blind_tilt(self._instance_id, evon_angle)
            except EvonApiError as err:
                self._rollback_optimistic_state()
                raise self._command_error(err) from err
            self._schedule_post_command_recheck(recheck_snapshot, device_reported_target=device_reported_target)

    def _device_reports_blind_target(
        self,
        data: dict[str, Any] | None,
        *,
        position: int | None = None,
        angle: int | None = None,
    ) -> bool:
        """Return True if the device already reported the given Evon position/angle.

        Reads the coordinator data (values the device reported), never the
        optimistic state. A ``None`` position/angle is not checked — set-position
        and set-tilt pass the cached value MoveToPosition will also send, which is
        None only when the HTTP fallback (which sends just one value) is used.
        Groups and moving blinds never count as "reported".
        """
        if self._is_group or not data or data.get("is_moving") is not False:
            return False
        if position is not None and data.get("position") != position:
            return False
        return angle is None or data.get("angle") == angle

    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        self._cancel_post_command_recheck_if_data_changed()

        data = self._get_data()
        if data:
            # Always update API caches for WebSocket control, even during quiesce.
            # An unknown position (None) clears the cache, so a tilt command falls
            # back to HTTP instead of sending a stale position with MoveToPosition.
            evon_position = data.get("position")
            evon_angle = data.get("angle", 0)
            self._api.update_blind_position(self._instance_id, evon_position)
            self._api.update_blind_angle(self._instance_id, evon_angle)

            # Clear optimistic state when coordinator data matches expected value.
            # Run BEFORE the quiesce early-return so a confirming WS event lifts
            # the entity out of quiesce promptly.
            all_cleared = True

            if self._optimistic_position is not None:
                # Convert Evon position to HA position for comparison
                evon_reported = data.get("position")
                # Allow small tolerance for rounding; an unknown position confirms nothing
                if (
                    evon_reported is not None
                    and abs(100 - evon_reported - self._optimistic_position) <= OPTIMISTIC_STATE_TOLERANCE
                ):
                    self._optimistic_position = None
                else:
                    all_cleared = False

            if self._optimistic_tilt is not None:
                # Convert Evon angle to HA tilt for comparison
                actual_tilt = 100 - data.get("angle", 0)
                if abs(actual_tilt - self._optimistic_tilt) <= OPTIMISTIC_STATE_TOLERANCE:
                    self._optimistic_tilt = None
                else:
                    all_cleared = False

            if self._optimistic_is_moving is not None:
                actual_is_moving = data.get("is_moving", False)
                if actual_is_moving == self._optimistic_is_moving:
                    self._optimistic_is_moving = None
                    self._optimistic_direction = None
                else:
                    all_cleared = False

            # Clear timestamp if all optimistic state has been confirmed
            if all_cleared:
                self._optimistic_state_set_at = None
                self._optimistic_direction = None

        # During quiesce window, skip async_write_ha_state to prevent UI flicker
        # from intermediate position values during blind movement.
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
