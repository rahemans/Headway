import csv
from datetime import date, datetime, timezone
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from departures import get_rail_trips, get_station_departures, get_upcoming_departures
from gtfs_loader import load_gtfs_table
from service_calendar import DALLAS_TIMEZONE, FeedDateError, get_active_services, get_feed_coverage


SATURDAY = date(2026, 11, 28)
WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def write_table(archive, name, columns, rows):
    table = StringIO()
    writer = csv.writer(table)
    writer.writerow(columns)
    writer.writerows(rows)
    archive.writestr(name + ".txt", table.getvalue())


class DepartureTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.feed = Path(directory) / "dart_gtfs.zip"
        self.enterContext(patch("gtfs_loader.GTFS_PATH", self.feed))

    def write_feed(self, departures=(), *, calendar=(), exceptions=(),
                   coverage=("20261127", "20261130"), route_name="RED", path=None):
        with ZipFile(path or self.feed, "w") as archive:
            write_table(archive, "routes", ("route_id", "route_short_name", "route_type"),
                        [("rail", route_name, "0"), ("bus", "BUS", "3")])
            trips = [
                (f"trip{index}", route, service, "Downtown")
                for index, (service, _, _, route, _) in enumerate(departures)
            ]
            write_table(archive, "trips", ("trip_id", "route_id", "service_id", "trip_headsign"), trips)
            times = [
                (f"trip{index}", stop, time, pickup)
                for index, (_, stop, time, _, pickup) in enumerate(departures)
            ]
            write_table(archive, "stop_times",
                        ("trip_id", "stop_id", "departure_time", "pickup_type"), times)
            if calendar:
                write_table(archive, "calendar", ("service_id", *WEEK, "start_date", "end_date"),
                            calendar)
            if exceptions:
                write_table(archive, "calendar_dates", ("service_id", "date", "exception_type"),
                            exceptions)
            if coverage:
                write_table(archive, "feed_info", ("feed_start_date", "feed_end_date"), [coverage])

    def test_calendar_additions_and_removals(self):
        self.write_feed(
            calendar=[
                ("regular", 0, 0, 0, 0, 0, 1, 0, "20261127", "20261130"),
                ("removed", 0, 0, 0, 0, 0, 1, 0, "20261127", "20261130"),
                ("out_of_range", 0, 0, 0, 0, 0, 1, 0, "20261001", "20261030"),
            ],
            exceptions=[
                ("added", "20261128", "1"), ("removed", "20261128", "2"),
                ("wrong_day", "20261129", "1"),
            ],
        )
        self.assertEqual(get_active_services(SATURDAY), {"regular", "added"})
        self.assertEqual(get_active_services(date(2026, 11, 29)), {"wrong_day"})

    def test_overnight_departure_uses_previous_service_date(self):
        self.write_feed(
            [("friday", "platform1", "24:10:00", "rail", "0"),
             ("saturday", "platform1", "05:00:00", "rail", "0")],
            exceptions=[("friday", "20261127", "1"), ("saturday", "20261128", "1")],
        )
        now = datetime(2026, 11, 28, 6, 5, tzinfo=timezone.utc)
        result = get_upcoming_departures(["platform1"], now=now)
        self.assertEqual(result["trip_id"].tolist(), ["trip0", "trip1"])
        self.assertEqual(result["minutes_away"].tolist(), [5, 295])
        first = result.iloc[0]["departure_datetime"]
        self.assertEqual(first.isoformat(), "2026-11-28T00:10:00-06:00")
        self.assertEqual(get_station_departures(["platform1"], SATURDAY)["trip_id"].tolist(),
                         ["trip1"])

    def test_countdown_rounds_up_keeps_exact_departures_and_excludes_past(self):
        self.write_feed(
            [("sat", "platform1", time, "rail", "0")
             for time in ("11:59:59", "12:00:00", "12:00:01", "12:01:00", "12:01:01")],
            exceptions=[("sat", "20261128", "1")],
        )
        now = datetime(2026, 11, 28, 12, tzinfo=DALLAS_TIMEZONE)
        result = get_upcoming_departures(["platform1"], now=now)
        self.assertEqual(result["trip_id"].tolist(), ["trip1", "trip2", "trip3", "trip4"])
        self.assertEqual(result["minutes_away"].tolist(), [0, 1, 1, 2])
        self.assertEqual(len(get_upcoming_departures(["platform1"], limit=2, now=now)), 2)
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            get_upcoming_departures(["platform1"], now=now.replace(tzinfo=None))

    def test_spring_forward_uses_elapsed_time_from_noon_minus_twelve_hours(self):
        self.write_feed(
            [("spring", "platform1", time, "rail", "0") for time in ("02:30:00", "03:00:00")],
            exceptions=[("spring", "20260308", "1")], coverage=("20260308", "20260308"),
        )
        result = get_upcoming_departures(["platform1"],
                                         now=datetime(2026, 3, 8, 7, 20, tzinfo=timezone.utc))
        self.assertEqual([value.isoformat() for value in result["departure_datetime"]],
                         ["2026-03-08T01:30:00-06:00", "2026-03-08T03:00:00-05:00"])
        self.assertEqual(result["minutes_away"].tolist(), [10, 40])

    def test_fall_back_distinguishes_the_two_ones_thirty(self):
        self.write_feed(
            [("fall", "platform1", time, "rail", "0") for time in ("00:30:00", "01:30:00")],
            exceptions=[("fall", "20261101", "1")], coverage=("20261101", "20261101"),
        )
        result = get_upcoming_departures(["platform1"],
                                         now=datetime(2026, 11, 1, 6, tzinfo=timezone.utc))
        self.assertEqual([value.isoformat() for value in result["departure_datetime"]],
                         ["2026-11-01T01:30:00-05:00", "2026-11-01T01:30:00-06:00"])
        self.assertEqual(result["minutes_away"].tolist(), [30, 90])

    def test_schedule_filters_bus_no_pickup_missing_time_and_duplicate_stop_ids(self):
        self.write_feed(
            [("sat", "platform1", "7:05:00", "rail", ""),
             ("sat", "platform2", "12:00:00", "rail", "0"),
             ("sat", "platform2", "11:00:00", "bus", "0"),
             ("sat", "platform2", "10:00:00", "rail", "1"),
             ("sat", "platform1", "", "rail", "0")],
            exceptions=[("sat", "20261128", "1")],
        )
        result = get_station_departures(["platform2", "platform1", "platform1"], SATURDAY)
        self.assertEqual(result["departure_time"].tolist(), ["7:05:00", "12:00:00"])

    def test_feed_end_is_inclusive_and_expired_requests_fail(self):
        self.write_feed(
            [("sat", "platform1", "12:00:00", "rail", "0"),
             ("sun", "platform1", "05:00:00", "rail", "0")],
            exceptions=[("sat", "20261128", "1"), ("sun", "20261129", "1")],
            coverage=("20261128", "20261128"),
        )
        result = get_upcoming_departures(["platform1"],
                                         now=datetime(2026, 11, 28, 10, tzinfo=DALLAS_TIMEZONE))
        self.assertEqual(result["trip_id"].tolist(), ["trip0"])
        # It's still Saturday in Dallas even when it's Sunday in UTC.
        result = get_upcoming_departures(["platform1"],
                                         now=datetime(2026, 11, 29, 2, tzinfo=timezone.utc))
        self.assertTrue(result.empty)
        with self.assertRaisesRegex(FeedDateError, "through 2026-11-28"):
            get_upcoming_departures(["platform1"], now=datetime(2026, 11, 29, 6,
                                                                tzinfo=timezone.utc))
        with self.assertRaises(FeedDateError):
            get_rail_trips(date(2026, 11, 27))

    def test_coverage_falls_back_to_calendar_and_added_service_dates(self):
        self.write_feed(
            calendar=[("regular", 0, 0, 0, 0, 0, 1, 0, "20261127", "20261128")],
            exceptions=[("added", "20261129", "1"), ("removed", "20261225", "2")],
            coverage=None,
        )
        coverage = get_feed_coverage()
        self.assertEqual(coverage.start_date, date(2026, 11, 27))
        self.assertEqual(coverage.end_date, date(2026, 11, 29))
        self.assertEqual(get_active_services(date(2026, 11, 29)), {"added"})

    def test_returned_results_cannot_poison_the_cache(self):
        self.write_feed([("sat", "platform1", "12:00:00", "rail", "0")],
                        exceptions=[("sat", "20261128", "1")])
        tables = [
            load_gtfs_table("routes.txt"),
            get_rail_trips(SATURDAY),
            get_station_departures(["platform1"], SATURDAY),
        ]
        for table in tables:
            table.loc[0, "route_short_name"] = "BROKEN"
            self.assertEqual(table.loc[0, "route_short_name"], "BROKEN")
        get_active_services(SATURDAY).clear()
        self.assertEqual(load_gtfs_table("routes.txt").loc[0, "route_short_name"], "RED")
        self.assertEqual(get_rail_trips(SATURDAY).loc[0, "route_short_name"], "RED")
        self.assertEqual(get_station_departures(["platform1"], SATURDAY).iloc[0]["route_short_name"],
                         "RED")
        self.assertEqual(get_active_services(SATURDAY), {"sat"})

    def test_replacement_invalidates_tables_schedule_calendar_and_coverage(self):
        self.write_feed([("old", "platform1", "12:00:00", "rail", "0")],
                        exceptions=[("old", "20261128", "1")])
        now = datetime(2026, 11, 28, 11, tzinfo=DALLAS_TIMEZONE)
        self.assertEqual(get_upcoming_departures(["platform1"], now=now).iloc[0]["minutes_away"], 60)
        self.assertEqual(get_active_services(SATURDAY), {"old"})
        self.assertEqual(load_gtfs_table("routes.txt").loc[0, "route_short_name"], "RED")
        self.assertEqual(get_feed_coverage().end_date, date(2026, 11, 30))

        replacement = self.feed.with_name("replacement.zip")
        self.write_feed([("new", "platform1", "13:00:00", "rail", "0")],
                        exceptions=[("new", "20261128", "1")], route_name="NEW",
                        coverage=("20261127", "20261129"), path=replacement)
        old = self.feed.stat()
        self.assertEqual(replacement.stat().st_size, old.st_size)
        os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
        replacement.replace(self.feed)

        self.assertEqual(get_upcoming_departures(["platform1"], now=now).iloc[0]["minutes_away"], 120)
        self.assertEqual(get_station_departures(["platform1"], SATURDAY).iloc[0]["route_short_name"],
                         "NEW")
        self.assertEqual(get_active_services(SATURDAY), {"new"})
        self.assertEqual(load_gtfs_table("routes.txt").loc[0, "route_short_name"], "NEW")
        self.assertEqual(get_feed_coverage().end_date, date(2026, 11, 29))


if __name__ == "__main__":
    unittest.main()
