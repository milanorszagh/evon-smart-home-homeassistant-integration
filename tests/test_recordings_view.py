"""Tests for the authenticated Evon recordings HTTP view."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from aiohttp import web
from homeassistant.helpers.http import KEY_HASS
import pytest

from custom_components.evon.recordings_view import EvonRecordingsView

RECORDING = "Test_Camera_20240115_190100.mp4"


def _request() -> MagicMock:
    """A request whose app carries a hass that runs executor jobs in a thread."""

    async def _executor(fn, *args):
        return await asyncio.to_thread(fn, *args)

    hass = MagicMock()
    hass.async_add_executor_job = AsyncMock(side_effect=_executor)
    request = MagicMock()
    request.app = {KEY_HASS: hass}
    return request


def _write(path: Path, data: bytes = b"data") -> Path:
    path.write_bytes(data)
    return path


def test_view_requires_auth():
    """The view must enforce HA auth (no anonymous access to footage)."""
    assert EvonRecordingsView.requires_auth is True
    assert EvonRecordingsView.url == "/evon/recordings/{filename}"


@pytest.mark.asyncio
async def test_serves_existing_recording_as_mp4(tmp_path):
    """A real recording file is served as video/mp4 with nosniff."""
    _write(tmp_path / RECORDING, b"fake mp4 data")

    view = EvonRecordingsView(str(tmp_path))
    response = await view.get(_request(), RECORDING)
    assert isinstance(response, web.FileResponse)
    assert response.headers["Content-Type"] == "video/mp4"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.asyncio
async def test_serves_recording_of_a_camera_with_non_ascii_name(tmp_path):
    """The recorder keeps Unicode letters in the camera name (str.isalnum)."""
    name = "Haustür_Kamera_20240115_190100.mp4"
    _write(tmp_path / name)

    response = await EvonRecordingsView(str(tmp_path)).get(_request(), name)
    assert isinstance(response, web.FileResponse)


@pytest.mark.asyncio
async def test_filesystem_checks_run_in_the_executor(tmp_path):
    """Regression (MEDIA-9): resolve()/is_file() ran in the event loop."""
    _write(tmp_path / RECORDING)
    request = _request()

    await EvonRecordingsView(str(tmp_path)).get(request, RECORDING)

    request.app[KEY_HASS].async_add_executor_job.assert_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename",
    [
        "evil.html",
        "image.svg",
        "notes.txt",
        f"{RECORDING}.html",
        "Test_Camera_2024_190100.mp4",
        "..%2Fsecrets.yaml",
    ],
)
async def test_rejects_existing_files_that_are_not_recordings(tmp_path, filename):
    """Regression (MEDIA-8): any regular file in the folder was served.

    A .html/.svg dropped into /media/evon_recordings would be active content on
    the HA origin. Each file here exists, so only the name check can refuse it.
    """
    _write(tmp_path / filename)

    view = EvonRecordingsView(str(tmp_path))
    with pytest.raises(web.HTTPNotFound):
        await view.get(_request(), filename)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filename",
    ["../secrets.yaml", "../" + RECORDING, "sub/dir/file.mp4", "back\\slash.mp4", "..", ".", ""],
)
async def test_rejects_traversal(tmp_path, filename):
    """Traversal attempts 404 even when the target file exists outside the folder."""
    rec_dir = tmp_path / "evon_recordings"
    rec_dir.mkdir()
    _write(tmp_path / "secrets.yaml", b"token: hunter2")
    _write(tmp_path / RECORDING)

    view = EvonRecordingsView(str(rec_dir))
    with pytest.raises(web.HTTPNotFound):
        await view.get(_request(), filename)


@pytest.mark.asyncio
async def test_rejects_missing_recording(tmp_path):
    view = EvonRecordingsView(str(tmp_path))
    with pytest.raises(web.HTTPNotFound):
        await view.get(_request(), RECORDING)


@pytest.mark.asyncio
async def test_rejects_symlink_escaping_the_folder(tmp_path):
    """A recording-named symlink to a file outside the folder is not served (MUT-40)."""
    rec_dir = tmp_path / "evon_recordings"
    rec_dir.mkdir()
    outside = _write(tmp_path / "outside.mp4", b"private")
    (rec_dir / RECORDING).symlink_to(outside)

    view = EvonRecordingsView(str(rec_dir))
    with pytest.raises(web.HTTPNotFound):
        await view.get(_request(), RECORDING)


@pytest.mark.asyncio
async def test_rejects_directory_with_a_recording_name(tmp_path):
    """The mp4_and_frames folder or any directory is never served."""
    (tmp_path / RECORDING).mkdir()

    view = EvonRecordingsView(str(tmp_path))
    with pytest.raises(web.HTTPNotFound):
        await view.get(_request(), RECORDING)
