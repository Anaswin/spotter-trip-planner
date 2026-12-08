from datetime import datetime, timedelta, timezone

import pytest

from planner.services import _hour_index, _to_inches, _to_mph, _utc_stamp


def test_unit_conversion_matches_the_risk_table_units():
    assert _to_inches(1, "inch") == 1
    assert _to_inches(25.4, "mm") == pytest.approx(1)
    assert _to_inches(2.54, "cm") == pytest.approx(1)
    assert _to_inches(None, "inch") == 0
    assert _to_mph(10, "mp/h") == 10
    assert _to_mph(1.609344, "km/h") == pytest.approx(1)
    assert _to_mph(1, "m/s") == pytest.approx(2.236936)
    assert _utc_stamp("2026-12-07T08:00") == "2026-12-07T08:00:00Z"


def test_checkpoint_uses_the_forecast_hour_that_contains_the_eta():
    base = datetime(2026, 12, 7, 8, tzinfo=timezone.utc)
    times = [base + timedelta(hours=i) for i in range(6)]
    assert _hour_index(times, base + timedelta(minutes=40)) == (0, False)
    assert _hour_index(times, base + timedelta(hours=3, minutes=1)) == (3, False)
    assert _hour_index(times, base - timedelta(minutes=1)) == (0, True)
    index, clamped = _hour_index(times, times[-1] + timedelta(minutes=30))
    assert index == 5 and clamped is False
    index, clamped = _hour_index(times, times[-1] + timedelta(hours=2))
    assert index == 5 and clamped is True
