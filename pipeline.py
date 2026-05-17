from __future__ import annotations

import json
import sys
from datetime import timezone
from pathlib import Path

import gpxpy

from classifier import classify_track, Segment

PROCESSED_LOG = Path("processed.json")
WALKS_GEOJSON = Path("walks.geojson")


def _load_processed() -> set[str]:
    if PROCESSED_LOG.exists():
        return set(json.loads(PROCESSED_LOG.read_text()))
    return set()


def _save_processed(processed: set[str]) -> None:
    PROCESSED_LOG.write_text(json.dumps(sorted(processed), indent=2))


def _load_features() -> list[dict]:
    if WALKS_GEOJSON.exists():
        return json.loads(WALKS_GEOJSON.read_text()).get("features", [])
    return []


def _save_features(features: list[dict]) -> None:
    WALKS_GEOJSON.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, indent=2)
    )


def _parse_gpx(path: Path) -> list[dict]:
    with open(path) as f:
        gpx = gpxpy.parse(f)

    points = []
    for track in gpx.tracks:
        for segment in track.segments:
            for pt in segment.points:
                if pt.time is None:
                    continue
                # <hdop> × 5 → approximate accuracy in metres; absent → treat as perfect
                hdop = pt.horizontal_dilution
                accuracy = hdop * 5.0 if hdop is not None else 0.0
                t = pt.time if pt.time.tzinfo is not None else pt.time.replace(tzinfo=timezone.utc)
                points.append({
                    "lat": pt.latitude,
                    "lon": pt.longitude,
                    "time": t,
                    "accuracy": accuracy,
                })
    return points


def _feature_key(feature: dict) -> tuple[str, str]:
    p = feature["properties"]
    return p["start_time"], p["end_time"]


def _segment_to_feature(seg: Segment) -> dict:
    return {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": [[p["lon"], p["lat"]] for p in seg.points],
        },
        "properties": {
            "start_time": seg.points[0]["time"].isoformat(),
            "end_time": seg.points[-1]["time"].isoformat(),
        },
    }


def process_folder(gpx_folder: str | Path) -> None:
    gpx_folder = Path(gpx_folder)
    processed = _load_processed()
    existing = _load_features()
    seen_keys = {_feature_key(f) for f in existing}

    new_features: list[dict] = []
    new_files: list[str] = []

    for gpx_file in sorted(gpx_folder.glob("*.gpx")):
        if gpx_file.name in processed:
            continue

        print(f"Processing {gpx_file.name} ...", end=" ", flush=True)
        try:
            points = _parse_gpx(gpx_file)
            segments = classify_track(points)
            added = 0
            for seg in segments:
                if seg.is_walking and len(seg.points) >= 2:
                    feat = _segment_to_feature(seg)
                    key = _feature_key(feat)
                    if key not in seen_keys:
                        new_features.append(feat)
                        seen_keys.add(key)
                        added += 1
            print(f"{added} walking segment(s)")
            new_files.append(gpx_file.name)
        except Exception as exc:
            print(f"ERROR: {exc}")

    if new_files:
        _save_features(existing + new_features)
        processed.update(new_files)
        _save_processed(processed)
        print(
            f"\nDone. {len(new_features)} new segment(s) from {len(new_files)} file(s)."
            f" Total in walks.geojson: {len(existing) + len(new_features)}."
        )
    else:
        print("No new GPX files to process.")


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "."
    process_folder(folder)
