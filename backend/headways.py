"""Scheduled rail headway and corridor-frequency analytics for Headway."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from math import atan2, cos, degrees, hypot, radians
import re

import pandas as pd

from departures import _rail_stop_index, _rail_trips, gtfs_time_to_seconds
from gtfs_loader import get_feed_version, open_feed, read_gtfs_table
from service_calendar import _active_services, get_feed_coverage
from stations import station_catalog, station_stop_ids


@dataclass(frozen=True)
class TimeWindow:
    key: str
    label: str
    start_seconds: int | None
    end_seconds: int | None

    @property
    def duration_hours(self) -> float | None:
        if self.start_seconds is None or self.end_seconds is None:
            return None
        return (self.end_seconds - self.start_seconds) / 3600.0

    def contains(self, seconds: int) -> bool:
        if self.start_seconds is None or self.end_seconds is None:
            return True
        return self.start_seconds <= seconds < self.end_seconds


TIME_WINDOWS: tuple[TimeWindow, ...] = (
    TimeWindow("all_day", "All Day", None, None),
    TimeWindow("am_peak", "AM Peak", 6 * 3600, 9 * 3600),
    TimeWindow("midday", "Midday", 9 * 3600, 15 * 3600),
    TimeWindow("pm_peak", "PM Peak", 15 * 3600, 19 * 3600),
    TimeWindow("evening", "Evening", 19 * 3600, 22 * 3600),
    # Covers 22:00 through 26:00 (2:00 AM) in GTFS service-day time.
    TimeWindow("late_night", "Late Night", 22 * 3600, 26 * 3600),
)
WINDOWS_BY_KEY = {window.key: window for window in TIME_WINDOWS}

DIRECTION_TOKEN_MAP = {
    "N": "Northbound",
    "NORTH": "Northbound",
    "S": "Southbound",
    "SOUTH": "Southbound",
    "E": "Eastbound",
    "EAST": "Eastbound",
    "W": "Westbound",
    "WEST": "Westbound",
}

ROUTE_TYPE_MODES = {
    "0": "light_rail",
    "1": "metro",
    "2": "commuter_rail",
}

# Cosine threshold for grouping outgoing corridor vectors (~45 degrees) so
# shared trunks stay unified while crossing branches separate.
CORRIDOR_CLUSTER_COS = 0.70

# Gap-severity calibration requires BOTH a meaningful relative jump over the
# corridor's median headway and a rider-meaningful absolute wait / excess.
# Steady infrequent service (e.g., clockface 60-min rail) reports "none" so
# the Gaps lens isolates irregular holes rather than duplicating Frequency.
MODERATE_GAP_RATIO = 1.75
MODERATE_GAP_MIN_MINUTES = 20.0
MODERATE_GAP_MIN_EXCESS_MINUTES = 10.0

HIGH_GAP_RATIO = 2.0
HIGH_GAP_MIN_MINUTES = 30.0
HIGH_GAP_MIN_EXCESS_MINUTES = 15.0

SEVERE_GAP_RATIO = 2.5
SEVERE_GAP_MIN_MINUTES = 45.0
SEVERE_GAP_MIN_EXCESS_MINUTES = 25.0
SEVERE_EXTREME_GAP_RATIO = 3.0
SEVERE_EXTREME_GAP_MIN_MINUTES = 35.0
SEVERE_ABSOLUTE_GAP_MINUTES = 75.0
SEVERE_ABSOLUTE_EXCESS_MINUTES = 30.0

MAX_SIMPLIFIED_SHAPE_POINTS = 18


def get_window(window_key: str) -> TimeWindow:
    window = WINDOWS_BY_KEY.get(window_key)
    if window is None:
        valid = ", ".join(WINDOWS_BY_KEY)
        raise ValueError(f"Unknown window '{window_key}'. Expected one of: {valid}.")
    return window


def _clean_text(value) -> str | None:
    if pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


def _parse_direction_from_headsign(headsign: str | None) -> str | None:
    if not headsign:
        return None
    tokens = [part.strip().upper() for part in re.split(r"\s*-\s*", headsign) if part.strip()]
    for token in tokens[:2]:
        if token in DIRECTION_TOKEN_MAP:
            return DIRECTION_TOKEN_MAP[token]
    return None


def _compass_label(dx: float, dy: float) -> str:
    if hypot(dx, dy) == 0:
        return "Service"
    angle = degrees(atan2(dy, dx))
    if -45 <= angle < 45:
        return "Eastbound"
    if 45 <= angle < 135:
        return "Northbound"
    if -135 <= angle < -45:
        return "Southbound"
    return "Westbound"


def _format_gtfs_time(seconds: int) -> str:
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    return f"{hours:02d}:{minutes:02d}"


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = fraction * (len(sorted_values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


def _is_irregular_gap(gap: float, median_headway: float | None) -> bool:
    if median_headway is None or median_headway <= 0:
        return False
    excess = gap - median_headway
    return (
        gap >= MODERATE_GAP_MIN_MINUTES
        and excess >= MODERATE_GAP_MIN_EXCESS_MINUTES
        and (gap / median_headway) >= MODERATE_GAP_RATIO
    )


def _gap_severity(
    departures: int,
    max_gap: float | None,
    median_headway: float | None,
    gap_ratio: float | None,
    *,
    pass_through_only: bool = False,
) -> str:
    if pass_through_only:
        return "pass_through"
    if departures == 0:
        return "no_service"
    if max_gap is None or median_headway is None:
        return "insufficient_data"

    excess = max_gap - median_headway
    if (
        (gap_ratio is not None and gap_ratio >= SEVERE_GAP_RATIO
         and max_gap >= SEVERE_GAP_MIN_MINUTES and excess >= SEVERE_GAP_MIN_EXCESS_MINUTES)
        or (gap_ratio is not None and gap_ratio >= SEVERE_EXTREME_GAP_RATIO
            and max_gap >= SEVERE_EXTREME_GAP_MIN_MINUTES and excess >= SEVERE_GAP_MIN_EXCESS_MINUTES)
        or (max_gap >= SEVERE_ABSOLUTE_GAP_MINUTES and excess >= SEVERE_ABSOLUTE_EXCESS_MINUTES)
    ):
        return "severe"
    if (
        (gap_ratio is not None and gap_ratio >= HIGH_GAP_RATIO
         and max_gap >= HIGH_GAP_MIN_MINUTES and excess >= HIGH_GAP_MIN_EXCESS_MINUTES)
        or (gap_ratio is not None and gap_ratio >= MODERATE_GAP_RATIO
            and max_gap >= SEVERE_GAP_MIN_MINUTES and excess >= 20.0)
    ):
        return "high"
    if (
        gap_ratio is not None
        and gap_ratio >= MODERATE_GAP_RATIO
        and max_gap >= MODERATE_GAP_MIN_MINUTES
        and excess >= MODERATE_GAP_MIN_EXCESS_MINUTES
    ):
        return "moderate"
    return "none"


def compute_interval_metrics(
    departure_seconds: list[int],
    window: TimeWindow,
    *,
    pass_through_only: bool = False,
) -> dict:
    """Compute distinct, non-conflated frequency and headway metrics.

    - ``trips_per_hour`` measures departure rate (count / window_hours for
      sub-windows, or count / active service span for ``all_day``).
    - ``median_headway_minutes`` captures typical consecutive spacing.
    - ``max_gap_minutes`` captures the worst observed wait between consecutive
      departures inside the window.
    """
    filtered = sorted(sec for sec in departure_seconds if window.contains(sec))
    count = len(filtered)

    if count == 0:
        return {
            "departures": 0,
            "trips_per_hour": 0.0 if window.duration_hours is not None else None,
            "rate_basis": "window_duration" if window.duration_hours is not None else "service_span",
            "window_hours": window.duration_hours,
            "span_minutes": None,
            "first_departure_seconds": None,
            "last_departure_seconds": None,
            "first_departure_time": None,
            "last_departure_time": None,
            "min_headway_minutes": None,
            "median_headway_minutes": None,
            "p90_headway_minutes": None,
            "max_gap_minutes": None,
            "gap_ratio": None,
            "irregular_gaps": 0,
            "gap_severity": _gap_severity(0, None, None, None, pass_through_only=pass_through_only),
        }

    first_sec = filtered[0]
    last_sec = filtered[-1]
    span_minutes = round((last_sec - first_sec) / 60.0, 2) if count >= 2 else None

    if window.duration_hours is not None:
        trips_per_hour = round(count / window.duration_hours, 2)
        rate_basis = "window_duration"
    elif count >= 2 and last_sec > first_sec:
        trips_per_hour = round(count / ((last_sec - first_sec) / 3600.0), 2)
        rate_basis = "service_span"
    else:
        trips_per_hour = None
        rate_basis = "service_span"

    if count < 2:
        return {
            "departures": count,
            "trips_per_hour": trips_per_hour,
            "rate_basis": rate_basis,
            "window_hours": window.duration_hours,
            "span_minutes": span_minutes,
            "first_departure_seconds": first_sec,
            "last_departure_seconds": last_sec,
            "first_departure_time": _format_gtfs_time(first_sec),
            "last_departure_time": _format_gtfs_time(last_sec),
            "min_headway_minutes": None,
            "median_headway_minutes": None,
            "p90_headway_minutes": None,
            "max_gap_minutes": None,
            "gap_ratio": None,
            "irregular_gaps": 0,
            "gap_severity": _gap_severity(count, None, None, None, pass_through_only=pass_through_only),
        }

    gaps = sorted((b - a) / 60.0 for a, b in zip(filtered, filtered[1:]))
    min_hw = round(gaps[0], 2)
    median_hw = round(_percentile(gaps, 0.5), 2)
    p90_hw = round(_percentile(gaps, 0.9), 2)
    max_gap = round(gaps[-1], 2)
    gap_ratio = round(max_gap / median_hw, 2) if median_hw > 0 else None

    irregular_gaps = sum(1 for gap in gaps if _is_irregular_gap(gap, median_hw))

    return {
        "departures": count,
        "trips_per_hour": trips_per_hour,
        "rate_basis": rate_basis,
        "window_hours": window.duration_hours,
        "span_minutes": span_minutes,
        "first_departure_seconds": first_sec,
        "last_departure_seconds": last_sec,
        "first_departure_time": _format_gtfs_time(first_sec),
        "last_departure_time": _format_gtfs_time(last_sec),
        "min_headway_minutes": min_hw,
        "median_headway_minutes": median_hw,
        "p90_headway_minutes": p90_hw,
        "max_gap_minutes": max_gap,
        "gap_ratio": gap_ratio,
        "irregular_gaps": irregular_gaps,
        "gap_severity": _gap_severity(count, max_gap, median_hw, gap_ratio),
    }


def _unit_vector(from_lon: float, from_lat: float, to_lon: float, to_lat: float) -> tuple[float, float]:
    ref_lat = (from_lat + to_lat) / 2.0
    dx = (to_lon - from_lon) * cos(radians(ref_lat))
    dy = to_lat - from_lat
    length = hypot(dx, dy)
    if length == 0:
        return (0.0, 0.0)
    return (dx / length, dy / length)


def _simplify_coords(coords: list[list[float]], max_points: int = MAX_SIMPLIFIED_SHAPE_POINTS) -> list[list[float]]:
    if len(coords) <= max_points:
        return coords
    step = (len(coords) - 1) / (max_points - 1)
    sampled = [coords[round(index * step)] for index in range(max_points - 1)]
    sampled.append(coords[-1])
    return sampled


@lru_cache(maxsize=1)
def _rail_shapes(version) -> dict[str, list[tuple[float, float]]]:
    trips = _rail_trips(version)
    needed_shapes = {str(s) for s in trips["shape_id"].dropna().unique() if str(s)}
    if not needed_shapes:
        return {}

    columns = {"shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"}
    with open_feed(version) as archive:
        if "shapes.txt" not in archive.namelist():
            return {}
        shapes = read_gtfs_table(archive, "shapes.txt", usecols=columns.__contains__)

    shapes = shapes.loc[shapes["shape_id"].isin(needed_shapes)].copy()
    if shapes.empty:
        return {}
    shapes["shape_pt_sequence"] = shapes["shape_pt_sequence"].astype(int)
    shapes["shape_pt_lon"] = shapes["shape_pt_lon"].astype(float)
    shapes["shape_pt_lat"] = shapes["shape_pt_lat"].astype(float)
    shapes = shapes.sort_values(["shape_id", "shape_pt_sequence"])

    result = {}
    for shape_id, grp in shapes.groupby("shape_id", sort=False):
        result[str(shape_id)] = list(zip(grp["shape_pt_lon"].tolist(), grp["shape_pt_lat"].tolist()))
    return result


def _clip_shape_segment(
    shape_points: list[tuple[float, float]],
    from_coord: tuple[float, float],
    to_coord: tuple[float, float],
) -> list[list[float]] | None:
    if len(shape_points) < 2:
        return None
    cos_lat = cos(radians((from_coord[1] + to_coord[1]) / 2.0))

    def dist_sq(pt, target):
        dx = (pt[0] - target[0]) * cos_lat
        dy = pt[1] - target[1]
        return dx * dx + dy * dy

    start_idx = min(range(len(shape_points)), key=lambda i: dist_sq(shape_points[i], from_coord))
    end_idx = min(range(len(shape_points)), key=lambda i: dist_sq(shape_points[i], to_coord))
    if start_idx == end_idx:
        return None
    if start_idx < end_idx:
        sliced = shape_points[start_idx:end_idx + 1]
    else:
        sliced = list(reversed(shape_points[end_idx:start_idx + 1]))

    coords = [[round(from_coord[0], 6), round(from_coord[1], 6)]]
    for lon, lat in sliced[1:-1]:
        coords.append([round(lon, 6), round(lat, 6)])
    coords.append([round(to_coord[0], 6), round(to_coord[1], 6)])
    return _simplify_coords(coords)


@lru_cache(maxsize=1)
def _rail_topology(version):
    """Build direction metadata, short-turn tags, pass-through counts, and edges."""
    catalog = station_catalog()
    mapping = station_stop_ids(version)
    stop_to_station = {stop_id: station_id for station_id, stop_ids in mapping.items() for stop_id in stop_ids}
    trips = _rail_trips(version)
    trip_meta = trips.set_index("trip_id")[
        ["service_id", "route_short_name", "direction_id", "trip_headsign", "shape_id"]
    ].to_dict("index")

    columns = {"trip_id", "stop_id", "stop_sequence", "departure_time", "pickup_type", "drop_off_type"}
    with open_feed(version) as archive:
        stop_times = read_gtfs_table(archive, "stop_times.txt", usecols=columns.__contains__)
        routes = read_gtfs_table(archive, "routes.txt", usecols={"route_id", "route_type"}.__contains__)

    route_types = dict(zip(routes["route_id"].astype(str).tolist(), routes["route_type"].astype(str).tolist()))
    trip_ids_all = trips["trip_id"].tolist()
    trip_route_ids = trips["route_id"].tolist()
    trip_route_names = trips["route_short_name"].tolist()
    trip_service_ids = trips["service_id"].tolist()
    trip_dir_ids = trips["direction_id"].astype(str).tolist()
    trip_headsigns = trips["trip_headsign"].tolist()
    trip_shape_ids = trips["shape_id"].tolist()

    line_route_types = {
        str(rname): route_types.get(str(rid), "")
        for rid, rname in zip(trip_route_ids, trip_route_names)
    }

    trip_meta = {
        tid: {
            "service_id": sid,
            "route_short_name": rname,
            "direction_id": did,
            "trip_headsign": hs,
            "shape_id": str(sh) if isinstance(sh, str) and sh else "",
        }
        for tid, sid, rname, did, hs, sh in zip(
            trip_ids_all, trip_service_ids, trip_route_names, trip_dir_ids, trip_headsigns, trip_shape_ids
        )
    }

    rail_st = stop_times.loc[stop_times["trip_id"].isin(trip_meta)].copy()
    rail_st["stop_sequence"] = rail_st["stop_sequence"].astype(int)
    rail_st["station_id"] = rail_st["stop_id"].map(stop_to_station)
    rail_st = rail_st.sort_values(["trip_id", "stop_sequence"])

    # Determine canonical direction label per (route, direction_id) from headsigns.
    headsign_dirs: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for rname, did, hs in zip(trip_route_names, trip_dir_ids, trip_headsigns):
        label = _parse_direction_from_headsign(_clean_text(hs))
        if label:
            headsign_dirs[(rname, did)][label] += 1
    route_dir_labels = {
        key: counter.most_common(1)[0][0]
        for key, counter in headsign_dirs.items()
    }

    # Count station-mapped stops per trip to classify standard vs short_turn vs extended.
    mapped_st = rail_st.dropna(subset=["station_id"]).copy()
    trip_stop_counts = mapped_st.groupby("trip_id")["station_id"].size().to_dict()
    pattern_counts: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for trip_id, count in trip_stop_counts.items():
        meta = trip_meta[trip_id]
        key = (meta["route_short_name"], meta["direction_id"])
        pattern_counts[key][count] += 1
    modal_stop_count = {key: counter.most_common(1)[0][0] for key, counter in pattern_counts.items()}

    trip_pattern: dict[str, str] = {}
    for trip_id, count in trip_stop_counts.items():
        meta = trip_meta[trip_id]
        modal = modal_stop_count[(meta["route_short_name"], meta["direction_id"])]
        if count < modal:
            trip_pattern[trip_id] = "short_turn"
        elif count > modal:
            trip_pattern[trip_id] = "extended"
        else:
            trip_pattern[trip_id] = "standard"

    # Build adjacent station-to-station edges and trip movement vectors per station
    # using plain Python lists (avoids pandas 3 StringArray scalar boxing overhead).
    mapped_st["next_station"] = mapped_st.groupby("trip_id")["station_id"].shift(-1)
    mapped_st["prev_station"] = mapped_st.groupby("trip_id")["station_id"].shift(1)

    ms_trip = mapped_st["trip_id"].tolist()
    ms_stop = mapped_st["stop_id"].tolist()
    ms_station = mapped_st["station_id"].tolist()
    ms_next = mapped_st["next_station"].tolist()
    ms_prev = mapped_st["prev_station"].tolist()
    ms_dep = mapped_st["departure_time"].tolist()
    ms_pickup = mapped_st["pickup_type"].tolist() if "pickup_type" in mapped_st else [""] * len(ms_trip)

    # Parse unique departure time strings once.
    dep_time_map = {
        t: gtfs_time_to_seconds(t)
        for t in {v for v in ms_dep if isinstance(v, str) and v.strip()}
    }

    terminal_trip_stops: set[tuple[str, str]] = set()
    edge_rows: list[tuple[str, str, str, str, int | None]] = []
    pt_rows: list[tuple[str, str, str]] = []
    pair_shape_counts: dict[tuple[str, str], Counter] = defaultdict(Counter)
    edge_pairs: set[tuple[str, str]] = set()
    trip_station_vector: dict[tuple[str, str], tuple[tuple[float, float], str]] = {}
    route_dir_vectors: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])

    # Single linear pass over plain Python values instead of 4 separate DataFrame passes.
    for tid, stop_id, sid, nxt_raw, prv_raw, dep_raw, pickup_raw in zip(
        ms_trip, ms_stop, ms_station, ms_next, ms_prev, ms_dep, ms_pickup
    ):
        meta = trip_meta[tid]
        service_id = meta["service_id"]
        route_name = meta["route_short_name"]
        dir_id = meta["direction_id"]
        shape_id = meta["shape_id"]

        nxt = nxt_raw if isinstance(nxt_raw, str) else None
        prv = prv_raw if isinstance(prv_raw, str) else None
        dep_sec = dep_time_map.get(dep_raw) if isinstance(dep_raw, str) else None
        pickup_str = pickup_raw if isinstance(pickup_raw, str) else ""

        if nxt is None:
            terminal_trip_stops.add((tid, stop_id))
        elif nxt != sid:
            pair = (sid, nxt) if sid < nxt else (nxt, sid)
            edge_rows.append((sid, nxt, service_id, route_name, dep_sec))
            edge_pairs.add(pair)
            if shape_id:
                pair_shape_counts[pair][shape_id] += 1

        if dep_sec is None or pickup_str == "1":
            pt_rows.append((sid, service_id, tid))

        st = catalog.get(sid)
        if st is None:
            continue
        if nxt and nxt in catalog and nxt != sid:
            target = catalog[nxt]
            vec = _unit_vector(st.longitude, st.latitude, target.longitude, target.latitude)
            hint = nxt
        elif prv and prv in catalog and prv != sid:
            origin = catalog[prv]
            vec = _unit_vector(origin.longitude, origin.latitude, st.longitude, st.latitude)
            hint = sid
        else:
            vec = (0.0, 0.0)
            hint = sid
        trip_station_vector[(tid, sid)] = (vec, hint)

        rkey = (route_name, dir_id)
        if rkey not in route_dir_labels:
            acc = route_dir_vectors[rkey]
            acc[0] += vec[0]
            acc[1] += vec[1]

    # Precompute undirected segment shapes using the most common shape_id traversing each pair.
    shapes = _rail_shapes(version)
    segment_geometries: dict[tuple[str, str], list[list[float]]] = {}
    for pair in pair_shape_counts:
        a, b = pair
        a_coord = (catalog[a].longitude, catalog[a].latitude)
        b_coord = (catalog[b].longitude, catalog[b].latitude)
        clipped = None
        for shape_id, _ in pair_shape_counts[pair].most_common(3):
            if shape_id in shapes:
                clipped = _clip_shape_segment(shapes[shape_id], a_coord, b_coord)
                if clipped:
                    break
        segment_geometries[pair] = clipped or [
            [round(a_coord[0], 6), round(a_coord[1], 6)],
            [round(b_coord[0], 6), round(b_coord[1], 6)],
        ]

    for a, b in edge_pairs:
        if (a, b) not in segment_geometries:
            segment_geometries[(a, b)] = [
                [round(catalog[a].longitude, 6), round(catalog[a].latitude, 6)],
                [round(catalog[b].longitude, 6), round(catalog[b].latitude, 6)],
            ]

    for key, (dx, dy) in route_dir_vectors.items():
        route_dir_labels[key] = _compass_label(dx, dy)

    return {
        "route_dir_labels": route_dir_labels,
        "trip_pattern": trip_pattern,
        "edge_rows": edge_rows,
        "pt_rows": pt_rows,
        "trip_station_vector": trip_station_vector,
        "segment_geometries": segment_geometries,
        "stop_to_station": stop_to_station,
        "terminal_trip_stops": terminal_trip_stops,
        "line_route_types": line_route_types,
    }


def _cluster_station_directions(rows_df: pd.DataFrame, topology: dict, catalog: dict) -> list[dict]:
    """Group a station's departures into physical corridor travel directions.

    Clusters are partitioned by GTFS ``route_type`` first so light rail
    (e.g., Red/Orange) and commuter rail (e.g., Silver/TRE) stay analytically
    distinct even when leaving a transfer station at nearly identical bearings
    (such as Cityline/Bush toward 12th Street, or EBJ Union/Victory).
    """
    if rows_df.empty:
        return []

    trip_station_vector = topology["trip_station_vector"]
    line_route_types = topology["line_route_types"]

    # Partition strictly by GTFS route_type before clustering outgoing track vectors.
    rows_by_mode: dict[str, list] = defaultdict(list)
    for row in rows_df.itertuples(index=False):
        route_type = line_route_types.get(row.route_short_name, "")
        rows_by_mode[route_type].append(row)

    raw_clusters: list[dict] = []
    for route_type, mode_rows in rows_by_mode.items():
        hint_counts: Counter = Counter()
        annotated = []
        for row in mode_rows:
            vec, hint = trip_station_vector.get((row.trip_id, row.station_id), ((0.0, 0.0), ""))
            if hint:
                hint_counts[hint] += 1
            annotated.append((row, vec, hint))
        annotated.sort(key=lambda item: (-hint_counts.get(item[2], 0), item[2]))

        mode_clusters: list[dict] = []
        for row, vec, hint in annotated:
            assigned = None
            best_dot = CORRIDOR_CLUSTER_COS
            if vec != (0.0, 0.0):
                for cluster in mode_clusters:
                    cx, cy = cluster["mean_vec"]
                    dot = vec[0] * cx + vec[1] * cy
                    if dot >= best_dot:
                        best_dot = dot
                        assigned = cluster
            elif mode_clusters:
                assigned = mode_clusters[0]

            if assigned is None:
                assigned = {
                    "route_type": route_type,
                    "service_mode": ROUTE_TYPE_MODES.get(route_type, "rail"),
                    "sum_vec": [vec[0], vec[1]],
                    "mean_vec": vec,
                    "count": 1,
                    "hints": Counter([hint]) if hint else Counter(),
                    "rows": [row],
                }
                mode_clusters.append(assigned)
            else:
                assigned["sum_vec"][0] += vec[0]
                assigned["sum_vec"][1] += vec[1]
                assigned["count"] += 1
                length = hypot(assigned["sum_vec"][0], assigned["sum_vec"][1])
                if length > 0:
                    assigned["mean_vec"] = (
                        assigned["sum_vec"][0] / length,
                        assigned["sum_vec"][1] / length,
                    )
                if hint:
                    assigned["hints"][hint] += 1
                assigned["rows"].append(row)

        raw_clusters.extend(mode_clusters)

    results = []
    ordered = sorted(
        raw_clusters,
        key=lambda c: (-c["count"], c["service_mode"], _compass_label(*c["mean_vec"])),
    )
    for idx, cluster in enumerate(ordered):
        compass = _compass_label(*cluster["mean_vec"])
        top_hint = cluster["hints"].most_common(1)[0][0] if cluster["hints"] else ""
        hint_name = catalog[top_hint].name if top_hint in catalog else None
        results.append({
            "direction_key": f"{compass.lower()}_{idx}" if len(ordered) > 1 else compass.lower(),
            "compass": compass,
            "route_type": cluster["route_type"],
            "service_mode": cluster["service_mode"],
            "toward_station_id": top_hint or None,
            "toward_station_name": hint_name,
            "rows": cluster["rows"],
        })
    return results


@lru_cache(maxsize=1)
def _representative_profiles(version) -> dict:
    coverage = get_feed_coverage(version)
    trips = _rail_trips(version)
    trip_counts_by_service = trips["service_id"].value_counts().to_dict()

    groups: dict[str, dict[tuple[tuple[str, ...], int], list[date]]] = {
        "weekday": defaultdict(list),
        "saturday": defaultdict(list),
        "sunday": defaultdict(list),
    }

    current = coverage.start_date
    while current <= coverage.end_date:
        active = _active_services(version, current)
        trip_count = sum(trip_counts_by_service.get(sid, 0) for sid in active)
        sig = (tuple(sorted(active)), trip_count)
        if current.weekday() < 5:
            groups["weekday"][sig].append(current)
        elif current.weekday() == 5:
            groups["saturday"][sig].append(current)
        else:
            groups["sunday"][sig].append(current)
        current += timedelta(days=1)

    profiles = {}
    for day_type, sig_map in groups.items():
        if not sig_map:
            profiles[day_type] = None
            continue
        # Prefer the most common signature across the feed; tie-break by earliest date.
        best_sig, dates = max(sig_map.items(), key=lambda item: (len(item[1]), -item[1][0].toordinal()))
        profiles[day_type] = {
            "service_date": dates[0].isoformat(),
            "trip_count": best_sig[1],
            "matching_days": len(dates),
        }
    return profiles


@lru_cache(maxsize=1)
def _station_metadata(version) -> dict[str, dict]:
    """Derive each public station's boardable lines and status directly from GTFS."""
    departures, _ = _rail_stop_index(version)
    topology = _rail_topology(version)
    catalog = station_catalog()

    stop_to_station = topology["stop_to_station"]
    terminal_pairs = topology["terminal_trip_stops"]
    lines_sets: dict[str, set[str]] = defaultdict(set)
    for tid, stop_id, rname in zip(
        departures["trip_id"].tolist(),
        departures["stop_id"].tolist(),
        departures["route_short_name"].tolist(),
    ):
        sid = stop_to_station.get(stop_id)
        if sid is not None and (tid, stop_id) not in terminal_pairs:
            lines_sets[sid].add(rname)

    pt_trips_by_station: dict[str, set[str]] = defaultdict(set)
    for sid, _service_id, tid in topology["pt_rows"]:
        pt_trips_by_station[sid].add(tid)

    station_meta = {}
    for sid in catalog:
        active_lines = sorted(lines_sets.get(sid, ()))
        pt_trips = len(pt_trips_by_station.get(sid, ()))
        status = (
            "pass_through_only" if not active_lines and pt_trips > 0
            else "active" if active_lines
            else "no_service"
        )
        station_meta[sid] = {
            "active_lines": active_lines,
            "status": status,
            "pass_through_trips": pt_trips,
        }
    return station_meta


def get_feed_metadata() -> dict:
    """Return feed coverage, representative day profiles, and time windows."""
    version = get_feed_version()
    coverage = get_feed_coverage(version)
    trips = _rail_trips(version)
    lines = sorted(trips["route_short_name"].dropna().unique().tolist())
    return {
        "coverage": {
            "start_date": coverage.start_date.isoformat(),
            "end_date": coverage.end_date.isoformat(),
        },
        "representative_dates": _representative_profiles(version),
        "lines": lines,
        "stations": _station_metadata(version),
        "time_windows": [
            {
                "key": window.key,
                "label": window.label,
                "start_time": _format_gtfs_time(window.start_seconds) if window.start_seconds is not None else None,
                "end_time": _format_gtfs_time(window.end_seconds) if window.end_seconds is not None else None,
                "duration_hours": window.duration_hours,
            }
            for window in TIME_WINDOWS
        ],
    }


def _resolve_service_date(version, service_date: date | None) -> date:
    coverage = get_feed_coverage(version)
    if service_date is not None:
        coverage.validate(service_date)
        return service_date
    profiles = _representative_profiles(version)
    weekday = profiles.get("weekday")
    if weekday is not None:
        return date.fromisoformat(weekday["service_date"])
    return coverage.start_date


@lru_cache(maxsize=16)
def _station_day_departures(version, service_date: date, line_filter: str | None) -> pd.DataFrame:
    active = _active_services(version, service_date)
    departures, _ = _rail_stop_index(version)
    topology = _rail_topology(version)

    df = departures.loc[departures["service_id"].isin(active)].copy()
    if line_filter:
        df = df.loc[df["route_short_name"] == line_filter].copy()
    if df.empty:
        return df

    df["station_id"] = df["stop_id"].map(topology["stop_to_station"])
    df = df.dropna(subset=["station_id"])
    # Exclude terminal arrival rows where the trip ends at this stop.
    terminal_pairs = topology["terminal_trip_stops"]
    is_terminal = [(t, s) in terminal_pairs for t, s in zip(df["trip_id"], df["stop_id"])]
    if any(is_terminal):
        df = df.loc[[not flag for flag in is_terminal]].copy()
    if df.empty:
        return df
    df["direction_id"] = df["direction_id"].astype(str)
    df["pattern_type"] = df["trip_id"].map(lambda t: topology["trip_pattern"].get(t, "standard"))
    return df


def get_station_headways(
    station_id: str,
    service_date: date | None = None,
    *,
    line: str | None = None,
) -> dict:
    """Return full-day headway analytics for one map station."""
    catalog = station_catalog()
    if station_id not in catalog:
        raise KeyError(station_id)

    version = get_feed_version()
    target_date = _resolve_service_date(version, service_date)
    line_filter = line.upper() if line else None
    topology = _rail_topology(version)
    station = catalog[station_id]

    active = _active_services(version, target_date)
    pass_through_trips = len({
        tid
        for sid, service_id, tid in topology["pt_rows"]
        if sid == station_id and service_id in active
    })

    day_df = _station_day_departures(version, target_date, line_filter)
    st_df = day_df.loc[day_df["station_id"] == station_id].copy() if not day_df.empty else day_df

    # Also capture all active lines serving this station regardless of line_filter.
    all_day_df = _station_day_departures(version, target_date, None) if line_filter else st_df
    all_st_df = all_day_df.loc[all_day_df["station_id"] == station_id] if not all_day_df.empty else all_day_df
    active_lines = sorted(all_st_df["route_short_name"].unique().tolist()) if not all_st_df.empty else []

    pass_through_only = st_df.empty and pass_through_trips > 0 and line_filter is None
    status = (
        "pass_through_only" if pass_through_only
        else "active" if not st_df.empty
        else "no_service"
    )

    combined_by_direction = []
    for cluster in _cluster_station_directions(st_df, topology, catalog):
        secs = [int(r.departure_seconds) for r in cluster["rows"]]
        lines_in_dir = sorted({r.route_short_name for r in cluster["rows"]})
        short_turns = sum(1 for r in cluster["rows"] if r.pattern_type == "short_turn")
        extended = sum(1 for r in cluster["rows"] if r.pattern_type == "extended")
        combined_by_direction.append({
            "direction_key": cluster["direction_key"],
            "compass": cluster["compass"],
            "route_type": cluster["route_type"],
            "service_mode": cluster["service_mode"],
            "toward_station_id": cluster["toward_station_id"],
            "toward_station_name": cluster["toward_station_name"],
            "lines": lines_in_dir,
            "short_turn_departures": short_turns,
            "extended_departures": extended,
            "windows": {
                window.key: compute_interval_metrics(secs, window)
                for window in TIME_WINDOWS
            },
            "departures": [
                {
                    "seconds": int(r.departure_seconds),
                    "time": _format_gtfs_time(int(r.departure_seconds)),
                    "line": r.route_short_name,
                    "direction_id": str(r.direction_id),
                    "headsign": _clean_text(r.trip_headsign),
                    "pattern_type": r.pattern_type,
                }
                for r in sorted(cluster["rows"], key=lambda x: int(x.departure_seconds))
            ],
        })

    by_line = []
    if not st_df.empty:
        for (route_name, dir_id), grp in st_df.groupby(["route_short_name", "direction_id"], sort=True):
            secs = sorted(int(v) for v in grp["departure_seconds"].tolist())
            dir_label = topology["route_dir_labels"].get((route_name, str(dir_id)), "Service")
            dest_counts = Counter(_clean_text(v) for v in grp["trip_headsign"].tolist() if _clean_text(v))
            by_line.append({
                "line": route_name,
                "direction_id": str(dir_id),
                "direction_label": dir_label,
                "short_turn_departures": int((grp["pattern_type"] == "short_turn").sum()),
                "extended_departures": int((grp["pattern_type"] == "extended").sum()),
                "headsigns": [
                    {"headsign": hs, "departures": cnt}
                    for hs, cnt in dest_counts.most_common()
                ],
                "windows": {
                    window.key: compute_interval_metrics(secs, window)
                    for window in TIME_WINDOWS
                },
            })

    return {
        "station_id": station.stop_id,
        "station_name": station.name,
        "service_date": target_date.isoformat(),
        "line_filter": line_filter,
        "status": status,
        "pass_through_trips": pass_through_trips,
        "active_lines": active_lines,
        "combined_by_direction": combined_by_direction,
        "by_line": by_line,
    }


def _headline_station_metrics(combined_by_direction: list[dict], window: TimeWindow, status: str) -> dict:
    """Summarize a station's directional metrics into MapLibre-ready fields."""
    if not combined_by_direction:
        return {
            "trips_total": 0,
            "trips_per_hour_best_direction": 0.0 if window.duration_hours is not None else None,
            "median_headway_minutes": None,
            "max_gap_minutes": None,
            "gap_ratio": None,
            "gap_severity": "pass_through" if status == "pass_through_only" else "no_service",
            "has_short_turns": False,
        }

    dir_metrics = [d["windows"][window.key] for d in combined_by_direction]
    trips_total = sum(m["departures"] for m in dir_metrics)
    rates = [m["trips_per_hour"] for m in dir_metrics if m["trips_per_hour"] is not None]
    medians = [m["median_headway_minutes"] for m in dir_metrics if m["median_headway_minutes"] is not None]
    max_gaps = [m["max_gap_minutes"] for m in dir_metrics if m["max_gap_minutes"] is not None]
    ratios = [m["gap_ratio"] for m in dir_metrics if m["gap_ratio"] is not None]

    severity_rank = {
        "pass_through": 0,
        "insufficient_data": 1,
        "none": 2,
        "moderate": 3,
        "high": 4,
        "severe": 5,
        "no_service": 6,
    }
    active_severities = [m["gap_severity"] for m in dir_metrics if m["departures"] > 0]
    worst_severity = (
        max(active_severities, key=lambda s: severity_rank.get(s, 0))
        if active_severities else "no_service"
    )

    return {
        "trips_total": trips_total,
        "trips_per_hour_best_direction": max(rates) if rates else None,
        "median_headway_minutes": min(medians) if medians else None,
        "max_gap_minutes": max(max_gaps) if max_gaps else None,
        "gap_ratio": max(ratios) if ratios else None,
        "gap_severity": worst_severity,
        "has_short_turns": any(d["short_turn_departures"] > 0 for d in combined_by_direction),
    }


@lru_cache(maxsize=24)
def _cached_network_frequency(
    version,
    target_date: date,
    window_key: str,
    line_filter: str | None,
) -> dict:
    """Compute and cache MapLibre-ready GeoJSON station and corridor-segment analytics."""
    window = get_window(window_key)
    catalog = station_catalog()
    topology = _rail_topology(version)
    active = _active_services(version, target_date)

    # 1. Build station GeoJSON features.
    day_df = _station_day_departures(version, target_date, line_filter)
    pt_sets: dict[str, set[str]] = defaultdict(set)
    for sid, service_id, tid in topology["pt_rows"]:
        if service_id in active:
            pt_sets[sid].add(tid)

    grouped_stations = {
        sid: grp for sid, grp in day_df.groupby("station_id", sort=False)
    } if not day_df.empty else {}

    station_features = []
    for sid, station in catalog.items():
        st_df = grouped_stations.get(sid)
        pass_through_trips = len(pt_sets.get(sid, ()))
        has_boardable = st_df is not None and not st_df.empty
        pass_through_only = not has_boardable and pass_through_trips > 0 and line_filter is None
        status = (
            "pass_through_only" if pass_through_only
            else "active" if has_boardable
            else "no_service"
        )

        combined_by_direction = []
        active_lines: list[str] = []
        if has_boardable:
            active_lines = sorted(st_df["route_short_name"].unique().tolist())
            for cluster in _cluster_station_directions(st_df, topology, catalog):
                secs = [int(r.departure_seconds) for r in cluster["rows"]]
                short_turns = sum(1 for r in cluster["rows"] if r.pattern_type == "short_turn")
                combined_by_direction.append({
                    "direction_key": cluster["direction_key"],
                    "compass": cluster["compass"],
                    "route_type": cluster["route_type"],
                    "service_mode": cluster["service_mode"],
                    "toward_station_id": cluster["toward_station_id"],
                    "toward_station_name": cluster["toward_station_name"],
                    "lines": sorted({r.route_short_name for r in cluster["rows"]}),
                    "short_turn_departures": short_turns,
                    "windows": {window.key: compute_interval_metrics(secs, window)},
                })

        headline = _headline_station_metrics(combined_by_direction, window, status)
        station_features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [station.longitude, station.latitude],
            },
            "properties": {
                "station_id": station.stop_id,
                "name": station.name,
                "status": status,
                "pass_through_trips": pass_through_trips,
                "active_lines": active_lines,
                "direction_count": len(combined_by_direction),
                "directions": [
                    {
                        "direction_key": d["direction_key"],
                        "compass": d["compass"],
                        "route_type": d["route_type"],
                        "service_mode": d["service_mode"],
                        "toward_station_name": d["toward_station_name"],
                        "lines": d["lines"],
                        **d["windows"][window.key],
                    }
                    for d in combined_by_direction
                ],
                **headline,
            },
        })

    # 2. Build corridor-segment GeoJSON features from pre-extracted plain Python tuples.
    all_pairs: set[tuple[str, str]] = set()
    window_edges_by_pair: dict[tuple[str, str], list[tuple[str, str, str, int | None]]] = defaultdict(list)
    is_all_day = window.key == "all_day"
    for src, dst, service_id, route_name, dep_sec in topology["edge_rows"]:
        if service_id not in active:
            continue
        if line_filter and route_name != line_filter:
            continue
        pair = (src, dst) if src < dst else (dst, src)
        all_pairs.add(pair)
        if dep_sec is not None:
            if window.contains(dep_sec):
                window_edges_by_pair[pair].append((src, dst, route_name, dep_sec))
        elif is_all_day:
            window_edges_by_pair[pair].append((src, dst, route_name, None))

    # For all_day rate, use the network's active span or each segment's own span.
    segment_features = []
    severity_rank = {"insufficient_data": 1, "none": 2, "moderate": 3, "high": 4, "severe": 5, "no_service": 6}
    for pair in sorted(all_pairs):
        a, b = pair
        rows = window_edges_by_pair.get(pair, [])
        lines_counter: Counter = Counter()
        dir_groups: dict[tuple[str, str], list[int]] = defaultdict(list)
        for src, dst, route_name, dep_sec in rows:
            lines_counter[route_name] += 1
            if dep_sec is not None:
                dir_groups[(src, dst)].append(dep_sec)
        lines_here = sorted(lines_counter)

        # Compute directional metrics strictly per physical edge direction (a->b vs b->a).
        dir_summaries = {}
        dir_rates = []
        dir_medians = []
        dir_max_gaps = []
        dir_ratios = []
        for (src, dst), secs in sorted(dir_groups.items()):
            metrics = compute_interval_metrics(secs, window)
            dir_summaries[f"{src}->{dst}"] = {
                "from_station_id": src,
                "to_station_id": dst,
                "departures": metrics["departures"],
                "trips_per_hour": metrics["trips_per_hour"],
                "median_headway_minutes": metrics["median_headway_minutes"],
                "max_gap_minutes": metrics["max_gap_minutes"],
                "gap_ratio": metrics["gap_ratio"],
                "gap_severity": metrics["gap_severity"],
            }
            if metrics["trips_per_hour"] is not None:
                dir_rates.append(metrics["trips_per_hour"])
            if metrics["median_headway_minutes"] is not None:
                dir_medians.append(metrics["median_headway_minutes"])
            if metrics["max_gap_minutes"] is not None:
                dir_max_gaps.append(metrics["max_gap_minutes"])
            if metrics["gap_ratio"] is not None:
                dir_ratios.append(metrics["gap_ratio"])

        trips_total = len(rows)
        if window.duration_hours is not None:
            trips_per_hour_total = round(trips_total / window.duration_hours, 2)
        elif dir_rates:
            trips_per_hour_total = round(sum(dir_rates), 2)
        else:
            trips_per_hour_total = None

        active_sevs = [d["gap_severity"] for d in dir_summaries.values() if d["departures"] > 0]
        gap_severity = max(active_sevs, key=lambda s: severity_rank.get(s, 0)) if active_sevs else "no_service"

        geom_coords = topology["segment_geometries"].get(pair, [
            [round(catalog[a].longitude, 6), round(catalog[a].latitude, 6)],
            [round(catalog[b].longitude, 6), round(catalog[b].latitude, 6)],
        ])
        segment_features.append({
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": geom_coords,
            },
            "properties": {
                "segment_id": f"{a}__{b}",
                "from_station_id": a,
                "to_station_id": b,
                "from_name": catalog[a].name,
                "to_name": catalog[b].name,
                "lines": lines_here,
                "line_count": len(lines_here),
                "dominant_line": lines_counter.most_common(1)[0][0] if lines_counter else None,
                "trips_total": trips_total,
                "trips_per_hour_total": trips_per_hour_total,
                "trips_per_hour_best_direction": max(dir_rates) if dir_rates else None,
                "median_headway_minutes": min(dir_medians) if dir_medians else None,
                "max_gap_minutes": max(dir_max_gaps) if dir_max_gaps else None,
                "gap_ratio": max(dir_ratios) if dir_ratios else None,
                "gap_severity": gap_severity,
                "by_line": dict(sorted(lines_counter.items())),
                "by_direction": dir_summaries,
            },
        })

    return {
        "service_date": target_date.isoformat(),
        "window": {
            "key": window.key,
            "label": window.label,
            "duration_hours": window.duration_hours,
        },
        "line_filter": line_filter,
        "summary": {
            "station_count": len(station_features),
            "active_stations": sum(1 for f in station_features if f["properties"]["status"] == "active"),
            "pass_through_stations": sum(
                1 for f in station_features if f["properties"]["status"] == "pass_through_only"
            ),
            "no_service_stations": sum(1 for f in station_features if f["properties"]["status"] == "no_service"),
            "segment_count": len(segment_features),
        },
        "stations": {
            "type": "FeatureCollection",
            "features": station_features,
        },
        "segments": {
            "type": "FeatureCollection",
            "features": segment_features,
        },
    }


def get_network_frequency(
    service_date: date | None = None,
    window_key: str = "all_day",
    *,
    line: str | None = None,
) -> dict:
    """Return MapLibre-ready GeoJSON station and corridor-segment analytics."""
    get_window(window_key)
    version = get_feed_version()
    target_date = _resolve_service_date(version, service_date)
    line_filter = line.upper() if line else None
    return _cached_network_frequency(version, target_date, window_key, line_filter)
