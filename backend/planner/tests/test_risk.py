from planner.risk import (
    classify_checkpoint,
    classify_rain,
    classify_snow,
    classify_wind,
    rank_routes,
    recommendation_reason,
    segment_risks,
    summarize_segments,
)


def test_wind_bands_and_exact_edges():
    assert classify_wind(0, 10000)[0] == "low"
    assert classify_wind(24.9, 10000)[0] == "low"
    assert classify_wind(25, 10000)[0] == "moderate"
    assert classify_wind(34.9, 10000)[0] == "moderate"
    assert classify_wind(35, 10000)[0] == "high"
    assert classify_wind(44.9, 10000)[0] == "high"
    assert classify_wind(45, 10000)[0] == "severe"
    assert classify_wind(54.9, 10000)[0] == "severe"
    assert classify_wind(55, 10000)[0] == "no_travel"
    assert classify_wind(70, 10000)[0] == "no_travel"


def test_load_rules_use_strict_weight_cutoffs():
    assert classify_wind(55, 1)[0] == "no_travel"
    assert classify_wind(55, 80000)[0] == "no_travel"

    assert classify_wind(45, 30000) == ("severe", None)
    assert classify_wind(54.9, 30000) == ("severe", None)
    risk, note = classify_wind(45, 30000.01)
    assert risk == "no_travel"
    assert note == "load_45"
    assert classify_wind(54, 50000)[0] == "no_travel"

    assert classify_wind(35, 40000) == ("high", None)
    assert classify_wind(44.9, 40000) == ("high", None)
    risk, note = classify_wind(35, 40000.01)
    assert risk == "severe"
    assert note == "load_35"

    # Load rules do not change bands below 35 mph.
    assert classify_wind(34.9, 80000) == ("moderate", None)
    assert classify_wind(10, 80000) == ("low", None)


def test_rain_and_snow_edges():
    assert classify_rain(0.099) == "low"
    assert classify_rain(0.10) == "moderate"
    assert classify_rain(0.249) == "moderate"
    assert classify_rain(0.25) == "high"
    assert classify_rain(0.499) == "high"
    assert classify_rain(0.50) == "severe"
    assert classify_rain(1.00) == "severe"
    assert classify_rain(1.001) == "no_travel"

    assert classify_snow(0.49) == "low"
    assert classify_snow(0.5) == "moderate"
    assert classify_snow(0.999) == "moderate"
    assert classify_snow(1.0) == "high"
    assert classify_snow(1.999) == "high"
    assert classify_snow(2.0) == "severe"
    assert classify_snow(3.0) == "severe"
    assert classify_snow(3.001) == "no_travel"


def test_checkpoint_uses_the_worst_condition():
    scored = classify_checkpoint(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0.6, load_lb=10000)
    assert scored["risk"] == "high"
    assert scored["drivers"] == ["rain"]
    assert scored["rain_risk"] == "high"
    assert scored["snow_risk"] == "moderate"

    calm = classify_checkpoint(5, 0.01, 0.1, 10000)
    assert calm["risk"] == "low"
    assert calm["drivers"] == []


def test_segment_miles_take_the_worse_endpoint():
    assert segment_risks(["low", "severe", "moderate"]) == ["severe", "severe"]


def test_summary_is_mile_weighted():
    summary = summarize_segments(
        [
            {"miles": 10, "risk": "severe"},
            {"miles": 30, "risk": "low"},
        ],
        duration_seconds=3600,
    )
    assert summary["severe_miles"] == 10
    assert summary["low_miles"] == 30
    assert summary["distance_miles"] == 40
    # 4*10 + 1*30 = 70; 70/40 = 1.75
    assert summary["average_risk"] == 1.75


def _route(no_travel, severe, high, average, seconds):
    return {
        "id": f"{no_travel}-{severe}-{high}-{average}-{seconds}",
        "summary": {
            "no_travel_miles": no_travel,
            "severe_miles": severe,
            "high_miles": high,
            "average_risk": average,
            "duration_seconds": seconds,
        },
    }


def test_rank_follows_the_safety_then_time_order():
    no_travel = _route(5, 0, 0, 1.2, 1000)
    severe = _route(0, 40, 0, 2.0, 1000)
    more_high = _route(0, 10, 80, 1.4, 1000)
    less_high_worse_avg = _route(0, 10, 20, 2.4, 9000)
    slow_low_avg = _route(0, 10, 20, 1.5, 8000)
    fast_same_risk = _route(0, 10, 20, 1.5, 4000)

    ordered = rank_routes(
        [no_travel, severe, more_high, less_high_worse_avg, slow_low_avg, fast_same_risk]
    )
    assert [route["id"] for route in ordered] == [
        fast_same_risk["id"],
        slow_low_avg["id"],
        less_high_worse_avg["id"],
        more_high["id"],
        severe["id"],
        no_travel["id"],
    ]
    assert recommendation_reason(ordered) == "Shortest travel time among routes with the same weather risk."


def test_reason_names_the_deciding_rule():
    best = _route(0, 5, 10, 2, 5000)
    other = _route(0, 25, 10, 2, 1000)
    assert recommendation_reason(rank_routes([other, best])) == "Fewest severe miles."
