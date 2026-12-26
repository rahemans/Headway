"""Local HTTP interface for Headway's scheduled rail departure engine."""

from datetime import date
import logging
from typing import Annotated, Literal
from zipfile import BadZipFile

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
import pandas as pd
from pydantic import AwareDatetime, BaseModel

from departures import get_upcoming_departures
from gtfs_loader import FeedChangedError, get_feed_version
from headways import get_feed_metadata, get_network_frequency, get_station_headways
from playback import get_network_playback
from service_calendar import FeedDateError
from stations import station_catalog, station_stop_ids


TimeWindowKey = Literal["all_day", "am_peak", "midday", "pm_peak", "evening", "late_night"]


logger = logging.getLogger(__name__)

app = FastAPI(title="Headway API", description="Scheduled DART rail departures and network analytics.")
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["GET"],
)


class Departure(BaseModel):
    route: str | None
    destination: str | None
    departure_time: AwareDatetime
    minutes_until_departure: int


class StationDepartures(BaseModel):
    station_id: str
    station_name: str
    departures: list[Departure]


def _text_or_none(value):
    if pd.isna(value):
        return None
    return str(value).strip() or None


@app.get("/health")
def health() -> dict[str, str]:
    """Check that the API process can serve requests."""
    return {"status": "ok"}


@app.get("/meta", responses={
    503: {"description": "Schedule data is unavailable"},
})
def meta() -> dict:
    """Return feed coverage dates, representative day profiles, lines, and time windows."""
    try:
        return get_feed_metadata()
    except (OSError, BadZipFile, FeedChangedError, KeyError, ValueError):
        logger.exception("Unable to read GTFS metadata")
        raise HTTPException(503, detail={
            "code": "gtfs_unavailable",
            "message": "The GTFS schedule is unavailable.",
        }) from None


@app.get("/network/frequency", responses={
    422: {"description": "Invalid date or window parameter"},
    503: {"description": "Schedule coverage or data is unavailable"},
})
def network_frequency(
    service_date: Annotated[date | None, Query(alias="date")] = None,
    window: TimeWindowKey = "all_day",
    line: Annotated[str | None, Query(min_length=1, max_length=20)] = None,
) -> dict:
    """Return MapLibre-ready GeoJSON stations and corridor segments for a day and window."""
    try:
        return get_network_frequency(service_date=service_date, window_key=window, line=line)
    except FeedDateError as error:
        raise HTTPException(503, detail={
            "code": "gtfs_out_of_coverage",
            "message": str(error),
        }) from None
    except (OSError, BadZipFile, FeedChangedError, KeyError, ValueError):
        logger.exception("Unable to compute network frequency")
        raise HTTPException(503, detail={
            "code": "gtfs_unavailable",
            "message": "The GTFS schedule is unavailable.",
        }) from None


@app.get("/network/playback", responses={
    422: {"description": "Invalid date parameter"},
    503: {"description": "Schedule coverage or data is unavailable"},
})
def network_playback(
    service_date: Annotated[date | None, Query(alias="date")] = None,
) -> dict:
    """Return prepared scheduled trips and GTFS shape polylines for 24h playback."""
    try:
        return get_network_playback(service_date=service_date)
    except FeedDateError as error:
        raise HTTPException(503, detail={
            "code": "gtfs_out_of_coverage",
            "message": str(error),
        }) from None
    except (OSError, BadZipFile, FeedChangedError, KeyError, ValueError):
        logger.exception("Unable to prepare network playback data")
        raise HTTPException(503, detail={
            "code": "gtfs_unavailable",
            "message": "The GTFS schedule is unavailable.",
        }) from None


@app.get("/stations/{station_id}/headways", responses={
    404: {"description": "Unknown map station ID"},
    503: {"description": "Schedule coverage or data is unavailable"},
})
def station_headways(
    station_id: str,
    service_date: Annotated[date | None, Query(alias="date")] = None,
    line: Annotated[str | None, Query(min_length=1, max_length=20)] = None,
) -> dict:
    """Return full-day headway metrics and departure offsets for a map station."""
    try:
        catalog = station_catalog()
    except (OSError, KeyError, ValueError):
        logger.exception("Unable to read map station data")
        raise HTTPException(503, detail={
            "code": "station_data_unavailable",
            "message": "The station catalog is unavailable.",
        }) from None

    if station_id not in catalog:
        raise HTTPException(404, detail={
            "code": "station_not_found",
            "message": "No map station matches that ID.",
        })

    try:
        return get_station_headways(station_id=station_id, service_date=service_date, line=line)
    except FeedDateError as error:
        raise HTTPException(503, detail={
            "code": "gtfs_out_of_coverage",
            "message": str(error),
        }) from None
    except (OSError, BadZipFile, FeedChangedError, KeyError, ValueError):
        logger.exception("Unable to compute station headways")
        raise HTTPException(503, detail={
            "code": "gtfs_unavailable",
            "message": "The GTFS schedule is unavailable.",
        }) from None


@app.get("/stations/{station_id}/departures", responses={
    404: {"description": "Unknown map station ID"},
    503: {"description": "Schedule coverage or data is unavailable"},
})
def station_departures(
    station_id: str,
    limit: Annotated[int, Query(ge=1, le=50)] = 6,
) -> StationDepartures:
    """Return the next scheduled rail departures for a map station."""
    try:
        station = station_catalog().get(station_id)
    except (OSError, KeyError, ValueError):
        logger.exception("Unable to read map station data")
        raise HTTPException(503, detail={
            "code": "station_data_unavailable",
            "message": "The station catalog is unavailable.",
        }) from None

    if station is None:
        raise HTTPException(404, detail={
            "code": "station_not_found",
            "message": "No map station matches that ID.",
        })

    try:
        version = get_feed_version()
        stop_ids = station_stop_ids(version)[station_id]
        upcoming = get_upcoming_departures(stop_ids, limit=limit)
        if get_feed_version() != version:
            raise FeedChangedError("GTFS ZIP changed during the request.")
    except FeedDateError as error:
        raise HTTPException(503, detail={
            "code": "gtfs_out_of_coverage",
            "message": str(error),
        }) from None
    except (OSError, BadZipFile, FeedChangedError, KeyError, ValueError):
        logger.exception("Unable to read the GTFS schedule")
        raise HTTPException(503, detail={
            "code": "gtfs_unavailable",
            "message": "The GTFS schedule is unavailable.",
        }) from None

    return StationDepartures(
        station_id=station.stop_id,
        station_name=station.name,
        departures=[
            Departure(
                route=_text_or_none(row.route_short_name),
                destination=_text_or_none(row.trip_headsign),
                departure_time=row.departure_datetime.to_pydatetime(),
                minutes_until_departure=int(row.minutes_away),
            )
            for row in upcoming.itertuples(index=False)
        ],
    )
