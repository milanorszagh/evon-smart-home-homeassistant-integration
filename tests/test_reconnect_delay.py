"""Tests for _calculate_reconnect_delay (C-L1) — the single home of these tests.

``random.random`` is patched everywhere so the results are deterministic. The
doubling between attempts lives in ``_run_loop`` and is tested through it in
test_ws_reconnect.py.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from custom_components.evon.const import (
    DEFAULT_WS_RECONNECT_DELAY,
    WS_RECONNECT_JITTER,
    WS_RECONNECT_MAX_DELAY,
)
from custom_components.evon.ws_client import _calculate_reconnect_delay

_RANDOM = "custom_components.evon.ws_client.random.random"


class TestCalculateReconnectDelay:
    """Test the pure function _calculate_reconnect_delay."""

    @pytest.mark.parametrize(
        ("rand", "expected"),
        [(0.0, 7.5), (0.25, 8.75), (0.5, 10.0), (0.75, 11.25), (1.0, 12.5)],
    )
    def test_jitter_is_plus_minus_25_percent_of_base(self, rand, expected):
        """random() in [0, 1] maps linearly onto base * (1 +- WS_RECONNECT_JITTER)."""
        with patch(_RANDOM, return_value=rand):
            delay = _calculate_reconnect_delay(10.0, 300.0)
        assert delay == pytest.approx(expected)
        assert 10.0 * (1 - WS_RECONNECT_JITTER) <= delay <= 10.0 * (1 + WS_RECONNECT_JITTER)

    def test_jitter_varies_with_random(self):
        delays = set()
        for rand in (0.1, 0.4, 0.9):
            with patch(_RANDOM, return_value=rand):
                delays.add(_calculate_reconnect_delay(10.0, 300.0))
        assert len(delays) == 3

    @pytest.mark.parametrize("rand", [0.0, 0.5, 1.0])
    @pytest.mark.parametrize("base", [0.0, 0.5])
    def test_never_below_one_second(self, base, rand):
        with patch(_RANDOM, return_value=rand):
            assert _calculate_reconnect_delay(base, 300.0) == 1.0

    @pytest.mark.parametrize("rand", [0.0, 0.5, 1.0])
    def test_clamped_to_max_delay(self, rand):
        """A base above the maximum (or upward jitter at the maximum) never exceeds it."""
        with patch(_RANDOM, return_value=rand):
            assert _calculate_reconnect_delay(400.0, 300.0) == 300.0
            assert _calculate_reconnect_delay(100.0, 60.0) == 60.0
            assert _calculate_reconnect_delay(300.0, 300.0) <= 300.0

    def test_max_delay_as_base_jitters_only_downward(self):
        with patch(_RANDOM, return_value=0.0):
            assert _calculate_reconnect_delay(300.0, 300.0) == 225.0

    def test_default_constants_reasonable(self):
        """The defaults the backoff starts from and caps at."""
        assert DEFAULT_WS_RECONNECT_DELAY == 5
        assert WS_RECONNECT_MAX_DELAY == 300
        assert 0 < WS_RECONNECT_JITTER < 1
