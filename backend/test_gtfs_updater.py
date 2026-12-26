"""Mocked offline unit tests for automatic DART GTFS feed updates."""

from datetime import datetime
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import httpx

import gtfs_loader
import gtfs_updater
from departures import get_upcoming_departures
from service_calendar import DALLAS_TIMEZONE


def _build_gtfs_zip(
    *,
    headsign: str = "Northbound Test",
    departure_time: str = "12:05:00",
    end_date: str = "20270131",
    route_type: str = "0",
    omit_files: tuple[str, ...] = (),
) -> bytes:
    buf = io.BytesIO()
    files = {
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "100,Test Station,32.78,-96.80\n"
            "101,Next Station,32.79,-96.80\n"
        ),
        "routes.txt": (
            "route_id,route_short_name,route_type\n"
            f"r1,RED,{route_type}\n"
        ),
        "trips.txt": (
            "trip_id,route_id,service_id,trip_headsign\n"
            f"t1,r1,wk,{headsign}\n"
        ),
        "stop_times.txt": (
            "trip_id,stop_id,stop_sequence,arrival_time,departure_time,pickup_type\n"
            f"t1,100,1,{departure_time},{departure_time},0\n"
            "t1,101,2,12:12:00,12:12:00,0\n"
        ),
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            f"wk,1,1,1,1,1,1,1,20261201,{end_date}\n"
        ),
        "feed_info.txt": (
            "feed_start_date,feed_end_date\n"
            f"20261201,{end_date}\n"
        ),
    }
    with ZipFile(buf, "w") as archive:
        for name, content in files.items():
            if name not in omit_files:
                archive.writestr(name, content)
    return buf.getvalue()


class GtfsUpdaterTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(self.enterContext(TemporaryDirectory()))
        self.config = gtfs_updater.GtfsUpdaterConfig(
            source_url="https://example.test/google_transit.zip",
            data_dir=self.tmp_dir,
            update_interval_seconds=3600,
        )

    def test_first_time_feed_download(self):
        payload = _build_gtfs_zip()
        seen_methods = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_methods.append(request.method)
            self.assertNotIn("if-none-match", request.headers)
            self.assertNotIn("if-modified-since", request.headers)
            return httpx.Response(
                200,
                content=payload,
                headers={"ETag": '"v1"', "Last-Modified": "Mon, 21 Dec 2026 00:00:00 GMT"},
            )

        result = gtfs_updater.ensure_local_feed(
            self.config, transport=httpx.MockTransport(handler)
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.status, "updated")
        self.assertTrue(result.updated)
        self.assertEqual(seen_methods, ["GET"])
        self.assertTrue(self.config.feed_path.is_file())
        self.assertTrue(self.config.metadata_path.is_file())

        meta = json.loads(self.config.metadata_path.read_text(encoding="utf-8"))
        self.assertEqual(meta["source_url"], self.config.source_url)
        self.assertEqual(meta["etag"], '"v1"')
        self.assertEqual(meta["last_modified"], "Mon, 21 Dec 2026 00:00:00 GMT")
        self.assertEqual(meta["coverage_start"], "2026-12-01")
        self.assertEqual(meta["coverage_end"], "2027-01-31")
        self.assertEqual(meta["status"], "updated")
        self.assertIsNotNone(meta["last_successful_download"])
        self.assertIsNotNone(meta["last_check"])
        self.assertIsNotNone(meta["sha256"])
        self.assertIsNone(meta["last_error"])

    def test_unchanged_feed_via_304_not_modified(self):
        payload = _build_gtfs_zip()
        gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    200,
                    content=payload,
                    headers={"ETag": '"v1"', "Last-Modified": "Mon, 21 Dec 2026 00:00:00 GMT"},
                )
            ),
        )
        before_download = self.config.feed_path.read_bytes()

        def check_conditional(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers.get("if-none-match"), '"v1"')
            self.assertEqual(request.headers.get("if-modified-since"), "Mon, 21 Dec 2026 00:00:00 GMT")
            return httpx.Response(304)

        result = gtfs_updater.update_gtfs_feed(
            self.config, transport=httpx.MockTransport(check_conditional)
        )
        self.assertEqual(result.status, "unchanged")
        self.assertFalse(result.updated)
        self.assertEqual(self.config.feed_path.read_bytes(), before_download)

    def test_unchanged_feed_via_sha256_when_no_http_validators(self):
        payload = _build_gtfs_zip()
        first = gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=payload)),
        )
        self.assertEqual(first.status, "updated")
        first_mtime = self.config.feed_path.stat().st_mtime_ns

        second = gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=payload)),
        )
        self.assertEqual(second.status, "unchanged")
        self.assertFalse(second.updated)
        # File must not have been rewritten when hash matched.
        self.assertEqual(self.config.feed_path.stat().st_mtime_ns, first_mtime)

    def test_updated_feed_replaces_existing_and_refreshes_metadata(self):
        v1 = _build_gtfs_zip(headsign="First", end_date="20270115")
        v2 = _build_gtfs_zip(headsign="Second", end_date="20270228")

        gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, content=v1, headers={"ETag": '"v1"'})
            ),
        )
        result = gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, content=v2, headers={"ETag": '"v2"'})
            ),
        )
        self.assertEqual(result.status, "updated")
        self.assertTrue(result.updated)
        self.assertEqual(result.metadata["etag"], '"v2"')
        self.assertEqual(result.metadata["coverage_end"], "2027-02-28")
        self.assertEqual(self.config.feed_path.read_bytes(), v2)

    def test_invalid_zip_preserves_previous_valid_feed(self):
        valid = _build_gtfs_zip(headsign="Keep Me")
        gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=valid)),
        )

        result = gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(200, content=b"not a valid zip file")
            ),
        )
        self.assertEqual(result.status, "error")
        self.assertFalse(result.updated)
        self.assertIsNotNone(result.metadata["last_error"])
        self.assertEqual(self.config.feed_path.read_bytes(), valid)
        # Ensure temp file was cleaned up.
        self.assertEqual(list(self.tmp_dir.glob(".dart_gtfs_*.tmp")), [])

    def test_missing_required_files_and_no_rail_preserves_previous_feed(self):
        valid = _build_gtfs_zip(headsign="Keep Me")
        gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=valid)),
        )

        for label, bad_payload in (
            ("missing stop_times", _build_gtfs_zip(omit_files=("stop_times.txt",))),
            ("missing calendars", _build_gtfs_zip(omit_files=("calendar.txt",))),
            ("bus only feed", _build_gtfs_zip(route_type="3")),
        ):
            with self.subTest(case=label):
                result = gtfs_updater.update_gtfs_feed(
                    self.config,
                    transport=httpx.MockTransport(
                        lambda _req, data=bad_payload: httpx.Response(200, content=data)
                    ),
                )
                self.assertEqual(result.status, "error")
                self.assertFalse(result.updated)
                self.assertEqual(self.config.feed_path.read_bytes(), valid)

    def test_failed_http_request_preserves_previous_valid_feed(self):
        valid = _build_gtfs_zip(headsign="Keep Me")
        gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=valid)),
        )

        res_500 = gtfs_updater.update_gtfs_feed(
            self.config,
            transport=httpx.MockTransport(lambda _req: httpx.Response(500)),
        )
        self.assertEqual(res_500.status, "error")
        self.assertIn("HTTP 500", res_500.message)
        self.assertEqual(self.config.feed_path.read_bytes(), valid)

        def fail_connect(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("network unreachable", request=request)

        res_net = gtfs_updater.update_gtfs_feed(
            self.config, transport=httpx.MockTransport(fail_connect)
        )
        self.assertEqual(res_net.status, "error")
        self.assertEqual(self.config.feed_path.read_bytes(), valid)

    def test_concurrent_update_prevention(self):
        entered = threading.Event()
        release = threading.Event()
        payload = _build_gtfs_zip()

        def slow_handler(_request: httpx.Request) -> httpx.Response:
            entered.set()
            release.wait(timeout=3.0)
            return httpx.Response(200, content=payload)

        results = {}

        def worker():
            results["first"] = gtfs_updater.update_gtfs_feed(
                self.config, transport=httpx.MockTransport(slow_handler)
            )

        t = threading.Thread(target=worker)
        t.start()
        self.assertTrue(entered.wait(timeout=2.0))
        try:
            second = gtfs_updater.update_gtfs_feed(
                self.config,
                transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=payload)),
            )
            self.assertEqual(second.status, "skipped_locked")
            self.assertFalse(second.updated)
        finally:
            release.set()
            t.join(timeout=3.0)

        self.assertEqual(results["first"].status, "updated")

    def test_newly_downloaded_feed_is_picked_up_by_loader_and_departures(self):
        v1 = _build_gtfs_zip(headsign="Old Headsign", departure_time="12:05:00")
        v2 = _build_gtfs_zip(headsign="New Headsign", departure_time="12:09:00")
        now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=DALLAS_TIMEZONE)

        with patch.object(gtfs_loader, "GTFS_PATH", self.config.feed_path):
            gtfs_updater.update_gtfs_feed(
                self.config,
                transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=v1)),
            )
            before = get_upcoming_departures(("100",), limit=2, now=now)
            self.assertEqual(before.iloc[0]["trip_headsign"], "Old Headsign")

            gtfs_updater.update_gtfs_feed(
                self.config,
                transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=v2)),
            )
            after = get_upcoming_departures(("100",), limit=2, now=now)
            self.assertEqual(after.iloc[0]["trip_headsign"], "New Headsign")
            self.assertEqual(int(after.iloc[0]["minutes_away"]), 9)

    def test_status_endpoint_returns_safe_metadata_without_local_paths(self):
        import asyncio
        from api import app

        async def _call():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                return await client.get("/gtfs/status")

        with patch("api.load_gtfs_config", return_value=self.config):
            response = asyncio.run(_call())
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "missing")
        self.assertNotIn(str(self.tmp_dir), response.text)


if __name__ == "__main__":
    unittest.main()
