"""Resolve a public map station to the GTFS stops used for departure lookups."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import json
from math import cos, hypot, radians
from pathlib import Path

from gtfs_loader import open_feed, read_gtfs_table


STATIONS_PATH = Path(__file__).resolve().parent.parent / "frontend/public/rail_stations.geojson"
# Current DART stops have no parent_station column. Bound exact-name matching
# to the station's immediate area, including the 277 m pair at 12th Street.
SAME_NAME_RADIUS_METERS = 300


@dataclass(frozen=True)
class Station:
    stop_id: str
    name: str
    longitude: float
    latitude: float
    parent_id: str


def station_catalog():
    return _read_station_catalog(STATIONS_PATH)


@lru_cache(maxsize=1)
def _read_station_catalog(path):
    with path.open(encoding="utf-8") as file:
        features = json.load(file)["features"]

    stations = {}
    for feature in features:
        props = feature["properties"]
        longitude, latitude = feature["geometry"]["coordinates"]
        station = Station(props["stop_id"], props["name"], longitude, latitude,
                          props.get("parent_station") or "")
        stations[station.stop_id] = station
    return stations


def _name_key(name):
    return " ".join(name.casefold().split())


def _is_nearby(station, stop):
    if not stop["stop_lat"] or not stop["stop_lon"]:
        return False
    # Approximate distance over a few hundred meters in Dallas–Fort Worth.
    north = (float(stop["stop_lat"]) - station.latitude) * 111_320
    east = (float(stop["stop_lon"]) - station.longitude) * 111_320 * cos(radians(station.latitude))
    return hypot(north, east) <= SAME_NAME_RADIUS_METERS


@lru_cache(maxsize=1)
def station_stop_ids(version):
    """Return each public station's deduplicated GTFS stop IDs for this feed."""
    columns = {"stop_id", "stop_name", "stop_lat", "stop_lon", "parent_station"}
    with open_feed(version) as archive:
        stops = read_gtfs_table(archive, "stops.txt", usecols=columns.__contains__)
    stops_by_id = {}
    stops_by_name = defaultdict(list)
    children_by_parent = defaultdict(list)

    for stop in stops.fillna("").to_dict("records"):
        stop_id = stop["stop_id"]
        stops_by_id[stop_id] = stop
        stops_by_name[_name_key(stop.get("stop_name", ""))].append(stop)
        if parent_id := stop.get("parent_station"):
            children_by_parent[parent_id].append(stop_id)

    result = {}
    for station in station_catalog().values():
        primary = stops_by_id.get(station.stop_id)
        parent_id = (primary or {}).get("parent_station") or station.parent_id
        # The map ID may be a boarding stop or the parent station itself.
        family = children_by_parent.get(parent_id or station.stop_id, ())
        stop_ids = [station.stop_id] if primary else []
        if family:
            stop_ids.extend(family)
        else:
            stop_ids.extend(stop["stop_id"] for stop in stops_by_name[_name_key(station.name)]
                            if _is_nearby(station, stop))
        result[station.stop_id] = tuple(dict.fromkeys(stop_ids))
    return result
