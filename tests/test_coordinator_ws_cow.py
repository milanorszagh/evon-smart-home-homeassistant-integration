"""Tests for copy-on-write semantics in WebSocket entity updates."""

from __future__ import annotations

import time
import types
from unittest.mock import MagicMock

import pytest


def make_ws_coordinator():
    """A coordinator stand-in with the REAL WS handler and button wiring bound.

    ``MagicMock(spec=EvonDataUpdateCoordinator)`` keeps unknown attribute names
    an error; the methods under test are the production ones, so coverage and
    renames are seen (an ast/exec copy hid both).
    """
    from custom_components.evon.coordinator import EvonDataUpdateCoordinator

    obj = MagicMock(spec=EvonDataUpdateCoordinator)
    obj.data = None
    obj._data_index = {}
    obj._ws_update_timestamps = {}
    obj._ws_key_update_timestamps = {}
    obj._button_detector = None
    obj._button_double_click_delay = 0.8
    obj._ws_client = None
    obj.hass = MagicMock()
    obj.config_entry = MagicMock()
    # A plain mock: the spec'd one is an AsyncMock whose coroutine the mocked
    # task factory would never await.
    obj.async_request_refresh = MagicMock()
    obj._maybe_import_energy_statistics = MagicMock()
    for name in (
        "_handle_ws_values_changed",
        "_replace_entity",
        "_get_button_detector",
        "_handle_button_press",
        "_button_press_timeout",
        "_fire_button_event",
    ):
        setattr(obj, name, types.MethodType(getattr(EvonDataUpdateCoordinator, name), obj))
    return obj


class TestCopyOnWriteWSUpdates:
    """Test that WS updates use copy-on-write instead of in-place mutation."""

    @pytest.fixture
    def coordinator_and_method(self):
        """Create a coordinator stand-in with the real WS handler bound."""
        return make_ws_coordinator()

    def _setup_data(self, coordinator, entity_type, entities):
        """Set up coordinator data and index for testing."""
        data = {entity_type: entities}
        coordinator.data = data

        # Build the index
        for entity in entities:
            if entity and "id" in entity:
                coordinator._data_index[(entity_type, entity["id"])] = entity

        return data

    def test_ws_update_calls_async_update_listeners_not_async_set_updated_data(self, coordinator_and_method):
        """WS updates should call async_update_listeners, NOT async_set_updated_data.

        async_set_updated_data cancels and reschedules the REST poll timer.
        If WS events for other devices fire frequently (every few seconds), the
        60-second REST poll timer is continuously reset and never actually fires,
        leaving stale state indefinitely (e.g., light showing 'on' when it's off).

        Using async_update_listeners notifies entities without touching the timer.
        """
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False, "brightness": 0}
        self._setup_data(coordinator, "lights", [light_entity])

        coordinator._handle_ws_values_changed("light_1", {"IsOn": True})

        coordinator.async_update_listeners.assert_called_once()
        coordinator.async_set_updated_data.assert_not_called()

    def test_ws_update_creates_new_entity_dict(self, coordinator_and_method):
        """After a WS update, the entity dict should be a different object (copy-on-write)."""
        coordinator = coordinator_and_method

        # Set up a light entity
        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False, "brightness": 0}
        data = self._setup_data(coordinator, "lights", [light_entity])

        # Capture the original entity identity
        original_id = id(light_entity)

        # Simulate WS update: turn on the light
        coordinator._handle_ws_values_changed("light_1", {"IsOn": True, "ScaledBrightness": 75})

        # The entity in the list should be a DIFFERENT object (copy-on-write)
        updated_entity = data["lights"][0]
        assert id(updated_entity) != original_id, (
            "Entity dict should be a new object after WS update (copy-on-write), "
            "but it's the same object (in-place mutation)"
        )

        # The updated entity should have the new values
        assert updated_entity["is_on"] is True
        assert updated_entity["brightness"] == 75

        # The original dict should NOT have been mutated
        assert light_entity["is_on"] is False
        assert light_entity["brightness"] == 0

    def test_data_index_updated_with_new_entity(self, coordinator_and_method):
        """After a WS update, _data_index should point to the new entity copy."""
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False, "brightness": 0}
        self._setup_data(coordinator, "lights", [light_entity])

        original_id = id(coordinator._data_index[("lights", "light_1")])

        coordinator._handle_ws_values_changed("light_1", {"IsOn": True})

        new_entity = coordinator._data_index[("lights", "light_1")]
        assert id(new_entity) != original_id, "_data_index should point to the new copy, not the original entity"
        assert new_entity["is_on"] is True

    def test_concurrent_reader_sees_consistent_data(self, coordinator_and_method):
        """Simulate a concurrent reader holding a reference to the old entity."""
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False, "brightness": 50}
        self._setup_data(coordinator, "lights", [light_entity])

        # A concurrent reader grabs a reference to the entity
        reader_ref = light_entity

        # WS update happens
        coordinator._handle_ws_values_changed("light_1", {"IsOn": True, "ScaledBrightness": 100})

        # The reader's reference should still have the OLD values (no partial update)
        assert reader_ref["is_on"] is False
        assert reader_ref["brightness"] == 50

    def test_doorbell_event_fires_with_cow(self, coordinator_and_method):
        """Doorbell events should still fire correctly with copy-on-write."""
        coordinator = coordinator_and_method

        intercom_entity = {
            "id": "intercom_1",
            "name": "Main Intercom",
            "doorbell_triggered": False,
        }
        self._setup_data(coordinator, "intercoms", [intercom_entity])

        coordinator._handle_ws_values_changed("intercom_1", {"DoorBellTriggered": True})

        # Doorbell event should have been fired
        coordinator.hass.bus.async_fire.assert_called_once()
        call_args = coordinator.hass.bus.async_fire.call_args
        assert call_args[0][0] == "evon_doorbell"
        assert call_args[0][1]["device_id"] == "intercom_1"

    def test_smart_meter_statistics_import_with_cow(self, coordinator_and_method):
        """Energy statistics import should use the new entity copy."""
        coordinator = coordinator_and_method

        meter_entity = {
            "id": "meter_1",
            "name": "Smart Meter",
            "power_l1": 100.0,
            "power_l2": 200.0,
            "power_l3": 300.0,
        }
        self._setup_data(coordinator, "smart_meters", [meter_entity])

        coordinator._handle_ws_values_changed("meter_1", {"P1": 150.0})

        # _maybe_import_energy_statistics should be called with the updated copy
        coordinator._maybe_import_energy_statistics.assert_called_once()
        call_args = coordinator._maybe_import_energy_statistics.call_args
        assert call_args[0][0] == "meter_1"
        # The entity passed should be the updated copy, not the original
        passed_entity = call_args[0][1]
        assert passed_entity["power_l1"] == 150.0

    def test_unknown_instance_ignored(self, coordinator_and_method):
        """WS updates for unknown instances should be silently ignored."""
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False}
        self._setup_data(coordinator, "lights", [light_entity])

        # Update for an unknown instance should not crash
        coordinator._handle_ws_values_changed("unknown_id", {"IsOn": True})

        # No data update should have been triggered
        coordinator.async_set_updated_data.assert_not_called()

    def test_empty_coord_data_no_copy(self, coordinator_and_method):
        """If ws_to_coordinator_data returns nothing, no copy should be created."""
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False}
        self._setup_data(coordinator, "lights", [light_entity])

        original_id = id(light_entity)

        # Send a property that doesn't map to any coordinator key
        coordinator._handle_ws_values_changed("light_1", {"UnknownProp": 42})

        # Entity should not have been replaced (no changes to apply)
        assert id(coordinator._data_index[("lights", "light_1")]) == original_id
        coordinator.async_set_updated_data.assert_not_called()

    def test_ws_update_records_timestamp(self, coordinator_and_method):
        """Each WS update records a per-entity timestamp used by the poll-merge step."""
        coordinator = coordinator_and_method

        light_entity = {"id": "light_1", "name": "Test Light", "is_on": False}
        self._setup_data(coordinator, "lights", [light_entity])

        before = time.monotonic()
        coordinator._handle_ws_values_changed("light_1", {"IsOn": True})
        after = time.monotonic()

        ts = coordinator._ws_update_timestamps.get(("lights", "light_1"))
        assert ts is not None
        assert before <= ts <= after

    def test_ws_update_records_per_key_timestamps_for_smart_meters(self, coordinator_and_method):
        """Meter WS events record which keys they updated, for the poll merge."""
        coordinator = coordinator_and_method
        meter = {"id": "m1", "name": "Meter", "power_l1": 1.0, "energy": 5.0}
        self._setup_data(coordinator, "smart_meters", [meter])
        coordinator._ws_key_update_timestamps = {}

        coordinator._handle_ws_values_changed("m1", {"P1": 2.0})

        assert set(coordinator._ws_key_update_timestamps[("smart_meters", "m1")]) >= {"power_l1"}
        assert "energy" not in coordinator._ws_key_update_timestamps[("smart_meters", "m1")]

    def test_ws_update_records_exactly_the_converted_meter_keys(self, coordinator_and_method):
        """The poll merge trusts exactly the keys a meter WS event converted."""
        from custom_components.evon.ws_mappings import ws_to_coordinator_data

        coordinator = coordinator_and_method
        meter = {"id": "m1", "name": "Meter", "power_l1": 1.0, "power_l2": 2.0, "power_l3": 3.0, "energy": 5.0}
        self._setup_data(coordinator, "smart_meters", [meter])
        properties = {"P1": 4.0, "Energy": 6.0}
        expected = set(ws_to_coordinator_data("smart_meters", properties, dict(meter)))

        coordinator._handle_ws_values_changed("m1", properties)

        assert set(coordinator._ws_key_update_timestamps[("smart_meters", "m1")]) == expected

    def test_conversion_failure_requests_refresh_without_touching_data(self, coordinator_and_method):
        from unittest.mock import patch

        coordinator = coordinator_and_method
        light = {"id": "light_1", "name": "Light", "is_on": True}
        data = self._setup_data(coordinator, "lights", [light])

        with patch(
            "custom_components.evon.coordinator.ws_to_coordinator_data",
            side_effect=ValueError("conversion failed"),
        ):
            coordinator._handle_ws_values_changed("light_1", {"IsOn": False})

        # Tied to the config entry, so an unload cancels it (COORD-18).
        coordinator.config_entry.async_create_background_task.assert_called_once()
        assert data["lights"][0] is light
        assert ("lights", "light_1") not in coordinator._ws_update_timestamps
        coordinator.async_update_listeners.assert_not_called()


class _FakeLoop:
    """Fake clock + loop.call_later that fires due timers in order."""

    class _Handle:
        def __init__(self, when, callback, args):
            self.when, self.callback, self.args = when, callback, args
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    def __init__(self):
        self.now = 0.0
        self.handles: list = []

    def call_later(self, delay, callback, *args):
        handle = self._Handle(self.now + delay, callback, args)
        self.handles.append(handle)
        return handle

    def advance(self, to: float) -> None:
        while True:
            due = [h for h in self.handles if not h.cancelled and h.when <= to]
            if not due:
                break
            handle = min(due, key=lambda h: h.when)
            handle.cancelled = True
            self.now = handle.when
            handle.callback(*handle.args)
        self.now = to


class TestButtonWiring:
    """WS IsOn events → ButtonPressDetector → timer → evon_button_press (TQ-COORD-6/7)."""

    def _setup(self):
        coordinator = make_ws_coordinator()
        loop = _FakeLoop()
        coordinator.hass.loop.call_later = loop.call_later
        button = {"id": "btn1", "name": "Hall Button", "last_event_type": None, "last_event_id": 0}
        coordinator.data = {"button_events": [button]}
        coordinator._data_index = {("button_events", "btn1"): button}
        return coordinator, loop, button

    def _press(self, coordinator, loop, events):
        from unittest.mock import patch

        with patch("custom_components.evon.coordinator.button_press.time.monotonic", lambda: loop.now):
            for when, is_on in events:
                loop.advance(when)
                coordinator._handle_ws_values_changed("btn1", {"IsOn": is_on})
            loop.advance(loop.now + 10.0)

    def test_subscription_snapshot_value_fires_no_press(self):
        """The IsOn=False every button reports in the initial values of a (re)subscribe
        is not a release (COORD-2: 34 phantom single presses per reconnect, journal
        2026-11-14/15). It still updates the entity data."""
        coordinator, loop, _ = self._setup()
        coordinator._ws_client = MagicMock(receiving_initial_values=True)

        self._press(coordinator, loop, [(0.0, False)])

        coordinator.hass.bus.async_fire.assert_not_called()
        assert coordinator._data_index[("button_events", "btn1")]["is_on"] is False

    def test_press_after_the_snapshot_is_detected(self):
        coordinator, loop, _ = self._setup()
        coordinator._ws_client = MagicMock(receiving_initial_values=True)
        self._press(coordinator, loop, [(0.0, False)])
        coordinator._ws_client.receiving_initial_values = False

        self._press(coordinator, loop, [(20.0, True), (20.15, False)])

        coordinator.hass.bus.async_fire.assert_called_once_with(
            "evon_button_press", {"device_id": "btn1", "name": "Hall Button", "press_type": "single_press"}
        )

    @pytest.mark.parametrize(
        ("before", "snapshot", "after", "expected"),
        [
            ([(0.0, True)], False, [(2.1, True), (2.3, False)], "single_press"),
            ([(0.0, True), (0.1, False)], False, [], "single_press"),
            ([(0.0, True)], True, [(2.0, False)], "long_press"),
        ],
        ids=["lost-release", "pending-click", "still-held"],
    )
    def test_snapshot_reconciles_an_open_press_without_firing(self, before, snapshot, after, expected):
        from unittest.mock import patch

        coordinator, loop, _ = self._setup()
        with patch("custom_components.evon.coordinator.button_press.time.monotonic", lambda: loop.now):
            for when, is_on in before:
                loop.advance(when)
                coordinator._handle_ws_values_changed("btn1", {"IsOn": is_on})
            loop.advance(0.2)
            coordinator._ws_client = MagicMock(receiving_initial_values=True)
            coordinator._handle_ws_values_changed("btn1", {"IsOn": snapshot})
            coordinator._ws_client.receiving_initial_values = False
            coordinator.hass.bus.async_fire.assert_not_called()

        self._press(coordinator, loop, after)
        coordinator.hass.bus.async_fire.assert_called_once_with(
            "evon_button_press", {"device_id": "btn1", "name": "Hall Button", "press_type": expected}
        )

    def test_short_press_fires_single_press_after_the_timer(self):
        from unittest.mock import patch

        coordinator, loop, original = self._setup()

        with patch("custom_components.evon.coordinator.button_press.time.monotonic", lambda: loop.now):
            coordinator._handle_ws_values_changed("btn1", {"IsOn": True})
            loop.advance(0.15)
            coordinator._handle_ws_values_changed("btn1", {"IsOn": False})
            before_timer = coordinator._data_index[("button_events", "btn1")]
            coordinator._ws_update_timestamps.clear()
            loop.advance(5.0)

        coordinator.hass.bus.async_fire.assert_called_once_with(
            "evon_button_press", {"device_id": "btn1", "name": "Hall Button", "press_type": "single_press"}
        )
        current = coordinator._data_index[("button_events", "btn1")]
        assert current["last_event_type"] == "single_press"
        assert current["last_event_id"] == 1
        # Copy-on-write: the event landed on a new dict that is in both the index
        # and the data list; a reader's old reference is untouched.
        assert coordinator.data["button_events"][0] is current
        assert current is not before_timer
        assert before_timer["last_event_id"] == 0
        assert original["last_event_id"] == 0
        # Recorded like a WS update, so a poll finishing later keeps the event.
        assert ("button_events", "btn1") in coordinator._ws_update_timestamps
        coordinator.async_update_listeners.assert_called()

    def test_repeated_presses_increment_last_event_id_on_the_current_dict(self):
        coordinator, loop, _ = self._setup()

        self._press(coordinator, loop, [(0.0, True), (0.1, False)])
        self._press(coordinator, loop, [(20.0, True), (20.1, False), (20.3, True), (20.4, False)])

        current = coordinator._data_index[("button_events", "btn1")]
        assert current["last_event_id"] == 2
        assert current["last_event_type"] == "double_press"
        assert [c.args[1]["press_type"] for c in coordinator.hass.bus.async_fire.call_args_list] == [
            "single_press",
            "double_press",
        ]

    def test_long_press_fires_on_release(self):
        coordinator, loop, _ = self._setup()

        self._press(coordinator, loop, [(0.0, True), (2.0, False)])

        current = coordinator._data_index[("button_events", "btn1")]
        assert current["last_event_type"] == "long_press"
        assert current["last_event_id"] == 1
        assert coordinator.data["button_events"][0] is current

    def test_timeout_for_a_removed_button_does_nothing(self):
        coordinator, loop, _ = self._setup()
        from unittest.mock import patch

        with patch("custom_components.evon.coordinator.button_press.time.monotonic", lambda: loop.now):
            coordinator._handle_ws_values_changed("btn1", {"IsOn": True})
            loop.advance(0.1)
            coordinator._handle_ws_values_changed("btn1", {"IsOn": False})
            coordinator._data_index = {}  # button gone after a poll
            loop.advance(5.0)

        coordinator.hass.bus.async_fire.assert_not_called()


class TestPollWsMerge:
    """Test that the periodic HTTP poll preserves WS updates that arrived during it."""

    def _make_coordinator(self):
        """Build a real EvonDataUpdateCoordinator-like object with the merge method bound."""
        from custom_components.evon.coordinator import EvonDataUpdateCoordinator

        obj = MagicMock(spec=EvonDataUpdateCoordinator)
        obj._data_index = {}
        obj._ws_update_timestamps = {}
        obj._ws_key_update_timestamps = {}
        # Bind the real method we want to test
        obj._merge_ws_updates_into_poll_result = types.MethodType(
            EvonDataUpdateCoordinator._merge_ws_updates_into_poll_result, obj
        )
        return obj

    def test_merge_preserves_ws_update_after_poll_start(self):
        """A WS update with timestamp > poll_start_time replaces the poll's entity."""
        coord = self._make_coordinator()
        poll_start = 100.0
        # Poll's stale result for this light
        result = {"lights": [{"id": "light_1", "name": "Test Light", "is_on": False, "brightness": 0}]}
        # WS-updated version in _data_index (different dict object)
        ws_entity = {"id": "light_1", "name": "Test Light", "is_on": True, "brightness": 75}
        coord._data_index[("lights", "light_1")] = ws_entity
        coord._ws_update_timestamps[("lights", "light_1")] = poll_start + 5.0  # arrived 5s into poll

        coord._merge_ws_updates_into_poll_result(result, poll_start)

        # Poll's stale entity replaced with WS-updated one
        assert result["lights"][0] is ws_entity
        assert result["lights"][0]["is_on"] is True
        assert result["lights"][0]["brightness"] == 75

    def test_merge_ignores_ws_update_from_before_poll(self):
        """A WS update with timestamp < poll_start_time is older than poll data — poll wins."""
        coord = self._make_coordinator()
        poll_start = 100.0
        result = {"lights": [{"id": "light_1", "name": "Fresh Poll", "is_on": True}]}
        coord._data_index[("lights", "light_1")] = {"id": "light_1", "name": "Old WS", "is_on": False}
        coord._ws_update_timestamps[("lights", "light_1")] = poll_start - 10.0  # older than poll

        coord._merge_ws_updates_into_poll_result(result, poll_start)

        # Poll's entity untouched
        assert result["lights"][0]["name"] == "Fresh Poll"
        assert result["lights"][0]["is_on"] is True

    def test_merge_smart_meter_keeps_ws_counters_and_poll_derived_values(self):
        """Smart meters: WS-delivered fields win (the poll's snapshot is older — it
        would regress the total_increasing energy counter), poll-only inputs and
        poll-derived values come from the poll, which just computed them."""
        from custom_components.evon.const import ENTITY_TYPE_SMART_METERS

        coord = self._make_coordinator()
        poll_start = 100.0
        poll_meter = {
            "id": "m1",
            "name": "Meter",
            "power": 200,
            "energy": 2697.4,
            "feed_in": 12,
            "energy_today_calculated": 5.5,
        }
        result = {ENTITY_TYPE_SMART_METERS: [poll_meter]}
        ws_meter = {
            "id": "m1",
            "name": "Meter",
            "power": 195,
            "energy": 2697.5,
            "feed_in": 10,
            "energy_today_calculated": 4.0,
        }
        coord._data_index[(ENTITY_TYPE_SMART_METERS, "m1")] = ws_meter
        coord._ws_update_timestamps[(ENTITY_TYPE_SMART_METERS, "m1")] = poll_start + 3.0
        coord._ws_key_update_timestamps[(ENTITY_TYPE_SMART_METERS, "m1")] = {
            "energy": poll_start + 3.0,
            "power": poll_start + 3.0,
        }

        coord._merge_ws_updates_into_poll_result(result, poll_start)

        merged = result[ENTITY_TYPE_SMART_METERS][0]
        assert merged["energy"] == 2697.5  # WS counter — must not regress to the poll's 2697.4
        assert merged["power"] == 195
        assert merged["feed_in"] == 12  # poll-only input
        assert merged["energy_today_calculated"] == 5.5  # poll-derived
        # Neither input is mutated: readers may still hold either dict
        assert ws_meter["energy_today_calculated"] == 4.0
        assert poll_meter["energy"] == 2697.4

    def test_merge_smart_meter_poll_wins_for_keys_ws_did_not_update_during_poll(self):
        """Meters push readings every few seconds, so almost every poll sees a WS
        event. Only the keys that event carried may override the poll; the rest
        (e.g. the daily array the controller shifts at midnight) must come from the
        poll, which read them more recently than the WS copy."""
        from custom_components.evon.const import ENTITY_TYPE_SMART_METERS

        coord = self._make_coordinator()
        poll_start = 100.0
        result = {
            ENTITY_TYPE_SMART_METERS: [{"id": "m1", "power_l1": 100, "energy_data_month": [1, 2, 3], "energy_24h": 9.0}]
        }
        coord._data_index[(ENTITY_TYPE_SMART_METERS, "m1")] = {
            "id": "m1",
            "power_l1": 120,
            "energy_data_month": [0, 1, 2],
            "energy_24h": 8.0,
        }
        coord._ws_update_timestamps[(ENTITY_TYPE_SMART_METERS, "m1")] = poll_start + 2.0
        coord._ws_key_update_timestamps[(ENTITY_TYPE_SMART_METERS, "m1")] = {
            "power_l1": poll_start + 2.0,  # pushed during the poll
            "energy_data_month": poll_start - 50.0,  # last pushed long before the poll
        }

        coord._merge_ws_updates_into_poll_result(result, poll_start)

        merged = result[ENTITY_TYPE_SMART_METERS][0]
        assert merged["power_l1"] == 120
        assert merged["energy_data_month"] == [1, 2, 3]
        assert merged["energy_24h"] == 9.0

    def test_merge_handles_missing_entity_in_index(self):
        """If a tracked timestamp points to an entity no longer in _data_index, skip it."""
        coord = self._make_coordinator()
        poll_start = 100.0
        result = {"lights": [{"id": "light_1", "is_on": False}]}
        # Timestamp recorded but entity gone from index (e.g. removed)
        coord._ws_update_timestamps[("lights", "ghost")] = poll_start + 5.0

        # Must not raise
        coord._merge_ws_updates_into_poll_result(result, poll_start)
        assert result["lights"][0]["is_on"] is False

    def test_merge_handles_missing_entity_in_result(self):
        """If a WS-tracked entity isn't in this poll's result, skip it (no crash)."""
        coord = self._make_coordinator()
        poll_start = 100.0
        result = {"lights": []}  # poll returned no lights at all
        coord._data_index[("lights", "light_1")] = {"id": "light_1", "is_on": True}
        coord._ws_update_timestamps[("lights", "light_1")] = poll_start + 5.0

        # Must not raise
        coord._merge_ws_updates_into_poll_result(result, poll_start)
        assert result["lights"] == []

    def test_merge_noop_when_no_timestamps(self):
        """No WS timestamps recorded → merge is a no-op."""
        coord = self._make_coordinator()
        original_result = {"lights": [{"id": "light_1", "is_on": False}]}
        result = original_result

        coord._merge_ws_updates_into_poll_result(result, 100.0)

        assert result is original_result
        assert result["lights"][0]["is_on"] is False
