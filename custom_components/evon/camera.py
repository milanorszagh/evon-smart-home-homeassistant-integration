"""Camera platform for Evon Smart Home integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .base_entity import EvonEntity
from .camera_recorder import EvonCameraRecorder, RecordingState
from .const import (
    CAMERA_IMAGE_UPDATE_TIMEOUT,
    CONF_MAX_RECORDING_DURATION,
    CONF_RECORDING_OUTPUT_FORMAT,
    DEFAULT_MAX_RECORDING_DURATION,
    DOMAIN,
    ENTITY_TYPE_CAMERAS,
    ENTITY_TYPE_SECURITY_DOORS,
    MAX_RECORDING_DURATION,
    MIN_RECORDING_DURATION,
    RECORDING_OUTPUT_MP4,
)
from .coordinator import EvonDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Evon cameras from a config entry."""
    coordinator: EvonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]

    entities: list[Camera] = []

    if coordinator.data and ENTITY_TYPE_CAMERAS in coordinator.data:
        for camera in coordinator.data[ENTITY_TYPE_CAMERAS]:
            entities.append(
                EvonCamera(
                    coordinator,
                    camera["id"],
                    camera["name"],
                    camera.get("room_name", ""),
                    entry,
                )
            )

    if entities:
        async_add_entities(entities)


class EvonCamera(EvonEntity, Camera):
    """Representation of an Evon camera (2N Intercom)."""

    _attr_supported_features = CameraEntityFeature.ON_OFF
    _entity_type = ENTITY_TYPE_CAMERAS
    # Change with every frame while a live view is open / with every state write
    # while recording; keep them out of the recorder so the other (large,
    # otherwise unchanged) attributes deduplicate.
    _unrecorded_attributes = EvonEntity._unrecorded_attributes | frozenset(
        {"image_last_updated", "recording_duration", "recording_frames"}
    )

    def __init__(
        self,
        coordinator: EvonDataUpdateCoordinator,
        instance_id: str,
        name: str,
        room_name: str,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the camera."""
        EvonEntity.__init__(self, coordinator, instance_id, name, room_name, entry)
        Camera.__init__(self)
        self._attr_name = None  # Use device name
        self._attr_unique_id = f"evon_camera_{instance_id}"
        self._is_streaming = False
        self._last_image: bytes | None = None
        self._image_lock = asyncio.Lock()
        self._image_event = asyncio.Event()
        self._tracked_image_path: str = ""
        # When the currently shown frame was captured (image_path last changed),
        # exposed as the image_last_updated attribute so a dashboard overlay can
        # show the age of the displayed picture (a real liveness indicator).
        self._image_captured_at: Any = None
        self._recorder = EvonCameraRecorder(coordinator.hass, self)
        self._recordings_refresh_task: asyncio.Task[None] | None = None

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        data = self._get_data()
        if data:
            new_path = data.get("image_path", "")
            if new_path and new_path != self._tracked_image_path:
                self._tracked_image_path = new_path
                self._image_captured_at = dt_util.utcnow()
                self._image_event.set()
        self._schedule_recordings_refresh()
        super()._handle_coordinator_update()

    @callback
    def _schedule_recordings_refresh(self) -> None:
        """Rescan the recordings folder in the background when the cache is due.

        Checked synchronously so a coordinator update (every WS event of any
        device) does not create a task per camera that returns at once (MEDIA-15),
        and at most one refresh runs at a time.
        """
        if self._recordings_refresh_task is not None and not self._recordings_refresh_task.done():
            return
        if not self._recorder.recordings_cache_needs_refresh():
            return
        self._recordings_refresh_task = self.hass.async_create_task(
            self._async_refresh_recordings_and_write(),
            name="evon_refresh_recordings",
        )

    async def _async_refresh_recordings_and_write(self) -> None:
        """Refresh the recordings cache, then write it (MEDIA-3).

        Without the write, the refreshed list only reached the state with the
        NEXT coordinator update.
        """
        await self._recorder.async_refresh_recordings_cache()
        if self.hass is not None:
            self.async_write_ha_state()

    @property
    def device_info(self) -> DeviceInfo:
        """Return device info for this camera."""
        return self._build_device_info("Intercom Camera")

    @property
    def is_streaming(self) -> bool:
        """Return true if the camera is streaming."""
        return self._is_streaming

    @property
    def is_on(self) -> bool:
        """Return true if the camera is on."""
        data = self._get_data()
        if data:
            return not data.get("error", False)
        return False

    @property
    def recorder(self) -> EvonCameraRecorder:
        """Return the camera recorder instance."""
        return self._recorder

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return extra state attributes."""
        attrs = super().extra_state_attributes
        data = self._get_data()
        if data:
            attrs["ip_address"] = data.get("ip_address")
            attrs["error"] = data.get("error", False)

        # Capture time of the currently shown frame (image_path last changed), for a
        # dashboard overlay that shows how fresh the displayed picture is.
        if self._image_captured_at is not None:
            attrs["image_last_updated"] = self._image_captured_at.isoformat()

        # Find linked door and get saved pictures
        saved_pictures = self._get_saved_pictures()
        if saved_pictures:
            attrs["saved_pictures"] = saved_pictures

        # Recording state
        attrs.update(self._recorder.get_extra_attributes())

        # Recent recordings
        attrs["recent_recordings"] = self._recorder.get_recent_recordings()

        return attrs

    def _get_saved_pictures(self) -> list[dict[str, Any]]:
        """Get saved pictures from the linked door entity."""
        if not self.coordinator.data or ENTITY_TYPE_SECURITY_DOORS not in self.coordinator.data:
            return []

        # Find the door that links to this camera
        for door in self.coordinator.data[ENTITY_TYPE_SECURITY_DOORS]:
            cam_instance = door.get("cam_instance_name", "")
            # CamInstanceName might be just "Cam" or full "Intercom2N1000.Cam"
            if cam_instance and (cam_instance == self._instance_id or self._instance_id.endswith(f".{cam_instance}")):
                return door.get("saved_pictures", [])
        return []

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        """Return a still image from the camera.

        When WebSocket is connected, requests a fresh image capture and waits
        for the Evon system to update the image path via ValuesChanged event.
        Falls back to the last known image path when WS is unavailable.
        """
        async with self._image_lock:
            try:
                data = self._get_data()
                if not data:
                    return self._last_image

                # Request a new image via WebSocket and wait for the path to update
                ws_client = self.coordinator.ws_client
                if ws_client and ws_client.is_connected:
                    self._image_event.clear()
                    await self._request_image_via_ws(ws_client)
                    try:
                        await asyncio.wait_for(
                            self._image_event.wait(),
                            timeout=CAMERA_IMAGE_UPDATE_TIMEOUT,
                        )
                    except TimeoutError:
                        _LOGGER.debug("Timeout waiting for camera image update from WS")
                    # Re-read data after WS update
                    data = self._get_data()

                # Fetch the image via HTTP
                image_path = data.get("image_path", "") if data else ""
                if not image_path:
                    return self._last_image

                image = await self._fetch_image(image_path)
                if image:
                    self._last_image = image
                return self._last_image

            except Exception as err:
                _LOGGER.warning("Error getting camera image: %s", err, exc_info=True)
                return self._last_image

    async def _request_image_via_ws(self, ws_client: Any) -> None:
        """Request a new image via WebSocket."""
        try:
            await ws_client.set_value(
                self._instance_id,
                "ImageRequest",
                True,
            )
        except Exception as err:
            _LOGGER.debug("Failed to request image via WS: %s", err)

    async def _fetch_image(self, image_path: str) -> bytes | None:
        """Fetch image from Evon server."""
        return await self.coordinator.api.fetch_image(image_path)

    async def async_turn_on(self) -> None:
        """Turn on the camera (start streaming)."""
        self._is_streaming = True
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        """Turn off the camera (stop streaming)."""
        self._is_streaming = False
        self.async_write_ha_state()

    async def async_get_saved_picture(self, index: int = 0) -> bytes | None:
        """Get a saved picture by index (0 = most recent).

        Args:
            index: The index of the saved picture (0-based, most recent first).

        Returns:
            The image bytes or None if not available.
        """
        saved_pictures = self._get_saved_pictures()
        if not saved_pictures or index >= len(saved_pictures):
            return None

        picture = saved_pictures[index]
        path = picture.get("path", "")
        if not path:
            return None

        return await self._fetch_image(path)

    async def async_start_recording(self, duration: int | None = None) -> None:
        """Start recording snapshots to video.

        Args:
            duration: Optional max duration in seconds. Uses config value if None.
        """
        max_dur = duration or self._entry.options.get(CONF_MAX_RECORDING_DURATION, DEFAULT_MAX_RECORDING_DURATION)
        # Defence in depth: the service schema already enforces this range, but the
        # method is also reachable from other code paths.
        max_dur = max(MIN_RECORDING_DURATION, min(int(max_dur), MAX_RECORDING_DURATION))
        output_fmt = self._entry.options.get(CONF_RECORDING_OUTPUT_FORMAT, RECORDING_OUTPUT_MP4)
        await self._recorder.async_start(max_duration=max_dur, output_format=output_fmt)
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Register camera in shared registry for cross-platform lookup."""
        await super().async_added_to_hass()
        self.hass.data[DOMAIN][self._entry.entry_id].setdefault("cameras", {})[self._instance_id] = self
        # List existing recordings right away instead of after the first coordinator update.
        self._schedule_recordings_refresh()

    async def async_will_remove_from_hass(self) -> None:
        """Clean up recorder and unregister from shared registry."""
        self.hass.data[DOMAIN][self._entry.entry_id]["cameras"].pop(self._instance_id, None)
        # Also while STARTING: otherwise the start finishes after removal and the
        # capture loop runs against a removed entity (async_stop cancels a start).
        if self._recorder.state != RecordingState.IDLE:
            _LOGGER.debug("Stopping active recording for %s on entity removal", self.entity_id)
            await self._recorder.async_stop()
        await super().async_will_remove_from_hass()

    async def async_stop_recording(self) -> str | None:
        """Stop recording and return path to the MP4 file."""
        path = await self._recorder.async_stop()
        self.async_write_ha_state()
        if path:
            self.hass.bus.async_fire(
                f"{DOMAIN}_recording_finished",
                {
                    "entity_id": self.entity_id,
                    "path": path,
                },
            )
        return path
