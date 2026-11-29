
import csv
import io
import zipfile

DATA_FILE = "dart_gtfs.zip"
OUTPUT_FILE = "rail_stops.csv"

# Load the required GTFS tables
with zipfile.ZipFile(DATA_FILE) as archive:
    def readTable(filename):
        with archive.open(filename) as file:
            return list(csv.DictReader(io.TextIOWrapper(file)))

    routes = readTable("routes.txt")
    trips = readTable("trips.txt")
    stopTimes = readTable("stop_times.txt")
    stops = readTable("stops.txt")

# Identify all rail routes
railRouteIds = {
    route["route_id"]
    for route in routes
    if route["route_type"] in ("0", "2")
}

# Identify trips belonging to rail routes
railTripIds = {
    trip["trip_id"]
    for trip in trips
    if trip["route_id"] in railRouteIds
}

# Find stops served by those trips
railStopIds = {
    stopTime["stop_id"]
    for stopTime in stopTimes
    if stopTime["trip_id"] in railTripIds
}

# Export stop locations
with open(OUTPUT_FILE, "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)

    writer.writerow([
        "stop_id",
        "stop_name",
        "latitude",
        "longitude",
        "location_type",
        "parent_station"
    ])

    for stop in stops:
        if stop["stop_id"] in railStopIds:
            writer.writerow([
                stop["stop_id"],
                stop["stop_name"],
                stop["stop_lat"],
                stop["stop_lon"],
                stop.get("location_type", ""),
                stop.get("parent_station", "")
            ])

print("Rail stop data exported to:", OUTPUT_FILE)
print("Total rail stop records:", len(railStopIds))
