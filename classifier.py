from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

ACCURACY_MAX_M = 25.0
GAP_SECONDS = 5 * 60
SPEED_THRESHOLD_KMH = 7.0
WALK_SPEED_MIN_KMH = 0.3
WALK_SPEED_MAX_KMH = 7.0
WALK_FRACTION_MIN = 0.65
COHERENCE_MIN = 0.5
WINDOW = 5
BURST_MIN = 3


@dataclass
class Segment:
    points: list[dict[str, Any]]
    is_walking: bool = False


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _speed_kmh(p1: dict, p2: dict) -> float:
    dist = _haversine_km(p1["lat"], p1["lon"], p2["lat"], p2["lon"])
    dt_h = (p2["time"] - p1["time"]).total_seconds() / 3600.0
    return dist / dt_h if dt_h > 0 else 0.0


def _split_on_gaps(points: list) -> list[list]:
    groups: list[list] = []
    current = [points[0]]
    for p in points[1:]:
        if (p["time"] - current[-1]["time"]).total_seconds() > GAP_SECONDS:
            groups.append(current)
            current = []
        current.append(p)
    groups.append(current)
    return groups


def _split_on_speed(points: list) -> list[list]:
    n = len(points)
    if n < 2:
        return [points]

    speeds = [_speed_kmh(points[i], points[i + 1]) for i in range(n - 1)]
    is_high = [s > SPEED_THRESHOLD_KMH for s in speeds]

    # Locate runs of BURST_MIN+ consecutive high-speed intervals and carve them out.
    # Interval indices i..j-1 correspond to points i..j.
    bursts: list[tuple[int, int]] = []
    i = 0
    while i < len(is_high):
        if is_high[i]:
            j = i + 1
            while j < len(is_high) and is_high[j]:
                j += 1
            if j - i >= BURST_MIN:
                bursts.append((i, j))
            i = j
        else:
            i += 1

    if not bursts:
        return [points]

    result: list[list] = []
    prev = 0
    for b_start, b_end in bursts:
        if prev < b_start:
            result.append(points[prev:b_start])
        result.append(points[b_start : b_end + 1])
        prev = b_end + 1
    if prev < n:
        result.append(points[prev:])
    return [s for s in result if s]


def _is_walking(points: list) -> bool:
    if len(points) < WINDOW:
        return False

    walk_windows = 0
    total_windows = 0
    for i in range(len(points) - WINDOW + 1):
        w = points[i : i + WINDOW]
        dist = sum(
            _haversine_km(w[j]["lat"], w[j]["lon"], w[j + 1]["lat"], w[j + 1]["lon"])
            for j in range(WINDOW - 1)
        )
        dt_h = (w[-1]["time"] - w[0]["time"]).total_seconds() / 3600.0
        if dt_h <= 0:
            continue
        avg_speed = dist / dt_h
        total_windows += 1
        if WALK_SPEED_MIN_KMH <= avg_speed <= WALK_SPEED_MAX_KMH:
            walk_windows += 1

    if total_windows == 0:
        return False
    walk_fraction = walk_windows / total_windows

    total_len = sum(
        _haversine_km(
            points[i]["lat"], points[i]["lon"],
            points[i + 1]["lat"], points[i + 1]["lon"],
        )
        for i in range(len(points) - 1)
    )
    displacement = _haversine_km(
        points[0]["lat"], points[0]["lon"],
        points[-1]["lat"], points[-1]["lon"],
    )
    coherence = displacement / total_len if total_len > 0 else 0.0

    return walk_fraction >= WALK_FRACTION_MIN and coherence >= COHERENCE_MIN


def classify_track(points: list[dict[str, Any]]) -> list[Segment]:
    """Classify a GPS track into walking and non-walking segments.

    Args:
        points: List of dicts with keys lat, lon, time (datetime), accuracy (metres).

    Returns:
        List of Segment objects, each with .points and .is_walking.
    """
    filtered = [p for p in points if p.get("accuracy", 0.0) <= ACCURACY_MAX_M]
    if not filtered:
        return []

    raw_segments: list[list] = []
    for gap_group in _split_on_gaps(filtered):
        raw_segments.extend(_split_on_speed(gap_group))

    return [Segment(points=s, is_walking=_is_walking(s)) for s in raw_segments]
