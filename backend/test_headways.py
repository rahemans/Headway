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
from headways import (
    WINDOWS_BY_KEY,
    compute_interval_metrics,
    get_feed_metadata,
    get_network_frequency,
    get_station_headways,
)


def _write_csv(archive, name, columns, rows):
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(rows)
    archive.writestr(f"{name}.txt", buffer.getvalue())


def _build_synthetic_feed(feed_path: Path, stations_path: Path):
    """Create a minimal 4-station synthetic rail network testing core edge cases:

    - A -> B -> C -> D (west-to-east corridor)
    - B is a pass-through-only station (pickup_type=1, drop_off_type=1)
    - RED runs both ways (dir=0 eastbound, dir=1 westbound)
    - GREEN runs both ways with OPPOSITE direction_id (dir=1 eastbound, dir=0 westbound)
    - ORANGE has a modal 3-stop pattern (A-B-C) plus 1 extended trip (A-B-C-D) and 1 short-turn (A-B)
    - Includes overnight departure at 24:30:00 and a Fri holiday matching Sunday service
    """
    stations_path.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.80, 32.78]},
             "properties": {"stop_id": "A", "name": "West Station"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.79, 32.78]},
             "properties": {"stop_id": "B", "name": "Pass Through Station"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.78, 32.78]},
             "properties": {"stop_id": "C", "name": "Trunk Station"}},
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.77, 32.78]},
             "properties": {"stop_id": "D", "name": "East Station"}},
        ],
    }), encoding="utf-8")

    stops = [
        ("A", "West Station", "32.78", "-96.80"),
        ("B", "Pass Through Station", "32.78", "-96.79"),
        ("C", "Trunk Station", "32.78", "-96.78"),
        ("D", "East Station", "32.78", "-96.77"),
    ]
    routes = [
        ("r_red", "RED", "0"),
        ("r_green", "GREEN", "0"),
        ("r_orange", "ORANGE", "0"),
    ]
    shapes = [
        ("sh_east", "32.78", "-96.80", "1"),
        ("sh_east", "32.782", "-96.795", "2"),
        ("sh_east", "32.78", "-96.79", "3"),
        ("sh_east", "32.781", "-96.785", "4"),
        ("sh_east", "32.78", "-96.78", "5"),
        ("sh_east", "32.78", "-96.77", "6"),
    ]

    trips = []
    stop_times = []

    def add_trip(tid, route, svc, dir_id, headsign, stop_list, start_sec, step_sec=300):
        trips.append((tid, route, svc, dir_id, headsign, "sh_east"))
        for idx, stop_id in enumerate(stop_list):
            t_sec = start_sec + idx * step_sec
            h, rem = divmod(t_sec, 3600)
            m, s = divmod(rem, 60)
            t_str = f"{h:02d}:{m:02d}:{s:02d}"
            pickup = "1" if stop_id == "B" else "0"
            dropoff = "1" if stop_id == "B" else "0"
            stop_times.append((tid, stop_id, str(idx + 1), t_str, pickup, dropoff))

    # Weekday: RED eastbound (dir=0) every 10 min in AM peak (06:00..06:40), plus 24:30 overnight.
    for i, sec in enumerate([6 * 3600, 6 * 3600 + 600, 6 * 3600 + 1200, 6 * 3600 + 1800, 24 * 3600 + 1800]):
        add_trip(f"red_e_{i}", "r_red", "wk", "0", "E - RED LINE - EAST", ["A", "B", "C", "D"], sec)
    # Weekday: RED westbound (dir=1)
    for i, sec in enumerate([7 * 3600, 7 * 3600 + 900]):
        add_trip(f"red_w_{i}", "r_red", "wk", "1", "W - RED LINE - WEST", ["D", "C", "B", "A"], sec)

    # Weekday: GREEN eastbound uses dir=1 (opposite of RED!), departing simultaneously at 06:00 at A.
    for i, sec in enumerate([6 * 3600, 6 * 3600 + 1500]):
        add_trip(f"grn_e_{i}", "r_green", "wk", "1", "E - GREEN LINE - EAST", ["A", "B", "C", "D"], sec)

    # Weekday: ORANGE eastbound (dir=0): 3 standard (A-B-C), 1 extended (A-B-C-D), 1 short-turn (A-B).
    for i, sec in enumerate([8 * 3600, 8 * 3600 + 600, 8 * 3600 + 1200]):
        add_trip(f"org_std_{i}", "r_orange", "wk", "0", "E - ORANGE - TRUNK", ["A", "B", "C"], sec)
    add_trip("org_ext", "r_orange", "wk", "0", "E - ORANGE - EAST", ["A", "B", "C", "D"], 8 * 3600 + 1800)
    add_trip("org_short", "r_orange", "wk", "0", "E - ORANGE - B", ["A", "B"], 8 * 3600 + 2400)

    # Sunday/holiday service: only 1 trip on RED so weekend & holiday detection are distinguishable.
    add_trip("sun_red", "r_red", "sun", "0", "E - RED LINE - EAST", ["A", "B", "C", "D"], 9 * 3600)
    # Saturday service: 2 trips.
    add_trip("sat_red_1", "r_red", "sat", "0", "E - RED LINE - EAST", ["A", "B", "C", "D"], 9 * 3600)
    add_trip("sat_red_2", "r_red", "sat", "0", "E - RED LINE - EAST", ["A", "B", "C", "D"], 10 * 3600)

    week = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    calendar = [
        ("wk", 1, 1, 1, 1, 1, 0, 0, "20261221", "20261227"),
        ("sat", 0, 0, 0, 0, 0, 1, 0, "20261221", "20261227"),
        ("sun", 0, 0, 0, 0, 0, 0, 1, "20261221", "20261227"),
    ]
    # Dec 25 (Friday) is replaced with Sunday service.
    exceptions = [
        ("wk", "20261225", "2"),
        ("sun", "20261225", "1"),
    ]

    with ZipFile(feed_path, "w") as archive:
        _write_csv(archive, "stops", ("stop_id", "stop_name", "stop_lat", "stop_lon"), stops)
        _write_csv(archive, "routes", ("route_id", "route_short_name", "route_type"), routes)
        _write_csv(archive, "shapes", ("shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"), shapes)
        _write_csv(archive, "trips", ("trip_id", "route_id", "service_id", "direction_id", "trip_headsign", "shape_id"), trips)
        _write_csv(archive, "stop_times", ("trip_id", "stop_id", "stop_sequence", "departure_time", "pickup_type", "drop_off_type"), stop_times)
        _write_csv(archive, "calendar", ("service_id", *week, "start_date", "end_date"), calendar)
        _write_csv(archive, "calendar_dates", ("service_id", "date", "exception_type"), exceptions)
        _write_csv(archive, "feed_info", ("feed_start_date", "feed_end_date"), [("20261221", "20261227")])


class HeadwayMathTests(unittest.TestCase):
    def test_distinguishes_median_max_gap_and_trips_per_hour(self):
        # AM Peak (06:00-09:00 = 3h): mostly 10-min spacing plus one 40-min gap.
        secs = [6 * 3600 + m * 60 for m in (0, 10, 20, 30, 70, 80, 90)]
        metrics = compute_interval_metrics(secs, WINDOWS_BY_KEY["am_peak"])
        self.assertEqual(metrics["departures"], 7)
        self.assertEqual(metrics["trips_per_hour"], round(7 / 3, 2))
        self.assertEqual(metrics["rate_basis"], "window_duration")
        self.assertEqual(metrics["median_headway_minutes"], 10.0)
        self.assertEqual(metrics["max_gap_minutes"], 40.0)
        self.assertEqual(metrics["gap_ratio"], 4.0)
        self.assertEqual(metrics["irregular_gaps"], 1)
        self.assertEqual(metrics["gap_severity"], "severe")

    def test_handles_zero_minute_combined_gaps_without_div_zero(self):
        secs = [6 * 3600, 6 * 3600, 6 * 3600 + 600]
        metrics = compute_interval_metrics(secs, WINDOWS_BY_KEY["am_peak"])
        self.assertEqual(metrics["min_headway_minutes"], 0.0)
        self.assertEqual(metrics["median_headway_minutes"], 5.0)
        self.assertEqual(metrics["max_gap_minutes"], 10.0)

        all_zero = compute_interval_metrics([6 * 3600, 6 * 3600], WINDOWS_BY_KEY["am_peak"])
        self.assertEqual(all_zero["median_headway_minutes"], 0.0)
        self.assertIsNone(all_zero["gap_ratio"])

    def test_gap_severity_separates_irregular_holes_from_normal_variation_and_hourly_service(self):
        # Frequent 5-min corridor with a single 10-min spacing: normal variation, not a gap.
        five_to_ten = compute_interval_metrics(
            [6 * 3600 + m * 60 for m in (0, 5, 10, 15, 25, 30, 35)],
            WINDOWS_BY_KEY["am_peak"],
        )
        self.assertEqual(five_to_ten["median_headway_minutes"], 5.0)
        self.assertEqual(five_to_ten["max_gap_minutes"], 10.0)
        self.assertEqual(five_to_ten["gap_severity"], "none")
        self.assertEqual(five_to_ten["irregular_gaps"], 0)

        # Steady clockface hourly commuter rail: infrequent, but zero irregular gap.
        steady_hourly = compute_interval_metrics(
            [9 * 3600, 10 * 3600, 11 * 3600, 12 * 3600],
            WINDOWS_BY_KEY["midday"],
        )
        self.assertEqual(steady_hourly["median_headway_minutes"], 60.0)
        self.assertEqual(steady_hourly["max_gap_minutes"], 60.0)
        self.assertEqual(steady_hourly["gap_severity"], "none")
        self.assertEqual(steady_hourly["irregular_gaps"], 0)

        # 10-min corridor jumping to 20-min spacing: moderate gap.
        ten_to_twenty = compute_interval_metrics(
            [15 * 3600 + m * 60 for m in (0, 10, 20, 30, 50, 60)],
            WINDOWS_BY_KEY["pm_peak"],
        )
        self.assertEqual(ten_to_twenty["gap_severity"], "moderate")
        self.assertEqual(ten_to_twenty["irregular_gaps"], 1)

        # 30-min corridor jumping to 60-min spacing: high gap.
        thirty_to_sixty = compute_interval_metrics(
            [9 * 3600 + m * 60 for m in (0, 30, 60, 90, 150, 180)],
            WINDOWS_BY_KEY["midday"],
        )
        self.assertEqual(thirty_to_sixty["gap_severity"], "high")
        self.assertEqual(thirty_to_sixty["irregular_gaps"], 1)

        # 30-min corridor jumping to 92-min hole (TRE-style): severe gap.
        thirty_to_ninety_two = compute_interval_metrics(
            [9 * 3600 + m * 60 for m in (0, 30, 60, 152, 182, 212)],
            WINDOWS_BY_KEY["midday"],
        )
        self.assertEqual(thirty_to_ninety_two["gap_severity"], "severe")
        self.assertEqual(thirty_to_ninety_two["irregular_gaps"], 1)

    def test_single_and_empty_departures_return_null_headways(self):
        empty = compute_interval_metrics([], WINDOWS_BY_KEY["midday"])
        self.assertEqual(empty["departures"], 0)
        self.assertEqual(empty["trips_per_hour"], 0.0)
        self.assertIsNone(empty["median_headway_minutes"])
        self.assertEqual(empty["gap_severity"], "no_service")

        single = compute_interval_metrics([10 * 3600], WINDOWS_BY_KEY["midday"])
        self.assertEqual(single["departures"], 1)
        self.assertIsNone(single["median_headway_minutes"])
        self.assertIsNone(single["max_gap_minutes"])
        self.assertEqual(single["gap_severity"], "insufficient_data")

        all_day_single = compute_interval_metrics([10 * 3600], WINDOWS_BY_KEY["all_day"])
        self.assertEqual(all_day_single["rate_basis"], "service_span")
        self.assertIsNone(all_day_single["trips_per_hour"])


class HeadwayEngineTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.feed = directory / "dart_gtfs.zip"
        self.stations = directory / "rail_stations.geojson"
        _build_synthetic_feed(self.feed, self.stations)
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))
        self.enterContext(patch("stations.STATIONS_PATH", self.stations))

    def test_meta_skips_holiday_for_representative_weekday(self):
        meta = get_feed_metadata()
        self.assertEqual(meta["coverage"], {"start_date": "2026-12-21", "end_date": "2026-12-27"})
        rep = meta["representative_dates"]
        self.assertEqual(rep["weekday"]["service_date"], "2026-12-21")
        self.assertEqual(rep["weekday"]["matching_days"], 4)  # Fri Dec 25 excluded
        self.assertEqual(rep["saturday"]["service_date"], "2026-12-26")
        self.assertEqual(rep["sunday"]["service_date"], "2026-12-27")
        self.assertEqual(rep["sunday"]["matching_days"], 1)
        self.assertEqual(meta["stations"]["A"]["active_lines"], ["GREEN", "ORANGE", "RED"])
        self.assertEqual(meta["stations"]["B"]["status"], "pass_through_only")
        self.assertEqual(meta["stations"]["B"]["active_lines"], [])
        self.assertEqual(meta["stations"]["B"]["pass_through_trips"], 17)

    def test_clusters_combined_trunk_separately_from_line_direction_ids(self):
        result = get_station_headways("A", date(2026, 12, 22))
        self.assertEqual(result["status"], "active")
        self.assertEqual(result["active_lines"], ["GREEN", "ORANGE", "RED"])

        # All eastbound trips at A (RED dir=0 + GREEN dir=1 + ORANGE dir=0) share 1 physical direction.
        # RED westbound trips terminate at A and must not appear as boardable departures there.
        self.assertEqual(len(result["combined_by_direction"]), 1)
        east_dirs = [d for d in result["combined_by_direction"] if d["compass"] == "Eastbound"]
        self.assertEqual(len(east_dirs), 1)
        self.assertEqual(east_dirs[0]["lines"], ["GREEN", "ORANGE", "RED"])
        # Includes overnight trip at 24:30:00 in late_night and all_day.
        self.assertEqual(east_dirs[0]["windows"]["late_night"]["departures"], 1)
        self.assertEqual(east_dirs[0]["windows"]["all_day"]["departures"], 12)
        self.assertEqual(east_dirs[0]["short_turn_departures"], 1)
        self.assertEqual(east_dirs[0]["extended_departures"], 1)

        # by_line preserves exact GTFS direction_id values (GREEN eastbound is dir=1, RED is dir=0).
        by_line = {(x["line"], x["direction_id"]): x for x in result["by_line"]}
        self.assertEqual(by_line[("GREEN", "1")]["direction_label"], "Eastbound")
        self.assertEqual(by_line[("RED", "0")]["direction_label"], "Eastbound")
        self.assertEqual(by_line[("ORANGE", "0")]["short_turn_departures"], 1)
        self.assertEqual(by_line[("ORANGE", "0")]["extended_departures"], 1)

    def test_pass_through_station_and_corridor_segment_geometry(self):
        pt = get_station_headways("B", date(2026, 12, 22))
        self.assertEqual(pt["status"], "pass_through_only")
        self.assertEqual(pt["pass_through_trips"], 14)

        net = get_network_frequency(date(2026, 12, 22), window_key="am_peak")
        self.assertEqual(net["summary"]["station_count"], 4)
        self.assertEqual(net["summary"]["pass_through_stations"], 1)
        self.assertEqual(net["summary"]["segment_count"], 3)

        by_seg = {f["properties"]["segment_id"]: f for f in net["segments"]["features"]}
        self.assertIn("A__B", by_seg)
        self.assertIn("B__C", by_seg)
        self.assertIn("C__D", by_seg)
        # Clipped from shapes.txt includes the curved intermediate point (-96.795, 32.782).
        self.assertIn([-96.795, 32.782], by_seg["A__B"]["geometry"]["coordinates"])
        # Only RED and GREEN traverse A__B in AM peak (ORANGE runs at 08:00, also in AM peak).
        self.assertEqual(by_seg["A__B"]["properties"]["lines"], ["GREEN", "ORANGE", "RED"])
        # B__C carries RED (4), GREEN (2), ORANGE (4 = 3 std + 1 ext; short-turn stopped at B).
        self.assertEqual(by_seg["B__C"]["properties"]["by_line"]["ORANGE"], 4)

    def test_separates_light_rail_and_commuter_rail_at_same_bearing(self):
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            feed = tmp_dir / "dart_gtfs.zip"
            stations = tmp_dir / "rail_stations.geojson"
            # Modeled on Cityline/Bush: RED (route_type=0) and SILVER (route_type=2)
            # exit HUB toward N1 and N2 only ~8 degrees apart.
            stations.write_text(json.dumps({
                "type": "FeatureCollection",
                "features": [
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.708, 33.001]},
                     "properties": {"stop_id": "HUB", "name": "Interchange Hub"}},
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.706, 33.012]},
                     "properties": {"stop_id": "N1", "name": "Light Rail North"}},
                    {"type": "Feature", "geometry": {"type": "Point", "coordinates": [-96.705, 33.011]},
                     "properties": {"stop_id": "N2", "name": "Commuter Rail North"}},
                ],
            }), encoding="utf-8")
            with ZipFile(feed, "w") as archive:
                _write_csv(archive, "stops", ("stop_id", "stop_name", "stop_lat", "stop_lon"), [
                    ("HUB", "Interchange Hub", "33.001", "-96.708"),
                    ("N1", "Light Rail North", "33.012", "-96.706"),
                    ("N2", "Commuter Rail North", "33.011", "-96.705"),
                ])
                _write_csv(archive, "routes", ("route_id", "route_short_name", "route_type"), [
                    ("r_red", "RED", "0"),
                    ("r_silver", "SILVER", "2"),
                ])
                _write_csv(archive, "trips", ("trip_id", "route_id", "service_id", "direction_id", "trip_headsign"), [
                    ("red_1", "r_red", "wk", "0", "N - RED LINE - N1"),
                    ("red_2", "r_red", "wk", "0", "N - RED LINE - N1"),
                    ("sil_1", "r_silver", "wk", "0", "E - SILVER LINE - N2"),
                    ("sil_2", "r_silver", "wk", "0", "E - SILVER LINE - N2"),
                ])
                _write_csv(archive, "stop_times", ("trip_id", "stop_id", "stop_sequence", "departure_time", "pickup_type"), [
                    ("red_1", "HUB", "1", "07:00:00", "0"),
                    ("red_1", "N1", "2", "07:05:00", "0"),
                    ("red_2", "HUB", "1", "07:10:00", "0"),
                    ("red_2", "N1", "2", "07:15:00", "0"),
                    ("sil_1", "HUB", "1", "07:04:00", "0"),
                    ("sil_1", "N2", "2", "07:09:00", "0"),
                    ("sil_2", "HUB", "1", "07:34:00", "0"),
                    ("sil_2", "N2", "2", "07:39:00", "0"),
                ])
                _write_csv(archive, "calendar_dates", ("service_id", "date", "exception_type"), [
                    ("wk", "20261221", "1"),
                ])
                _write_csv(archive, "feed_info", ("feed_start_date", "feed_end_date"), [
                    ("20261221", "20261221"),
                ])
            with patch("gtfs_loader.GTFS_PATH", feed), patch("stations.STATIONS_PATH", stations):
                res = get_station_headways("HUB", date(2026, 12, 21))

        self.assertEqual(len(res["combined_by_direction"]), 2)
        by_mode = {d["service_mode"]: d for d in res["combined_by_direction"]}
        self.assertEqual(by_mode["light_rail"]["lines"], ["RED"])
        self.assertEqual(by_mode["light_rail"]["toward_station_id"], "N1")
        self.assertEqual(by_mode["light_rail"]["windows"]["am_peak"]["median_headway_minutes"], 10.0)
        self.assertEqual(by_mode["commuter_rail"]["lines"], ["SILVER"])
        self.assertEqual(by_mode["commuter_rail"]["toward_station_id"], "N2")
        self.assertEqual(by_mode["commuter_rail"]["windows"]["am_peak"]["median_headway_minutes"], 30.0)
        self.assertEqual(len(res["by_line"]), 2)

    def test_line_filter_keeps_active_lines_metadata(self):
        filtered = get_station_headways("A", date(2026, 12, 22), line="orange")
        self.assertEqual(filtered["line_filter"], "ORANGE")
        self.assertEqual(filtered["active_lines"], ["GREEN", "ORANGE", "RED"])
        self.assertEqual([x["line"] for x in filtered["by_line"]], ["ORANGE"])


class HeadwayApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.feed = directory / "dart_gtfs.zip"
        self.stations = directory / "rail_stations.geojson"
        _build_synthetic_feed(self.feed, self.stations)
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))
        self.enterContext(patch("stations.STATIONS_PATH", self.stations))

    async def asyncSetUp(self):
        self.client = await self.enterAsyncContext(
            AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        )

    async def test_meta_network_and_station_headway_endpoints(self):
        meta = await self.client.get("/meta")
        self.assertEqual(meta.status_code, 200)
        self.assertEqual(len(meta.json()["time_windows"]), 6)

        net = await self.client.get("/network/frequency", params={"date": "2026-12-22", "window": "am_peak"})
        self.assertEqual(net.status_code, 200)
        body = net.json()
        self.assertEqual(body["stations"]["type"], "FeatureCollection")
        self.assertEqual(body["segments"]["type"], "FeatureCollection")

        bad_win = await self.client.get("/network/frequency", params={"window": "bogus"})
        self.assertEqual(bad_win.status_code, 422)

        expired = await self.client.get("/network/frequency", params={"date": "2027-01-01"})
        self.assertEqual(expired.status_code, 503)
        self.assertEqual(expired.json()["detail"]["code"], "gtfs_out_of_coverage")

        st = await self.client.get("/stations/A/headways", params={"date": "2026-12-22"})
        self.assertEqual(st.status_code, 200)
        self.assertEqual(st.json()["station_id"], "A")

        missing = await self.client.get("/stations/NOPE/headways")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["detail"]["code"], "station_not_found")


if __name__ == "__main__":
    unittest.main()
