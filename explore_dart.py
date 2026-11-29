import csv
import io
import zipfile

# Open the locally downloaded DART schedule
DATA_FILE = "dart_gtfs.zip"

with zipfile.ZipFile(DATA_FILE) as archive:
    with archive.open("routes.txt") as file:
        routes = list(csv.DictReader(io.TextIOWrapper(file)))

# Identify all rail routes
# 0 = Light rail
# 2 = Conventional rail
# 100-117 = Extended railway classifications
railRoutes = [
    route for route in routes
    if route["route_type"] in ("0", "2")
    or (
        route["route_type"].isdigit()
        and 100 <= int(route["route_type"]) <= 117
    )
]

print("\nDART Rail Routes\n")

for route in railRoutes:
    print(
        route["route_short_name"],
        "-",
        route["route_long_name"],
        "| Type:", route["route_type"]
    )

print("\nTotal rail routes:", len(railRoutes))


# Read station and stop information
with zipfile.ZipFile(DATA_FILE) as archive:
    with archive.open("stops.txt") as file:
        stops = list(csv.DictReader(io.TextIOWrapper(file)))

print("\nSample DART Stops\n")

for stop in stops[:10]:
    print(
        stop["stop_name"],
        "| Latitude:", stop["stop_lat"],
        "| Longitude:", stop["stop_lon"]
    )

print("\nTotal stop records:", len(stops))


# Check which route types exist in our dataset
print("\nAll GTFS Route Types\n")

routeTypes = sorted(set(route["route_type"] for route in routes))

for routeType in routeTypes:
    count = sum(
        1 for route in routes
        if route["route_type"] == routeType
    )
    print("Type:", routeType, "| Routes:", count)

# Search for Silver Line by name or known route ID
print("\nSearching for Silver Line\n")

silverRoutes = [
    route for route in routes
    if "SILVER" in (
        route["route_short_name"] + " " + route["route_long_name"]
    ).upper()
    or route["route_id"] == "27392"
]

for route in silverRoutes:
    print(route)

if not silverRoutes:
    print("Silver Line not found in this GTFS file.")


# Connect rail routes to their stations

# Load the trip and stop time datasets
with zipfile.ZipFile(DATA_FILE) as archive:
    with archive.open("trips.txt") as file:
        trips = list(csv.DictReader(io.TextIOWrapper(file)))

    with archive.open("stop_times.txt") as file:
        stopTimes = list(csv.DictReader(io.TextIOWrapper(file)))

# Get the route IDs for our six rail services
railRouteIds = {
    route["route_id"] for route in railRoutes
}

# Identify scheduled trips belonging to rail routes
railTripIds = {
    trip["trip_id"]
    for trip in trips
    if trip["route_id"] in railRouteIds
}

# Identify stops served by those rail trips
railStopIds = {
    stopTime["stop_id"]
    for stopTime in stopTimes
    if stopTime["trip_id"] in railTripIds
}

# Match those IDs to our station records
railStops = [
    stop for stop in stops
    if stop["stop_id"] in railStopIds
]

print("\nRail Stop Records\n")

for stop in sorted(railStops, key=lambda s: s["stop_name"]):
    print(stop["stop_name"])

print("\nTotal rail stop records:", len(railStops))


# Load scheduled trips and stop times
with zipfile.ZipFile(DATA_FILE) as archive:
    with archive.open("trips.txt") as file:
        trips = list(csv.DictReader(io.TextIOWrapper(file)))

    with archive.open("stop_times.txt") as file:
        stopTimes = list(csv.DictReader(io.TextIOWrapper(file)))

# Find trip IDs belonging to our six rail routes
railRouteIds = {
    route["route_id"] for route in railRoutes
}

railTripIds = {
    trip["trip_id"]
    for trip in trips
    if trip["route_id"] in railRouteIds
}

# Find stop IDs associated with those trips
railStopIds = {
    stopTime["stop_id"]
    for stopTime in stopTimes
    if stopTime["trip_id"] in railTripIds
}

# Find matching station/stop records
railStops = [
    stop for stop in stops
    if stop["stop_id"] in railStopIds
]

print("\nRail Stop Records\n")

for stop in sorted(railStops, key=lambda s: s["stop_name"]):
    print(stop["stop_name"])

print("\nTotal rail stop records:", len(railStops))


# Read scheduled trips and stop times
with zipfile.ZipFile(DATA_FILE) as archive:
    with archive.open("trips.txt") as file:
        trips = list(csv.DictReader(io.TextIOWrapper(file)))

    with archive.open("stop_times.txt") as file:
        stopTimes = list(csv.DictReader(io.TextIOWrapper(file)))

# Find trips belonging to rail routes
railRouteIds = {route["route_id"] for route in railRoutes}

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

# Retrieve the matching stop records
railStops = [
    stop for stop in stops
    if stop["stop_id"] in railStopIds
]

print("\nRail Stop Records\n")

for stop in sorted(railStops, key=lambda s: s["stop_name"]):
    print(stop["stop_name"])

print("\nTotal rail stop records:", len(railStops))
