"""Tests for Evon energy statistics import."""

from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.evon.statistics import (
    _get_last_import_times,
    _import_meter_statistics,
    _import_monthly_statistics,
    import_energy_statistics,
)
from tests.conftest import HAS_HA_TEST_FRAMEWORK, requires_ha_test_framework

# =============================================================================
# Unit tests (run without HA test framework)
# =============================================================================


@pytest.fixture(autouse=True)
def _no_stored_statistics():
    """Default: the recorder holds no statistics yet (first import).

    The import reads the stored sum before its window; tests that need a stored
    history patch statistics_during_period with a fake store themselves.
    """
    with patch(
        "custom_components.evon.statistics.statistics_during_period",
        MagicMock(return_value={}),
    ):
        yield


def _make_hass():
    """Create a minimal mock hass for statistics tests."""
    hass = MagicMock()
    hass.data = {}
    return hass


def _make_recorder_mock():
    """Create a recorder mock whose async_add_executor_job passes through to the function."""
    mock_recorder = MagicMock()
    mock_recorder.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
    return mock_recorder


class TestGetLastImportTimes:
    """Test rate-limit state management."""

    def test_creates_dict_on_first_access(self):
        hass = _make_hass()
        times = _get_last_import_times(hass)
        assert isinstance(times, dict)
        assert len(times) == 0

    def test_returns_same_dict_on_subsequent_access(self):
        hass = _make_hass()
        times1 = _get_last_import_times(hass)
        times1["meter1"] = datetime.now(tz=timezone.utc)  # noqa: UP017
        times2 = _get_last_import_times(hass)
        assert times2 is times1
        assert "meter1" in times2


class TestImportEnergyStatisticsRateLimiting:
    """Test rate limiting in import_energy_statistics."""

    @pytest.mark.asyncio
    async def test_empty_data_returns_early(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [], force=True)
        mock_add.assert_not_called()

    @pytest.mark.asyncio
    async def test_rate_limited_within_interval(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            # First call: forced
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=True)
            assert mock_add.call_count == 1

            # Second call: rate-limited
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=False)
            assert mock_add.call_count == 1  # No additional calls

    @pytest.mark.asyncio
    async def test_force_bypasses_rate_limit(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=True)
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=True)
            assert mock_add.call_count == 2

    @pytest.mark.asyncio
    async def test_no_recorder_returns_early(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=None),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=True)
        mock_add.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_recorder_instance_returns_early(self):
        """`get_instance` raises KeyError when the recorder integration is not loaded (after_dependencies)."""
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", side_effect=KeyError("recorder_instance")),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], force=True)
        mock_add.assert_not_called()


class TestImportMeterStatistics:
    """Test daily statistics import."""

    @pytest.mark.asyncio
    async def test_basic_daily_import(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_meter_statistics(hass, "evon:energy_meter1", "Meter 1", [1.0, 2.0, 3.0])
        mock_add.assert_called_once()
        metadata, statistics = mock_add.call_args[0][1], mock_add.call_args[0][2]
        assert metadata["statistic_id"] == "evon:energy_meter1"
        assert metadata["has_sum"] is True
        assert metadata["has_mean"] is False
        assert metadata["source"] == "evon"
        # baseline + 3 data points
        assert len(statistics) == 4
        assert statistics[0]["sum"] == 0.0  # baseline
        assert statistics[1]["sum"] == 1.0
        assert statistics[2]["sum"] == 3.0
        assert statistics[3]["sum"] == 6.0

    @pytest.mark.asyncio
    async def test_none_values_cleaned_to_zero(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_meter_statistics(hass, "evon:test", "Test", [None, 2.0, None])
        statistics = mock_add.call_args[0][2]
        # [0.0, 2.0, 0.0] → cumulative: [0.0, 2.0, 2.0]
        assert statistics[1]["sum"] == 0.0
        assert statistics[2]["sum"] == 2.0
        assert statistics[3]["sum"] == 2.0

    @pytest.mark.asyncio
    async def test_string_values_converted(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_meter_statistics(hass, "evon:test", "Test", ["1.5", "invalid", "3.0"])
        statistics = mock_add.call_args[0][2]
        # [1.5, 0.0, 3.0] → cumulative: [1.5, 1.5, 4.5]
        assert statistics[1]["sum"] == 1.5
        assert statistics[2]["sum"] == 1.5
        assert statistics[3]["sum"] == 4.5

    @pytest.mark.asyncio
    async def test_empty_cleaned_values_returns_early(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_meter_statistics(hass, "evon:test", "Test", [])
        mock_add.assert_not_called()

    @pytest.mark.asyncio
    async def test_single_day(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_meter_statistics(hass, "evon:test", "Test", [5.0])
        statistics = mock_add.call_args[0][2]
        assert len(statistics) == 2  # baseline + 1 day
        assert statistics[0]["sum"] == 0.0
        assert statistics[1]["sum"] == 5.0


class TestImportMonthlyStatistics:
    """Test monthly statistics import."""

    @pytest.mark.asyncio
    async def test_basic_monthly_import(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_monthly_statistics(hass, "evon:monthly_test", "Test Monthly", [10.0, 20.0, 30.0])
        mock_add.assert_called_once()
        metadata, statistics = mock_add.call_args[0][1], mock_add.call_args[0][2]
        assert metadata["statistic_id"] == "evon:monthly_test"
        # baseline + 3 months
        assert len(statistics) == 4
        assert statistics[0]["sum"] == 0.0
        assert statistics[1]["sum"] == 10.0
        assert statistics[2]["sum"] == 30.0
        assert statistics[3]["sum"] == 60.0

    @pytest.mark.asyncio
    async def test_empty_monthly_returns_early(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_monthly_statistics(hass, "evon:test", "Test", [])
        mock_add.assert_not_called()

    @pytest.mark.asyncio
    async def test_monthly_none_values_cleaned(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_monthly_statistics(hass, "evon:test", "Test", [None, 20.0])
        statistics = mock_add.call_args[0][2]
        assert statistics[1]["sum"] == 0.0
        assert statistics[2]["sum"] == 20.0

    @pytest.mark.asyncio
    async def test_single_month(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await _import_monthly_statistics(hass, "evon:test", "Test", [42.0])
        statistics = mock_add.call_args[0][2]
        assert len(statistics) == 2  # baseline + 1 month
        assert statistics[1]["sum"] == 42.0


class TestImportEnergyStatisticsFull:
    """Test the full import_energy_statistics function."""

    @pytest.mark.asyncio
    async def test_meter_id_normalized(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "SmartMeter.123", "Meter", [1.0], force=True)
        metadata = mock_add.call_args[0][1]
        assert metadata["statistic_id"] == "evon:energy_smartmeter_123"

    @pytest.mark.asyncio
    async def test_with_feed_in_data(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], feed_in_data_month=[0.5], force=True)
        # 2 calls: consumption + feed-in
        assert mock_add.call_count == 2
        ids = [call[0][1]["statistic_id"] for call in mock_add.call_args_list]
        assert "evon:energy_meter1" in ids
        assert "evon:feed_in_meter1" in ids

    @pytest.mark.asyncio
    async def test_with_yearly_data(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0], energy_data_year=[10.0], force=True)
        # 2 calls: daily + monthly
        assert mock_add.call_count == 2

    @pytest.mark.asyncio
    async def test_all_data_types(self):
        hass = _make_hass()
        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(
                hass,
                "Meter1",
                "Meter",
                [1.0],
                feed_in_data_month=[0.5],
                energy_data_year=[10.0],
                force=True,
            )
        # 3 calls: daily + feed-in + monthly
        assert mock_add.call_count == 3


# =============================================================================
# Integration tests (require pytest-homeassistant)
# =============================================================================

if HAS_HA_TEST_FRAMEWORK:
    from homeassistant.core import HomeAssistant


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_energy_statistics_basic(hass: HomeAssistant) -> None:
    """Test basic import flow with simple energy data."""
    mock_recorder_instance = _make_recorder_mock()
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=mock_recorder_instance,
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [1.0, 2.0, 3.0],
            force=True,
        )

    mock_add_stats.assert_called_once()
    call_args = mock_add_stats.call_args
    metadata = call_args[0][1]
    statistics = call_args[0][2]

    # Verify metadata
    assert metadata["statistic_id"] == "evon:energy_smartmeter123"
    assert metadata["name"] == "Smart Meter Energy"
    assert metadata["source"] == "evon"
    assert metadata["has_sum"] is True
    assert metadata["has_mean"] is False

    # Verify statistics: baseline + 3 data points = 4 entries
    assert len(statistics) == 4
    # Baseline should have sum=0.0
    assert statistics[0]["sum"] == 0.0
    # Cumulative sums: 1.0, 3.0, 6.0
    assert statistics[1]["sum"] == 1.0
    assert statistics[2]["sum"] == 3.0
    assert statistics[3]["sum"] == 6.0


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_energy_statistics_empty_data(hass: HomeAssistant) -> None:
    """Test that empty energy data returns early without importing."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=_make_recorder_mock(),
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [],
            force=True,
        )

    mock_add_stats.assert_not_called()


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_energy_statistics_rate_limiting(hass: HomeAssistant) -> None:
    """Test that the second call without force is rate-limited."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=_make_recorder_mock(),
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        # First call with force=True should import
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [1.0, 2.0, 3.0],
            force=True,
        )
        assert mock_add_stats.call_count == 1

        # Second call without force should be rate-limited
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [1.0, 2.0, 3.0],
            force=False,
        )
        # Call count should remain 1 (rate-limited)
        assert mock_add_stats.call_count == 1


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_energy_statistics_with_feed_in(hass: HomeAssistant) -> None:
    """Test import with both consumption and feed-in data."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=_make_recorder_mock(),
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            energy_data_month=[1.0, 2.0, 3.0],
            feed_in_data_month=[0.5, 1.0, 1.5],
            force=True,
        )

    # Should be called twice: once for consumption, once for feed-in
    assert mock_add_stats.call_count == 2

    # First call: consumption
    consumption_metadata = mock_add_stats.call_args_list[0][0][1]
    assert consumption_metadata["statistic_id"] == "evon:energy_smartmeter123"
    assert consumption_metadata["name"] == "Smart Meter Energy"

    # Second call: feed-in
    feed_in_metadata = mock_add_stats.call_args_list[1][0][1]
    assert feed_in_metadata["statistic_id"] == "evon:feed_in_smartmeter123"
    assert feed_in_metadata["name"] == "Smart Meter Feed-in"


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_energy_statistics_with_monthly(hass: HomeAssistant) -> None:
    """Test import with both daily and monthly energy data."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=_make_recorder_mock(),
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            energy_data_month=[1.0, 2.0, 3.0],
            energy_data_year=[10.0, 20.0, 30.0],
            force=True,
        )

    # Should be called at least twice: daily consumption + monthly consumption
    assert mock_add_stats.call_count >= 2

    # First call: daily consumption
    daily_metadata = mock_add_stats.call_args_list[0][0][1]
    assert daily_metadata["statistic_id"] == "evon:energy_smartmeter123"

    # Second call: monthly consumption
    monthly_metadata = mock_add_stats.call_args_list[1][0][1]
    assert monthly_metadata["statistic_id"] == "evon:energy_monthly_smartmeter123"
    assert monthly_metadata["name"] == "Smart Meter Monthly Energy"


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_statistics_data_cleaning(hass: HomeAssistant) -> None:
    """Test that None values and string values are cleaned properly."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=_make_recorder_mock(),
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [None, "1.5", 2.0, "invalid"],
            force=True,
        )

    mock_add_stats.assert_called_once()
    statistics = mock_add_stats.call_args[0][2]

    # Cleaned values: [0.0, 1.5, 2.0, 0.0]
    # baseline + 4 data points = 5 entries
    assert len(statistics) == 5
    # Baseline
    assert statistics[0]["sum"] == 0.0
    # Cumulative sums: 0.0, 1.5, 3.5, 3.5
    assert statistics[1]["sum"] == 0.0  # None -> 0.0
    assert statistics[2]["sum"] == 1.5  # "1.5" -> 1.5, cumulative = 0.0 + 1.5
    assert statistics[3]["sum"] == 3.5  # 2.0 -> 2.0, cumulative = 1.5 + 2.0
    assert statistics[4]["sum"] == 3.5  # "invalid" -> 0.0, cumulative = 3.5 + 0.0


@requires_ha_test_framework
@pytest.mark.asyncio
async def test_import_statistics_no_recorder(hass: HomeAssistant) -> None:
    """Test that import is skipped when recorder is not available."""
    mock_add_stats = MagicMock()

    with (
        patch(
            "custom_components.evon.statistics.get_instance",
            return_value=None,
        ),
        patch(
            "custom_components.evon.statistics.async_add_external_statistics",
            mock_add_stats,
        ),
    ):
        await import_energy_statistics(
            hass,
            "SmartMeter123",
            "Smart Meter",
            [1.0, 2.0, 3.0],
            force=True,
        )

    mock_add_stats.assert_not_called()


# =============================================================================
# Consecutive imports against a stored history (COORD-3)
# =============================================================================

_VIENNA = ZoneInfo("Europe/Vienna")


class _FakeStatisticsStore:
    """In-memory stand-in for the recorder's external statistics table.

    ``add`` mimics async_add_external_statistics (rows are upserted by start),
    ``during_period`` mimics statistics_during_period for the one id the import
    asks for (rows with start_time <= start < end_time, ascending, start as a
    UTC timestamp like the real recorder returns).
    """

    def __init__(self) -> None:
        self.rows: dict[str, dict[datetime, float]] = {}

    def add(self, hass, metadata, statistics) -> None:
        table = self.rows.setdefault(metadata["statistic_id"], {})
        for row in statistics:
            table[row["start"]] = row["sum"]

    def during_period(self, hass, start_time, end_time, statistic_ids, period, units, types):
        result = {}
        for statistic_id in statistic_ids:
            rows = [
                {"start": start.timestamp(), "sum": value}
                for start, value in sorted(self.rows.get(statistic_id, {}).items())
                if start_time <= start and (end_time is None or start < end_time)
            ]
            if rows:
                result[statistic_id] = rows
        return result

    def changes(self, statistic_id: str) -> dict:
        """Per-period change (sum minus previous row's sum), keyed by local date."""
        table = sorted(self.rows[statistic_id].items())
        return {table[i][0].date(): round(table[i][1] - table[i - 1][1], 6) for i in range(1, len(table))}


async def _import_at(store: _FakeStatisticsStore, now: datetime, **kwargs) -> None:
    with (
        patch("custom_components.evon.statistics.dt_util.now", return_value=now),
        patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
        patch("custom_components.evon.statistics.async_add_external_statistics", store.add),
        patch("custom_components.evon.statistics.statistics_during_period", store.during_period),
    ):
        await import_energy_statistics(MagicMock(data={}), "SmartMeter1", "Meter", force=True, **kwargs)


class TestImportAcrossDays:
    """Each import must continue the stored history, not re-base it at 0.

    Before the fix every import wrote ``sum=0`` the day before its window, so a
    day that dropped out of the window got ``change = 0 - 0``: one day of daily
    history (and one month of monthly history) was wiped per day.
    """

    @pytest.mark.asyncio
    async def test_day_that_left_the_window_keeps_its_change(self):
        store = _FakeStatisticsStore()
        await _import_at(store, datetime(2026, 11, 10, 12, 0, tzinfo=_VIENNA), energy_data_month=[10.0] * 5)

        rows = store.rows["evon:energy_smartmeter1"]
        # Window = the 5 days up to yesterday (Nov 5..9) plus the baseline (Nov 4),
        # each row at local midnight.
        assert sorted(rows) == [datetime(2026, 11, d, 0, 0, tzinfo=_VIENNA) for d in range(4, 10)]

        # Next day: the array shifted by one day; yesterday (Nov 10) used 20 kWh,
        # and the controller corrected Nov 8 from 10 to 12 kWh.
        await _import_at(
            store, datetime(2026, 11, 11, 12, 0, tzinfo=_VIENNA), energy_data_month=[10.0, 10.0, 12.0, 10.0, 20.0]
        )
        # And again the day after.
        await _import_at(
            store, datetime(2026, 11, 12, 12, 0, tzinfo=_VIENNA), energy_data_month=[10.0, 12.0, 10.0, 20.0, 15.0]
        )

        changes = store.changes("evon:energy_smartmeter1")
        assert changes == {
            date(2026, 11, 5): 10.0,  # left the window on Nov 11: kept
            date(2026, 11, 6): 10.0,  # left the window on Nov 12: kept
            date(2026, 11, 7): 10.0,
            date(2026, 11, 8): 12.0,  # correction inside the window applied
            date(2026, 11, 9): 10.0,
            date(2026, 11, 10): 20.0,
            date(2026, 11, 11): 15.0,
        }
        # The cumulative sum never goes backwards.
        sums = [value for _, value in sorted(rows.items())]
        assert sums == sorted(sums)

    @pytest.mark.asyncio
    async def test_first_import_starts_at_zero(self):
        store = _FakeStatisticsStore()
        await _import_at(store, datetime(2026, 11, 10, 12, 0, tzinfo=_VIENNA), energy_data_month=[1.0, 2.0])
        rows = sorted(store.rows["evon:energy_smartmeter1"].items())
        assert [value for _, value in rows] == [0.0, 1.0, 3.0]

    @pytest.mark.asyncio
    async def test_monthly_year_wrap_starts_and_consecutive_months(self):
        store = _FakeStatisticsStore()
        # January: previous month is December of the previous year; 14 months
        # reach back across two year boundaries (Nov 2025 .. Dec 2026).
        await _import_at(
            store,
            datetime(2027, 1, 15, 12, 0, tzinfo=_VIENNA),
            energy_data_month=[1.0],
            energy_data_year=[100.0] * 14,
        )
        monthly = store.rows["evon:energy_monthly_smartmeter1"]
        expected_starts = [datetime(2025, 10, 1, tzinfo=_VIENNA)] + [
            datetime(2025 + (m - 1) // 12, (m - 1) % 12 + 1, 1, tzinfo=_VIENNA) for m in range(11, 25)
        ]
        assert sorted(monthly) == expected_starts
        # Local midnight on the 1st (CET +01:00 in winter, CEST +02:00 in summer).
        assert all(start.hour == 0 and start.day == 1 for start in monthly)

        # February: the window moved by one month; Jan 2027 used 300 kWh.
        await _import_at(
            store,
            datetime(2027, 2, 15, 12, 0, tzinfo=_VIENNA),
            energy_data_month=[1.0],
            energy_data_year=[100.0] * 13 + [300.0],
        )
        changes = store.changes("evon:energy_monthly_smartmeter1")
        assert changes[date(2025, 11, 1)] == 100.0  # left the window: kept
        assert changes[date(2025, 12, 1)] == 100.0
        assert changes[date(2027, 1, 1)] == 300.0
        assert all(value >= 0 for value in changes.values())

    @pytest.mark.asyncio
    async def test_daily_starts_across_dst(self):
        store = _FakeStatisticsStore()
        # 30 Oct 2026, 10:00 — DST ended on 25 Oct; the window spans the change.
        await _import_at(store, datetime(2026, 10, 30, 10, 0, tzinfo=_VIENNA), energy_data_month=[1.0] * 10)
        starts = sorted(store.rows["evon:energy_smartmeter1"])
        assert starts[0] == datetime(2026, 10, 19, 0, 0, tzinfo=_VIENNA)
        assert starts[-1] == datetime(2026, 10, 29, 0, 0, tzinfo=_VIENNA)
        assert all(start.hour == 0 for start in starts)

    @pytest.mark.asyncio
    async def test_monthly_window_starting_in_december_of_previous_year(self):
        """Window start computed as month 0 must wrap to December (MUT-48)."""
        store = _FakeStatisticsStore()
        # Previous month = November; 12 months back from it is December 2025.
        await _import_at(
            store,
            datetime(2026, 12, 15, 12, 0, tzinfo=_VIENNA),
            energy_data_month=[1.0],
            energy_data_year=[50.0] * 12,
        )
        starts = sorted(store.rows["evon:energy_monthly_smartmeter1"])
        assert starts[0] == datetime(2025, 11, 1, tzinfo=_VIENNA)  # baseline
        assert starts[1] == datetime(2025, 12, 1, tzinfo=_VIENNA)
        assert starts[-1] == datetime(2026, 11, 1, tzinfo=_VIENNA)
        assert len(starts) == 13


class TestImportFailureHandling:
    """COORD-12: an invalid statistic id or any other import error must neither
    escape the fire-and-forget task nor be retried on every meter WS event."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("meter_id", "expected"),
        [
            # Existing ids stay byte-identical (stored statistics keep their id).
            ("SmartMeter3006939", "evon:energy_smartmeter3006939"),
            ("SC1_M07.SmartMeter1", "evon:energy_sc1_m07_smartmeter1"),
            # Ids that used to produce an invalid statistic_id.
            ("Meter-1__x_", "evon:energy_meter_1_x"),
            ("_Meter.", "evon:energy_meter"),
        ],
    )
    async def test_statistic_id_is_valid(self, meter_id, expected):
        from homeassistant.components.recorder.statistics import valid_statistic_id

        mock_add = MagicMock()
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(_make_hass(), meter_id, "Meter", [1.0], force=True)
        statistic_id = mock_add.call_args[0][1]["statistic_id"]
        assert statistic_id == expected
        assert valid_statistic_id(statistic_id)

    @pytest.mark.asyncio
    async def test_failed_import_does_not_raise_and_is_rate_limited(self):
        from custom_components.evon.statistics import is_import_rate_limited

        hass = _make_hass()
        mock_add = MagicMock(side_effect=ValueError("Invalid statistic_id"))
        with (
            patch("custom_components.evon.statistics.get_instance", return_value=_make_recorder_mock()),
            patch("custom_components.evon.statistics.async_add_external_statistics", mock_add),
        ):
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0])
            assert is_import_rate_limited(hass, "Meter1")
            # The next meter event within the hour does not try again.
            await import_energy_statistics(hass, "Meter1", "Meter", [1.0])
        assert mock_add.call_count == 1
