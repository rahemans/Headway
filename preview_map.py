
import csv
import folium

DATA_FILE = "rail_stops.csv"
OUTPUT_FILE = "rail_preview.html"

# Read exported rail stop coordinates
with open(DATA_FILE, newline="", encoding="utf-8") as file:
    stops = list(csv.DictReader(file))

# Center the map around Dallas
railMap = folium.Map(
    location=[32.85, -96.80],
    zoom_start=10,
    tiles=None
)

# Add a marker for each rail stop record
for stop in stops:
    folium.CircleMarker(
        location=[
            float(stop["latitude"]),
            float(stop["longitude"])
        ],
        radius=4,
        color="#2563eb",
        fill=True,
        fill_opacity=0.8,
        popup=stop["stop_name"]
    ).add_to(railMap)

# Save the interactive map
railMap.save(OUTPUT_FILE)

print("Map created:", OUTPUT_FILE)
print("Stop markers:", len(stops))
