from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd

from gtfs_loader import get_feed_version, open_feed, read_gtfs_table
from service_calendar import DALLAS_TIMEZONE, FeedDateError, _active_services, get_feed_coverage


DEPARTURE_COLUMNS = ["stop_id", "trip_id", "route_short_name", "trip_headsign", "departure_time"]


@lru_cache(maxsize=1)
def _rail_trips(version):
    with open_feed(version) as archive:
        routes = read_gtfs_table(archive, "routes.txt")
        trips = read_gtfs_table(archive, "trips.txt")

    rail_routes = routes.loc[routes["route_type"].isin(["0", "1", "2"]),
                             ["route_id", "route_short_name"]]
    merged = trips.merge(rail_routes, on="route_id")
    for optional_col in ("direction_id", "shape_id"):
        if optional_col not in merged:
            merged[optional_col] = ""
    return merged


def get_rail_trips(service_date):
    version = get_feed_version()
    active = _active_services(version, service_date)
    trips = _rail_trips(version)
    return trips.loc[trips["service_id"].isin(active)].reset_index(drop=True).copy()


def gtfs_time_to_seconds(gtfs_time):
    hours, minutes, seconds = map(int, gtfs_time.split(":"))
    return hours * 3600 + minutes * 60 + seconds


@lru_cache(maxsize=1)
def _rail_stop_index(version):
    trips = _rail_trips(version)[
        ["trip_id", "service_id", "route_short_name", "trip_headsign", "direction_id", "shape_id"]
    ]
    columns = {"trip_id", "stop_id", "departure_time", "pickup_type"}
    with open_feed(version) as archive:
        stop_times = read_gtfs_table(archive, "stop_times.txt", usecols=columns.__contains__)

    # Discard bus rows and unboardable stops before joining and parsing times.
    boardable = stop_times["trip_id"].isin(trips["trip_id"]) & stop_times["departure_time"].notna()
    if "pickup_type" in stop_times:
        boardable &= stop_times["pickup_type"] != "1"
    departures = stop_times.loc[boardable, ["stop_id", "trip_id", "departure_time"]].merge(
        trips, on="trip_id"
    )
    # Parse each unique GTFS time string once instead of splitting/casting every row.
    unique_times = departures["departure_time"].dropna().unique()
    time_map = {t: gtfs_time_to_seconds(t) for t in unique_times}
    departures["departure_seconds"] = departures["departure_time"].map(time_map)
    rows_by_stop = departures.groupby("stop_id", sort=False).indices
    return departures, rows_by_stop


def _station_rows(version, stop_ids):
    departures, rows_by_stop = _rail_stop_index(version)
    positions = [
        position
        for stop_id in dict.fromkeys(stop_ids)
        for position in rows_by_stop.get(stop_id, ())
    ]
    # Preserve feed order for departures at the same time, regardless of stop ID order.
    return departures.iloc[sorted(positions)]


def get_station_departures(stop_ids, service_date):
    version = get_feed_version()
    active = _active_services(version, service_date)
    station = _station_rows(version, stop_ids)
    return (station.loc[station["service_id"].isin(active)]
            .sort_values("departure_seconds", kind="stable")
            .loc[:, DEPARTURE_COLUMNS].copy())


def _service_start_utc(service_date):
    # GTFS measures time from local noon minus 12 elapsed hours, including on DST days.
    noon = datetime(service_date.year, service_date.month, service_date.day,
                    12, tzinfo=DALLAS_TIMEZONE)
    return noon.astimezone(timezone.utc) - timedelta(hours=12)


def get_upcoming_departures(stop_ids, limit=6, *, now=None):
    if now is None:
        now = datetime.now(DALLAS_TIMEZONE)
    elif now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime.")

    now_utc = now.astimezone(timezone.utc)
    today = now_utc.astimezone(DALLAS_TIMEZONE).date()
    version = get_feed_version()
    coverage = get_feed_coverage(version)
    coverage.validate(today)
    station = _station_rows(version, stop_ids)

    days = []
    # Yesterday can have times after 24:00. Tomorrow can provide the next early train.
    for offset in (-1, 0, 1):
        service_date = today + timedelta(days=offset)
        if not coverage.includes(service_date):
            continue
        active = _active_services(version, service_date)
        day = station.loc[station["service_id"].isin(active)].copy()
        if day.empty:
            continue

        departure_utc = _service_start_utc(service_date) + pd.to_timedelta(
            day["departure_seconds"], unit="s"
        )
        day["departure_datetime"] = departure_utc.dt.tz_convert(DALLAS_TIMEZONE)
        days.append(day)

    columns = DEPARTURE_COLUMNS + ["departure_datetime", "minutes_away"]
    if not days:
        return pd.DataFrame(columns=columns)

    upcoming = pd.concat(days, ignore_index=True)
    wait = upcoming["departure_datetime"].dt.tz_convert(timezone.utc) - now_utc
    upcoming = upcoming.loc[wait >= timedelta(0)].copy()
    upcoming["minutes_away"] = (wait.loc[upcoming.index].dt.ceil("min")
                                // timedelta(minutes=1)).astype(int)
    return upcoming.sort_values("departure_datetime", kind="stable").head(limit).loc[:, columns]


if __name__ == "__main__":
    stop_ids = ["33598", "34288"]
    now = datetime.now(DALLAS_TIMEZONE)

    print("Station: UT Dallas")
    print("Current time:", now.strftime("%I:%M:%S %p"))
    print("\nUpcoming departures:\n")

    try:
        departures = get_upcoming_departures(stop_ids, now=now)
    except FeedDateError as error:
        raise SystemExit(str(error)) from None

    if departures.empty:
        print("No upcoming departures found.")
    else:
        for _, row in departures.iterrows():
            departure = row["departure_datetime"]
            print(
                f"{row['route_short_name']} | "
                f"{row['trip_headsign']} | "
                f"{departure.strftime('%I:%M %p')} | "
                f"{row['minutes_away']} min"
            )
