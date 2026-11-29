"""Local HTTP interface for Headway's scheduled rail departure engine."""

import logging
from typing import Annotated
from zipfile import BadZipFile

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
import pandas as pd
from pydantic import AwareDatetime, BaseModel

from departures import get_upcoming_departures
from gtfs_loader import FeedChangedError, get_feed_version
from service_calendar import FeedDateError
from stations import station_catalog, station_stop_ids


logger = logging.getLogger(__name__)

app = FastAPI(title="Headway API", description="Scheduled DART rail departures.")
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
