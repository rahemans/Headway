# Scheduled rail departures

Run these commands from the repository root with your Python virtual environment activated.

## Start the API

Keep `dart_gtfs.zip` in the repository root. Install the backend dependencies and start Uvicorn:

```sh
python -m pip install -r backend/requirements.txt
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

Open `http://127.0.0.1:8000/docs` for the interactive API reference or try:

```sh
curl http://127.0.0.1:8000/health
curl 'http://127.0.0.1:8000/stations/33598/departures?limit=3'
```

| Endpoint or result | Meaning |
| --- | --- |
| `GET /health` | Returns `{"status":"ok"}` when the API process is running, independent of feed availability. |
| `GET /stations/{station_id}/departures` | Takes the `properties.stop_id` from a station on the map. The optional `limit` defaults to 6 and accepts 1–50. |
| `200` | Returns `station_id`, `station_name`, and a `departures` array. Each departure has `route`, `destination`, `departure_time` (ISO 8601 with a Dallas UTC offset), and `minutes_until_departure`. Missing route labels or headsigns are `null`. An empty array means there are no upcoming rail departures in the lookup window. |
| `404` | The station ID is absent from the public rail station catalog. |
| `422` | The requested limit is invalid. |
| `503` | The schedule is outside its coverage dates, or the station catalog or GTFS feed could not be used. The response includes `detail.code` and `detail.message`. |

`api.py` validates requests, calls the existing departure engine, and formats the result as JSON. `stations.py` reads the map's existing `frontend/public/rail_stations.geojson` and resolves stop IDs using the feed's parent-station links. Where those links are missing, it groups stops whose normalized names match within 300 meters. The engine applies the rail and boarding filters. Station-to-stop maps refresh when the ZIP changes. Restart the API if you replace the map's station catalog.

CORS allows the default Vite development origins `http://localhost:5173` and `http://127.0.0.1:5173`.

## Run checks and the departure script

```sh
python backend/departures.py
python -m unittest discover -s backend -v
python backend/benchmark_departures.py
```

## How lookups work

- `gtfs_loader.py` identifies the ZIP by its path and file metadata. Changing or replacing the ZIP changes the cache key. Raw tables returned by `load_gtfs_table()` are copies.
- `service_calendar.py` applies weekly schedules and dated additions and removals. It caches active service IDs as immutable sets. Coverage dates come from `feed_info.txt` when present, with missing bounds inferred from regular service and added exception dates. Requests outside the inclusive range raise `FeedDateError`. Upcoming lookups validate the current Dallas date and skip adjacent dates outside coverage.
- `departures.py` joins rail routes and trips once and parses only the stop-time columns used by the lookup. A dictionary maps each stop ID to its rows in the rail departure table. An upcoming request selects the station's rows once, then filters those rows by active service for each date.
- `get_upcoming_departures(..., now=...)` accepts a timezone-aware reference time for tests or replay. GTFS times use local noon minus 12 elapsed hours as their origin. The code compares actual instants in UTC, presents them in Dallas time, and rounds nonnegative waits up to whole minutes.

The caches live in memory for the current process. Use an atomic file replacement when updating `dart_gtfs.zip`. A request already using an old feed may finish with that version or report that the file changed mid-read. New requests use the replacement automatically.

## Benchmark

The harness fixes the reference clock at noon in Dallas on Saturday, November 28, 2026, with a 15-second offset. It uses the two UT Dallas stop IDs and the default six-departure limit. It takes the median of the first request in five fresh Python processes and of five subsequent requests per process. Measurements exclude Python startup and module imports. The ZIP can already be in the operating system's file cache.

Use the same ZIP and environment for comparisons. If you have the original three modules in a separate `backend/` directory with the ZIP beside that directory, pass `--backend-dir /path/to/baseline/backend`. The harness prints the Saturday schedule count and a checksum of the returned upcoming departures so you can also compare results.

These are scheduled departures. The lookup checks yesterday, today, and tomorrow in Dallas and uses one local GTFS feed at a time.
