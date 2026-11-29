"""Build annotated rail route geometry for a future parallel-line map layer.

Input: frontend/public/rail_routes.geojson (or rail_routes.geojson in project root).
Output: rail_display.geojson in the project root.

This does not modify existing GTFS files, exports, or frontend files.
Uses only the Python standard library.
"""

import json
import math
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
INPUT_OPTIONS = [
    PROJECT_DIR / "rail_routes.geojson",
    PROJECT_DIR / "frontend" / "public" / "rail_routes.geojson",
]
OUTPUT_FILE = PROJECT_DIR / "rail_display.geojson"

# Nearby, near-parallel route segments are treated as using the same corridor.
# These are approximate map-display tolerances, not physical track measurements.
MATCH_DISTANCE_METERS = 16.0
DIRECTION_TOLERANCE_DEGREES = 25.0
CELL_SIZE_METERS = 32.0


def to_xy(point, latitude_scale):
    """Approximate local meters, sufficient for comparing nearby DFW segments."""
    lon, lat = point
    return (lon * 111_320.0 * latitude_scale, lat * 111_320.0)


def segment_info(start, end, latitude_scale):
    ax, ay = to_xy(start, latitude_scale)
    bx, by = to_xy(end, latitude_scale)
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < 0.05:
        return None
    return {
        "ax": ax, "ay": ay, "bx": bx, "by": by,
        "mx": (ax + bx) / 2, "my": (ay + by) / 2,
        "ux": dx / length, "uy": dy / length,
        "length": length,
    }


def point_to_segment_distance(px, py, seg):
    vx = seg["bx"] - seg["ax"]
    vy = seg["by"] - seg["ay"]
    length_sq = vx * vx + vy * vy
    t = max(0.0, min(1.0, ((px - seg["ax"]) * vx + (py - seg["ay"]) * vy) / length_sq))
    return math.hypot(px - (seg["ax"] + t * vx), py - (seg["ay"] + t * vy))


def cells_for_segment(seg):
    """Index a segment's bounding box plus the proximity tolerance."""
    margin = MATCH_DISTANCE_METERS
    min_x = math.floor((min(seg["ax"], seg["bx"]) - margin) / CELL_SIZE_METERS)
    max_x = math.floor((max(seg["ax"], seg["bx"]) + margin) / CELL_SIZE_METERS)
    min_y = math.floor((min(seg["ay"], seg["by"]) - margin) / CELL_SIZE_METERS)
    max_y = math.floor((max(seg["ay"], seg["by"]) + margin) / CELL_SIZE_METERS)
    for x in range(min_x, max_x + 1):
        for y in range(min_y, max_y + 1):
            yield x, y


def canonical_orientation(seg):
    # Directional sign: MapLibre line-offset reverses when a shape reverses.
    # Choose eastward as canonical, then northward for mostly vertical tracks.
    if abs(seg["ux"]) >= abs(seg["uy"]):
        return 1 if seg["ux"] >= 0 else -1
    return 1 if seg["uy"] >= 0 else -1


def main():
    source = next((path for path in INPUT_OPTIONS if path.exists()), None)
    if source is None:
        raise SystemExit(
            "Can't find rail_routes.geojson. Run export_routes.py first, "
            "or check frontend/public/rail_routes.geojson."
        )

    data = json.loads(source.read_text(encoding="utf-8"))
    raw_features = data.get("features", [])
    # Exact duplicate route geometries (including reverse direction) can be
    # removed within the same service without altering their coordinates.
    features = []
    seen = set()
    duplicates = 0
    for feature in raw_features:
        if feature.get("geometry", {}).get("type") != "LineString":
            continue
        coords = feature["geometry"].get("coordinates", [])
        if len(coords) < 2:
            continue
        line = str(feature.get("properties", {}).get("line", "")).upper()
        serial = tuple((float(p[0]), float(p[1])) for p in coords)
        signature = (line, min(serial, serial[::-1]))
        if signature in seen:
            duplicates += 1
            continue
        seen.add(signature)
        features.append(feature)

    if not features:
        raise SystemExit("No LineString features found in rail_routes.geojson.")

    all_latitudes = [p[1] for f in features for p in f["geometry"]["coordinates"]]
    latitude_scale = math.cos(math.radians(sum(all_latitudes) / len(all_latitudes)))

    segments = []
    feature_segment_ids = []
    grid = defaultdict(list)
    for feature in features:
        coords = feature["geometry"]["coordinates"]
        ids = []
        for a, b in zip(coords, coords[1:]):
            seg = segment_info(a, b, latitude_scale)
            if seg is None:
                ids.append(None)
                continue
            seg["line"] = feature["properties"]["line"].upper()
            seg["start"] = a
            seg["end"] = b
            sid = len(segments)
            segments.append(seg)
            ids.append(sid)
            for cell in cells_for_segment(seg):
                grid[cell].append(sid)
        feature_segment_ids.append(ids)

    # Find other *services* near each piece. Ignore shapes of the same line.
    # Midpoints and orientation avoid marking crossing routes as shared tracks.
    shared_sets = []
    min_alignment = math.cos(math.radians(DIRECTION_TOLERANCE_DEGREES))
    for sid, seg in enumerate(segments):
        nearby = set()
        for cell in cells_for_segment(seg):
            nearby.update(grid[cell])
        shared = {seg["line"]}
        for other_id in nearby:
            if other_id == sid:
                continue
            other = segments[other_id]
            if other["line"] == seg["line"]:
                continue
            alignment = abs(seg["ux"] * other["ux"] + seg["uy"] * other["uy"])
            if alignment < min_alignment:
                continue
            # Check both segment-to-segment proximities for different sampling.
            distance = min(
                point_to_segment_distance(seg["mx"], seg["my"], other),
                point_to_segment_distance(other["mx"], other["my"], seg),
            )
            if distance <= MATCH_DISTANCE_METERS:
                shared.add(other["line"])
        shared_sets.append(tuple(sorted(shared)))

    # Group consecutive segments with identical service-sharing metadata.
    # This avoids rendering thousands of single-segment features.
    display_features = []
    shared_groups = Counter()
    for feature, ids in zip(features, feature_segment_ids):
        coords = feature["geometry"]["coordinates"]
        line = feature["properties"]["line"].upper()
        run = []
        run_key = None

        def flush():
            if len(run) < 2 or run_key is None:
                return
            lines, orientation = run_key
            rank = lines.index(line)
            # Half-integer offsets for even numbers of services.
            slot = (rank - (len(lines) - 1) / 2) * orientation if len(lines) > 1 else 0
            props = dict(feature["properties"])
            props.update({
                "shared_lines": list(lines),
                "shared_count": len(lines),
                "offset_slot": slot,
            })
            display_features.append({
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "LineString", "coordinates": list(run)},
            })
            if len(lines) > 1:
                shared_groups[lines] += 1

        for i, sid in enumerate(ids):
            if sid is None:
                flush()
                run, run_key = [], None
                continue
            seg = segments[sid]
            lines = shared_sets[sid]
            orientation = canonical_orientation(seg) if len(lines) > 1 else 1
            key = (lines, orientation)
            if key != run_key:
                flush()
                run = [coords[i], coords[i + 1]]
                run_key = key
            else:
                run.append(coords[i + 1])
        flush()

    result = {"type": "FeatureCollection", "features": display_features}
    OUTPUT_FILE.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")

    print(f"Input: {source}")
    print(f"Original GTFS shapes: {len(raw_features)}")
    print(f"Exact duplicate shapes skipped: {duplicates}")
    print(f"Display segments/groups: {len(display_features)}")
    print(f"Shared corridor groups: {sum(shared_groups.values())}")
    print(f"Output: {OUTPUT_FILE}")
    if shared_groups:
        print("Most common detected shared corridors:")
        for lines, count in shared_groups.most_common(8):
            print(f"  {' + '.join(lines)}: {count} pieces")
    print("\nYour current map is unchanged. Do not swap GeoJSON sources yet.")
    print("Matches are approximate; inspect results before rendering offsets.")


if __name__ == "__main__":
    main()
