"""Prepare compact scheduled rail trip & shape geometry payloads for 24h playback."""

from collections import defaultdict
from datetime import date
from functools import lru_cache
from math import cos, hypot, radians

import pandas as pd

from departures import _rail_trips, gtfs_time_to_seconds
from gtfs_loader import get_feed_version, open_feed, read_gtfs_table
from headways import TIME_WINDOWS, _rail_topology, _resolve_service_date
from service_calendar import _active_services


def _dist_meters(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    cos_lat = cos(radians((lat1 + lat2) / 2.0))
    return hypot((lon2 - lon1) * 111_320.0 * cos_lat, (lat2 - lat1) * 111_320.0)


def _clean_text(value) -> str | None:
    if pd.isna(value):
        return None
    text = str(value).strip()
    return text or None


@lru_cache(maxsize=1)
def _playback_static_data(version):
    """Cache raw rail shapes, stop coords, and stop_times for playback slicing."""
    trips = _rail_trips(version)
    rail_trip_ids = set(trips["trip_id"].tolist())
    needed_shapes = {str(s) for s in trips["shape_id"].dropna().unique() if str(s)}
    topology = _rail_topology(version)

    st_cols = {"trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time", "shape_dist_traveled", "pickup_type"}
    sh_cols = {"shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"}
    stop_cols = {"stop_id", "stop_lat", "stop_lon"}

    with open_feed(version) as archive:
        stop_times = read_gtfs_table(archive, "stop_times.txt", usecols=st_cols.__contains__)
        stops = read_gtfs_table(archive, "stops.txt", usecols=stop_cols.__contains__)
        shapes_df = (
            read_gtfs_table(archive, "shapes.txt", usecols=sh_cols.__contains__)
            if "shapes.txt" in archive.namelist()
            else pd.DataFrame(columns=list(sh_cols))
        )

    stop_coords = {}
    for row in stops.dropna(subset=["stop_lat", "stop_lon"]).itertuples(index=False):
        try:
            stop_coords[str(row.stop_id)] = (float(row.stop_lon), float(row.stop_lat))
        except ValueError:
            continue

    # Parse rail stop_times once.
    rst = stop_times.loc[stop_times["trip_id"].isin(rail_trip_ids)].copy()
    rst["stop_sequence"] = rst["stop_sequence"].astype(int)
    rst = rst.sort_values(["trip_id", "stop_sequence"])

    # Parse rail shapes with cumulative distance fallback if shape_dist_traveled is missing.
    shapes_map: dict[str, dict] = {}
    if not shapes_df.empty and needed_shapes:
        rsh = shapes_df.loc[shapes_df["shape_id"].isin(needed_shapes)].copy()
        if not rsh.empty:
            rsh["shape_pt_sequence"] = rsh["shape_pt_sequence"].astype(int)
            rsh["shape_pt_lon"] = rsh["shape_pt_lon"].astype(float)
            rsh["shape_pt_lat"] = rsh["shape_pt_lat"].astype(float)
            has_dist = "shape_dist_traveled" in rsh and rsh["shape_dist_traveled"].notna().all()
            if has_dist:
                try:
                    rsh["dist_val"] = rsh["shape_dist_traveled"].astype(float)
                except ValueError:
                    has_dist = False
            rsh = rsh.sort_values(["shape_id", "shape_pt_sequence"])

            for shape_id, grp in rsh.groupby("shape_id", sort=False):
                lons = grp["shape_pt_lon"].tolist()
                lats = grp["shape_pt_lat"].tolist()
                if len(lons) < 2:
                    continue
                if has_dist:
                    raw_dists = grp["dist_val"].tolist()
                    # Verify non-decreasing valid distances; otherwise compute cumulative meters.
                    monotonic = all(raw_dists[i] >= raw_dists[i - 1] for i in range(1, len(raw_dists)))
                    use_gtfs_dist = monotonic and raw_dists[-1] > raw_dists[0]
                else:
                    use_gtfs_dist = False

                if use_gtfs_dist:
                    dists_raw = raw_dists
                else:
                    dists_raw = [0.0]
                    for i in range(1, len(lons)):
                        dists_raw.append(
                            dists_raw[-1] + _dist_meters(lons[i - 1], lats[i - 1], lons[i], lats[i])
                        )

                # Deduplicate zero-length consecutive shape points and keep rounded compact arrays.
                coords = [[round(lons[0], 5), round(lats[0], 5)]]
                dists = [round(dists_raw[0], 1)]
                for i in range(1, len(lons)):
                    if dists_raw[i] > dists_raw[i - 1] or i == len(lons) - 1:
                        coords.append([round(lons[i], 5), round(lats[i], 5)])
                        dists.append(round(dists_raw[i], 1))

                if len(coords) >= 2 and dists[-1] > dists[0]:
                    shapes_map[str(shape_id)] = {
                        "coords": coords,
                        "dists": dists,
                        "uses_gtfs_dist": use_gtfs_dist,
                    }

    return {
        "stop_times": rst,
        "stop_coords": stop_coords,
        "shapes": shapes_map,
        "trip_pattern": topology["trip_pattern"],
        "terminal_trip_stops": topology["terminal_trip_stops"],
    }


def _fallback_shape_from_stops(stop_ids: list[str], stop_coords: dict[str, tuple[float, float]]):
    coords = []
    dists = []
    for sid in stop_ids:
        pt = stop_coords.get(sid)
        if pt is None:
            return None
        if not coords:
            coords.append([round(pt[0], 5), round(pt[1], 5)])
            dists.append(0.0)
        else:
            prev = coords[-1]
            step = _dist_meters(prev[0], prev[1], pt[0], pt[1])
            coords.append([round(pt[0], 5), round(pt[1], 5)])
            dists.append(round(dists[-1] + step, 1))
    if len(coords) < 2 or dists[-1] <= dists[0]:
        return None
    return {"coords": coords, "dists": dists}


def _closest_shape_distance(lon: float, lat: float, shape_obj: dict, min_idx: int = 0) -> tuple[float, int]:
    coords = shape_obj["coords"]
    dists = shape_obj["dists"]
    best_d = float("inf")
    best_i = min_idx
    for i in range(min_idx, len(coords)):
        d = _dist_meters(lon, lat, coords[i][0], coords[i][1])
        if d < best_d:
            best_d = d
            best_i = i
    return dists[best_i], best_i


@lru_cache(maxsize=8)
def _build_playback_payload(version, target_date: date) -> dict:
    active = _active_services(version, target_date)
    trips = _rail_trips(version)
    day_trips = trips.loc[trips["service_id"].isin(active)].copy()

    if day_trips.empty:
        return {
            "service_date": target_date.isoformat(),
            "has_service": False,
            "time_range": {"start_seconds": 4 * 3600, "end_seconds": 26 * 3600},
            "trip_count": 0,
            "period_departures": {w.key: 0 for w in TIME_WINDOWS},
            "shapes": {},
            "trips": [],
        }

    static = _playback_static_data(version)
    rst = static["stop_times"]
    stop_coords = static["stop_coords"]
    all_shapes = static["shapes"]
    trip_pattern = static["trip_pattern"]
    terminal_pairs = static["terminal_trip_stops"]

    trip_ids = set(day_trips["trip_id"].tolist())
    day_st = rst.loc[rst["trip_id"].isin(trip_ids)]
    st_by_trip = defaultdict(list)
    for row in day_st.itertuples(index=False):
        st_by_trip[row.trip_id].append(row)

    used_shapes: dict[str, dict] = {}
    out_trips = []
    min_sec = None
    max_sec = None
    period_departures = {w.key: 0 for w in TIME_WINDOWS}

    for trip in day_trips.itertuples(index=False):
        rows = st_by_trip.get(trip.trip_id)
        if not rows or len(rows) < 2:
            continue

        # Resolve shape (prefer GTFS shape; fall back cleanly to straight stop polyline).
        raw_shape_id = str(trip.shape_id) if pd.notna(trip.shape_id) and str(trip.shape_id) else ""
        shape_obj = all_shapes.get(raw_shape_id)
        uses_gtfs_dist = bool(shape_obj and shape_obj.get("uses_gtfs_dist"))
        shape_key = raw_shape_id

        stop_ids = [str(r.stop_id) for r in rows]
        if shape_obj is None:
            fb = _fallback_shape_from_stops(stop_ids, stop_coords)
            if fb is None:
                continue
            shape_key = f"fallback_{trip.trip_id}"
            shape_obj = fb
            uses_gtfs_dist = False

        stops_out = []
        valid = True
        has_stop_dist = uses_gtfs_dist and all(
            pd.notna(r.shape_dist_traveled) and str(r.shape_dist_traveled).strip() for r in rows
        )
        prev_idx = 0
        prev_arr = -1
        prev_dist = -1.0

        for r in rows:
            arr_raw = _clean_text(r.arrival_time)
            dep_raw = _clean_text(r.departure_time)
            if not arr_raw and not dep_raw:
                valid = False
                break
            arr_s = gtfs_time_to_seconds(arr_raw or dep_raw)
            dep_s = gtfs_time_to_seconds(dep_raw or arr_raw)
            if dep_s < arr_s:
                dep_s = arr_s
            if arr_s < prev_arr:
                arr_s = prev_arr
            if dep_s < arr_s:
                dep_s = arr_s

            if has_stop_dist:
                dist = float(r.shape_dist_traveled)
            elif shape_key.startswith("fallback_"):
                dist = shape_obj["dists"][len(stops_out)] if len(stops_out) < len(shape_obj["dists"]) else shape_obj["dists"][-1]
            else:
                pt = stop_coords.get(str(r.stop_id))
                if pt is None:
                    valid = False
                    break
                dist, prev_idx = _closest_shape_distance(pt[0], pt[1], shape_obj, prev_idx)

            if dist < prev_dist:
                dist = prev_dist
            prev_arr = dep_s
            prev_dist = dist
            stops_out.append([arr_s, dep_s, round(dist, 1)])

            # Count boardable non-terminal departures per period for the activity HUD.
            pickup = _clean_text(getattr(r, "pickup_type", None))
            if pickup != "1" and (trip.trip_id, str(r.stop_id)) not in terminal_pairs:
                for w in TIME_WINDOWS:
                    if w.contains(dep_s):
                        period_departures[w.key] += 1

        if not valid or len(stops_out) < 2 or stops_out[-1][2] <= stops_out[0][2]:
            continue

        start_s = stops_out[0][0]
        end_s = stops_out[-1][1]
        if end_s <= start_s:
            continue

        min_sec = start_s if min_sec is None else min(min_sec, start_s)
        max_sec = end_s if max_sec is None else max(max_sec, end_s)

        if shape_key not in used_shapes:
            used_shapes[shape_key] = {
                "coords": shape_obj["coords"],
                "dists": shape_obj["dists"],
            }

        out_trips.append({
            "trip_id": str(trip.trip_id),
            "line": str(trip.route_short_name),
            "direction_id": str(trip.direction_id),
            "headsign": _clean_text(trip.trip_headsign),
            "shape_id": shape_key,
            "pattern_type": trip_pattern.get(trip.trip_id, "standard"),
            "start_seconds": start_s,
            "end_seconds": end_s,
            "stops": stops_out,
        })

    out_trips.sort(key=lambda t: (t["start_seconds"], t["line"], t["trip_id"]))
    return {
        "service_date": target_date.isoformat(),
        "has_service": bool(out_trips),
        "time_range": {
            "start_seconds": min_sec if min_sec is not None else 4 * 3600,
            "end_seconds": max_sec if max_sec is not None else 26 * 3600,
        },
        "trip_count": len(out_trips),
        "period_departures": period_departures,
        "shapes": used_shapes,
        "trips": out_trips,
    }


def get_network_playback(service_date: date | None = None) -> dict:
    """Return compact prepared schedule & shape geometry for client-side playback."""
    version = get_feed_version()
    target_date = _resolve_service_date(version, service_date)
    return _build_playback_payload(version, target_date)
