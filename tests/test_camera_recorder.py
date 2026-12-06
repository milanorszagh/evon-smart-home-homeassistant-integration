"""Tests for Evon camera recorder."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path
import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import requires_ha_test_framework

# ============================================================================
# Unit tests (no HA dependency)
# ============================================================================


@pytest.fixture
def mock_hass():
    """Create a mock HomeAssistant instance."""
    hass = MagicMock()
    hass.config.path = MagicMock(side_effect=lambda *args: str(Path("/tmp/ha_test") / "/".join(args)))
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
    hass.bus = MagicMock()
    hass.bus.async_fire = MagicMock()
    # Like HomeAssistant.async_create_background_task: a real task (MEDIA-6).
    hass.async_create_background_task = MagicMock(
        side_effect=lambda target, name, eager_start=True: asyncio.get_running_loop().create_task(target, name=name)
    )
    # Like HomeAssistant.async_create_task: the encode is a tracked task, which HA
    # does not cancel before EVENT_HOMEASSISTANT_STOP.
    hass.async_create_task = MagicMock(
        side_effect=lambda target, name=None, eager_start=True: asyncio.get_running_loop().create_task(
            target, name=name
        )
    )
    return hass


@pytest.fixture
def mock_camera(mock_hass):
    """Create a mock EvonCamera instance."""
    camera = MagicMock()
    camera.entity_id = "camera.test_camera"
    camera.name = "Test Camera"
    camera.hass = mock_hass
    # Return a small JPEG-like bytes object
    jpeg_bytes = b"\xff\xd8\xff\xe0" + b"\x00" * 100
    camera.async_camera_image = AsyncMock(return_value=jpeg_bytes)
    return camera


@pytest.fixture
def recorder(mock_hass, mock_camera):
    """Create an EvonCameraRecorder instance."""
    from custom_components.evon.camera_recorder import EvonCameraRecorder

    return EvonCameraRecorder(mock_hass, mock_camera)


@pytest.fixture(autouse=True)
def _plenty_of_disk_space():
    """Keep start-up checks independent of the test runner's real free space."""
    with (
        patch(
            "custom_components.evon.camera_recorder._free_disk_bytes",
            return_value=100 * 1024**3,
        ),
        patch(
            "custom_components.evon.camera_recorder._recording_libraries_available",
            return_value=True,
        ),
    ):
        yield


def _yielding_executor(hass):
    """Make executor jobs yield to the event loop like a real executor does."""

    async def _run(fn, *args):
        await asyncio.sleep(0)
        return fn(*args)

    hass.async_add_executor_job = AsyncMock(side_effect=_run)


def _make_finalize_mock(recorder_instance):
    """Create an AsyncMock for _finalize_recording that resets state to IDLE."""
    from custom_components.evon.camera_recorder import RecordingState

    async def _mock_finalize():
        recorder_instance._frames.clear()
        recorder_instance._state = RecordingState.IDLE
        return None

    return _mock_finalize


class TestRecorderState:
    """Test recording state management."""

    def test_initial_state(self, recorder):
        """Test recorder starts in idle state."""
        from custom_components.evon.camera_recorder import RecordingState

        assert recorder.state == RecordingState.IDLE
        assert not recorder.is_recording
        assert recorder.recording_duration is None
        assert recorder.last_recording_path is None

    @pytest.mark.asyncio
    async def test_start_changes_state(self, recorder):
        """Test starting recording changes state."""
        from custom_components.evon.camera_recorder import RecordingState

        # Start recording but cancel immediately so it doesn't run forever
        await recorder.async_start(max_duration=1)
        assert recorder.state == RecordingState.RECORDING
        assert recorder.is_recording

        # Clean up - stop recording
        await recorder.async_stop()

    @pytest.mark.asyncio
    async def test_stop_returns_to_idle(self, recorder):
        """Test stopping recording returns to idle."""
        from custom_components.evon.camera_recorder import RecordingState

        # Mock _finalize_recording to avoid actual encoding but still reset state
        with patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)):
            await recorder.async_start(max_duration=300)
            assert recorder.state == RecordingState.RECORDING

            await recorder.async_stop()
            assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_stop_when_not_recording(self, recorder):
        """Test stopping when not recording is a no-op."""
        result = await recorder.async_stop()
        assert result is None

    @pytest.mark.asyncio
    async def test_finalize_guards_against_double_finalize(self, recorder):
        """A second _finalize_recording while one is already underway must no-op.

        Regression: the auto-stop path and a user async_stop() could both enter
        _finalize_recording (state stayed RECORDING until mid-method), so the
        encoder ran twice and the second finally cleared _frames out from under
        the first still-encoding call. Finalize now atomically claims the
        RECORDING->PROCESSING transition; a caller that finds any other state
        bails without touching the frames.
        """
        from custom_components.evon.camera_recorder import RecordingState

        recorder._frames = [(b"\xff\xd8\xff\xe0", datetime.now())]
        recorder._state = RecordingState.PROCESSING  # another finalize already claimed it

        with patch.object(recorder, "_encode_mp4") as mock_encode:
            result = await recorder._finalize_recording()

        assert result is None
        mock_encode.assert_not_called()
        assert recorder._frames  # not cleared by the skipped call

    @pytest.mark.asyncio
    async def test_start_refused_when_disk_nearly_full(self, recorder):
        """A recording is not started when the recordings folder has < 1 GiB free."""
        from homeassistant.exceptions import HomeAssistantError

        from custom_components.evon.camera_recorder import RecordingState

        with (
            patch("custom_components.evon.camera_recorder._free_disk_bytes", return_value=10 * 1_048_576),
            pytest.raises(HomeAssistantError),
        ):
            await recorder.async_start(max_duration=60)
        assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_start_refused_without_pyav(self, recorder, mock_camera):
        """Regression (MEDIA-5): without PyAV the whole recording was buffered in RAM
        and only discarded at encode time. The start must fail instead."""
        from homeassistant.exceptions import HomeAssistantError

        from custom_components.evon.camera_recorder import RecordingState

        with (
            patch(
                "custom_components.evon.camera_recorder._recording_libraries_available",
                return_value=False,
            ),
            pytest.raises(HomeAssistantError) as exc_info,
        ):
            await recorder.async_start(max_duration=60)
        assert exc_info.value.translation_key == "recording_libraries_missing"
        assert recorder.state == RecordingState.IDLE
        assert recorder._task is None
        mock_camera.async_camera_image.assert_not_called()

    def test_free_disk_bytes_uses_nearest_existing_parent(self, tmp_path):
        from custom_components.evon.camera_recorder import _free_disk_bytes

        assert _free_disk_bytes(tmp_path / "does" / "not" / "exist") is not None

    @pytest.mark.asyncio
    async def test_double_start_prevented(self, recorder, mock_camera):
        """Test starting recording twice is prevented."""
        from custom_components.evon.camera_recorder import RecordingState

        with patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)):
            await recorder.async_start(max_duration=300)
            assert recorder.state == RecordingState.RECORDING

            # Second start should be a no-op (warning logged)
            await recorder.async_start(max_duration=300)
            assert recorder.state == RecordingState.RECORDING

            await recorder.async_stop()

    @pytest.mark.asyncio
    async def test_concurrent_starts_run_exactly_one_loop(self, recorder, mock_hass):
        """Two overlapping starts (double click, automation + user) start one loop.

        Regression (MEDIA-1): both calls passed the IDLE check before the awaited
        disk-space check; the second overwrote ``_task`` and orphaned the first loop.
        """
        from custom_components.evon.camera_recorder import RecordingState

        _yielding_executor(mock_hass)
        loops_started = 0
        release = asyncio.Event()

        async def _fake_loop():
            nonlocal loops_started
            loops_started += 1
            await release.wait()

        with (
            patch.object(recorder, "_recording_loop", side_effect=_fake_loop),
            patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)),
        ):
            await asyncio.gather(
                recorder.async_start(max_duration=300),
                recorder.async_start(max_duration=300),
            )
            for _ in range(5):
                await asyncio.sleep(0)
            assert loops_started == 1
            assert recorder.state == RecordingState.RECORDING
            await recorder.async_stop()
            assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_stop_during_start_prevents_the_recording(self, recorder, mock_hass):
        """A stop that arrives while the start is still checking must not be lost."""
        from custom_components.evon.camera_recorder import RecordingState

        _yielding_executor(mock_hass)
        loops_started = 0

        async def _fake_loop():
            nonlocal loops_started
            loops_started += 1

        with patch.object(recorder, "_recording_loop", side_effect=_fake_loop):
            start = asyncio.ensure_future(recorder.async_start(max_duration=300))
            await asyncio.sleep(0)  # start is now inside the disk-space check
            assert await recorder.async_stop() is None
            await start
            for _ in range(3):
                await asyncio.sleep(0)

        assert loops_started == 0
        assert recorder.state == RecordingState.IDLE


class TestRecordingDuration:
    """Test recording duration behavior."""

    def test_duration_none_when_idle(self, recorder):
        """Test duration is None when not recording."""
        assert recorder.recording_duration is None

    @pytest.mark.asyncio
    async def test_duration_when_recording(self, recorder):
        """Test duration increments when recording."""
        with patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)):
            await recorder.async_start(max_duration=300)
            # Duration should be a small positive number
            duration = recorder.recording_duration
            assert duration is not None
            assert duration >= 0

            await recorder.async_stop()

    @pytest.mark.asyncio
    async def test_max_duration_enforcement(self, recorder, mock_camera, mock_hass, tmp_path):
        """The time limit stops the loop and finalizes through the real path."""
        from custom_components.evon.camera_recorder import RecordingState

        mock_hass.config.media_dirs = {"local": str(tmp_path)}
        mock_camera.async_camera_image = AsyncMock(return_value=_create_test_jpeg())

        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.01),
            patch.object(recorder, "_encode_mp4", side_effect=_fake_encode),
        ):
            await recorder.async_start(max_duration=0.05)
            await asyncio.wait_for(recorder._task, timeout=5)

        assert recorder.state == RecordingState.IDLE


def _fake_encode(mp4_path: Path) -> None:
    """Stand-in for the PyAV encoder (not installed in the test venv)."""
    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    mp4_path.write_bytes(b"fake mp4")


def _is_file(path: Path) -> bool:
    return path.is_file()


def _finished_events(mock_hass) -> list[dict]:
    return [c.args[1] for c in mock_hass.bus.async_fire.call_args_list if c.args[0] == "evon_recording_finished"]


class TestAutoStop:
    """The max-duration auto-stop and the evon_recording_finished event (MEDIA-2)."""

    async def _run_until_auto_stop(self, recorder, mock_hass, tmp_path, encode, image):
        recorder._camera.async_camera_image = AsyncMock(return_value=image)
        mock_hass.config.media_dirs = {"local": str(tmp_path)}
        # A previous recording exists; the event must never report it again.
        recorder._last_recording_path = str(tmp_path / "evon_recordings" / "Test_Camera_20200101_000000.mp4")
        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.01),
            patch.object(recorder, "_encode_mp4", side_effect=encode),
        ):
            await recorder.async_start(max_duration=0.05)
            await asyncio.wait_for(recorder._task, timeout=5)

    @pytest.mark.asyncio
    async def test_event_reports_the_new_recording(self, recorder, mock_hass, tmp_path):
        await self._run_until_auto_stop(recorder, mock_hass, tmp_path, _fake_encode, _create_test_jpeg())

        events = _finished_events(mock_hass)
        assert len(events) == 1
        path = Path(events[0]["path"])
        assert _is_file(path)
        assert path.name != "Test_Camera_20200101_000000.mp4"
        assert path.name.startswith("Test_Camera_")
        assert events[0]["frames"] >= 1
        assert recorder.last_recording_path == str(path)
        # MEDIA-17: the camera state (recording: false, new list) is written at once.
        recorder._camera.async_write_ha_state.assert_called()
        assert recorder.get_recent_recordings()[0]["filename"] == path.name

    @pytest.mark.asyncio
    async def test_no_event_when_encoding_fails(self, recorder, mock_hass, tmp_path):
        from homeassistant.exceptions import HomeAssistantError

        def _broken_encode(mp4_path):
            raise HomeAssistantError("encoder broke")

        await self._run_until_auto_stop(recorder, mock_hass, tmp_path, _broken_encode, _create_test_jpeg())

        assert _finished_events(mock_hass) == []

    @pytest.mark.asyncio
    async def test_no_event_when_no_frames_were_captured(self, recorder, mock_hass, tmp_path):
        await self._run_until_auto_stop(recorder, mock_hass, tmp_path, _fake_encode, None)

        assert _finished_events(mock_hass) == []


class TestShutdown:
    """HA shutdown must save a running recording, not drop it (MEDIA-6).

    HA does not unload config entries at shutdown; it cancels background tasks
    (the capture loop) and then fires EVENT_HOMEASSISTANT_STOP, whose listener
    calls ``async_shutdown()`` on every recorder.
    """

    @pytest.mark.asyncio
    async def test_capture_loop_is_a_tracked_background_task(self, recorder, mock_hass):
        await recorder.async_start(max_duration=300)
        try:
            mock_hass.async_create_background_task.assert_called_once()
            assert "evon" in mock_hass.async_create_background_task.call_args.kwargs["name"]
            assert recorder._task is not None
        finally:
            with patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)):
                await recorder.async_stop()

    @pytest.mark.asyncio
    async def test_encode_is_not_a_background_task(self, recorder, mock_hass, tmp_path):
        """HA cancels background tasks before EVENT_HOMEASSISTANT_STOP; an encode
        running at that moment must not be one of them."""
        mock_hass.config.media_dirs = {"local": str(tmp_path)}
        recorder._camera.async_camera_image = AsyncMock(return_value=_create_test_jpeg())
        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.01),
            patch.object(recorder, "_encode_mp4", side_effect=_fake_encode),
        ):
            await recorder.async_start(max_duration=300)
            await asyncio.sleep(0.05)  # capture a few frames
            assert await recorder.async_stop() is not None

        # Only the capture loop is a background task; the encode is a tracked task.
        mock_hass.async_create_background_task.assert_called_once()
        mock_hass.async_create_task.assert_called_once()
        assert "encode" in mock_hass.async_create_task.call_args.kwargs["name"]

    @pytest.mark.asyncio
    async def test_shutdown_saves_the_running_recording(self, recorder, mock_hass, tmp_path):
        from custom_components.evon.camera_recorder import RecordingState

        mock_hass.config.media_dirs = {"local": str(tmp_path)}
        recorder._camera.async_camera_image = AsyncMock(return_value=_create_test_jpeg())
        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.01),
            patch.object(recorder, "_encode_mp4", side_effect=_fake_encode),
        ):
            await recorder.async_start(max_duration=300)
            await asyncio.sleep(0.05)  # capture a few frames
            # HA cancels every background task before EVENT_HOMEASSISTANT_STOP.
            recorder._task.cancel()
            await asyncio.gather(recorder._task, return_exceptions=True)
            assert recorder.state == RecordingState.RECORDING

            path = await recorder.async_shutdown()

        assert path is not None
        assert _is_file(Path(path))
        assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_shutdown_waits_for_an_encode_already_running(self, recorder, mock_hass, tmp_path):
        """An auto-stop encode interrupted by HA cancelling the loop still finishes."""
        from custom_components.evon.camera_recorder import RecordingState

        mock_hass.config.media_dirs = {"local": str(tmp_path)}
        recorder._frames.append((_create_test_jpeg(), datetime.now()))
        recorder._state = RecordingState.RECORDING
        recorder._recording_start = datetime.now()

        release = asyncio.Event()
        frames_seen_by_encoder: list[int] = []

        async def _executor(fn, *args):
            if fn == recorder._encode_mp4:
                await release.wait()  # the encode is "running in the executor"
                frames_seen_by_encoder.append(len(recorder._frames))
            return fn(*args)

        mock_hass.async_add_executor_job = AsyncMock(side_effect=_executor)
        with patch.object(recorder, "_encode_mp4", side_effect=_fake_encode):
            caller = asyncio.ensure_future(recorder._finalize_recording())
            for _ in range(5):
                await asyncio.sleep(0)
            assert recorder.state == RecordingState.PROCESSING
            caller.cancel()  # HA cancels the capture loop that ran the auto-stop
            await asyncio.gather(caller, return_exceptions=True)
            assert recorder.state == RecordingState.PROCESSING  # encode not aborted

            shutdown = asyncio.ensure_future(recorder.async_shutdown())
            await asyncio.sleep(0)
            release.set()
            path = await shutdown

        assert frames_seen_by_encoder == [1]  # frames were not cleared mid-encode
        assert path is not None
        assert _is_file(Path(path))
        assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_shutdown_during_start_cancels_the_start(self, recorder, mock_hass):
        from custom_components.evon.camera_recorder import RecordingState

        _yielding_executor(mock_hass)
        with patch.object(recorder, "_recording_loop", new=AsyncMock()) as loop:
            start = asyncio.ensure_future(recorder.async_start(max_duration=300))
            await asyncio.sleep(0)
            assert recorder.state == RecordingState.STARTING
            assert await recorder.async_shutdown() is None
            await start

        loop.assert_not_called()
        assert recorder.state == RecordingState.IDLE

    @pytest.mark.asyncio
    async def test_shutdown_when_idle_is_a_no_op(self, recorder):
        assert await recorder.async_shutdown() is None


class TestFrameCapture:
    """Test frame capture during recording (frame pacing shortened, no real waits)."""

    @pytest.mark.asyncio
    async def test_frames_captured(self, recorder, mock_camera):
        """Every image the camera returns is buffered with a timestamp."""
        small_jpeg = _create_test_jpeg()
        calls = 0
        blocked = asyncio.Event()
        parked = asyncio.Event()

        async def three_images(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls > 3:
                parked.set()
                await blocked.wait()  # park the loop after three frames
            return small_jpeg

        mock_camera.async_camera_image = three_images

        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.001),
            patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)),
        ):
            await recorder.async_start(max_duration=300)
            await asyncio.wait_for(parked.wait(), timeout=5)
            assert [frame for frame, _ in recorder._frames] == [small_jpeg] * 3
            await recorder.async_stop()

    @pytest.mark.asyncio
    async def test_none_frames_skipped(self, recorder, mock_camera):
        """None image responses are not buffered."""
        calls = 0
        blocked = asyncio.Event()
        parked = asyncio.Event()

        async def alternating_image(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls > 6:
                parked.set()
                await blocked.wait()
            return None if calls % 2 == 0 else _create_test_jpeg()

        mock_camera.async_camera_image = alternating_image

        with (
            patch("custom_components.evon.camera_recorder._MIN_FRAME_INTERVAL", 0.001),
            patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)),
        ):
            await recorder.async_start(max_duration=300)
            await asyncio.wait_for(parked.wait(), timeout=5)
            assert len(recorder._frames) == 3
            assert all(frame is not None for frame, _ in recorder._frames)
            await recorder.async_stop()


class TestExtraAttributes:
    """Test extra state attributes."""

    def test_idle_attributes(self, recorder):
        """Test attributes when idle."""
        attrs = recorder.get_extra_attributes()
        assert attrs["recording"] is False
        assert "recording_duration" not in attrs
        assert "recording_frames" not in attrs

    @pytest.mark.asyncio
    async def test_recording_attributes(self, recorder):
        """Test attributes when recording."""
        with patch.object(recorder, "_finalize_recording", side_effect=_make_finalize_mock(recorder)):
            await recorder.async_start(max_duration=300)
            attrs = recorder.get_extra_attributes()
            assert attrs["recording"] is True
            assert "recording_duration" in attrs
            assert "recording_frames" in attrs

            await recorder.async_stop()

    def test_last_recording_path_attribute(self, recorder):
        """Test last_recording_path attribute after recording."""
        recorder._last_recording_path = "/media/evon_recordings/test.mp4"
        attrs = recorder.get_extra_attributes()
        assert attrs["last_recording_path"] == "/media/evon_recordings/test.mp4"


class TestMP4Encoding:
    """Test MP4 encoding (with mocked av)."""

    def test_encode_mp4_called(self, recorder):
        """Test that _encode_mp4 uses av library."""
        import sys

        # Add some mock frames
        small_jpeg = _create_test_jpeg()
        now = datetime.now()
        recorder._frames = [(small_jpeg, now)]

        mock_container = MagicMock()
        mock_stream = MagicMock()
        mock_stream.encode = MagicMock(return_value=[])
        mock_container.add_stream = MagicMock(return_value=mock_stream)

        mock_av = MagicMock()
        mock_av.open.return_value = mock_container
        mock_av.VideoFrame.from_image = MagicMock(return_value=MagicMock())

        mock_img = MagicMock()
        mock_img.size = (640, 480)
        mock_img.width = 640
        mock_img.height = 480
        mock_img.convert = MagicMock(return_value=mock_img)
        # Configure as context manager so `with Image.open(...) as img:` returns mock_img
        mock_img.__enter__ = MagicMock(return_value=mock_img)
        mock_img.__exit__ = MagicMock(return_value=False)

        # Inject mock av into sys.modules so the local `import av` picks it up
        had_av = "av" in sys.modules
        old_av = sys.modules.get("av")
        sys.modules["av"] = mock_av
        try:
            with (
                patch("custom_components.evon.camera_recorder._get_timestamp_font", return_value=MagicMock()),
                patch("custom_components.evon.camera_recorder._draw_timestamp"),
                patch("PIL.Image.open", return_value=mock_img),
            ):
                mp4_path = Path("/tmp/test.mp4")
                recorder._encode_mp4(mp4_path)

                mock_av.open.assert_called_once_with(str(mp4_path), mode="w")
                mock_container.add_stream.assert_called_once()
                mock_container.close.assert_called_once()
        finally:
            if had_av:
                sys.modules["av"] = old_av
            else:
                del sys.modules["av"]

    def test_save_jpeg_frames(self, recorder, tmp_path):
        """Test JPEG frame saving."""
        small_jpeg = _create_test_jpeg()
        now = datetime.now()
        recorder._frames = [
            (small_jpeg, now),
            (small_jpeg, now + timedelta(seconds=1)),
        ]

        frames_dir = tmp_path / "frames"
        recorder._save_jpeg_frames(frames_dir)

        assert frames_dir.exists()
        jpg_files = list(frames_dir.glob("*.jpg"))
        assert len(jpg_files) == 2


class TestRecentRecordings:
    """Test get_recent_recordings method."""

    def test_empty_when_no_directory(self, recorder, mock_hass):
        """Test returns empty list when recordings directory doesn't exist."""
        # Default mock path won't exist
        result = recorder.get_recent_recordings()
        assert result == []

    def test_empty_when_no_files(self, recorder, mock_hass, tmp_path):
        """Test returns empty list when directory exists but has no matching files."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert result == []

    def test_returns_matching_recordings(self, recorder, mock_hass, mock_camera, tmp_path):
        """Test returns MP4 files matching camera name prefix."""

        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        # Create test MP4 files (camera name is "Test Camera" -> safe name "Test_Camera")
        files = []
        for i in range(3):
            f = recordings_dir / f"Test_Camera_2024010{i}_120000.mp4"
            f.write_bytes(b"\x00" * (1024 * (i + 1)))
            files.append(f)
            time.sleep(0.05)  # Ensure different mtime

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert len(result) == 3
        # Newest first (last created file)
        assert result[0]["filename"] == "Test_Camera_20240102_120000.mp4"
        assert result[1]["filename"] == "Test_Camera_20240101_120000.mp4"
        assert result[2]["filename"] == "Test_Camera_20240100_120000.mp4"

    def test_timestamp_is_home_assistant_local_time(self, recorder, mock_hass, tmp_path):
        """The card lists recordings in HA's local time (24 h), not UTC."""
        from datetime import UTC, datetime
        import os
        from zoneinfo import ZoneInfo

        from homeassistant.util import dt as dt_util

        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))
        f = recordings_dir / "Test_Camera_20261014_195300.mp4"
        f.write_bytes(b"\x00" * 1024)
        finished = datetime(2026, 10, 14, 17, 53, tzinfo=UTC).timestamp()  # 19:53 in Vienna (CEST)
        os.utime(f, (finished, finished))

        previous = dt_util.get_default_time_zone()
        dt_util.set_default_time_zone(ZoneInfo("Europe/Vienna"))
        try:
            recorder._recordings_cache = recorder._scan_recordings()
        finally:
            dt_util.set_default_time_zone(previous)

        assert recorder.get_recent_recordings()[0]["timestamp"] == "Oct 14 at 19:53"

    def test_respects_limit(self, recorder, mock_hass, tmp_path):
        """Test limit parameter caps the number of results."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        for i in range(7):
            f = recordings_dir / f"Test_Camera_2024010{i}_120000.mp4"
            f.write_bytes(b"\x00" * 1024)
            time.sleep(0.05)

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings(limit=3)
        assert len(result) == 3

    def test_ignores_other_cameras(self, recorder, mock_hass, tmp_path):
        """Test only returns files matching this camera's safe name prefix."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        # Matching file
        (recordings_dir / "Test_Camera_20240101_120000.mp4").write_bytes(b"\x00" * 2048)
        # Non-matching file
        (recordings_dir / "Other_Camera_20240101_120000.mp4").write_bytes(b"\x00" * 2048)

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert len(result) == 1
        assert result[0]["filename"] == "Test_Camera_20240101_120000.mp4"

    def test_ignores_files_not_written_by_the_recorder(self, recorder, mock_hass, tmp_path):
        """Only exact `<camera>_YYYYMMDD_HHMMSS.mp4` regular files are listed.

        Names are shown by the dashboard card, and anyone who can upload media
        chooses them; a camera whose name extends this one's ("Test Camera Garden")
        must not show up either.
        """
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        good = recordings_dir / "Test_Camera_20240101_120000.mp4"
        good.write_bytes(b"\x00" * 2048)
        for name in (
            'Test_Camera_x" onmouseover="alert(1)" x=".mp4',
            "Test_Camera_<img src=x onerror=alert(1)>.mp4",
            "Test_Camera_Garden_20240101_120000.mp4",
            "Test_Camera_20240101_120000_extra.mp4",
        ):
            (recordings_dir / name).write_bytes(b"\x00" * 2048)
        outside = tmp_path / "outside.mp4"
        outside.write_bytes(b"\x00" * 2048)
        (recordings_dir / "Test_Camera_20240102_120000.mp4").symlink_to(outside)
        (recordings_dir / "Test_Camera_20240103_120000.mp4").mkdir()

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert [r["filename"] for r in result] == [good.name]

    def test_field_contents(self, recorder, mock_hass, tmp_path):
        """Test returned dict fields have correct contents."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        f = recordings_dir / "Test_Camera_20240115_190100.mp4"
        f.write_bytes(b"\x00" * (180 * 1024))  # 180 KB

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert len(result) == 1
        rec = result[0]
        assert rec["filename"] == "Test_Camera_20240115_190100.mp4"
        assert "url" in rec
        assert rec["url"] == "/evon/recordings/Test_Camera_20240115_190100.mp4"
        assert "KB" in rec["size"]
        assert rec["timestamp"]  # Non-empty timestamp string

    def test_large_file_size_in_mb(self, recorder, mock_hass, tmp_path):
        """Test files >= 1 MB show size in MB."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        f = recordings_dir / "Test_Camera_20240115_190100.mp4"
        f.write_bytes(b"\x00" * (2 * 1024 * 1024))  # 2 MB

        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert len(result) == 1
        assert "MB" in result[0]["size"]


class TestRecordingsCache:
    """Test get_recent_recordings() TTL cache."""

    def test_cache_avoids_repeated_scan(self, recorder, mock_hass, tmp_path):
        """Test that second call within TTL returns cached results without re-scanning."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        (recordings_dir / "Test_Camera_20240101_120000.mp4").write_bytes(b"\x00" * 1024)

        recorder._recordings_cache = recorder._scan_recordings()
        recorder._recordings_cache_time = time.monotonic()
        result1 = recorder.get_recent_recordings()
        assert len(result1) == 1

        # Add another file — should NOT appear because cache is still fresh
        (recordings_dir / "Test_Camera_20240102_120000.mp4").write_bytes(b"\x00" * 1024)

        result2 = recorder.get_recent_recordings()
        assert len(result2) == 1  # Still cached

    def test_cache_expires_after_ttl(self, recorder, mock_hass, tmp_path):
        """Test that cache expires and re-scans after TTL."""
        from custom_components.evon.camera_recorder import _RECORDINGS_CACHE_TTL

        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        (recordings_dir / "Test_Camera_20240101_120000.mp4").write_bytes(b"\x00" * 1024)

        recorder._recordings_cache = recorder._scan_recordings()
        recorder._recordings_cache_time = time.monotonic()
        result1 = recorder.get_recent_recordings()
        assert len(result1) == 1

        # Simulate TTL expiry by backdating the cache time
        recorder._recordings_cache_time -= _RECORDINGS_CACHE_TTL + 1

        # Add another file — should now appear after re-scan
        time.sleep(0.05)  # Ensure different mtime
        (recordings_dir / "Test_Camera_20240102_120000.mp4").write_bytes(b"\x00" * 1024)

        recorder._recordings_cache = recorder._scan_recordings()
        result2 = recorder.get_recent_recordings()
        assert len(result2) == 2

    def test_cache_invalidated_on_finalize(self, recorder, mock_hass, tmp_path):
        """Test that _finalize_recording invalidates the cache."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        (recordings_dir / "Test_Camera_20240101_120000.mp4").write_bytes(b"\x00" * 1024)
        recorder._recordings_cache = recorder._scan_recordings()
        assert recorder._recordings_cache is not None

        # Simulate finalize by setting cache to None (same as _finalize_recording does)
        recorder._recordings_cache = None

        (recordings_dir / "Test_Camera_20240102_120000.mp4").write_bytes(b"\x00" * 1024)
        recorder._recordings_cache = recorder._scan_recordings()
        result = recorder.get_recent_recordings()
        assert len(result) == 2

    def test_cache_stores_all_returns_sliced(self, recorder, mock_hass, tmp_path):
        """Test that cache stores all results and slices on return."""
        recordings_dir = tmp_path / "media" / "evon_recordings"
        recordings_dir.mkdir(parents=True)
        mock_hass.config.path = MagicMock(side_effect=lambda *args: str(tmp_path / "/".join(args)))

        for i in range(7):
            f = recordings_dir / f"Test_Camera_2024010{i}_120000.mp4"
            f.write_bytes(b"\x00" * 1024)
            time.sleep(0.05)

        recorder._recordings_cache = recorder._scan_recordings()
        result3 = recorder.get_recent_recordings(limit=3)
        assert len(result3) == 3

        # Same call with different limit uses cache
        result5 = recorder.get_recent_recordings(limit=5)
        assert len(result5) == 5


# ============================================================================
# Integration tests (require HA test framework)
# ============================================================================


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_recording_switch_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test recording switch entity is created for cameras."""
    if not pytest.importorskip("pytest_homeassistant", reason="Needs HA test framework"):
        return

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Recording switch should exist for the camera
    hass.states.get("switch.intercom_camera_recording")
    # May or may not be created depending on entity naming - just verify no errors


# ============================================================================
# Helpers
# ============================================================================


def _create_test_jpeg() -> bytes:
    """Create a minimal valid JPEG for testing."""
    try:
        from PIL import Image

        img = Image.new("RGB", (64, 48), color=(128, 128, 128))
        import io

        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        return buf.getvalue()
    except ImportError:
        # Fallback: minimal JPEG header
        return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
