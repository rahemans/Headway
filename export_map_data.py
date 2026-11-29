
import csv
import io
import json
import zipfile
from collections import defaultdict

DATA_FILE = "dart_gtfs.zip"
OUTPUT_FILE = "rail_stations.geojson"

RAIL_LINES = {"RED", "BLUE", "GREEN", "ORANGE", "SILVER", "TRE"}


def readTable(archive, filename):
    with archive.open(filename) as file:
        return list(csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig")))


with zipfile.ZipFile(DATA_FILE) as archive:
    routes = readTable(archive, "routes.txt")
    trips = readTable(archive, "trips.txt")
    stopTimes = readTable(archive, "stop_times.txt")
    stops = readTable(archive, "stops.txt")

routeNames = {
    route["route_id"]: route["route_short_name"]
    for route in routes
    if route["route_short_name"].upper() in RAIL_LINES
}

tripRoutes = {
    trip["trip_id"]: routeNames[trip["route_id"]]
    for trip in trips
    if trip["route_id"] in routeNames
}

stopLines = defaultdict(set)

for stopTime in stopTimes:
    line = tripRoutes.get(stopTime["trip_id"])

    if line:
        stopLines[stopTime["stop_id"]].add(line)

features = []

for stop in stops:
    stopId = stop["stop_id"]

    if stopId not in stopLines:
        continue

    if not stop["stop_lat"] or not stop["stop_lon"]:
        continue

    features.append({
        "type": "Feature",
        "properties": {
            "stop_id": stopId,
            "name": stop["stop_name"],
            "lines": sorted(stopLines[stopId]),
            "parent_station": stop.get("parent_station", "")
        },
        "geometry": {
            "type": "Point",
            "coordinates": [
                float(stop["stop_lon"]),
                float(stop["stop_lat"])
            ]
        }
    })

with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
    json.dump({
        "type": "FeatureCollection",
        "features": features
    }, file, indent=2)

print("Exported:", OUTPUT_FILE)
print("Rail stop records:", len(features))
