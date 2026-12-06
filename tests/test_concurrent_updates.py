"""Tests for concurrent WS + HTTP updates (C-M12).

The WS handler is synchronous, so the poll can never replace ``self.data`` while
it runs (the old "data replaced mid-handler" scenario was impossible). What can
overlap is a WS event arriving while a poll is in flight; the poll's merge step
must then keep the WS value.
"""

from __future__ import annotations

import time
import types

import pytest

from tests.test_coordinator_ws_cow import make_ws_coordinator


@pytest.fixture
def coordinator():
    """Coordinator stand-in with the real WS handler and the real poll merge."""
    from custom_components.evon.coordinator import EvonDataUpdateCoordinator

    coord = make_ws_coordinator()
    coord._merge_ws_updates_into_poll_result = types.MethodType(
        EvonDataUpdateCoordinator._merge_ws_updates_into_poll_result, coord
    )
    return coord


class TestConcurrentWSAndHTTP:
    """Test WS value update arriving during/after HTTP poll."""

    def test_ws_update_applies_to_current_data(self, coordinator):
        """Test that WS update correctly modifies the entity in data."""
        light_entity = {"id": "light_1", "is_on": False, "brightness": 0, "name": "Test Light"}
        data = {"lights": [light_entity]}
        coordinator.data = data
        coordinator._data_index = {("lights", "light_1"): light_entity}

        coordinator._handle_ws_values_changed("light_1", {"IsOn": True, "ScaledBrightness": 80})

        # The original entity is not mutated (copy-on-write) ...
        assert light_entity["is_on"] is False
        # ... the data list holds the updated copy.
        updated = data["lights"][0]
        assert updated["is_on"] is True
        assert updated["brightness"] == 80

        coordinator.async_update_listeners.assert_called_once()
        coordinator.async_set_updated_data.assert_not_called()

    def test_ws_update_during_poll_survives_the_poll_result(self, coordinator):
        """A WS event that lands while a poll is in flight beats the poll's
        older snapshot when the poll completes."""
        light_entity = {"id": "light_1", "is_on": False, "brightness": 0, "name": "Test Light"}
        coordinator.data = {"lights": [light_entity]}
        coordinator._data_index = {("lights", "light_1"): light_entity}

        poll_start = time.monotonic()
        # WS confirms the light turned on while the poll is still fetching ...
        coordinator._handle_ws_values_changed("light_1", {"IsOn": True, "ScaledBrightness": 80})
        # ... and the poll's snapshot, taken at poll_start, still says off.
        poll_result = {"lights": [{"id": "light_1", "is_on": False, "brightness": 0, "name": "Test Light"}]}

        coordinator._merge_ws_updates_into_poll_result(poll_result, poll_start)

        assert poll_result["lights"][0]["is_on"] is True
        assert poll_result["lights"][0]["brightness"] == 80

    def test_ws_update_before_poll_start_loses_to_the_poll(self, coordinator):
        light_entity = {"id": "light_1", "is_on": False, "brightness": 0, "name": "Test Light"}
        coordinator.data = {"lights": [light_entity]}
        coordinator._data_index = {("lights", "light_1"): light_entity}

        coordinator._handle_ws_values_changed("light_1", {"IsOn": True})
        poll_start = time.monotonic() + 1.0  # poll started after the WS event
        poll_result = {"lights": [{"id": "light_1", "is_on": False, "brightness": 0, "name": "Test Light"}]}

        coordinator._merge_ws_updates_into_poll_result(poll_result, poll_start)

        assert poll_result["lights"][0]["is_on"] is False

    def test_ws_update_for_unknown_instance_ignored(self, coordinator):
        """Test that WS updates for unknown instances are silently ignored."""
        coordinator.data = {"lights": []}
        coordinator._data_index = {}

        coordinator._handle_ws_values_changed("unknown_device", {"IsOn": True})

        coordinator.async_update_listeners.assert_not_called()
        assert coordinator._ws_update_timestamps == {}

    def test_ws_update_with_empty_properties_ignored(self, coordinator):
        """Test that WS updates with empty properties are ignored."""
        light = {"id": "light_1", "is_on": True}
        coordinator.data = {"lights": [light]}
        coordinator._data_index = {("lights", "light_1"): light}

        coordinator._handle_ws_values_changed("light_1", {})

        coordinator.async_update_listeners.assert_not_called()
        assert coordinator._data_index[("lights", "light_1")] is light

    def test_ws_update_with_none_data_ignored(self, coordinator):
        """Test that WS update is ignored when coordinator data is None."""
        coordinator.data = None

        coordinator._handle_ws_values_changed("light_1", {"IsOn": True})

        coordinator.async_update_listeners.assert_not_called()
