from datetime import datetime, timedelta, timezone

from planner.geo import (
    cumulative_from_annotations,
    haversine_miles,
    sample_route,
    sample_targets,
)


def _north_line(degrees, steps):
    coords = []
    for index in range(steps + 1):
        lat = 40.0 + degrees * (index / steps)
        coords.append([-100.0, lat])
    return coords


def test_sample_targets_include_ends_and_drop_a_tiny_tail():
    assert sample_targets(50, 25) == [0.0, 25.0, 50.0]
    assert sample_targets(50.4, 25) == [0.0, 25.0, 50.4]
    # 0.4 mile tail is merged back onto the destination.
    targets = sample_targets(25.4, 25)
    assert targets[0] == 0.0
    assert targets[-1] == 25.4
    assert len(targets) == 2


def test_samples_land_on_the_requested_interval():
    coords = _north_line(1.0, 20)
    distances = []
    for start, end in zip(coords, coords[1:]):
        distances.append(haversine_miles(start[1], start[0], end[1], end[0]) * 1609.344)
    total_seconds = 3600
    durations = [total_seconds / len(distances)] * len(distances)
    cum_miles, cum_seconds = cumulative_from_annotations(coords, distances, durations)
    checkpoints, segments = sample_route(coords, cum_miles, cum_seconds, 25)

    assert checkpoints[0]["mile"] == 0
    assert abs(checkpoints[-1]["mile"] - cum_miles[-1]) < 1e-6
    for earlier, later in zip(checkpoints, checkpoints[1:]):
        gap = later["mile"] - earlier["mile"]
        assert gap <= 25.01 or later is checkpoints[-1]
    assert abs(sum(segment["miles"] for segment in segments) - cum_miles[-1]) < 1e-6
    # Constant annotation speed: halfway in distance is halfway in time.
    mid = next(point for point in checkpoints if abs(point["mile"] - 25) < 0.2)
    assert abs(mid["seconds"] - (25 / cum_miles[-1]) * cum_seconds[-1]) < 30


def test_eta_uses_annotation_time_not_a_straight_line():
    coords = [[-100.0, 40.0], [-100.0, 40.2], [-100.0, 40.4]]
    # Second edge is geographically similar but much slower.
    distances = [20000.0, 20000.0]
    durations = [600.0, 3000.0]
    cum_miles, cum_seconds = cumulative_from_annotations(coords, distances, durations)
    checkpoints, _segments = sample_route(coords, cum_miles, cum_seconds, 50)
    end = checkpoints[-1]
    assert abs(end["seconds"] - 3600) < 1
    assert end["seconds"] > cum_seconds[1]
