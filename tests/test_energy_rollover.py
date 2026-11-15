"""Tests for energy midnight rollover edge cases (C-M3)."""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone
import types
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

_UTC = timezone.utc  # noqa: UP017


@pytest.fixture
def mock_hass():
    """Create a mock HomeAssistant instance."""
    hass = MagicMock()
    hass.is_stopping = False
    return hass


@pytest.fixture
def calc_method(mock_hass):
    """The REAL _calculate_energy_today_and_month bound to a coordinator stand-in.

    The recorder and the entity registry are patched where the coordinator
    module looks them up; entity ids are ``sensor.<unique_id>``.
    """
    with energy_coordinator(mock_hass, lambda unique_id: f"sensor.{unique_id}") as (obj, method):
        yield obj, method


@contextlib.contextmanager
def energy_coordinator(hass, entity_id_for_unique_id):
    """Yield (coordinator stand-in, bound real method) with recorder/registry patched."""
    from custom_components.evon.coordinator import EvonDataUpdateCoordinator

    mock_recorder = MagicMock()
    mock_recorder.async_add_executor_job = AsyncMock()
    mock_ent_reg = MagicMock()
    mock_ent_reg.async_get_entity_id.side_effect = lambda domain, platform, unique_id: entity_id_for_unique_id(
        unique_id
    )

    obj = MagicMock(spec=EvonDataUpdateCoordinator)
    obj.hass = hass
    obj._energy_stats_consecutive_failures = 0
    obj._mock_recorder = mock_recorder
    method = types.MethodType(EvonDataUpdateCoordinator._calculate_energy_today_and_month, obj)
    with (
        patch("custom_components.evon.coordinator.get_recorder_instance", return_value=mock_recorder),
        patch("custom_components.evon.coordinator.er.async_get", return_value=mock_ent_reg),
    ):
        yield obj, method


def _patch_dt_now(fixed_time):
    """Freeze the coordinator's clock (restored even if the test body raises)."""
    return patch("custom_components.evon.coordinator.dt_util.now", return_value=fixed_time)


class TestMidnightBoundary:
    """Test energy calculation at midnight boundary (day = 1)."""

    @pytest.mark.asyncio
    async def test_first_day_of_month_no_historical_data(self, calc_method, mock_hass):
        """On day 1 of the month, days_this_month_excluding_today=0.

        energy_this_month should equal energy_today only.
        """
        coordinator, calc = calc_method

        # A full 31-day array (last element = yesterday, i.e. last month's last
        # day): none of it belongs to the new month.
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [7.0] * 31}]

        # Return statistics showing 2 kWh today
        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 2.0}],
        }

        # Simulate day 1 by patching dt_util.now
        day1 = datetime(2024, 3, 1, 0, 5, 0, tzinfo=_UTC)
        with _patch_dt_now(day1):
            await calc(smart_meters)

        # On day 1, no previous days in month, so month = today only
        assert smart_meters[0]["energy_today_calculated"] == 2.0
        assert smart_meters[0]["energy_this_month_calculated"] == 2.0

    @pytest.mark.asyncio
    async def test_day_2_includes_day_1_data(self, calc_method, mock_hass):
        """On day 2, energy_data_month[-1:] should be used for previous day."""
        coordinator, calc = calc_method

        # energy_data_month has 1 entry (day 1's consumption)
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [10.5]}]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 3.0}],
        }

        day2 = datetime(2024, 3, 2, 14, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(day2):
            await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 3.0
        # Month = day1 (10.5) + today (3.0) = 13.5
        assert smart_meters[0]["energy_this_month_calculated"] == 13.5

    @pytest.mark.asyncio
    async def test_midnight_exactly_day1_zero_stats(self, calc_method, mock_hass):
        """At exactly midnight on day 1, no stats for today yet."""
        coordinator, calc = calc_method

        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": []}]

        # No statistics yet (empty dict)
        coordinator._mock_recorder.async_add_executor_job.return_value = {}

        midnight = datetime(2024, 3, 1, 0, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(midnight):
            await calc(smart_meters)

        # No stats available for today
        assert smart_meters[0]["energy_today_calculated"] is None
        # energy_this_month = energy_today when no monthly data
        assert smart_meters[0]["energy_this_month_calculated"] is None


class TestMonthBoundary:
    """Test energy calculation at month boundary."""

    @pytest.mark.asyncio
    async def test_last_day_of_month(self, calc_method, mock_hass):
        """On day 31, sum 30 previous days plus today."""
        coordinator, calc = calc_method

        # 30 days of historical data (5 kWh each)
        energy_data = [5.0] * 30
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": energy_data}]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 4.0}],
        }

        day31 = datetime(2024, 1, 31, 18, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(day31):
            await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 4.0
        # Month = 30 days * 5 kWh + 4 kWh today = 154 kWh
        assert smart_meters[0]["energy_this_month_calculated"] == 154.0

    @pytest.mark.asyncio
    async def test_month_with_string_values_in_data(self, calc_method, mock_hass):
        """Test that string values in energy_data_month are parsed correctly."""
        coordinator, calc = calc_method

        # Mix of float and string values
        energy_data = [1.5, "2.5", 3.0, "invalid", 4.0]
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": energy_data}]

        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 1.0}],
        }

        # Day 6 means we look at last 5 entries
        day6 = datetime(2024, 3, 6, 12, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(day6):
            await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 1.0
        # Sum of valid values: 1.5 + 2.5 + 3.0 + 0 (invalid skipped) + 4.0 = 11.0 + today 1.0 = 12.0
        assert smart_meters[0]["energy_this_month_calculated"] == 12.0


class TestMonthSlice:
    """The month total takes exactly the days of this month before today."""

    @pytest.mark.asyncio
    async def test_day_2_with_full_array_uses_only_yesterday(self, calc_method, mock_hass):
        coordinator, calc = calc_method
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [100.0] * 30 + [10.5]}]
        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 3.0}],
        }

        with _patch_dt_now(datetime(2024, 3, 2, 14, 0, 0, tzinfo=_UTC)):
            await calc(smart_meters)

        assert smart_meters[0]["energy_this_month_calculated"] == 13.5

    @pytest.mark.asyncio
    async def test_short_array_sums_every_day_it_has(self, calc_method, mock_hass):
        """COORD-10: a meter with a shorter history (20 days on day 31) contributes
        the 20 days it has instead of nothing."""
        coordinator, calc = calc_method
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [2.0] * 20}]
        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 4.0}],
        }

        with _patch_dt_now(datetime(2024, 1, 31, 18, 0, 0, tzinfo=_UTC)):
            await calc(smart_meters)

        assert smart_meters[0]["energy_this_month_calculated"] == 44.0

    @pytest.mark.asyncio
    async def test_negative_hourly_sum_is_clamped_to_zero(self, calc_method, mock_hass):
        """A meter correction can make today's hourly changes sum below 0; energy
        today is then 0, never negative (MUT-50)."""
        coordinator, calc = calc_method
        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [5.0] * 31}]
        coordinator._mock_recorder.async_add_executor_job.return_value = {
            "sensor.evon_meter_energy_meter_a": [{"change": 1.0}, {"change": -3.0}, {"change": None}],
        }

        with _patch_dt_now(datetime(2024, 3, 3, 12, 0, 0, tzinfo=_UTC)):
            await calc(smart_meters)

        assert smart_meters[0]["energy_today_calculated"] == 0.0
        assert smart_meters[0]["energy_this_month_calculated"] == 10.0


class TestStatsFailure:
    """Test behavior when statistics_during_period fails."""

    @pytest.mark.asyncio
    async def test_stats_failure_increments_counter(self, calc_method, mock_hass):
        """Test that statistics failures increment the failure counter."""
        coordinator, calc = calc_method
        coordinator._energy_stats_consecutive_failures = 0

        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": [5.0]}]

        coordinator._mock_recorder.async_add_executor_job.side_effect = ValueError("recorder not ready")

        day2 = datetime(2024, 3, 2, 12, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(day2):
            await calc(smart_meters)

        assert coordinator._energy_stats_consecutive_failures == 1
        # energy_today should be None since stats failed
        assert smart_meters[0]["energy_today_calculated"] is None

    @pytest.mark.asyncio
    async def test_stats_success_resets_counter(self, calc_method, mock_hass):
        """Test that a successful stats call resets the failure counter."""
        coordinator, calc = calc_method
        coordinator._energy_stats_consecutive_failures = 5

        smart_meters = [{"name": "Meter A", "id": "meter_a", "energy_data_month": []}]

        coordinator._mock_recorder.async_add_executor_job.return_value = {}

        day1 = datetime(2024, 3, 1, 12, 0, 0, tzinfo=_UTC)
        with _patch_dt_now(day1):
            await calc(smart_meters)

        assert coordinator._energy_stats_consecutive_failures == 0
