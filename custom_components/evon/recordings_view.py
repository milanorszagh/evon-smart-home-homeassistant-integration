"""Authenticated HTTP view for serving Evon camera recordings.

Replaces the previous unauthenticated ``/evon/recordings`` static path. Static
paths registered via ``async_register_static_paths`` are served without any auth
check (same as the ``www/`` folder), which made every camera recording MP4
downloadable by anyone who could reach the Home Assistant HTTP port — including
over a Nabu Casa remote URL or reverse proxy.

``HomeAssistantView`` enforces auth by default (``requires_auth = True``), so
both a bearer token and an ``auth/sign_path`` signed URL — the latter is what
the Lovelace card uses for inline ``<video>`` playback — are accepted, while an
anonymous request gets 401. Files also remain browsable through ``media_source``
(the HA media browser), which is likewise auth-gated.
"""

from __future__ import annotations

import logging
from pathlib import Path
import re

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.helpers.http import KEY_HASS

_LOGGER = logging.getLogger(__name__)

# The only names the recorder writes (``<safe camera name>_YYYYMMDD_HHMMSS.mp4``,
# the same shape ``_scan_recordings`` lists). Anything else in the folder — e.g.
# an .html/.svg uploaded via Samba — would be active content on the HA origin.
# ``\w`` (not ``[A-Za-z0-9_]``): the recorder keeps Unicode letters (str.isalnum).
_RECORDING_NAME = re.compile(r"[\w-]+_[0-9]{8}_[0-9]{6}\.mp4")


class EvonRecordingsView(HomeAssistantView):
    """Serve Evon camera recording files behind Home Assistant auth."""

    url = "/evon/recordings/{filename}"
    name = "evon:recordings"
    requires_auth = True

    def __init__(self, recordings_dir: str) -> None:
        """Store the directory that holds the recording files."""
        self._recordings_dir = Path(recordings_dir).resolve()

    async def get(self, request: web.Request, filename: str) -> web.StreamResponse:
        """Serve a single recording file, rejecting anything else.

        Only recorder-shaped names are accepted (no separators or dot segments
        can match), and the resolved path must be a regular file inside the
        recordings directory (a symlink pointing outside is refused).
        """
        if not _RECORDING_NAME.fullmatch(filename):
            raise web.HTTPNotFound

        hass = request.app[KEY_HASS]
        candidate = await hass.async_add_executor_job(self._resolve_recording, filename)
        if candidate is None:
            raise web.HTTPNotFound

        return web.FileResponse(
            candidate,
            headers={"Content-Type": "video/mp4", "X-Content-Type-Options": "nosniff"},
        )

    def _resolve_recording(self, filename: str) -> Path | None:
        """Return the confined, existing recording path (filesystem I/O; executor)."""
        candidate = (self._recordings_dir / filename).resolve()
        if not candidate.is_relative_to(self._recordings_dir) or not candidate.is_file():
            return None
        return candidate
