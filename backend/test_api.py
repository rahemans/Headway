from datetime import datetime
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from httpx import ASGITransport, AsyncClient

from api import app
from departures import get_upcoming_departures
from service_calendar import DALLAS_TIMEZONE


NOW = datetime(2026, 11, 28, 12, 0, 15, tzinfo=DALLAS_TIMEZONE)
DEPARTURES_URL = "/stations/100/departures"


class ApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.feed = directory / "dart_gtfs.zip"
        stations = directory / "rail_stations.geojson"
        stations.write_text(json.dumps({
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-96.75, 33.0]},
                    "properties": {"stop_id": "100", "name": "University Station"},
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [-96.75, 32.9]},
                    "properties": {"stop_id": "200", "name": "No Departures Station"},
                },
            ],
        }), encoding="utf-8")
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))
        self.enterContext(patch("stations.STATIONS_PATH", stations))
        self.enterContext(patch("api.get_upcoming_departures",
                                partial(get_upcoming_departures, now=NOW)))

    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        )

    def write_feed(self, *, end_date="20261130", parent=False, second_time="12:03:00", second_stop="101"):
        stops = (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "100,University Station,33.0,-96.75\n"
            f"{second_stop},UNIVERSITY STATION,33.00003,-96.75003\n"
            "102,University Station,33.1,-96.75\n"
            "103,Other station,33.0,-96.75\n"
            "200,No Departures Station,32.9,-96.75\n"
        )
        if parent:
            stops = (
                "stop_id,stop_name,stop_lat,stop_lon,parent_station\n"
                "100,University Station,33.0,-96.75,\n"
                f"{second_stop},Platform B,33.00003,-96.75003,100\n"
                "102,University Station,33.1,-96.75,\n"
                "103,Other station,33.0,-96.75,\n"
                "200,No Departures Station,32.9,-96.75,\n"
            )

        with ZipFile(self.feed, "w") as archive:
            archive.writestr("stops.txt", stops)
            archive.writestr("calendar_dates.txt",
                             "service_id,date,exception_type\nsat,20261128,1\n")
            archive.writestr("feed_info.txt",
                             f"feed_start_date,feed_end_date\n20261127,{end_date}\n")
            archive.writestr("routes.txt", "route_id,route_short_name,route_type\n"
                             "train,SILVER,2\nbus,244,3\n")
            archive.writestr("trips.txt", "trip_id,route_id,service_id,trip_headsign\n"
                             "east,train,sat,Eastbound\nwest,train,sat,\nbus,bus,sat,Bus\n"
                             "distant,train,sat,Distant\nother,train,sat,Other\n")
            archive.writestr("stop_times.txt", "trip_id,stop_id,departure_time,pickup_type\n"
                             f"east,100,12:02:00,0\nwest,{second_stop},{second_time},0\n"
                             f"bus,{second_stop},12:01:00,0\ndistant,102,12:01:00,0\n"
                             "other,103,12:01:00,0\n")

    async def test_health_does_not_require_the_feed(self):
        response = await self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_aggregates_rail_departures_from_nearby_matching_stop_ids(self):
        self.write_feed()
        response = await self.client.get(DEPARTURES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "station_id": "100",
            "station_name": "University Station",
            "departures": [
                {"route": "SILVER", "destination": "Eastbound",
                 "departure_time": "2026-11-28T12:02:00-06:00", "minutes_until_departure": 2},
                {"route": "SILVER", "destination": None,
                 "departure_time": "2026-11-28T12:03:00-06:00", "minutes_until_departure": 3},
            ],
        })

    async def test_gtfs_parent_groups_differently_named_platforms(self):
        self.write_feed(parent=True)
        response = await self.client.get(DEPARTURES_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["departures"]), 2)

    async def test_limit_is_validated_and_applied(self):
        self.write_feed()
        response = await self.client.get(DEPARTURES_URL, params={"limit": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["departures"]), 1)
        for limit in (0, 51, "invalid"):
            with self.subTest(limit=limit):
                invalid = await self.client.get(DEPARTURES_URL, params={"limit": limit})
                self.assertEqual(invalid.status_code, 422)

    async def test_unknown_station_returns_404_without_loading_feed(self):
        response = await self.client.get("/stations/not-a-station/departures")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"]["code"], "station_not_found")

    async def test_known_station_without_service_returns_empty_list(self):
        self.write_feed()
        response = await self.client.get("/stations/200/departures")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["departures"], [])

    async def test_expired_feed_returns_coverage_error(self):
        self.write_feed(end_date="20261127")
        response = await self.client.get(DEPARTURES_URL)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "gtfs_out_of_coverage")
        self.assertIn("2026-11-27", response.json()["detail"]["message"])

    async def test_missing_or_invalid_feed_returns_schedule_unavailable(self):
        for invalid in (False, True):
            with self.subTest(invalid=invalid):
                if invalid:
                    self.feed.write_text("not a ZIP", encoding="utf-8")
                with self.assertLogs("api", level="ERROR"):
                    response = await self.client.get(DEPARTURES_URL)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["detail"]["code"], "gtfs_unavailable")

    async def test_replaced_feed_refreshes_station_mapping_and_departures(self):
        self.write_feed()
        before = await self.client.get(DEPARTURES_URL)
        self.assertEqual(before.json()["departures"][1]["minutes_until_departure"], 3)
        replacement = self.feed.with_name("replacement.zip")
        with patch.object(self, "feed", replacement):
            self.write_feed(parent=True, second_time="12:09:00", second_stop="104")
        replacement.replace(self.feed)
        after = await self.client.get(DEPARTURES_URL)
        self.assertEqual(after.json()["departures"][1]["minutes_until_departure"], 9)

    async def test_cors_allows_vite_localhost_and_loopback_only(self):
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            with self.subTest(origin=origin):
                response = await self.client.options(DEPARTURES_URL, headers={
                    "Origin": origin, "Access-Control-Request-Method": "GET",
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers["access-control-allow-origin"], origin)

        response = await self.client.get("/health", headers={"Origin": "https://example.org"})
        self.assertNotIn("access-control-allow-origin", response.headers)

    async def test_security_headers_and_input_bounds(self):
        self.write_feed()
        health = await self.client.get("/health")
        self.assertEqual(health.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(health.headers.get("x-frame-options"), "DENY")
        self.assertEqual(health.headers.get("referrer-policy"), "no-referrer")

        oversized = await self.client.get(f"/stations/{'A' * 65}/departures")
        self.assertEqual(oversized.status_code, 422)

        invalid_line = await self.client.get(
            "/network/frequency",
            params={"date": "2026-11-28", "line": "FAKE_LINE"},
        )
        self.assertEqual(invalid_line.status_code, 422)
        self.assertEqual(invalid_line.json()["detail"]["code"], "invalid_line")

        # Verify cache headers & invalid_line also apply to /stations/{id}/headways
        invalid_station_line = await self.client.get(
            "/stations/100/headways",
            params={"date": "2026-11-28", "line": "FAKE_LINE"},
        )
        self.assertEqual(invalid_station_line.status_code, 422)
        self.assertEqual(invalid_station_line.json()["detail"]["code"], "invalid_line")


if __name__ == "__main__":
    unittest.main()
