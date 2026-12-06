"""Brightness conversion edge cases, driven through the real EvonLight (C-M5).

Evon uses 0-100 %, Home Assistant 0-255. AGENTS.md (Common Pitfalls #3): convert
with round() in both directions and clamp HA→Evon to at least 1 % so HA
brightness 1 never turns into 0 %.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import requires_ha_test_framework

pytestmark = requires_ha_test_framework


def _make_light(data):
    from custom_components.evon.light import EvonLight

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.ws_connected = True
    coordinator.get_ws_update_timestamp = MagicMock(return_value=None)
    coordinator.get_entity_data = MagicMock(return_value=dict(data))
    entry = MagicMock()
    entry.options = {}
    api = MagicMock()
    api.turn_on_light = AsyncMock()
    api.set_light_brightness = AsyncMock()
    light = EvonLight(coordinator, "light_1", "Test", "", entry, api)
    light.hass = MagicMock()
    light.async_write_ha_state = MagicMock()
    return light


@pytest.mark.parametrize(
    ("evon", "ha"),
    [(0, 0), (1, 3), (50, 128), (75, 191), (99, 252), (100, 255)],
)
def test_reported_brightness_reads_as_rounded_ha_value(evon, ha):
    """EvonLight.brightness converts the device's percentage with round()."""
    light = _make_light({"is_on": True, "brightness": evon})
    assert light.brightness == ha


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ha", "evon"),
    [(1, 1), (2, 1), (3, 1), (127, 50), (128, 50), (254, 100), (255, 100)],
)
async def test_turn_on_brightness_sends_rounded_clamped_percentage(ha, evon):
    """HA brightness → Evon percentage: round(), clamped to 1..100 (HA 1 → Evon 1, not 0)."""
    light = _make_light({"is_on": False, "brightness": 0})
    with patch("custom_components.evon.base_entity.async_call_later"):
        await light.async_turn_on(brightness=ha)

    light._api.set_light_brightness.assert_awaited_once_with("light_1", evon)
    assert light.brightness == ha  # optimistic value is the requested HA brightness


@pytest.mark.asyncio
@pytest.mark.parametrize(("evon", "ha"), [(1, 3), (50, 128), (99, 252)])
async def test_turn_on_restores_last_brightness_as_displayed(evon, ha):
    """A plain turn_on shows the last reported brightness with the same rounding the
    brightness property uses (CTRL-8: no 127 → 128 jump after confirmation)."""
    light = _make_light({"is_on": True, "brightness": evon})
    light._handle_coordinator_update()  # remembers the last reported brightness
    assert light.brightness == ha

    # Evon fades to 0 % on turn-off, so the restore must come from the remembered value.
    light.coordinator.get_entity_data.return_value = {"is_on": False, "brightness": 0}
    light._handle_coordinator_update()
    with patch("custom_components.evon.base_entity.async_call_later"):
        await light.async_turn_on()

    assert light.brightness == ha
