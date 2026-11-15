"""Tests for batched energy statistics calculation in the coordinator."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from tests.test_energy_rollover import energy_coordinator


class TestBatchedEnergyStatistics:
    """Test that _calculate_energy_today_and_month makes a single batched call."""

    @pytest.fixture
    def mock_hass(self):
        """Create a mock HomeAssistant instance."""
        hass = MagicMock()
        hass.is_stopping = False
        return hass

    @pytest.fixture
    def coordinator_and_method(self, mock_hass):
        """The REAL method bound to a coordinator stand-in (recorder/registry patched)."""
        with energy_coordinator(
            mock_hass,
            lambda unique_id: f"sensor.{unique_id.replace('evon_meter_energy_', '')}_energy_total",
        ) as pair:
            yield pair

    @pytest.mark.asyncio
    async def test_single_call_for_multiple_meters(self, coordinator_and_method, mock_hass):
        """Verify statistics_during_period is called exactly ONCE for 3 meters."""
        coordinator, calc = coordinator_and_method

        smart_meters = [
            {"name": "Meter A", "id": "meter_a"},
            {"name": "Meter B", "id": "meter_b"},
            {"name": "Meter C", "id": "meter_c"},
        ]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.meter_a_energy_total": [{"change": 1.5}, {"change": 2.0}],
            "sensor.meter_b_energy_total": [{"change": 3.0}],
        }

        await calc(smart_meters)

        # The key assertion: exactly ONE call to recorder's async_add_executor_job
        assert coordinator._mock_recorder.async_add_executor_job.call_count == 1

        # Verify the call included all 3 entity IDs
        call_args = coordinator._mock_recorder.async_add_executor_job.call_args
        entity_ids_arg = call_args[0][4]  # 5th positional arg is the entity_ids list
        assert len(entity_ids_arg) == 3
        assert "sensor.meter_a_energy_total" in entity_ids_arg
        assert "sensor.meter_b_energy_total" in entity_ids_arg
        assert "sensor.meter_c_energy_total" in entity_ids_arg

    @pytest.mark.asyncio
    async def test_energy_today_calculated_from_stats(self, coordinator_and_method, mock_hass):
        """Verify energy_today is calculated correctly from hourly changes."""
        coordinator, calc = coordinator_and_method

        smart_meters = [
            {"name": "Meter A", "id": "meter_a"},
        ]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.meter_a_energy_total": [
                {"change": 1.5},
                {"change": 2.0},
                {"change": 0.5},
            ],
        }

        await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 4.0

    @pytest.mark.asyncio
    async def test_no_stats_returns_none(self, coordinator_and_method, mock_hass):
        """Verify energy_today is None when no stats are available."""
        coordinator, calc = coordinator_and_method

        smart_meters = [
            {"name": "Meter A", "id": "meter_a"},
        ]

        coordinator._mock_recorder.async_add_executor_job.return_value = {}

        await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] is None

    @pytest.mark.asyncio
    async def test_skipped_while_hass_stopping(self, coordinator_and_method, mock_hass):
        """A poll still in flight when HA starts stopping must not touch the
        recorder executor (it is already shut down: "cannot schedule new futures
        after shutdown")."""
        obj, method = coordinator_and_method
        mock_hass.is_stopping = True
        meters = [{"id": "meter_1", "name": "Meter 1", "energy_data_month": None}]

        await method(meters)

        obj._mock_recorder.async_add_executor_job.assert_not_called()
        assert "energy_today_calculated" not in meters[0]

    @pytest.mark.asyncio
    async def test_empty_meters_no_call(self, coordinator_and_method, mock_hass):
        """Verify no call is made when there are no smart meters."""
        coordinator, calc = coordinator_and_method

        await calc([])

        assert coordinator._mock_recorder.async_add_executor_job.call_count == 0

    @pytest.mark.asyncio
    async def test_month_calculation_with_energy_data(self, coordinator_and_method, mock_hass):
        """Verify monthly energy calculation combines historical data and today."""
        coordinator, calc = coordinator_and_method

        smart_meters = [
            {
                "name": "Meter A",
                "id": "meter_a",
                "energy_data_month": [10.0] * 30,
            },
        ]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.meter_a_energy_total": [{"change": 5.0}],
        }

        # Day 16: the 15 days before today (last 15 elements) + today.
        with patch(
            "custom_components.evon.coordinator.dt_util.now",
            return_value=datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc),  # noqa: UP017
        ):
            await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 5.0
        assert smart_meters[0]["energy_this_month_calculated"] == 155.0

    @pytest.mark.asyncio
    async def test_batch_error_handling(self, coordinator_and_method, mock_hass):
        """Verify error in batch call is handled gracefully."""
        coordinator, calc = coordinator_and_method

        smart_meters = [
            {"name": "Meter A", "id": "meter_a"},
            {"name": "Meter B", "id": "meter_b"},
        ]

        coordinator._mock_recorder.async_add_executor_job.side_effect = Exception("Recorder not ready")

        await calc(smart_meters)

        # Both meters should have None for energy_today
        assert smart_meters[0]["energy_today_calculated"] is None
        assert smart_meters[1]["energy_today_calculated"] is None
        # Failure counter should increment once (not twice)
        assert coordinator._energy_stats_consecutive_failures == 1
