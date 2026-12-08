"""Geocoding, driving routes, and checkpoint weather.

Public services, no API keys:
- Nominatim for place search
- OSRM for up to three driving routes (not a truck-legal network)
- Open-Meteo for hourly wind, rain, and snow

Checkpoint weather is the forecast hour that contains the ETA. The heatmap is
the same risk model on a corridor grid for forecast hours 0 through 48.
"""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

from planner.geo import (
    corridor_points,
    cumulative_from_annotations,
    destination_point,
    point_along,
    sample_route,
    separation_miles,
)
from planner.risk import (
    LOAD_WIND_35,
    LOAD_WIND_45,
    classify_checkpoint,
    rank_routes,
    recommendation_reason,
    segment_risks,
    summarize_segments,
)

logger = logging.getLogger(__name__)

NOMINATIM_URL = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
OPEN_METEO_URL = os.environ.get("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
USER_AGENT = "WeatherAwareTruckRouting/1.0 (educational assessment)"
ALLOWED_INTERVALS = (10, 25, 50)
FORECAST_HOURS = 49  # slider positions 0..48
WEATHER_CHUNK = 40

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT

_nominatim_lock = threading.Lock()
_nominatim_last = 0.0
_geocode_cache = {}
_CACHE_SECONDS = 3600


class PlanError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _parse_departure(value):
    if not value or not isinstance(value, str):
        raise PlanError("Departure date and time are required.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PlanError("Departure time is not a valid date.") from exc
    if parsed.tzinfo is None:
        raise PlanError("Departure time must include a timezone offset.")
    return parsed.astimezone(timezone.utc)


def _parse_load(value):
    try:
        load = float(value)
    except (TypeError, ValueError) as exc:
        raise PlanError("Load weight must be a number of pounds.") from exc
    if load <= 0 or load > 200000:
        raise PlanError("Load weight must be between 1 and 200,000 lb.")
    return load


def _parse_interval(value):
    try:
        interval = int(value)
    except (TypeError, ValueError) as exc:
        raise PlanError("Sample interval must be 10, 25, or 50 miles.") from exc
    if interval not in ALLOWED_INTERVALS:
        raise PlanError("Sample interval must be 10, 25, or 50 miles.")
    return interval


def search_places(query, limit=5):
    text = (query or "").strip()
    if len(text) < 2:
        return []
    payload = _nominatim(text, limit=limit)
    return [_place_from_hit(hit) for hit in payload]


def _place_from_hit(hit):
    detail = hit.get("display_name") or ""
    label = hit.get("name") or detail.split(",")[0].strip() or detail
    return {
        "label": label,
        "detail": detail,
        "lat": float(hit["lat"]),
        "lon": float(hit["lon"]),
    }


def _nominatim(query, limit):
    global _nominatim_last
    cache_key = (query.strip().lower(), limit)
    cached = _geocode_cache.get(cache_key)
    if cached and time.time() - cached[0] < _CACHE_SECONDS:
        return cached[1]

    with _nominatim_lock:
        wait = 1.05 - (time.time() - _nominatim_last)
        if wait > 0:
            time.sleep(wait)
        try:
            response = _session.get(
                NOMINATIM_URL,
                params={"q": query, "format": "jsonv2", "limit": limit, "addressdetails": 0},
                timeout=(5, 20),
            )
        except requests.RequestException as exc:
            raise PlanError("Place search is unavailable. Try again.", status=502) from exc
        finally:
            _nominatim_last = time.time()

    if response.status_code == 429:
        raise PlanError("Place search is busy. Wait a moment and try again.", status=429)
    if response.status_code >= 400:
        raise PlanError("Place search failed.", status=502)
    data = response.json()
    _geocode_cache[cache_key] = (time.time(), data)
    return data


def resolve_place(value, role):
    if isinstance(value, dict) and value.get("lat") is not None and value.get("lon") is not None:
        try:
            lat = float(value["lat"])
            lon = float(value["lon"])
        except (TypeError, ValueError) as exc:
            raise PlanError(f"{role} coordinates are invalid.") from exc
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise PlanError(f"{role} coordinates are invalid.")
        label = (value.get("label") or "").strip() or f"{lat:.3f}, {lon:.3f}"
        detail = (value.get("detail") or label).strip()
        return {"label": label, "detail": detail, "lat": lat, "lon": lon}
    if isinstance(value, str) and value.strip():
        hits = _nominatim(value.strip(), limit=1)
        if not hits:
            raise PlanError(f"Could not find {role.lower()}: {value.strip()}.")
        return _place_from_hit(hits[0])
    raise PlanError(f"{role} is required.")


def _osrm(points, alternatives=False):
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in points)
    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
        "annotations": "duration,distance",
        "alternatives": "true" if alternatives else "false",
    }
    url = f"{OSRM_URL}/route/v1/driving/{path}"
    try:
        response = _session.get(url, params=params, timeout=(5, 45))
    except requests.RequestException as exc:
        raise PlanError("Routing service is unavailable. Try again.", status=502) from exc
    if response.status_code >= 400:
        raise PlanError("Routing service rejected this trip.", status=502)
    data = response.json()
    if data.get("code") != "Ok" or not data.get("routes"):
        return []
    built = []
    for route in data["routes"]:
        coords = route["geometry"]["coordinates"]
        if len(coords) < 2:
            continue
        distances = []
        durations = []
        for leg in route.get("legs", []):
            annotation = leg.get("annotation") or {}
            distances.extend(annotation.get("distance") or [])
            durations.extend(annotation.get("duration") or [])
        cum_miles, cum_seconds = cumulative_from_annotations(coords, distances, durations)
        built.append(
            {
                "coords": coords,
                "cum_miles": cum_miles,
                "cum_seconds": cum_seconds,
                "distance_miles": route["distance"] / 1609.344,
                "duration_seconds": float(route["duration"]),
            }
        )
    return built


def _distinct(candidate, existing):
    for route in existing:
        if separation_miles(
            candidate["coords"],
            candidate["cum_miles"],
            route["coords"],
            route["cum_miles"],
        ) < 8:
            return False
    fastest = existing[0]["distance_miles"] if existing else candidate["distance_miles"]
    if fastest > 0 and candidate["distance_miles"] > fastest * 1.65:
        return False
    return True


def build_routes(origin, destination):
    start = (origin["lon"], origin["lat"])
    end = (destination["lon"], destination["lat"])
    found = _osrm([start, end], alternatives=True)
    if not found:
        raise PlanError("No drivable route found between those places.")
    found.sort(key=lambda route: route["duration_seconds"])

    routes = [found[0]]
    for extra in found[1:]:
        if _distinct(extra, routes):
            routes.append(extra)
        if len(routes) == 3:
            return _name_routes(routes)

    primary = routes[0]
    offset = max(25.0, min(150.0, primary["cum_miles"][-1] * 0.12))
    candidates = []
    for fraction in (0.5, 0.34, 0.66):
        lat, lon, bearing = point_along(primary["coords"], primary["cum_miles"], fraction)
        for side, turn in (("north", 90.0), ("south", -90.0)):
            via_lat, via_lon = destination_point(lat, lon, bearing + turn, offset)
            candidates.append((side, via_lon, via_lat))

    for side, via_lon, via_lat in candidates:
        if len(routes) >= 3:
            break
        try:
            via_routes = _osrm([start, (via_lon, via_lat), end], alternatives=False)
        except PlanError:
            logger.info("Via route failed for %s %.3f,%.3f", side, via_lat, via_lon)
            continue
        if not via_routes:
            continue
        candidate = via_routes[0]
        candidate["via_side"] = side
        if _distinct(candidate, routes):
            routes.append(candidate)
    return _name_routes(routes)


def _name_routes(routes):
    for index, route in enumerate(routes):
        if index == 0:
            route["name"] = "Fastest"
            route["strategy"] = "fastest"
        elif "via_side" in route:
            route["name"] = "North detour" if route["via_side"] == "north" else "South detour"
            route["strategy"] = route["via_side"]
        else:
            route["name"] = "Alternate" if index == 1 else "Alternate 2"
            route["strategy"] = "alternate"
        route["id"] = f"route-{index + 1}"
    return routes


def _utc_stamp(stamp):
    if stamp.endswith("Z"):
        return stamp
    if len(stamp) == 16:
        return stamp + ":00Z"
    return stamp + "Z"


def _to_mph(value, unit):
    if value is None:
        return 0.0
    number = float(value)
    unit = (unit or "").lower()
    if unit in {"mp/h", "mph"}:
        return number
    if unit in {"km/h", "kmh"}:
        return number / 1.609344
    if unit in {"m/s", "ms"}:
        return number * 2.236936
    return number


def _to_inches(value, unit):
    if value is None:
        return 0.0
    number = float(value)
    unit = (unit or "").lower()
    if unit == "inch":
        return number
    if unit == "cm":
        return number / 2.54
    if unit == "mm":
        return number / 25.4
    return number


def _fetch_weather_chunk(cells):
    params = {
        "latitude": ",".join(str(lat) for lat, _lon in cells),
        "longitude": ",".join(str(lon) for _lat, lon in cells),
        "hourly": "wind_speed_10m,wind_gusts_10m,rain,snowfall,precipitation",
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "UTC",
        "forecast_days": 7,
    }
    query = urlencode(params, safe=",")
    last_error = None
    for attempt in range(4):
        try:
            response = _session.get(f"{OPEN_METEO_URL}?{query}", timeout=(5, 60))
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(0.8)
            continue
        if response.status_code in {429, 502, 503} and attempt < 3:
            time.sleep(25.0 if response.status_code == 429 else 1.0)
            continue
        if response.status_code >= 400:
            raise PlanError("Weather service rejected the corridor request.", status=502)
        payload = response.json()
        if isinstance(payload, dict) and payload.get("error"):
            raise PlanError(payload.get("reason") or "Weather service rejected the forecast.", status=502)
        if isinstance(payload, dict):
            payload = [payload]
        if len(payload) != len(cells):
            raise PlanError("Weather service returned an unexpected forecast.", status=502)
        out = {}
        for cell, item in zip(cells, payload):
            out[cell] = _series_from_item(item)
        return out
    raise PlanError("Weather service is unavailable. Try again.", status=502) from last_error


def _series_from_item(item):
    hourly = item["hourly"]
    units = item.get("hourly_units") or {}
    times = [_utc_stamp(stamp) for stamp in hourly["time"]]
    wind_unit = units.get("wind_speed_10m", "mp/h")
    gust_unit = units.get("wind_gusts_10m", wind_unit)
    rain_unit = units.get("rain", "inch")
    snow_unit = units.get("snowfall", "inch")
    precip_unit = units.get("precipitation", "inch")
    return {
        "time": times,
        "wind_mph": [_to_mph(v, wind_unit) for v in hourly["wind_speed_10m"]],
        "gust_mph": [_to_mph(v, gust_unit) for v in hourly["wind_gusts_10m"]],
        "rain_in": [_to_inches(v, rain_unit) for v in hourly["rain"]],
        "snow_in": [_to_inches(v, snow_unit) for v in hourly["snowfall"]],
        "precip_in": [_to_inches(v, precip_unit) for v in hourly["precipitation"]],
    }


def _fetch_weather(cells):
    if not cells:
        return {}
    chunks = [cells[index : index + WEATHER_CHUNK] for index in range(0, len(cells), WEATHER_CHUNK)]
    merged = {}
    workers = min(4, len(chunks))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_weather_chunk, chunk) for chunk in chunks]
        for future in as_completed(futures):
            merged.update(future.result())
    return merged


def _parse_times(stamps):
    parsed = []
    for stamp in stamps:
        parsed.append(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    return parsed


def _hour_index(times, eta):
    if eta <= times[0]:
        return 0, eta < times[0]
    last = len(times) - 1
    if eta >= times[last] + timedelta(hours=1):
        return last, True
    lo, hi = 0, last
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if times[mid] <= eta:
            lo = mid
        else:
            hi = mid - 1
    return lo, False


def _conditions_at(series, index, load_lb):
    rain = series["rain_in"][index]
    snow = series["snow_in"][index]
    precip = series["precip_in"][index]
    if rain <= 0 and snow <= 0 and precip > 0:
        rain = precip
    scored = classify_checkpoint(series["wind_mph"][index], rain, snow, load_lb)
    scored.update(
        {
            "wind_mph": round(series["wind_mph"][index], 1),
            "gust_mph": round(series["gust_mph"][index], 1),
            "rain_in_hr": round(rain, 3),
            "snow_in_hr": round(snow, 2),
            "weather_time": series["time"][index],
        }
    )
    return scored


def _load_note(adjustment, wind_mph):
    if adjustment == LOAD_WIND_45:
        return (
            f"Wind {wind_mph:.0f} mph is in the 45–54 band. "
            "Load over 30,000 lb raises it from severe to no travel."
        )
    if adjustment == LOAD_WIND_35:
        return (
            f"Wind {wind_mph:.0f} mph is in the 35–44 band. "
            "Load over 40,000 lb raises it from high to severe."
        )
    return None


def _score_route(route, weather, load_lb, interval, departure):
    checkpoints, segments = sample_route(
        route["coords"], route["cum_miles"], route["cum_seconds"], interval
    )
    scored_points = []
    for point in checkpoints:
        cell = (round(point["lat"], 2), round(point["lon"], 2))
        series = weather.get(cell)
        if series is None:
            raise PlanError("Weather was missing for a checkpoint.", status=502)
        times = _parse_times(series["time"])
        eta = departure + timedelta(seconds=point["seconds"])
        index, clamped = _hour_index(times, eta)
        conditions = _conditions_at(series, index, load_lb)
        scored_points.append(
            {
                "mile": round(point["mile"], 2),
                "lat": round(point["lat"], 5),
                "lon": round(point["lon"], 5),
                "eta": eta.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "forecast_clamped": clamped,
                "risk": conditions["risk"],
                "wind_mph": conditions["wind_mph"],
                "gust_mph": conditions["gust_mph"],
                "rain_in_hr": conditions["rain_in_hr"],
                "snow_in_hr": conditions["snow_in_hr"],
                "wind_risk": conditions["wind_risk"],
                "rain_risk": conditions["rain_risk"],
                "snow_risk": conditions["snow_risk"],
                "load_adjustment": conditions["load_adjustment"],
                "load_note": _load_note(conditions["load_adjustment"], conditions["wind_mph"]),
                "drivers": conditions["drivers"],
                "weather_time": conditions["weather_time"],
            }
        )

    risks = segment_risks([point["risk"] for point in scored_points])
    for segment, risk in zip(segments, risks):
        segment["risk"] = risk
        segment["miles"] = round(segment["miles"], 2)

    summary = summarize_segments(segments, route["duration_seconds"])
    for key in (
        "low_miles",
        "moderate_miles",
        "high_miles",
        "severe_miles",
        "no_travel_miles",
        "distance_miles",
        "average_risk",
    ):
        summary[key] = round(summary[key], 2 if key != "average_risk" else 3)

    return {
        "id": route["id"],
        "name": route["name"],
        "strategy": route["strategy"],
        "distance_miles": round(route["distance_miles"], 1),
        "duration_seconds": round(route["duration_seconds"], 1),
        "checkpoints": scored_points,
        "segments": segments,
        "summary": summary,
    }


def _heatmap(cells, weather, load_lb):
    if not cells:
        return {"times": [], "points": []}
    sample_series = next(iter(weather.values()))
    times = sample_series["time"][:FORECAST_HOURS]
    hour_count = len(times)
    points = []
    for cell in cells:
        series = weather.get(cell)
        if series is None:
            continue
        risks = []
        for index in range(hour_count):
            conditions = _conditions_at(series, index, load_lb)
            risks.append(conditions["risk"])
        points.append({"lat": cell[0], "lon": cell[1], "risks": risks})
    return {"times": times, "points": points}


def plan_trip(payload):
    started = time.time()
    departure = _parse_departure(payload.get("departure"))
    load_lb = _parse_load(payload.get("load_weight_lb"))
    interval = _parse_interval(payload.get("sample_interval_miles"))
    origin = resolve_place(payload.get("origin"), "Origin")
    destination = resolve_place(payload.get("destination"), "Destination")
    if haversine_close(origin, destination):
        raise PlanError("Origin and destination are the same place.")

    routes = build_routes(origin, destination)
    paths = [(route["coords"], route["cum_miles"]) for route in routes]
    cells = []
    seen = set()
    for route in routes:
        checkpoints, _segments = sample_route(
            route["coords"], route["cum_miles"], route["cum_seconds"], interval
        )
        for point in checkpoints:
            key = (round(point["lat"], 2), round(point["lon"], 2))
            if key not in seen:
                seen.add(key)
                cells.append(key)
    corridor = []
    for key in corridor_points(paths):
        if key not in seen:
            seen.add(key)
            corridor.append(key)
    # Every checkpoint is scored. Only the decorative corridor is thinned.
    corridor_room = 100
    if len(corridor) > corridor_room:
        stride = max(1, len(corridor) // corridor_room)
        corridor = corridor[::stride][:corridor_room]
    cells.extend(corridor)

    weather = _fetch_weather(cells)
    scored = [
        _score_route(route, weather, load_lb, interval, departure) for route in routes
    ]
    ordered = rank_routes(scored)
    for rank, route in enumerate(ordered, start=1):
        route["rank"] = rank
        route["recommended"] = rank == 1

    forecast = _heatmap(cells, weather, load_lb)
    logger.info(
        "Planned %s -> %s in %.1fs (%d routes, %d weather cells)",
        origin["label"],
        destination["label"],
        time.time() - started,
        len(ordered),
        len(cells),
    )
    return {
        "origin": origin,
        "destination": destination,
        "departure": departure.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "load_weight_lb": load_lb,
        "sample_interval_miles": interval,
        "recommended_route_id": ordered[0]["id"],
        "recommendation_reason": recommendation_reason(ordered),
        "routes": ordered,
        "forecast": forecast,
        "risk_levels": ["low", "moderate", "high", "severe", "no_travel"],
        "route_note": (
            None
            if len(ordered) >= 3
            else "Fewer than three distinct driving routes were found for this pair of places."
        ),
    }


def haversine_close(origin, destination):
    from planner.geo import haversine_miles

    return haversine_miles(origin["lat"], origin["lon"], destination["lat"], destination["lon"]) < 1


