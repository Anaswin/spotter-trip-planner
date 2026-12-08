"""Weather and load risk for truck checkpoints.

Bands are continuous. A value on the edge between two classes takes the more
severe class. Severe includes its upper endpoint; No Travel starts strictly
above that endpoint (wind >= 55 mph, rain > 1.00 in/hr, snow > 3.0 in/hr).

Wind is sustained speed. Gusts are reported and are not a separate class.
Load adjustments apply only to wind, after the wind band is chosen:

- >= 55 mph is No Travel for every load
- 45 mph up to 55 mph and load > 30,000 lb is No Travel
- 35 mph up to 45 mph and load > 40,000 lb is Severe

A checkpoint's risk is the worst class among wind, rain, and snow.
Each segment between checkpoints takes the worse of its two endpoints, so a
hazard at either end is counted in the miles. Miles are what the ranker uses.

Route order, best first:
1. Fewest no-travel miles (No Travel is above Severe)
2. Fewest severe miles
3. Fewest high miles
4. Lowest mile-weighted average risk (low=1 ... no travel=5)
5. Shortest travel time
"""

LEVELS = ("low", "moderate", "high", "severe", "no_travel")
SCORE = {name: index + 1 for index, name in enumerate(LEVELS)}

LOAD_WIND_45 = "load_45"
LOAD_WIND_35 = "load_35"


def worse(left, right):
    return left if SCORE[left] >= SCORE[right] else right


def classify_wind(mph, load_lb):
    """Return (risk, load_adjustment or None)."""
    speed = max(0.0, float(mph or 0.0))
    load = float(load_lb or 0.0)
    if speed >= 55:
        return "no_travel", None
    if speed >= 45:
        if load > 30000:
            return "no_travel", LOAD_WIND_45
        return "severe", None
    if speed >= 35:
        if load > 40000:
            return "severe", LOAD_WIND_35
        return "high", None
    if speed >= 25:
        return "moderate", None
    return "low", None


def classify_rain(inches_per_hour):
    amount = max(0.0, float(inches_per_hour or 0.0))
    if amount > 1.0:
        return "no_travel"
    if amount >= 0.50:
        return "severe"
    if amount >= 0.25:
        return "high"
    if amount >= 0.10:
        return "moderate"
    return "low"


def classify_snow(inches_per_hour):
    amount = max(0.0, float(inches_per_hour or 0.0))
    if amount > 3.0:
        return "no_travel"
    if amount >= 2.0:
        return "severe"
    if amount >= 1.0:
        return "high"
    if amount >= 0.5:
        return "moderate"
    return "low"


def classify_checkpoint(wind_mph, rain_in_hr, snow_in_hr, load_lb):
    wind_risk, load_adjustment = classify_wind(wind_mph, load_lb)
    rain_risk = classify_rain(rain_in_hr)
    snow_risk = classify_snow(snow_in_hr)
    overall = worse(wind_risk, worse(rain_risk, snow_risk))
    if SCORE[overall] == 1:
        drivers = []
    else:
        drivers = [
            name
            for name, level in (
                ("wind", wind_risk),
                ("rain", rain_risk),
                ("snow", snow_risk),
            )
            if level == overall
        ]
    return {
        "risk": overall,
        "wind_risk": wind_risk,
        "rain_risk": rain_risk,
        "snow_risk": snow_risk,
        "load_adjustment": load_adjustment,
        "drivers": drivers,
    }


def segment_risks(endpoint_risks):
    """Risk of each span between consecutive checkpoints."""
    return [worse(a, b) for a, b in zip(endpoint_risks, endpoint_risks[1:])]


def summarize_segments(segments, duration_seconds):
    """segments: iterable of {"miles": float, "risk": level}."""
    totals = {level: 0.0 for level in LEVELS}
    weighted = 0.0
    miles = 0.0
    for segment in segments:
        length = float(segment["miles"])
        risk = segment["risk"]
        totals[risk] += length
        weighted += SCORE[risk] * length
        miles += length
    average = (weighted / miles) if miles else 0.0
    return {
        "low_miles": totals["low"],
        "moderate_miles": totals["moderate"],
        "high_miles": totals["high"],
        "severe_miles": totals["severe"],
        "no_travel_miles": totals["no_travel"],
        "average_risk": average,
        "distance_miles": miles,
        "duration_seconds": float(duration_seconds),
    }


def recommendation_key(summary):
    return (
        round(summary["no_travel_miles"], 4),
        round(summary["severe_miles"], 4),
        round(summary["high_miles"], 4),
        round(summary["average_risk"], 6),
        round(summary["duration_seconds"], 3),
    )


def rank_routes(routes):
    """Best route first. `routes` items must contain "summary"."""
    return sorted(routes, key=lambda route: recommendation_key(route["summary"]))


def recommendation_reason(ordered_routes):
    if len(ordered_routes) < 2:
        return "Only drivable option."
    best = ordered_routes[0]["summary"]
    other = ordered_routes[1]["summary"]
    if best["no_travel_miles"] < other["no_travel_miles"] - 0.05:
        return "Fewest no-travel miles."
    if best["severe_miles"] < other["severe_miles"] - 0.05:
        return "Fewest severe miles."
    if best["high_miles"] < other["high_miles"] - 0.05:
        return "Fewest high miles."
    if best["average_risk"] < other["average_risk"] - 0.01:
        return "Lowest average risk."
    return "Shortest travel time among routes with the same weather risk."
