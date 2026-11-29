
import csv
import io
import json
import zipfile
from collections import defaultdict

DATA_FILE = "dart_gtfs.zip"
OUTPUT_FILE = "rail_routes.geojson"

RAIL_LINES = {"RED", "BLUE", "GREEN", "ORANGE", "SILVER", "TRE"}


def readTable(archive, filename):
    with archive.open(filename) as file:
        return list(csv.DictReader(io.TextIOWrapper(file, encoding="utf-8-sig")))


with zipfile.ZipFile(DATA_FILE) as archive:
    routes = readTable(archive, "routes.txt")
    trips = readTable(archive, "trips.txt")
    shapes = readTable(archive, "shapes.txt")

# Match route IDs to their line names and colors
railRoutes = {
    route["route_id"]: route
    for route in routes
    if route["route_short_name"].upper() in RAIL_LINES
}

# Connect routes to their geographic shapes
routeShapes = set()

for trip in trips:
    if trip["route_id"] in railRoutes and trip.get("shape_id"):
        routeShapes.add((trip["route_id"], trip["shape_id"]))

neededShapes = {shapeId for _, shapeId in routeShapes}

# Group geographic points by shape ID
shapePoints = defaultdict(list)

for point in shapes:
    shapeId = point["shape_id"]

    if shapeId in neededShapes:
        shapePoints[shapeId].append((
            int(point["shape_pt_sequence"]),
            [
                float(point["shape_pt_lon"]),
                float(point["shape_pt_lat"])
            ]
        ))

# Create GeoJSON line features
features = []

for routeId, shapeId in sorted(routeShapes):
    route = railRoutes[routeId]
    points = sorted(shapePoints[shapeId])

    if len(points) < 2:
        continue

    features.append({
        "type": "Feature",
        "properties": {
            "line": route["route_short_name"],
            "route_id": routeId,
            "shape_id": shapeId,
            "color": "#" + route.get("route_color", "64748B")
        },
        "geometry": {
            "type": "LineString",
            "coordinates": [coordinates for _, coordinates in points]
        }
    })

geojson = {
    "type": "FeatureCollection",
    "features": features
}

with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
    json.dump(geojson, file)

print("Exported:", OUTPUT_FILE)
print("Rail routes:", len(railRoutes))
print("Geographic path features:", len(features))

for route in railRoutes.values():
    print(" -", route["route_short_name"])
