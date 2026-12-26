"""Mocked offline unit tests for automatic DART GTFS feed updates."""

from datetime import datetime, timedelta, timezone
import io
import json
import os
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
    start_date: str = "20261201",
    end_date: str = "20270131",
    route_type: str = "0",
    calendar_dates_csv: str | None = None,
    include_feed_info: bool = True,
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
            f"wk,1,1,1,1,1,1,1,{start_date},{end_date}\n"
        ),
    }
    if include_feed_info:
        files["feed_info.txt"] = (
            "feed_start_date,feed_end_date\n"
            f"{start_date},{end_date}\n"
        )
    if calendar_dates_csv is not None:
        files["calendar_dates.txt"] = calendar_dates_csv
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

    def test_monthly_interval_default_and_env_overrides(self):
        self.assertEqual(gtfs_updater.DEFAULT_UPDATE_INTERVAL_SECONDS, 2592000)

        with patch.dict(os.environ, {}, clear=True):
            cfg = gtfs_updater.load_config()
            self.assertEqual(cfg.update_interval_seconds, 2592000)
            self.assertEqual(cfg.source_url, gtfs_updater.DEFAULT_GTFS_URL)

        with patch.dict(
            os.environ,
            {
                "HEADWAY_GTFS_URL": "https://mirror.example/gtfs.zip",
                "HEADWAY_GTFS_DIR": str(self.tmp_dir),
                "HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS": "86400",
            },
            clear=True,
        ):
            cfg = gtfs_updater.load_config()
            self.assertEqual(cfg.source_url, "https://mirror.example/gtfs.zip")
            self.assertEqual(cfg.data_dir, self.tmp_dir.resolve())
            self.assertEqual(cfg.update_interval_seconds, 86400)

        with patch.dict(
            os.environ,
            {"HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS": "0"},
            clear=True,
        ):
            stop_event, thread = gtfs_updater.start_background_updater(gtfs_updater.load_config())
            self.assertIsNone(thread)
            stop_event.set()

    def test_skips_unnecessary_check_after_recent_restart(self):
        now = datetime(2026, 12, 26, 12, 0, 0, tzinfo=timezone.utc)
        recent_meta = {
            "status": "updated",
            "last_check": (now - timedelta(days=2)).isoformat().replace("+00:00", "Z"),
        }
        cfg = gtfs_updater.GtfsUpdaterConfig(
            source_url="https://example.test/gtfs.zip",
            data_dir=self.tmp_dir,
            update_interval_seconds=2592000,
        )
        remaining = gtfs_updater.seconds_until_next_check(cfg, metadata=recent_meta, now=now)
        self.assertAlmostEqual(remaining, 28 * 24 * 3600, delta=1.0)

        stale_meta = {
            "status": "unchanged",
            "last_check": (now - timedelta(days=31)).isoformat().replace("+00:00", "Z"),
        }
        self.assertEqual(
            gtfs_updater.seconds_until_next_check(cfg, metadata=stale_meta, now=now),
            0.0,
        )

        error_meta = {
            "status": "error",
            "last_check": (now - timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
        }
        self.assertAlmostEqual(
            gtfs_updater.seconds_until_next_check(cfg, metadata=error_meta, now=now),
            55 * 60,
            delta=1.0,
        )

        old_error_meta = {
            "status": "error",
            "last_check": (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
        }
        self.assertEqual(
            gtfs_updater.seconds_until_next_check(cfg, metadata=old_error_meta, now=now),
            0.0,
        )

    def test_retry_interval_config_and_background_loop_transitions(self):
        self.assertEqual(gtfs_updater.DEFAULT_RETRY_INTERVAL_SECONDS, 3600)
        with patch.dict(os.environ, {}, clear=True):
            cfg = gtfs_updater.load_config()
            self.assertEqual(cfg.retry_interval_seconds, 3600)

        with patch.dict(
            os.environ,
            {"HEADWAY_GTFS_RETRY_INTERVAL_SECONDS": "120"},
            clear=True,
        ):
            cfg = gtfs_updater.load_config()
            self.assertEqual(cfg.retry_interval_seconds, 120)

        # Verify failed initial download uses retry_interval_seconds (NOT 30 days),
        # and successful retry / unchanged return to update_interval_seconds (30 days).
        test_cfg = gtfs_updater.GtfsUpdaterConfig(
            source_url="https://example.test/gtfs.zip",
            data_dir=self.tmp_dir,
            update_interval_seconds=2592000,
            retry_interval_seconds=3600,
        )
        self.assertEqual(gtfs_updater._delay_for_status(test_cfg, "error"), 3600.0)
        self.assertEqual(gtfs_updater._delay_for_status(test_cfg, "skipped_locked"), 3600.0)
        self.assertEqual(gtfs_updater._delay_for_status(test_cfg, "updated"), 2592000.0)
        self.assertEqual(gtfs_updater._delay_for_status(test_cfg, "unchanged"), 2592000.0)

        # Exercise the real background updater loop:
        # 1) failed initial download -> schedules retry_interval_seconds
        # 2) retry fails -> stays on retry_interval_seconds
        # 3) retry succeeds -> switches to update_interval_seconds
        # 4) unchanged check -> stays on update_interval_seconds
        valid_payload = _build_gtfs_zip()
        initial_res = gtfs_updater.ensure_local_feed(
            test_cfg,
            transport=httpx.MockTransport(lambda _req: httpx.Response(503)),
        )
        self.assertIsNotNone(initial_res)
        self.assertEqual(initial_res.status, "error")

        outcomes = iter([
            httpx.Response(500),
            httpx.Response(200, content=valid_payload),
            httpx.Response(200, content=valid_payload),
        ])
        recorded_delays: list[float] = []
        done = threading.Event()

        class FakeStopEvent:
            def __init__(self):
                self._count = 0

            def wait(self, timeout=None):
                recorded_delays.append(float(timeout))
                self._count += 1
                if self._count <= 3:
                    return False
                done.set()
                return True

            def set(self):
                done.set()

        real_event_cls = threading.Event
        call_count = 0

        def event_factory():
            nonlocal call_count
            call_count += 1
            return fake_event if call_count == 1 else real_event_cls()

        fake_event = FakeStopEvent()
        with patch.object(gtfs_updater.threading, "Event", side_effect=event_factory):
            _ev, thread = gtfs_updater.start_background_updater(
                test_cfg,
                initial_status=initial_res.status,
                transport=httpx.MockTransport(lambda _req: next(outcomes)),
            )
            self.assertIsNotNone(thread)
            self.assertTrue(done.wait(timeout=3.0))
            thread.join(timeout=3.0)

        self.assertEqual(recorded_delays, [3600.0, 3600.0, 2592000.0, 2592000.0])
        self.assertEqual(test_cfg.feed_path.read_bytes(), valid_payload)

    def test_failed_update_preserves_existing_feed_and_retries_shortly(self):
        valid_payload = _build_gtfs_zip(headsign="Working Feed", end_date="20270131")
        test_cfg = gtfs_updater.GtfsUpdaterConfig(
            source_url="https://example.test/gtfs.zip",
            data_dir=self.tmp_dir,
            update_interval_seconds=2592000,
            retry_interval_seconds=3600,
        )
        ok = gtfs_updater.update_gtfs_feed(
            test_cfg,
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(
                    200,
                    content=valid_payload,
                    headers={"ETag": '"v1"'},
                )
            ),
        )
        self.assertEqual(ok.status, "updated")
        prev_sha = ok.metadata["sha256"]

        fail = gtfs_updater.update_gtfs_feed(
            test_cfg,
            transport=httpx.MockTransport(lambda _req: httpx.Response(502)),
        )
        self.assertEqual(fail.status, "error")
        self.assertEqual(test_cfg.feed_path.read_bytes(), valid_payload)
        self.assertEqual(fail.metadata["sha256"], prev_sha)
        self.assertEqual(fail.metadata["etag"], '"v1"')
        self.assertEqual(fail.metadata["coverage_end"], "2027-01-31")
        self.assertEqual(gtfs_updater._delay_for_status(test_cfg, fail.status), 3600.0)

    def test_coverage_boundaries_calendar_exceptions_and_february_unlock(self):
        import asyncio
        from api import app

        stations_file = self.tmp_dir / "rail_stations.geojson"
        stations_file.write_text(
            json.dumps({
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-96.80, 32.78]},
                        "properties": {"stop_id": "100", "name": "Test Station"},
                    },
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [-96.80, 32.79]},
                        "properties": {"stop_id": "101", "name": "Next Station"},
                    },
                ],
            }),
            encoding="utf-8",
        )

        # Feed v1 covers 2026-12-21 through 2027-01-31, with a removed service date (2026-12-25)
        # and an added service exception extending inferred coverage when feed_info.txt is omitted.
        feed_v1 = _build_gtfs_zip(
            start_date="20261221",
            end_date="20270130",
            include_feed_info=False,
            calendar_dates_csv=(
                "service_id,date,exception_type\n"
                "wk,20261225,2\n"
                "wk,20270131,1\n"
            ),
        )
        # Feed v2 replaces v1 and extends coverage through February 2027.
        feed_v2 = _build_gtfs_zip(
            start_date="20261221",
            end_date="20270228",
            include_feed_info=True,
        )

        async def _scenario():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as client:
                # 1. Before coverage -> 503 gtfs_out_of_coverage with coverage bounds.
                before = await client.get("/network/frequency", params={"date": "2026-12-20"})
                self.assertEqual(before.status_code, 503)
                self.assertEqual(before.json()["detail"]["code"], "gtfs_out_of_coverage")
                self.assertEqual(before.json()["detail"]["coverage_start"], "2026-12-21")
                self.assertEqual(before.json()["detail"]["coverage_end"], "2027-01-31")

                # 2. Within coverage (via calendar_dates addition on 2027-01-31) -> 200 active.
                added_day = await client.get("/network/frequency", params={"date": "2027-01-31"})
                self.assertEqual(added_day.status_code, 200)
                self.assertEqual(added_day.json()["summary"]["active_stations"], 1)

                # 3. Within coverage, removed by calendar_dates exception (2026-12-25) -> 200 no service (NOT 503!).
                no_service = await client.get("/network/playback", params={"date": "2026-12-25"})
                self.assertEqual(no_service.status_code, 200)
                self.assertFalse(no_service.json()["has_service"])

                # 4. After coverage (2027-02-01) -> 503 gtfs_out_of_coverage (NOT silent zero service!).
                feb_before = await client.get("/network/frequency", params={"date": "2027-02-01"})
                self.assertEqual(feb_before.status_code, 503)
                self.assertEqual(feb_before.json()["detail"]["code"], "gtfs_out_of_coverage")

                feb_pb = await client.get("/network/playback", params={"date": "2027-02-01"})
                self.assertEqual(feb_pb.status_code, 503)
                self.assertEqual(feb_pb.json()["detail"]["code"], "gtfs_out_of_coverage")

                # 5. Replace feed with v2 covering February -> immediately unlocked!
                res = gtfs_updater.update_gtfs_feed(
                    self.config,
                    transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=feed_v2)),
                )
                self.assertEqual(res.status, "updated")

                meta_after = await client.get("/meta")
                self.assertEqual(meta_after.status_code, 200)
                self.assertEqual(meta_after.json()["coverage"]["end_date"], "2027-02-28")

                status_after = await client.get("/gtfs/status")
                self.assertEqual(status_after.json()["coverage_end"], "2027-02-28")

                feb_after = await client.get("/network/frequency", params={"date": "2027-02-01"})
                self.assertEqual(feb_after.status_code, 200)
                self.assertEqual(feb_after.json()["summary"]["active_stations"], 1)

                feb_pb_after = await client.get("/network/playback", params={"date": "2027-02-01"})
                self.assertEqual(feb_pb_after.status_code, 200)
                self.assertTrue(feb_pb_after.json()["has_service"])

        with (
            patch.object(gtfs_loader, "GTFS_PATH", self.config.feed_path),
            patch("stations.STATIONS_PATH", stations_file),
            patch("api.load_gtfs_config", return_value=self.config),
        ):
            gtfs_updater.update_gtfs_feed(
                self.config,
                transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=feed_v1)),
            )
            asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
