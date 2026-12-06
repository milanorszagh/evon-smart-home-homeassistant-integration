"""Tests for Evon camera platform."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.evon.const import ENTITY_TYPE_CAMERAS, ENTITY_TYPE_SECURITY_DOORS
from tests.conftest import HAS_HA_TEST_FRAMEWORK, requires_ha_test_framework

# Entity classes require proper HA base classes (metaclass inheritance)
if HAS_HA_TEST_FRAMEWORK:
    from custom_components.evon.camera import EvonCamera


# =============================================================================
# Unit tests (require HA test framework for entity class imports)
# =============================================================================


def _make_coordinator(cam_data=None, door_data=None):
    """Create a mock coordinator with optional camera/door data."""
    coord = MagicMock()
    coord.last_update_success = True
    coord.data = {}
    if cam_data is not None:
        coord.data[ENTITY_TYPE_CAMERAS] = cam_data
    if door_data is not None:
        coord.data[ENTITY_TYPE_SECURITY_DOORS] = door_data
    coord.hass = MagicMock()
    coord.api = MagicMock()
    coord.api.fetch_image = AsyncMock(return_value=b"\xff\xd8\xff\xe0JFIF")
    coord.ws_client = None  # No WS by default

    def _get_entity_data(entity_type, instance_id):
        for entity in coord.data.get(entity_type, []):
            if entity.get("id") == instance_id:
                return entity
        return None

    coord.get_entity_data = MagicMock(side_effect=_get_entity_data)
    return coord


def _make_entry():
    entry = MagicMock()
    entry.entry_id = "test_entry"
    entry.options = {}
    return entry


SAMPLE_CAM = {
    "id": "Intercom1.Cam",
    "name": "Intercom Camera",
    "room_name": "Hallway",
    "image_path": "/images/current.jpg",
    "ip_address": "192.168.1.50",
    "error": False,
}

SAMPLE_DOOR = {
    "id": "Security.Door1",
    "name": "Front Door",
    "cam_instance_name": "Intercom1.Cam",
    "saved_pictures": [
        {"path": "/images/snap1.jpg", "timestamp": 1706900000000},
        {"path": "/images/snap2.jpg", "timestamp": 1706899000000},
    ],
}


@requires_ha_test_framework
class TestEvonCamera:
    """Test EvonCamera entity properties."""

    def test_unique_id(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam._attr_unique_id == "evon_camera_Intercom1.Cam"

    def test_is_on_when_no_error(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam.is_on is True

    def test_is_off_when_error(self):
        cam_data = {**SAMPLE_CAM, "error": True}
        coord = _make_coordinator(cam_data=[cam_data])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam.is_on is False

    def test_is_off_when_no_data(self):
        coord = _make_coordinator(cam_data=[])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam.is_on is False

    def test_is_streaming_default_false(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam.is_streaming is False

    def test_recorder_property(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert cam.recorder is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("duration", "expected"), [(None, 300), (5, 30), (120, 120), (10**9, 3600)])
    async def test_start_recording_clamps_duration(self, duration, expected):
        """The recording length stays within 30-3600 s whatever the caller passes."""
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam._recorder = MagicMock()
        cam._recorder.async_start = AsyncMock()
        cam.async_write_ha_state = MagicMock()
        await cam.async_start_recording(duration=duration)
        assert cam._recorder.async_start.call_args.kwargs["max_duration"] == expected

    def test_get_saved_pictures_finds_linked_door(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[SAMPLE_DOOR])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        pics = cam._get_saved_pictures()
        assert len(pics) == 2

    def test_get_saved_pictures_no_doors(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        pics = cam._get_saved_pictures()
        assert pics == []

    def test_get_saved_pictures_no_matching_door(self):
        other_door = {**SAMPLE_DOOR, "cam_instance_name": "OtherCam"}
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[other_door])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        pics = cam._get_saved_pictures()
        assert pics == []

    def test_get_saved_pictures_partial_cam_match(self):
        """Door with cam_instance_name='Cam' should match 'Intercom1.Cam'."""
        door = {**SAMPLE_DOOR, "cam_instance_name": "Cam"}
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[door])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        pics = cam._get_saved_pictures()
        assert len(pics) == 2

    def test_image_last_updated_absent_without_frame(self):
        """No image_last_updated attribute until a frame has been seen."""
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert "image_last_updated" not in cam.extra_state_attributes

    def test_image_last_updated_is_not_recorded(self):
        """It changes with every frame; recording it would write a new attribute
        row (repeating recent_recordings / saved_pictures) per frame while a live
        view is open. The overlay reads the live state, so history is not needed."""
        assert "image_last_updated" in EvonCamera._unrecorded_attributes

    def test_recording_progress_is_not_recorded(self):
        """Regression (MEDIA-4): duration/frames change on every state write while
        recording; each change stored a new attribute row repeating the lists."""
        assert {"recording_duration", "recording_frames"} <= EvonCamera._unrecorded_attributes

    def test_image_last_updated_in_attributes(self):
        """The captured-at time of the current frame is exposed as ISO."""
        from datetime import UTC, datetime

        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam._image_captured_at = datetime(2026, 10, 14, 19, 53, tzinfo=UTC)
        assert cam.extra_state_attributes["image_last_updated"] == "2026-10-14T19:53:00+00:00"


@requires_ha_test_framework
class TestEvonCameraImage:
    """Test async_camera_image method."""

    @pytest.mark.asyncio
    async def test_returns_image_without_ws(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        image = await cam.async_camera_image()
        assert image is not None
        coord.api.fetch_image.assert_awaited_once_with("/images/current.jpg")

    @pytest.mark.asyncio
    async def test_caches_last_image(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        await cam.async_camera_image()
        assert cam._last_image is not None

    @pytest.mark.asyncio
    async def test_returns_cached_on_no_data(self):
        coord = _make_coordinator(cam_data=[])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam._last_image = b"cached"
        image = await cam.async_camera_image()
        assert image == b"cached"

    @pytest.mark.asyncio
    async def test_returns_cached_on_empty_path(self):
        cam_data = {**SAMPLE_CAM, "image_path": ""}
        coord = _make_coordinator(cam_data=[cam_data])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam._last_image = b"cached"
        image = await cam.async_camera_image()
        assert image == b"cached"

    @pytest.mark.asyncio
    async def test_returns_cached_on_fetch_failure(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        coord.api.fetch_image = AsyncMock(return_value=None)
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam._last_image = b"old"
        image = await cam.async_camera_image()
        assert image == b"old"


@requires_ha_test_framework
class TestEvonCameraSavedPictures:
    """Test async_get_saved_picture method."""

    @pytest.mark.asyncio
    async def test_get_saved_picture_index_0(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[SAMPLE_DOOR])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        image = await cam.async_get_saved_picture(0)
        assert image is not None
        coord.api.fetch_image.assert_awaited_once_with("/images/snap1.jpg")

    @pytest.mark.asyncio
    async def test_get_saved_picture_index_out_of_bounds(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[SAMPLE_DOOR])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        image = await cam.async_get_saved_picture(10)
        assert image is None

    @pytest.mark.asyncio
    async def test_get_saved_picture_no_pictures(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        image = await cam.async_get_saved_picture(0)
        assert image is None

    @pytest.mark.asyncio
    async def test_get_saved_picture_empty_path(self):
        door = {**SAMPLE_DOOR, "saved_pictures": [{"timestamp": 123}]}
        coord = _make_coordinator(cam_data=[SAMPLE_CAM], door_data=[door])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        image = await cam.async_get_saved_picture(0)
        assert image is None


@requires_ha_test_framework
class TestEvonCameraNoOnOff:
    """MEDIA-14: turn_on/turn_off changed nothing visible, so ON_OFF is not offered."""

    def test_on_off_feature_not_advertised(self):
        from homeassistant.components.camera import CameraEntityFeature

        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert not cam.supported_features & CameraEntityFeature.ON_OFF

    def test_no_own_turn_on_off(self):
        """The dead turn_on/turn_off code and its streaming flag are gone."""
        assert "async_turn_on" not in EvonCamera.__dict__
        assert "async_turn_off" not in EvonCamera.__dict__
        assert "is_streaming" not in EvonCamera.__dict__
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        assert not hasattr(cam, "_is_streaming")


def _recording_camera(tmp_path):
    """A camera whose real recorder writes into tmp_path (encoder stubbed)."""
    from custom_components.evon.camera_recorder import RecordingState

    coord = _make_coordinator(cam_data=[SAMPLE_CAM])
    coord.hass.config.media_dirs = {"local": str(tmp_path)}

    async def _executor(fn, *args):
        return fn(*args)

    coord.hass.async_add_executor_job = AsyncMock(side_effect=_executor)
    # Like HomeAssistant.async_create_background_task (the capture loop runs in one, MEDIA-6).
    coord.hass.async_create_background_task = MagicMock(
        side_effect=lambda target, name, eager_start=True: asyncio.get_running_loop().create_task(target, name=name)
    )
    # Like HomeAssistant.async_create_task: the encode is a tracked task (MEDIA-6).
    coord.hass.async_create_task = MagicMock(
        side_effect=lambda target, name=None, eager_start=True: asyncio.get_running_loop().create_task(
            target, name=name
        )
    )
    cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
    cam.hass = MagicMock()
    cam.entity_id = "camera.intercom_camera"
    written: list[dict] = []
    cam.async_write_ha_state = MagicMock(side_effect=lambda: written.append(dict(cam.extra_state_attributes)))

    rec_dir = tmp_path / "evon_recordings"
    rec_dir.mkdir()
    (rec_dir / "camera_20200101_000000.mp4").write_bytes(b"old")

    recorder = cam.recorder
    recorder._recordings_cache = recorder._scan_recordings()
    recorder._state = RecordingState.RECORDING
    recorder._recording_start = datetime(2026, 11, 15, 12, 0, 0, tzinfo=UTC)
    recorder._frames.append((b"jpeg", datetime(2026, 11, 15, 12, 0, 1, tzinfo=UTC)))
    return cam, written


def _fake_encode(mp4_path):
    mp4_path.write_bytes(b"new mp4")


@requires_ha_test_framework
class TestEvonCameraStopRecording:
    """async_stop_recording / removal while recording."""

    @pytest.mark.asyncio
    async def test_recent_recordings_list_the_new_file_right_after_stop(self, tmp_path):
        """Regression (MEDIA-3): the state written by the stop showed recent_recordings: []."""
        cam, written = _recording_camera(tmp_path)

        with patch.object(cam.recorder, "_encode_mp4", side_effect=_fake_encode):
            path = await cam.async_stop_recording()

        assert path is not None
        assert path.endswith("camera_20261115_120000.mp4")
        assert written, "stop must write the state"
        names = [r["filename"] for r in written[-1]["recent_recordings"]]
        assert names[0] == "camera_20261115_120000.mp4"
        assert "camera_20200101_000000.mp4" in names
        assert all(w["recent_recordings"] for w in written)
        cam.hass.bus.async_fire.assert_called_once_with(
            "evon_recording_finished", {"entity_id": "camera.intercom_camera", "path": path}
        )

    @pytest.mark.asyncio
    async def test_stop_without_recording_fires_nothing(self, tmp_path):
        cam, _ = _recording_camera(tmp_path)
        cam.recorder._frames.clear()

        assert await cam.async_stop_recording() is None
        cam.hass.bus.async_fire.assert_not_called()


@requires_ha_test_framework
class TestEvonCameraRecordingsRefresh:
    """Coordinator updates refresh the recordings list only when it is due."""

    def _camera(self):
        coord = _make_coordinator(cam_data=[SAMPLE_CAM])
        cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
        cam.hass = MagicMock()
        pending = MagicMock()
        pending.done.return_value = False

        def _create_task(coro, name=None):
            coro.close()
            return pending

        cam.hass.async_create_task = MagicMock(side_effect=_create_task)
        cam.async_write_ha_state = MagicMock()
        return cam, pending

    def test_no_task_while_the_cache_is_fresh(self):
        """Regression (MEDIA-15): every update created a task per camera."""
        cam, _ = self._camera()
        cam.recorder._recordings_cache = []
        cam.recorder._recordings_cache_time = __import__("time").monotonic()

        cam._handle_coordinator_update()
        cam._handle_coordinator_update()

        cam.hass.async_create_task.assert_not_called()

    def test_one_refresh_at_a_time(self):
        cam, pending = self._camera()  # cache never loaded -> due

        cam._handle_coordinator_update()
        cam._handle_coordinator_update()
        assert cam.hass.async_create_task.call_count == 1

        pending.done.return_value = True
        cam._handle_coordinator_update()
        assert cam.hass.async_create_task.call_count == 2

    @pytest.mark.asyncio
    async def test_refresh_writes_the_new_list(self, tmp_path):
        """The refreshed list is written at once, not with the next coordinator update."""
        cam, written = _recording_camera(tmp_path)
        cam.recorder._recordings_cache = None

        await cam._async_refresh_recordings_and_write()

        assert [r["filename"] for r in written[-1]["recent_recordings"]] == ["camera_20200101_000000.mp4"]


def _live_camera(cam_data=None):
    """Camera with a mocked hass whose state writes are recorded."""
    cam_data = dict(SAMPLE_CAM) if cam_data is None else cam_data
    coord = _make_coordinator(cam_data=[cam_data])
    cam = EvonCamera(coord, "Intercom1.Cam", "Intercom Camera", "Hallway", _make_entry())
    cam.hass = MagicMock()
    cam.async_write_ha_state = MagicMock()
    # Recordings list is fresh: no background refresh task in these tests.
    cam.recorder._recordings_cache = []
    cam.recorder._recordings_cache_time = __import__("time").monotonic()
    return cam, coord, cam_data


@requires_ha_test_framework
class TestEvonCameraFrameTracking:
    """image_path changes drive image_last_updated and wake a waiting image request."""

    def test_new_image_path_sets_image_last_updated(self):
        cam, _, cam_data = _live_camera()

        cam._handle_coordinator_update()
        first = cam.extra_state_attributes["image_last_updated"]

        cam._handle_coordinator_update()  # same path: same frame
        assert cam.extra_state_attributes["image_last_updated"] == first

        cam_data["image_path"] = "/images/next.jpg"
        with patch(
            "custom_components.evon.camera.dt_util.utcnow",
            return_value=datetime(2030, 1, 1, tzinfo=UTC),
        ):
            cam._handle_coordinator_update()
        assert cam.extra_state_attributes["image_last_updated"] == "2030-01-01T00:00:00+00:00"

    @pytest.mark.asyncio
    async def test_ws_image_request_wakes_on_the_new_path(self):
        """The image is fetched from the NEW path as soon as the WS event arrives."""
        import asyncio

        cam, coord, cam_data = _live_camera()
        cam._tracked_image_path = cam_data["image_path"]

        async def _set_value(instance_id, prop, value):
            assert (instance_id, prop, value) == ("Intercom1.Cam", "ImageRequest", True)

            def _ws_event():
                cam_data["image_path"] = "/images/fresh.jpg"
                cam._handle_coordinator_update()

            asyncio.get_running_loop().call_soon(_ws_event)

        coord.ws_client = MagicMock(is_connected=True)
        coord.ws_client.set_value = AsyncMock(side_effect=_set_value)

        with patch("custom_components.evon.camera.CAMERA_IMAGE_UPDATE_TIMEOUT", 30):
            image = await asyncio.wait_for(cam.async_camera_image(), timeout=2)

        assert image == b"\xff\xd8\xff\xe0JFIF"
        coord.api.fetch_image.assert_awaited_once_with("/images/fresh.jpg")

    @pytest.mark.asyncio
    async def test_ws_timeout_falls_back_to_the_current_path(self):
        cam, coord, _ = _live_camera()
        coord.ws_client = MagicMock(is_connected=True)
        coord.ws_client.set_value = AsyncMock()

        with patch("custom_components.evon.camera.CAMERA_IMAGE_UPDATE_TIMEOUT", 0.01):
            image = await cam.async_camera_image()

        assert image is not None
        coord.api.fetch_image.assert_awaited_once_with("/images/current.jpg")


@requires_ha_test_framework
class TestEvonCameraRemoval:
    @pytest.mark.asyncio
    async def test_removal_stops_an_active_recording(self):
        cam, _, _ = _live_camera()
        cam.hass.data = {"evon": {"test_entry": {"cameras": {"Intercom1.Cam": cam}}}}
        from custom_components.evon.camera_recorder import RecordingState

        cam._recorder = MagicMock(is_recording=True, state=RecordingState.RECORDING)
        cam._recorder.async_stop = AsyncMock(return_value=None)

        await cam.async_will_remove_from_hass()

        cam._recorder.async_stop.assert_awaited_once()
        assert cam.hass.data["evon"]["test_entry"]["cameras"] == {}

    @pytest.mark.asyncio
    async def test_removal_without_recording_does_not_stop(self):
        cam, _, _ = _live_camera()
        cam.hass.data = {"evon": {"test_entry": {"cameras": {"Intercom1.Cam": cam}}}}
        from custom_components.evon.camera_recorder import RecordingState

        cam._recorder = MagicMock(is_recording=False, state=RecordingState.IDLE)
        cam._recorder.async_stop = AsyncMock()

        await cam.async_will_remove_from_hass()

        cam._recorder.async_stop.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_removal_cancels_a_recording_that_is_still_starting(self):
        """A start that is still in its disk/library checks (STARTING) must be
        cancelled too, or it finishes after removal and runs the capture loop
        against a removed entity for up to max_duration (REVIEW-D3)."""
        cam, _, _ = _live_camera()
        cam.hass.data = {"evon": {"test_entry": {"cameras": {"Intercom1.Cam": cam}}}}
        from custom_components.evon.camera_recorder import RecordingState

        cam._recorder = MagicMock(is_recording=False, state=RecordingState.STARTING)
        cam._recorder.async_stop = AsyncMock(return_value=None)

        await cam.async_will_remove_from_hass()

        cam._recorder.async_stop.assert_awaited_once()


# =============================================================================
# Integration tests (require pytest-homeassistant)
# =============================================================================


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_camera_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test camera entity is created."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Camera entity should exist
    state = hass.states.get("camera.intercom_camera")
    assert state is not None


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_camera_attributes(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test camera extra state attributes."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("camera.intercom_camera")
    assert state is not None
    # Camera should have IP address attribute
    assert "ip_address" in state.attributes or state.attributes.get("ip_address") is not None


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_camera_unique_id(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test camera has unique ID."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    from homeassistant.helpers import entity_registry as er

    entity_registry = er.async_get(hass)
    entry = entity_registry.async_get("camera.intercom_camera")
    assert entry is not None
    assert entry.unique_id == "evon_camera_intercom_1.Cam"
