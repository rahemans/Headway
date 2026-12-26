import csv
from datetime import date
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from httpx import ASGITransport, AsyncClient

from api import app
from playback import get_network_playback


def _write_csv(archive, name, columns, rows):
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(rows)
    archive.writestr(f"{name}.txt", buffer.getvalue())


def _build_playback_feed(feed_path: Path, stations_path: Path):
    stations_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.80, 32.78]},
             "properties": {"stop_id": "A", "name": "Station A"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.79, 32.78]},
             "properties": {"stop_id": "B", "name": "Station B"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.78, 32.78]},
             "properties": {"stop_id": "C", "name": "Station C"}},
        ],
    }), encoding="utf-8")

    with ZipFile(feed_path, "w") as archive:
        _write_csv(archive, "stops", ("stop_id", "stop_name", "stop_lat", "stop_lon"), [
            ("A", "Station A", "32.78", "-96.80"),
            ("B", "Station B", "32.78", "-96.79"),
            ("C", "Station C", "32.78", "-96.78"),
        ])
        _write_csv(archive, "routes", ("route_id", "route_short_name", "route_type"), [
            ("r_red", "RED", "0"),
            ("r_blue", "BLUE", "0"),
        ])
        _write_csv(archive, "shapes", ("shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"), [
            ("sh_abc", "32.78", "-96.80", "1", "0"),
            ("sh_abc", "32.785", "-96.795", "2", "600"),
            ("sh_abc", "32.78", "-96.79", "3", "1200"),
            ("sh_abc", "32.78", "-96.78", "4", "2200"),
        ])
        _write_csv(archive, "trips", ("trip_id", "route_id", "service_id", "direction_id", "trip_headsign", "shape_id"), [
            ("t_std1", "r_red", "wk", "0", "E - RED - C", "sh_abc"),
            ("t_std2", "r_red", "wk", "0", "E - RED - C", "sh_abc"),
            ("t_short", "r_red", "wk", "0", "E - RED - B", "sh_abc"),
            ("t_overnight", "r_red", "wk", "0", "E - RED - C", "sh_abc"),
            ("t_noshape", "r_blue", "wk", "0", "E - BLUE - C", ""),
        ])
        _write_csv(archive, "stop_times", ("trip_id", "stop_id", "stop_sequence", "arrival_time", "departure_time", "pickup_type", "shape_dist_traveled"), [
            # Standard trip with explicit 60s dwell at B.
            ("t_std1", "A", "1", "07:00:00", "07:00:00", "0", "0"),
            ("t_std1", "B", "2", "07:05:00", "07:06:00", "0", "1200"),
            ("t_std1", "C", "3", "07:10:00", "07:10:00", "0", "2200"),
            ("t_std2", "A", "1", "07:20:00", "07:20:00", "0", "0"),
            ("t_std2", "B", "2", "07:25:00", "07:25:00", "0", "1200"),
            ("t_std2", "C", "3", "07:30:00", "07:30:00", "0", "2200"),
            # Short-turn trip ending at B.
            ("t_short", "A", "1", "08:00:00", "08:00:00", "0", "0"),
            ("t_short", "B", "2", "08:05:00", "08:05:00", "0", "1200"),
            # Overnight trip crossing midnight (>24:00:00).
            ("t_overnight", "A", "1", "23:55:00", "23:55:00", "0", "0"),
            ("t_overnight", "B", "2", "24:00:00", "24:00:00", "0", "1200"),
            ("t_overnight", "C", "3", "24:05:00", "24:05:00", "0", "2200"),
            # Trip with missing shape_id should fall back to straight stop polyline.
            ("t_noshape", "A", "1", "10:00:00", "10:00:00", "0", ""),
            ("t_noshape", "C", "2", "10:10:00", "10:10:00", "0", ""),
        ])
        _write_csv(archive, "calendar_dates", ("service_id", "date", "exception_type"), [
            ("wk", "20261221", "1"),
        ])
        _write_csv(archive, "feed_info", ("feed_start_date", "feed_end_date"), [
            ("20261221", "20261222"),
        ])


class PlaybackTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.feed = directory / "dart_gtfs.zip"
        self.stations = directory / "rail_stations.geojson"
        _build_playback_feed(self.feed, self.stations)
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))
        self.enterContext(patch("stations.STATIONS_PATH", self.stations))

    def test_preserves_dwell_overnight_short_turns_and_shape_fallback(self):
        payload = get_network_playback(date(2026, 12, 21))
        self.assertTrue(payload["has_service"])
        self.assertEqual(payload["trip_count"], 5)
        self.assertEqual(payload["time_range"]["start_seconds"], 7 * 3600)
        self.assertEqual(payload["time_range"]["end_seconds"], 24 * 3600 + 300)

        by_id = {t["trip_id"]: t for t in payload["trips"]}
        # Explicit 60s dwell preserved at stop B.
        self.assertEqual(by_id["t_std1"]["stops"][1], [7 * 3600 + 300, 7 * 3600 + 360, 1200.0])
        # Short-turn flagged accurately.
        self.assertEqual(by_id["t_short"]["pattern_type"], "short_turn")
        # Overnight trip preserves >24:00 seconds.
        self.assertEqual(by_id["t_overnight"]["end_seconds"], 24 * 3600 + 300)
        # Missing shape falls back to stop-coordinate polyline.
        fb_shape_id = by_id["t_noshape"]["shape_id"]
        self.assertTrue(fb_shape_id.startswith("fallback_"))
        self.assertEqual(len(payload["shapes"][fb_shape_id]["coords"]), 2)
        # Period departure counts populated from boardable non-terminal stops.
        self.assertGreater(payload["period_departures"]["am_peak"], 0)
        self.assertGreater(payload["period_departures"]["late_night"], 0)

    def test_no_service_date_returns_empty_payload(self):
        payload = get_network_playback(date(2026, 12, 22))
        self.assertFalse(payload["has_service"])
        self.assertEqual(payload["trip_count"], 0)
        self.assertEqual(payload["trips"], [])
        self.assertEqual(payload["shapes"], {})


class PlaybackApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.feed = directory / "dart_gtfs.zip"
        self.stations = directory / "rail_stations.geojson"
        _build_playback_feed(self.feed, self.stations)
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))
        self.enterContext(patch("stations.STATIONS_PATH", self.stations))

    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        )

    async def test_playback_endpoint_and_errors(self):
        ok = await self.client.get("/network/playback", params={"date": "2026-12-21"})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.json()["trip_count"], 5)

        empty = await self.client.get("/network/playback", params={"date": "2026-12-22"})
        self.assertEqual(empty.status_code, 200)
        self.assertFalse(empty.json()["has_service"])

        bad = await self.client.get("/network/playback", params={"date": "not-a-date"})
        self.assertEqual(bad.status_code, 422)

        oob = await self.client.get("/network/playback", params={"date": "2027-02-01"})
        self.assertEqual(oob.status_code, 503)
        self.assertEqual(oob.json()["detail"]["code"], "gtfs_out_of_coverage")


if __name__ == "__main__":
    unittest.main()
