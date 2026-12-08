"""Distance, sampling, and corridor geometry along a routed line."""

import math

EARTH_MILES = 3958.7613
METERS_PER_MILE = 1609.344


def haversine_miles(lat1, lon1, lat2, lon2):
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    )
    return 2 * EARTH_MILES * math.asin(min(1.0, math.sqrt(a)))


def bearing_degrees(lat1, lon1, lat2, lon2):
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lam = math.radians(lon2 - lon1)
    y = math.sin(d_lam) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(d_lam)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def destination_point(lat, lon, bearing_deg, distance_miles):
    if distance_miles == 0:
        return lat, lon
    angular = distance_miles / EARTH_MILES
    theta = math.radians(bearing_deg)
    phi1 = math.radians(lat)
    lam1 = math.radians(lon)
    phi2 = math.asin(
        math.sin(phi1) * math.cos(angular)
        + math.cos(phi1) * math.sin(angular) * math.cos(theta)
    )
    lam2 = lam1 + math.atan2(
        math.sin(theta) * math.sin(angular) * math.cos(phi1),
        math.cos(angular) - math.sin(phi1) * math.sin(phi2),
    )
    return math.degrees(phi2), ((math.degrees(lam2) + 540.0) % 360.0) - 180.0


def cumulative_from_annotations(coords, distances_m, durations_s):
    """Build per-vertex cumulative miles and seconds.

    `coords` is GeoJSON [lon, lat]. Annotation arrays match coords length - 1.
    Falls back to haversine and even time split when annotations do not align.
    """
    if (
        distances_m
        and durations_s
        and len(distances_m) == len(coords) - 1
        and len(durations_s) == len(coords) - 1
    ):
        cum_miles = [0.0]
        cum_seconds = [0.0]
        for dist_m, dur_s in zip(distances_m, durations_s):
            cum_miles.append(cum_miles[-1] + (dist_m / METERS_PER_MILE))
            cum_seconds.append(cum_seconds[-1] + dur_s)
        return cum_miles, cum_seconds

    cum_miles = [0.0]
    for index in range(1, len(coords)):
        lon1, lat1 = coords[index - 1]
        lon2, lat2 = coords[index]
        cum_miles.append(cum_miles[-1] + haversine_miles(lat1, lon1, lat2, lon2))
    total = cum_miles[-1] or 1.0
    duration = float(sum(durations_s)) if durations_s else 0.0
    cum_seconds = [duration * (mile / total) for mile in cum_miles]
    return cum_miles, cum_seconds


def _locate(cum_miles, cum_seconds, coords, target_miles):
    """Point, seconds, and the first vertex index strictly after the point."""
    if target_miles <= 0:
        lon, lat = coords[0]
        return lat, lon, 0.0, 1 if len(coords) > 1 else 0
    if target_miles >= cum_miles[-1]:
        lon, lat = coords[-1]
        return lat, lon, cum_seconds[-1], len(coords)

    lo, hi = 0, len(cum_miles) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if cum_miles[mid] < target_miles:
            lo = mid + 1
        else:
            hi = mid
    if cum_miles[lo] == target_miles or lo == 0:
        lon, lat = coords[lo]
        return lat, lon, cum_seconds[lo], min(lo + 1, len(coords))

    span = cum_miles[lo] - cum_miles[lo - 1]
    fraction = 0.0 if span == 0 else (target_miles - cum_miles[lo - 1]) / span
    lon1, lat1 = coords[lo - 1]
    lon2, lat2 = coords[lo]
    lat = lat1 + (lat2 - lat1) * fraction
    lon = lon1 + (lon2 - lon1) * fraction
    seconds = cum_seconds[lo - 1] + (cum_seconds[lo] - cum_seconds[lo - 1]) * fraction
    return lat, lon, seconds, lo


def sample_targets(total_miles, interval_miles):
    if total_miles <= 0:
        return [0.0]
    targets = [0.0]
    mile = float(interval_miles)
    while mile < total_miles - 0.5:
        targets.append(mile)
        mile += interval_miles
    targets.append(total_miles)
    if len(targets) >= 2 and targets[-1] - targets[-2] < 1.0:
        targets.pop(-2)
    return targets


def sample_route(coords, cum_miles, cum_seconds, interval_miles):
    """Checkpoints and the road geometry of each segment between them."""
    total = cum_miles[-1]
    targets = sample_targets(total, interval_miles)
    checkpoints = []
    for target in targets:
        lat, lon, seconds, next_vertex = _locate(cum_miles, cum_seconds, coords, target)
        checkpoints.append(
            {
                "mile": target,
                "lat": lat,
                "lon": lon,
                "seconds": seconds,
                "next_vertex": next_vertex,
            }
        )

    segments = []
    for start, end in zip(checkpoints, checkpoints[1:]):
        points = [[start["lon"], start["lat"]]]
        for index in range(start["next_vertex"], end["next_vertex"]):
            if index >= len(coords):
                break
            lon, lat = coords[index]
            if index < len(cum_miles) and cum_miles[index] >= end["mile"] - 1e-6:
                break
            if points[-1][0] != lon or points[-1][1] != lat:
                points.append([lon, lat])
        end_point = [end["lon"], end["lat"]]
        if points[-1] != end_point:
            points.append(end_point)
        segments.append(
            {
                "miles": end["mile"] - start["mile"],
                "coordinates": downsample_lonlat(points, min_miles=0.35),
            }
        )
    return checkpoints, segments


def downsample_lonlat(coords, min_miles=0.35):
    if len(coords) <= 2:
        return [[round(lon, 5), round(lat, 5)] for lon, lat in coords]
    kept = [coords[0]]
    anchor = coords[0]
    for lon, lat in coords[1:-1]:
        if haversine_miles(anchor[1], anchor[0], lat, lon) >= min_miles:
            kept.append([lon, lat])
            anchor = [lon, lat]
    kept.append(coords[-1])
    return [[round(lon, 5), round(lat, 5)] for lon, lat in kept]


def point_along(coords, cum_miles, fraction):
    target = cum_miles[-1] * fraction
    lat, lon, _seconds, next_vertex = _locate(cum_miles, [0.0] * len(cum_miles), coords, target)
    ahead = min(len(coords) - 1, max(next_vertex, 1))
    behind = max(0, ahead - 1)
    # Walk forward a few vertices so the bearing is stable on a wiggly road.
    cursor = behind
    step_miles = 0.0
    while cursor + 1 < len(coords) and step_miles < 2.0:
        lon1, lat1 = coords[cursor]
        lon2, lat2 = coords[cursor + 1]
        step_miles += haversine_miles(lat1, lon1, lat2, lon2)
        cursor += 1
    lon1, lat1 = coords[behind]
    lon2, lat2 = coords[cursor]
    bearing = bearing_degrees(lat1, lon1, lat2, lon2)
    return lat, lon, bearing


def corridor_points(route_paths, spacing_miles=24.0, lateral_miles=(0.0, 14.0, -14.0)):
    """Unique weather cells (lat, lon rounded to 0.01°) along every route."""
    cells = []
    seen = set()

    def add(lat, lon):
        key = (round(lat, 2), round(lon, 2))
        if key in seen:
            return
        seen.add(key)
        cells.append(key)

    for coords, cum_miles in route_paths:
        total = cum_miles[-1]
        if total <= 0:
            lon, lat = coords[0]
            add(lat, lon)
            continue
        mile = 0.0
        while mile <= total + 1e-6:
            lat, lon, _seconds, next_vertex = _locate(
                cum_miles, [0.0] * len(cum_miles), coords, min(mile, total)
            )
            ahead = min(len(coords) - 1, max(next_vertex, 1))
            behind = max(0, ahead - 1)
            bearing = bearing_degrees(coords[behind][1], coords[behind][0], coords[ahead][1], coords[ahead][0])
            for offset in lateral_miles:
                if offset == 0:
                    add(lat, lon)
                else:
                    side = bearing + (90.0 if offset > 0 else -90.0)
                    olat, olon = destination_point(lat, lon, side, abs(offset))
                    add(olat, olon)
            if mile >= total:
                break
            mile += spacing_miles
    return cells


def separation_miles(coords_a, cum_a, coords_b, cum_b, samples=12):
    """Mean distance from samples of A to the nearest sample of B."""
    if cum_a[-1] <= 0 or cum_b[-1] <= 0:
        return 0.0
    points_b = []
    for index in range(samples):
        fraction = index / (samples - 1)
        lat, lon, _bearing = point_along(coords_b, cum_b, fraction)
        points_b.append((lat, lon))
    total = 0.0
    for index in range(samples):
        fraction = index / (samples - 1)
        lat, lon, _bearing = point_along(coords_a, cum_a, fraction)
        total += min(haversine_miles(lat, lon, blat, blon) for blat, blon in points_b)
    return total / samples
