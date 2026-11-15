"""Integration tests for Evon switch platform."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from tests.conftest import MOCK_INSTANCE_DETAILS, requires_ha_test_framework

pytestmark = requires_ha_test_framework


@pytest.mark.asyncio
async def test_bathroom_radiator_setup(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test bathroom radiator switch is created."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("switch.bathroom_radiator")
    assert state is not None
    # Output is True in mock data
    assert state.state == "on"


@pytest.mark.asyncio
async def test_bathroom_radiator_turn_on(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning on bathroom radiator."""
    # Modify the mock to return radiator as off initially
    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["bathroom_radiator_1"] = {
        "Output": False,
        "NextSwitchPoint": 0,
        "EnableForMins": 30,
    }
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )

    # SwitchOneTime is used for explicit turn on
    mock_evon_api_class.turn_on_bathroom_radiator.assert_called_once_with("bathroom_radiator_1")


@pytest.mark.asyncio
async def test_bathroom_radiator_turn_off(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turning off bathroom radiator."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )

    # Switch (toggle) is used for turn off when radiator is on
    mock_evon_api_class.turn_off_bathroom_radiator.assert_called_once_with("bathroom_radiator_1")


@pytest.mark.asyncio
async def test_bathroom_radiator_attributes(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test bathroom radiator attributes."""
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("switch.bathroom_radiator")
    assert state is not None

    # Check evon_id attribute
    assert state.attributes.get("evon_id") == "bathroom_radiator_1"

    # Check timer attributes
    assert state.attributes.get("time_remaining_mins") == 25
    assert state.attributes.get("duration_mins") == 30


@pytest.mark.asyncio
async def test_bathroom_radiator_double_toggle_guard(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that calling turn_off twice doesn't send a second toggle.

    The radiator uses Switch() (toggle) for turn_off. If the user taps off
    twice quickly, the second toggle would turn it back ON. The optimistic
    state guard should prevent this.
    """
    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # First turn_off - should call the API
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )
    mock_evon_api_class.turn_off_bathroom_radiator.assert_called_once()

    # Second turn_off - should be blocked by optimistic guard
    mock_evon_api_class.turn_off_bathroom_radiator.reset_mock()
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )
    mock_evon_api_class.turn_off_bathroom_radiator.assert_not_called()


@pytest.mark.asyncio
async def test_bathroom_radiator_turn_off_skips_when_already_off(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test turn_off does nothing when radiator is already off."""
    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["bathroom_radiator_1"] = {
        "Output": False,
        "NextSwitchPoint": 0,
        "EnableForMins": 30,
    }
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )

    # Should not call API since radiator is already off
    mock_evon_api_class.turn_off_bathroom_radiator.assert_not_called()


# =============================================================================
# Additional Bathroom Radiator Tests
# =============================================================================


@pytest.mark.asyncio
async def test_bathroom_radiator_optimistic_on_shows_time(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that after turning on a radiator, extra_state_attributes show optimistic time_remaining_mins."""
    # Start with radiator off
    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["bathroom_radiator_1"] = {
        "Output": False,
        "NextSwitchPoint": 0,
        "EnableForMins": 30,
    }
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.bathroom_radiator"},
        blocking=True,
    )

    state = hass.states.get("switch.bathroom_radiator")
    assert state is not None
    # Optimistic time_remaining_mins should equal duration_mins (30)
    assert state.attributes.get("time_remaining_mins") == 30


@pytest.mark.asyncio
async def test_bathroom_radiator_api_error_resets_state(hass, mock_config_entry_v2, mock_evon_api_class):
    """Test that when turn_on_bathroom_radiator raises EvonApiError, optimistic state is cleared."""
    from custom_components.evon.api import EvonApiError

    # Start with radiator off
    mock_instance_details = MOCK_INSTANCE_DETAILS.copy()
    mock_instance_details["bathroom_radiator_1"] = {
        "Output": False,
        "NextSwitchPoint": 0,
        "EnableForMins": 30,
    }
    mock_evon_api_class.get_instance = AsyncMock(
        side_effect=lambda instance_id: mock_instance_details.get(instance_id, {})
    )

    mock_config_entry_v2.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry_v2.entry_id)
    await hass.async_block_till_done()

    # Make turn_on_bathroom_radiator raise an error
    mock_evon_api_class.turn_on_bathroom_radiator = AsyncMock(side_effect=EvonApiError("API error"))

    with pytest.raises(EvonApiError):
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.bathroom_radiator"},
            blocking=True,
        )

    # After error, state should revert to original "off" (optimistic cleared)
    state = hass.states.get("switch.bathroom_radiator")
    assert state.state == "off"


# =============================================================================
# Post-Command Recheck Tests (EvonSwitch)
# =============================================================================


def _make_evon_switch(*, is_on=False):
    """EvonSwitch is not instantiated in production (process_switches returns []);
    the tests using it pin the shared optimistic/recheck mechanics of a plain
    on/off switch for a future relay class."""
    from unittest.mock import MagicMock

    from custom_components.evon.switch import EvonSwitch

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.ws_connected = True
    coordinator.get_ws_update_timestamp = MagicMock(return_value=None)
    coordinator.async_request_refresh = AsyncMock()
    coordinator.get_entity_data = MagicMock(return_value={"id": "switch_1", "name": "Test", "is_on": is_on})
    api = MagicMock()
    api.turn_on_switch = AsyncMock()
    api.turn_off_switch = AsyncMock()
    entry = MagicMock()
    entry.entry_id = "test_entry"
    switch = EvonSwitch(coordinator, "switch_1", "Test", "", entry, api)
    switch.hass = MagicMock()
    switch.entity_id = "switch.test"
    switch.async_write_ha_state = MagicMock()
    return switch


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("factory", "method"),
    [
        (lambda: _make_evon_switch(is_on=False), "async_turn_on"),
        (lambda: _make_evon_switch(is_on=True), "async_turn_off"),
        (lambda: _make_radiator(is_on=False), "async_turn_on"),
        # the radiator must report on, otherwise turn_off sends no toggle
        (lambda: _make_radiator(is_on=True, time_remaining=25.0), "async_turn_off"),
    ],
    ids=["switch-on", "switch-off", "radiator-on", "radiator-off"],
)
async def test_command_schedules_single_recheck(factory, method):
    """Commands arm exactly one deferred recheck, no immediate refresh (TQ-CTRL-9)."""
    from custom_components.evon.const import POST_COMMAND_QUIESCE_PERIOD

    entity = factory()
    with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
        await getattr(entity, method)()

    entity.coordinator.async_request_refresh.assert_not_called()
    mock_schedule.assert_called_once()
    assert mock_schedule.call_args[0][1] == POST_COMMAND_QUIESCE_PERIOD
    assert mock_schedule.call_args[0][2] == entity._do_post_command_recheck


# =============================================================================
# Fix #1 regression guards — comparison-clear runs before quiesce early-return
# =============================================================================


class TestSwitchQuiesceComparisonClear:
    """Pin Fix #1 behavior on EvonSwitch: comparison-clear runs even during quiesce.

    Base-mechanics test: EvonSwitch is not instantiated in production (see
    _make_evon_switch); TestRadiatorQuiesceComparisonClear covers the real switch.
    """

    def _make_switch(self, hass, mock_config_entry_v2, mock_evon_api_class, *, is_on_in_data):
        from unittest.mock import MagicMock

        from custom_components.evon.switch import EvonSwitch

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.ws_connected = True
        coordinator.get_ws_update_timestamp = MagicMock(return_value=None)
        coordinator.get_entity_data = MagicMock(return_value={"id": "switch_1", "name": "Test", "is_on": is_on_in_data})
        switch = EvonSwitch(coordinator, "switch_1", "Test", "Living Room", mock_config_entry_v2, mock_evon_api_class)
        switch.hass = hass
        switch.async_write_ha_state = MagicMock()
        return switch

    def test_matching_ws_during_quiesce_clears_optimistic(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """A WS event that matches optimistic during the quiesce window clears it."""
        import time

        switch = self._make_switch(hass, mock_config_entry_v2, mock_evon_api_class, is_on_in_data=True)
        # User asked to turn on; coordinator now also says is_on=True (WS confirmed).
        switch._optimistic_is_on = True
        switch._optimistic_state_set_at = time.monotonic()

        switch._handle_coordinator_update()

        assert switch._optimistic_is_on is None
        assert switch._optimistic_state_set_at is None

    def test_disagreeing_ws_during_quiesce_keeps_optimistic_and_suppresses_write(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """A WS event that disagrees during quiesce preserves optimistic and skips super()."""
        import time

        switch = self._make_switch(hass, mock_config_entry_v2, mock_evon_api_class, is_on_in_data=True)
        # User asked to turn off; Evon still reports is_on=True.
        switch._optimistic_is_on = False
        timestamp = time.monotonic()
        switch._optimistic_state_set_at = timestamp

        switch._handle_coordinator_update()

        # Optimistic preserved.
        assert switch._optimistic_is_on is False
        assert switch._optimistic_state_set_at == timestamp
        # async_write_ha_state suppressed during quiesce.
        switch.async_write_ha_state.assert_not_called()


class TestRadiatorQuiesceComparisonClear:
    """Pin Fix #1 behavior on EvonBathroomRadiatorSwitch, including the
    'turning on but time_remaining not yet reported' edge case."""

    def _make_radiator(self, hass, mock_config_entry_v2, mock_evon_api_class, *, is_on, time_remaining):
        from unittest.mock import MagicMock

        from custom_components.evon.switch import EvonBathroomRadiatorSwitch

        coordinator = MagicMock()
        coordinator.last_update_success = True
        coordinator.get_entity_data = MagicMock(
            return_value={
                "id": "radiator_1",
                "name": "Test",
                "is_on": is_on,
                "duration_mins": 30,
                "time_remaining": time_remaining,
            }
        )
        radiator = EvonBathroomRadiatorSwitch(
            coordinator, "radiator_1", "Test", "Bathroom", mock_config_entry_v2, mock_evon_api_class
        )
        radiator.hass = hass
        radiator.async_write_ha_state = MagicMock()
        return radiator

    def test_turn_on_with_time_remaining_zero_keeps_optimistic(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """When turning on, a WS event reporting is_on=True but time_remaining<=0 must NOT clear
        optimistic — Evon hasn't reported the duration yet, so we keep the optimistic value
        (which holds the configured duration_mins) until the real time_remaining lands."""
        import time

        radiator = self._make_radiator(hass, mock_config_entry_v2, mock_evon_api_class, is_on=True, time_remaining=0)
        radiator._optimistic_is_on = True
        radiator._optimistic_time_remaining_mins = 30.0
        radiator._optimistic_state_set_at = time.monotonic()

        radiator._handle_coordinator_update()

        # Optimistic preserved — Evon hasn't reported time_remaining yet.
        assert radiator._optimistic_is_on is True
        assert radiator._optimistic_time_remaining_mins == 30.0
        assert radiator._optimistic_state_set_at is not None

    def test_turn_on_with_time_remaining_reported_clears_optimistic(
        self, hass, mock_config_entry_v2, mock_evon_api_class
    ):
        """Once Evon reports a positive time_remaining, the matching turn-on confirmation clears."""
        import time

        radiator = self._make_radiator(hass, mock_config_entry_v2, mock_evon_api_class, is_on=True, time_remaining=29.5)
        radiator._optimistic_is_on = True
        radiator._optimistic_time_remaining_mins = 30.0
        radiator._optimistic_state_set_at = time.monotonic()

        radiator._handle_coordinator_update()

        assert radiator._optimistic_is_on is None
        assert radiator._optimistic_time_remaining_mins is None
        assert radiator._optimistic_state_set_at is None


# =============================================================================
# async_will_remove_from_hass cancels pending recheck
# =============================================================================


class TestSwitchWillRemoveFromHass:
    """Pin lifecycle: removing an entity cancels its pending recheck timer (base mechanics)."""

    @pytest.mark.asyncio
    async def test_remove_cancels_pending_recheck(self, hass, mock_config_entry_v2, mock_evon_api_class):
        from unittest.mock import MagicMock

        from custom_components.evon.switch import EvonSwitch

        coordinator = MagicMock()
        coordinator.get_entity_data = MagicMock(return_value={"id": "switch_1", "name": "Test", "is_on": False})
        switch = EvonSwitch(coordinator, "switch_1", "Test", "Living Room", mock_config_entry_v2, mock_evon_api_class)
        switch.hass = hass
        switch.async_write_ha_state = MagicMock()

        cancel_handle = MagicMock()
        with patch("custom_components.evon.base_entity.async_call_later", return_value=cancel_handle):
            switch._schedule_post_command_recheck()

        await switch.async_will_remove_from_hass()

        cancel_handle.assert_called_once()
        assert switch._recheck_cancel is None


class TestWsConfirmationDuringCommand:
    """A WS confirmation racing the command response must not arm a redundant recheck.

    In WS-control mode the confirming ValuesChanged often lands while
    `await self._api.turn_on_switch(...)` is still in flight. The pre-await
    snapshot lets _schedule_post_command_recheck detect that and skip arming —
    otherwise single-event devices (relays) would fire a full HTTP poll 5s
    after every toggle despite a perfectly healthy WebSocket.
    """

    @pytest.fixture
    def switch_entity(self, hass, mock_config_entry_v2, mock_evon_api_class):
        """Create an EvonSwitch with a wired-up mock coordinator."""
        from unittest.mock import MagicMock

        from custom_components.evon.switch import EvonSwitch

        coordinator = MagicMock()
        coordinator.ws_connected = True
        coordinator.async_request_refresh = AsyncMock()
        coordinator.data = {"switches": [{"id": "switch_1", "name": "Test Switch", "is_on": False}]}
        coordinator.get_entity_data = MagicMock(return_value={"id": "switch_1", "name": "Test Switch", "is_on": False})
        # No WS update recorded before the command.
        coordinator.get_ws_update_timestamp = MagicMock(return_value=None)

        entry = mock_config_entry_v2
        api = mock_evon_api_class

        switch = EvonSwitch(coordinator, "switch_1", "Test Switch", "Living Room", entry, api)
        switch.hass = hass
        switch.entity_id = "switch.test_switch"
        switch.async_write_ha_state = MagicMock()
        return switch

    @pytest.mark.asyncio
    async def test_ws_confirmation_during_command_skips_recheck(self, switch_entity, mock_evon_api_class):
        """WS timestamp advances during the API await → no recheck armed."""
        from unittest.mock import MagicMock

        switch = switch_entity

        async def _confirm_via_ws(instance_id):
            # Simulate the WS confirmation arriving mid-command.
            switch.coordinator.get_ws_update_timestamp = MagicMock(return_value=123.45)

        mock_evon_api_class.turn_on_switch = AsyncMock(side_effect=_confirm_via_ws)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await switch.async_turn_on()

        mock_schedule.assert_not_called()
        assert switch._recheck_cancel is None

    @pytest.mark.asyncio
    async def test_no_ws_confirmation_during_command_arms_recheck(self, switch_entity, mock_evon_api_class):
        """Timestamp unchanged during the await → safety net arms as before."""
        from unittest.mock import MagicMock

        switch = switch_entity
        mock_evon_api_class.turn_on_switch = AsyncMock()

        with patch(
            "custom_components.evon.base_entity.async_call_later",
            return_value=MagicMock(),
        ) as mock_schedule:
            await switch.async_turn_on()

        mock_schedule.assert_called_once()
        assert switch._recheck_cancel is not None


# =============================================================================
# Unit-style helpers (real EvonBathroomRadiatorSwitch, MagicMock coordinator)
# =============================================================================


def _make_radiator(*, is_on, time_remaining=-1, ws_connected=True, ws_timestamp=None):
    """Create a radiator backed by a MagicMock coordinator (fresh data dict)."""
    from unittest.mock import MagicMock

    from custom_components.evon.switch import EvonBathroomRadiatorSwitch

    coordinator = MagicMock()
    coordinator.last_update_success = True
    coordinator.ws_connected = ws_connected
    coordinator.get_ws_update_timestamp = MagicMock(return_value=ws_timestamp)
    coordinator.async_request_refresh = AsyncMock()
    coordinator.get_entity_data = MagicMock(
        return_value={"id": "radiator_1", "is_on": is_on, "duration_mins": 30, "time_remaining": time_remaining}
    )
    entry = MagicMock()
    entry.entry_id = "test_entry"
    api = MagicMock()
    api.turn_on_bathroom_radiator = AsyncMock()
    api.turn_off_bathroom_radiator = AsyncMock()
    radiator = EvonBathroomRadiatorSwitch(coordinator, "radiator_1", "Radiator", "", entry, api)
    radiator.hass = MagicMock()
    radiator.entity_id = "switch.radiator"
    radiator.async_write_ha_state = MagicMock()
    return radiator


class TestRadiatorTurnOffWhileTurnOnPending:
    """turn_off right after an unconfirmed turn_on (CTRL-3).

    The radiator only has a toggle, so turn_off must never toggle while the device
    reports it off — but silently dropping the request leaves a 30 min heater
    running while the user believes they switched it off.
    """

    @pytest.mark.asyncio
    async def test_turn_off_while_on_unconfirmed_raises_and_sends_nothing(self):
        from homeassistant.exceptions import HomeAssistantError

        radiator = _make_radiator(is_on=False)
        with patch("custom_components.evon.base_entity.async_call_later"):
            await radiator.async_turn_on()
            with pytest.raises(HomeAssistantError) as exc_info:
                await radiator.async_turn_off()
        assert exc_info.value.translation_key == "radiator_turn_on_unconfirmed"
        assert set(exc_info.value.translation_placeholders) == {"name"}

        radiator._api.turn_off_bathroom_radiator.assert_not_called()

    @pytest.mark.asyncio
    async def test_turn_off_after_device_reports_on_toggles(self):
        """Device reports on (time_remaining not yet reported keeps optimistic on):
        the toggle is safe and is sent."""
        radiator = _make_radiator(is_on=False)
        with patch("custom_components.evon.base_entity.async_call_later"):
            await radiator.async_turn_on()
            radiator.coordinator.get_entity_data.return_value = {
                "id": "radiator_1",
                "is_on": True,
                "duration_mins": 30,
                "time_remaining": -1,
            }
            radiator._handle_coordinator_update()
            assert radiator._optimistic_is_on is True  # still waiting for time_remaining
            await radiator.async_turn_off()

        radiator._api.turn_off_bathroom_radiator.assert_awaited_once_with("radiator_1")
        assert radiator.is_on is False

    @pytest.mark.asyncio
    async def test_expired_double_tap_guard_allows_retry(self):
        """A stale optimistic off (lost toggle, no state write since) must not block
        a retry beyond the 30 s backstop."""
        from custom_components.evon.const import OPTIMISTIC_STATE_TIMEOUT

        radiator = _make_radiator(is_on=True, time_remaining=20)
        with patch("custom_components.evon.base_entity.async_call_later"):
            await radiator.async_turn_off()
            radiator._optimistic_state_set_at -= OPTIMISTIC_STATE_TIMEOUT + 1
            await radiator.async_turn_off()

        assert radiator._api.turn_off_bathroom_radiator.await_count == 2

    @pytest.mark.asyncio
    async def test_fresh_double_tap_guard_still_blocks(self):
        radiator = _make_radiator(is_on=True, time_remaining=20)
        with patch("custom_components.evon.base_entity.async_call_later"):
            await radiator.async_turn_off()
            await radiator.async_turn_off()

        radiator._api.turn_off_bathroom_radiator.assert_awaited_once()


class TestRadiatorWsConfirmationDuringCommand:
    """The radiator's WS confirmation can land while the command is in flight (TQ-CTRL-11)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("is_on", "method", "api_method"),
        [(False, "async_turn_on", "turn_on_bathroom_radiator"), (True, "async_turn_off", "turn_off_bathroom_radiator")],
    )
    async def test_ws_confirmation_during_command_skips_recheck(self, is_on, method, api_method):
        radiator = _make_radiator(is_on=is_on, time_remaining=25.0 if is_on else -1)

        async def _confirm_via_ws(_instance_id):
            radiator.coordinator.get_ws_update_timestamp.return_value = 123.45

        getattr(radiator._api, api_method).side_effect = _confirm_via_ws

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await getattr(radiator, method)()

        mock_schedule.assert_not_called()
        assert radiator._recheck_cancel is None

    @pytest.mark.asyncio
    async def test_no_ws_confirmation_arms_recheck(self):
        radiator = _make_radiator(is_on=False)

        with patch("custom_components.evon.base_entity.async_call_later") as mock_schedule:
            await radiator.async_turn_on()

        mock_schedule.assert_called_once()


def _make_recording_switch(*, options, camera):
    from unittest.mock import MagicMock

    from custom_components.evon.const import DOMAIN
    from custom_components.evon.switch import EvonCameraRecordingSwitch

    entry = MagicMock()
    entry.entry_id = "test_entry"
    entry.options = options
    switch = EvonCameraRecordingSwitch(MagicMock(), "intercom_1.Cam", "Cam", "", entry)
    cameras = {"intercom_1.Cam": camera} if camera is not None else {}
    switch.hass = MagicMock()
    switch.hass.data = {DOMAIN: {"test_entry": {"cameras": cameras}}}
    switch.entity_id = "switch.cam_recording"
    switch.async_write_ha_state = MagicMock()
    return switch


def _camera_mock():
    from unittest.mock import MagicMock

    camera = MagicMock()
    camera.async_start_recording = AsyncMock()
    camera.async_stop_recording = AsyncMock()
    return camera


class TestCameraRecordingSwitch:
    """The recording switch drives the linked camera entity."""

    @pytest.mark.asyncio
    async def test_turn_on_uses_configured_max_duration(self):
        from custom_components.evon.const import CONF_MAX_RECORDING_DURATION

        camera = _camera_mock()
        switch = _make_recording_switch(options={CONF_MAX_RECORDING_DURATION: 120}, camera=camera)

        await switch.async_turn_on()

        camera.async_start_recording.assert_awaited_once_with(duration=120)
        switch.async_write_ha_state.assert_called_once()

    @pytest.mark.asyncio
    async def test_turn_on_defaults_duration_when_option_missing(self):
        from custom_components.evon.const import DEFAULT_MAX_RECORDING_DURATION

        camera = _camera_mock()
        switch = _make_recording_switch(options={}, camera=camera)

        await switch.async_turn_on()

        camera.async_start_recording.assert_awaited_once_with(duration=DEFAULT_MAX_RECORDING_DURATION)

    @pytest.mark.asyncio
    async def test_turn_off_stops_recording(self):
        camera = _camera_mock()
        switch = _make_recording_switch(options={}, camera=camera)

        await switch.async_turn_off()

        camera.async_stop_recording.assert_awaited_once_with()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("method", ["async_turn_on", "async_turn_off"])
    async def test_missing_camera_entity_raises(self, method):
        from homeassistant.exceptions import HomeAssistantError

        switch = _make_recording_switch(options={}, camera=None)

        with pytest.raises(HomeAssistantError) as exc_info:
            await getattr(switch, method)()
        assert exc_info.value.translation_key == "camera_not_found"
        assert set(exc_info.value.translation_placeholders) == {"entity_id"}


class TestRadiatorTurnOffErrorRechecks:
    """A failed radiator toggle may still have run on the controller.

    With NET-6 the API raises EvonApiError when the WS frame was sent but not
    confirmed (instead of re-sending the toggle over HTTP). The rollback then shows
    the last reported state ("on"), so the real state must be re-read.
    """

    @pytest.mark.asyncio
    async def test_failed_turn_off_rolls_back_and_schedules_recheck(self):
        from custom_components.evon.api import EvonApiError
        from custom_components.evon.const import POST_COMMAND_QUIESCE_PERIOD

        radiator = _make_radiator(is_on=True, time_remaining=20)
        radiator._api.turn_off_bathroom_radiator.side_effect = EvonApiError("not confirmed")

        with (
            patch("custom_components.evon.base_entity.async_call_later") as mock_schedule,
            pytest.raises(EvonApiError),
        ):
            await radiator.async_turn_off()

        assert radiator._optimistic_is_on is None
        assert radiator._optimistic_state_set_at is None
        assert radiator.is_on is True
        mock_schedule.assert_called_once()
        assert mock_schedule.call_args[0][1] == POST_COMMAND_QUIESCE_PERIOD
        assert mock_schedule.call_args[0][2] == radiator._do_post_command_recheck

    @pytest.mark.asyncio
    async def test_failed_turn_off_after_ws_event_skips_recheck(self):
        """A WS event during the failed command already re-read the state."""
        from custom_components.evon.api import EvonApiError

        radiator = _make_radiator(is_on=True, time_remaining=20)

        async def _ws_event_then_fail(_instance_id):
            radiator.coordinator.get_ws_update_timestamp.return_value = 99.0
            raise EvonApiError("not confirmed")

        radiator._api.turn_off_bathroom_radiator.side_effect = _ws_event_then_fail

        with (
            patch("custom_components.evon.base_entity.async_call_later") as mock_schedule,
            pytest.raises(EvonApiError),
        ):
            await radiator.async_turn_off()

        mock_schedule.assert_not_called()
