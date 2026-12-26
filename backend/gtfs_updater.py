"""Automatic DART GTFS feed downloader, validator, and safe atomic updater."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
from urllib.parse import urlparse
from zipfile import BadZipFile, ZipFile

import httpx
import pandas as pd

from gtfs_loader import read_gtfs_table
from service_calendar import _optional_table, compute_feed_coverage


logger = logging.getLogger(__name__)

# Canonical HTTPS target (http://www.dart.org/transitdata/latest/google_transit.zip redirects here).
DEFAULT_GTFS_URL = "https://www.dart.org/transitdata/latest/google_transit.zip"
DEFAULT_GTFS_DIR = Path(__file__).resolve().parent.parent
DEFAULT_UPDATE_INTERVAL_SECONDS = 30 * 24 * 3600  # 2592000 seconds (30 days)
DEFAULT_RETRY_INTERVAL_SECONDS = 3600  # 3600 seconds (1 hour)

FEED_FILENAME = "dart_gtfs.zip"
METADATA_FILENAME = "gtfs_metadata.json"

REQUIRED_CORE_FILES = ("routes.txt", "trips.txt", "stops.txt", "stop_times.txt")
CALENDAR_FILES = ("calendar.txt", "calendar_dates.txt")
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB safety cap
CHUNK_SIZE = 64 * 1024

_update_lock = threading.Lock()


class GtfsValidationError(ValueError):
    """Downloaded or local GTFS archive failed integrity or schema checks."""


@dataclass(frozen=True)
class GtfsUpdaterConfig:
    source_url: str
    data_dir: Path
    update_interval_seconds: int
    retry_interval_seconds: int = DEFAULT_RETRY_INTERVAL_SECONDS

    @property
    def feed_path(self) -> Path:
        return self.data_dir / FEED_FILENAME

    @property
    def metadata_path(self) -> Path:
        return self.data_dir / METADATA_FILENAME


@dataclass(frozen=True)
class UpdateResult:
    status: str  # "updated" | "unchanged" | "error" | "skipped_locked"
    updated: bool
    message: str
    metadata: dict


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _validate_url_scheme(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("GTFS feed URL must be a valid http or https URL.")
    return url.strip()


def load_config() -> GtfsUpdaterConfig:
    raw_url = os.environ.get("HEADWAY_GTFS_URL", DEFAULT_GTFS_URL)
    source_url = _validate_url_scheme(raw_url)

    raw_dir = os.environ.get("HEADWAY_GTFS_DIR", "").strip()
    data_dir = Path(raw_dir).expanduser().resolve() if raw_dir else DEFAULT_GTFS_DIR

    raw_interval = os.environ.get("HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS", "").strip()
    if raw_interval:
        try:
            interval = max(0, int(raw_interval))
        except ValueError:
            logger.warning(
                "Invalid HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS=%r; using default %ds",
                raw_interval,
                DEFAULT_UPDATE_INTERVAL_SECONDS,
            )
            interval = DEFAULT_UPDATE_INTERVAL_SECONDS
    else:
        interval = DEFAULT_UPDATE_INTERVAL_SECONDS

    raw_retry = os.environ.get("HEADWAY_GTFS_RETRY_INTERVAL_SECONDS", "").strip()
    if raw_retry:
        try:
            retry_interval = max(1, int(raw_retry))
        except ValueError:
            logger.warning(
                "Invalid HEADWAY_GTFS_RETRY_INTERVAL_SECONDS=%r; using default %ds",
                raw_retry,
                DEFAULT_RETRY_INTERVAL_SECONDS,
            )
            retry_interval = DEFAULT_RETRY_INTERVAL_SECONDS
    else:
        retry_interval = DEFAULT_RETRY_INTERVAL_SECONDS

    return GtfsUpdaterConfig(
        source_url=source_url,
        data_dir=data_dir,
        update_interval_seconds=interval,
        retry_interval_seconds=retry_interval,
    )


def _compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _empty_metadata(source_url: str) -> dict:
    return {
        "source_url": source_url,
        "last_successful_download": None,
        "last_check": None,
        "etag": None,
        "last_modified": None,
        "sha256": None,
        "coverage_start": None,
        "coverage_end": None,
        "status": "missing",
        "last_error": None,
    }


def read_metadata(config: GtfsUpdaterConfig) -> dict:
    base = _empty_metadata(config.source_url)
    path = config.metadata_path
    if not path.is_file():
        return base
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warning("Could not parse GTFS metadata file; starting fresh.")
        return base
    if not isinstance(loaded, dict):
        return base
    for key in base:
        if key in loaded:
            base[key] = loaded[key]
    base["source_url"] = config.source_url
    return base


def _write_metadata(config: GtfsUpdaterConfig, metadata: dict) -> None:
    config.data_dir.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=config.data_dir,
            prefix=".gtfs_meta_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            json.dump(metadata, handle, indent=2, sort_keys=True)
            handle.write("\n")
        tmp_path.replace(config.metadata_path)
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def validate_gtfs_archive(zip_path: Path) -> tuple[str, str]:
    """Validate ZIP integrity, required GTFS files, and rail schedule parseability.

    Returns ``(coverage_start_iso, coverage_end_iso)`` when valid.
    Raises ``GtfsValidationError`` on any failure.
    """
    if not zip_path.is_file():
        raise GtfsValidationError("GTFS archive file does not exist.")
    try:
        with ZipFile(zip_path) as archive:
            bad_entry = archive.testzip()
            if bad_entry is not None:
                raise GtfsValidationError(f"Corrupt entry in GTFS ZIP archive: {bad_entry}")

            names = set(archive.namelist())
            missing_core = [name for name in REQUIRED_CORE_FILES if name not in names]
            if missing_core:
                raise GtfsValidationError(
                    f"Missing required GTFS file(s): {', '.join(missing_core)}."
                )
            if not any(name in names for name in CALENDAR_FILES):
                raise GtfsValidationError(
                    "GTFS archive must contain calendar.txt or calendar_dates.txt."
                )

            # Verify core tables parse cleanly and contain usable rail schedule data.
            routes = read_gtfs_table(archive, "routes.txt")
            if "route_id" not in routes or "route_type" not in routes:
                raise GtfsValidationError("routes.txt is missing required columns.")
            rail_routes = routes.loc[routes["route_type"].isin(["0", "1", "2"]), ["route_id"]]
            if rail_routes.empty:
                raise GtfsValidationError("GTFS feed contains no rail routes (route_type 0, 1, or 2).")

            trips = read_gtfs_table(archive, "trips.txt")
            if "trip_id" not in trips or "route_id" not in trips or "service_id" not in trips:
                raise GtfsValidationError("trips.txt is missing required columns.")
            rail_trips = trips.loc[trips["route_id"].isin(rail_routes["route_id"])]
            if rail_trips.empty:
                raise GtfsValidationError("GTFS feed contains no rail trips.")

            stops = read_gtfs_table(
                archive,
                "stops.txt",
                usecols=lambda col: col in {"stop_id", "stop_name"},
            )
            if stops.empty or "stop_id" not in stops:
                raise GtfsValidationError("stops.txt is empty or missing stop_id.")

            stop_times_cols = {"trip_id", "stop_id", "departure_time"}
            stop_times = read_gtfs_table(
                archive,
                "stop_times.txt",
                usecols=lambda col: col in stop_times_cols,
            )
            if not stop_times_cols.issubset(stop_times.columns):
                raise GtfsValidationError("stop_times.txt is missing required columns.")
            rail_stop_rows = stop_times.loc[stop_times["trip_id"].isin(rail_trips["trip_id"])]
            if rail_stop_rows.empty:
                raise GtfsValidationError("GTFS feed contains no rail stop times.")

            # Validate coverage date range using the same rules as service_calendar.py.
            calendar = _optional_table(archive, "calendar.txt")
            exceptions = _optional_table(archive, "calendar_dates.txt")
            info = _optional_table(archive, "feed_info.txt")
            coverage = compute_feed_coverage(calendar, exceptions, info)
            return coverage.start_date.isoformat(), coverage.end_date.isoformat()
    except GtfsValidationError:
        raise
    except (BadZipFile, OSError, KeyError, ValueError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise GtfsValidationError(f"Invalid GTFS archive: {exc}") from exc


def _record_error(
    config: GtfsUpdaterConfig,
    metadata: dict,
    checked_at: str,
    message: str,
) -> UpdateResult:
    updated_meta = {
        **metadata,
        "source_url": config.source_url,
        "last_check": checked_at,
        "status": "error",
        "last_error": message,
    }
    try:
        _write_metadata(config, updated_meta)
    except OSError:
        logger.warning("Failed to persist GTFS error metadata.")
    return UpdateResult(status="error", updated=False, message=message, metadata=updated_meta)


def update_gtfs_feed(
    config: GtfsUpdaterConfig | None = None,
    *,
    force: bool = False,
    transport: httpx.BaseTransport | None = None,
    timeout: httpx.Timeout | None = None,
) -> UpdateResult:
    """Safely download, validate, and atomically apply an updated GTFS ZIP feed.

    - Uses ``If-None-Match`` / ``If-Modified-Since`` conditional GET headers when
      metadata exists (note: uses GET, never HEAD, since DART returns 404 on HEAD).
    - Falls back to SHA-256 content comparison when HTTP validators are absent.
    - Never overwrites an existing working feed on network or validation failure.
    - Prevents concurrent update attempts with a non-blocking process lock.
    """
    cfg = config or load_config()
    if not _update_lock.acquire(blocking=False):
        meta = read_metadata(cfg)
        return UpdateResult(
            status="skipped_locked",
            updated=False,
            message="A GTFS feed update is already in progress.",
            metadata=meta,
        )

    tmp_path: Path | None = None
    try:
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        checked_at = _utc_now_iso()
        metadata = read_metadata(cfg)
        feed_exists = cfg.feed_path.is_file()

        headers = {"User-Agent": "Headway/1.0 (+https://github.com/rahemans/Headway)"}
        if feed_exists and not force:
            if metadata.get("etag"):
                headers["If-None-Match"] = str(metadata["etag"])
            if metadata.get("last_modified"):
                headers["If-Modified-Since"] = str(metadata["last_modified"])

        request_timeout = timeout or httpx.Timeout(20.0, read=60.0)
        try:
            with httpx.Client(
                follow_redirects=True,
                timeout=request_timeout,
                transport=transport,
            ) as client:
                with client.stream("GET", cfg.source_url, headers=headers) as response:
                    if response.status_code == 304 and feed_exists:
                        updated_meta = {
                            **metadata,
                            "source_url": cfg.source_url,
                            "last_check": checked_at,
                            "status": "unchanged",
                            "last_error": None,
                        }
                        _write_metadata(cfg, updated_meta)
                        return UpdateResult(
                            status="unchanged",
                            updated=False,
                            message="GTFS feed is unchanged (HTTP 304 Not Modified).",
                            metadata=updated_meta,
                        )

                    if response.status_code != 200:
                        return _record_error(
                            cfg,
                            metadata,
                            checked_at,
                            f"Feed download failed with HTTP {response.status_code}.",
                        )

                    etag = response.headers.get("etag")
                    last_modified = response.headers.get("last-modified")
                    digest = hashlib.sha256()
                    total_bytes = 0

                    with tempfile.NamedTemporaryFile(
                        mode="wb",
                        dir=cfg.data_dir,
                        prefix=".dart_gtfs_",
                        suffix=".tmp",
                        delete=False,
                    ) as tmp_file:
                        tmp_path = Path(tmp_file.name)
                        for chunk in response.iter_bytes(chunk_size=CHUNK_SIZE):
                            if not chunk:
                                continue
                            total_bytes += len(chunk)
                            if total_bytes > MAX_DOWNLOAD_BYTES:
                                return _record_error(
                                    cfg,
                                    metadata,
                                    checked_at,
                                    "Downloaded GTFS feed exceeded the maximum allowed size.",
                                )
                            digest.update(chunk)
                            tmp_file.write(chunk)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("GTFS download failed: %s", exc)
            return _record_error(
                cfg,
                metadata,
                checked_at,
                f"Failed to download GTFS feed: {exc.__class__.__name__}.",
            )

        new_sha256 = digest.hexdigest()
        existing_sha256 = metadata.get("sha256")
        if feed_exists and not existing_sha256:
            try:
                existing_sha256 = _compute_sha256(cfg.feed_path)
            except OSError:
                existing_sha256 = None

        if feed_exists and not force and existing_sha256 and new_sha256 == existing_sha256:
            updated_meta = {
                **metadata,
                "source_url": cfg.source_url,
                "last_check": checked_at,
                "etag": etag or metadata.get("etag"),
                "last_modified": last_modified or metadata.get("last_modified"),
                "sha256": new_sha256,
                "status": "unchanged",
                "last_error": None,
            }
            _write_metadata(cfg, updated_meta)
            return UpdateResult(
                status="unchanged",
                updated=False,
                message="GTFS feed content hash is unchanged.",
                metadata=updated_meta,
            )

        # Validate integrity, required files, and parseability BEFORE replacing working feed.
        try:
            coverage_start, coverage_end = validate_gtfs_archive(tmp_path)
        except GtfsValidationError as exc:
            logger.warning("Downloaded GTFS feed rejected: %s", exc)
            return _record_error(cfg, metadata, checked_at, str(exc))

        # Atomic replacement inside the same directory ensures in-flight readers stay safe.
        tmp_path.replace(cfg.feed_path)
        tmp_path = None

        updated_meta = {
            "source_url": cfg.source_url,
            "last_successful_download": checked_at,
            "last_check": checked_at,
            "etag": etag,
            "last_modified": last_modified,
            "sha256": new_sha256,
            "coverage_start": coverage_start,
            "coverage_end": coverage_end,
            "status": "updated",
            "last_error": None,
        }
        _write_metadata(cfg, updated_meta)
        logger.info(
            "Updated GTFS feed (%s through %s, sha256=%s).",
            coverage_start,
            coverage_end,
            new_sha256[:12],
        )
        return UpdateResult(
            status="updated",
            updated=True,
            message=f"Updated GTFS feed ({coverage_start} through {coverage_end}).",
            metadata=updated_meta,
        )
    finally:
        if tmp_path is not None and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        _update_lock.release()


def ensure_local_feed(
    config: GtfsUpdaterConfig | None = None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> UpdateResult | None:
    """Validate existing local feed on startup, downloading only if missing or invalid."""
    cfg = config or load_config()
    if cfg.feed_path.is_file():
        try:
            coverage_start, coverage_end = validate_gtfs_archive(cfg.feed_path)
            meta = read_metadata(cfg)
            if not meta.get("sha256") or not meta.get("coverage_start") or meta.get("status") == "missing":
                meta = {
                    **meta,
                    "source_url": cfg.source_url,
                    "sha256": meta.get("sha256") or _compute_sha256(cfg.feed_path),
                    "coverage_start": coverage_start,
                    "coverage_end": coverage_end,
                    "status": "ready",
                }
                _write_metadata(cfg, meta)
            return None
        except GtfsValidationError as exc:
            logger.warning("Local GTFS feed is invalid (%s); attempting download.", exc)

    return update_gtfs_feed(cfg, force=True, transport=transport)


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _delay_for_status(config: GtfsUpdaterConfig, status: str) -> float:
    if status in {"updated", "unchanged", "ready"}:
        return float(config.update_interval_seconds)
    # On error or skipped_locked, retry after the shorter retry interval
    # (capped at update_interval_seconds if the caller configured a shorter cycle).
    return float(min(config.retry_interval_seconds, config.update_interval_seconds))


def seconds_until_next_check(
    config: GtfsUpdaterConfig,
    *,
    metadata: dict | None = None,
    now: datetime | None = None,
) -> float:
    """Return how long to wait before the next automatic GTFS check.

    - Uses ``update_interval_seconds`` after ``updated``/``unchanged``/``ready``
      so restarts do not trigger redundant checks.
    - Uses ``retry_interval_seconds`` after ``error`` so failed checks retry
      promptly without hammering DART on rapid restart loops.
    """
    if config.update_interval_seconds <= 0:
        return float(config.update_interval_seconds)
    meta = metadata if metadata is not None else read_metadata(config)
    status = str(meta.get("status") or "")
    if status not in {"updated", "unchanged", "ready", "error"}:
        return 0.0
    interval = _delay_for_status(config, status)
    last_ts = _parse_iso_utc(meta.get("last_check")) or _parse_iso_utc(meta.get("last_successful_download"))
    if last_ts is None:
        return 0.0
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    elapsed = (current - last_ts).total_seconds()
    if elapsed < 0:
        # Clock skew guard: do not skip checks indefinitely if system clock moves backward.
        return interval
    remaining = interval - elapsed
    return remaining if remaining > 0 else 0.0


def start_background_updater(
    config: GtfsUpdaterConfig | None = None,
    *,
    initial_status: str | None = None,
    skip_immediate_check: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> tuple[threading.Event, threading.Thread | None]:
    """Start a daemon thread that checks for GTFS updates on the configured interval."""
    cfg = config or load_config()
    stop_event = threading.Event()
    if cfg.update_interval_seconds <= 0:
        return stop_event, None

    if initial_status is not None:
        initial_delay = _delay_for_status(cfg, initial_status)
    elif skip_immediate_check:
        initial_delay = float(cfg.update_interval_seconds)
    else:
        initial_delay = seconds_until_next_check(cfg)

    def _loop() -> None:
        delay = initial_delay
        while not stop_event.wait(delay):
            try:
                result = update_gtfs_feed(cfg, transport=transport)
                logger.info("Scheduled GTFS check: %s (%s)", result.status, result.message)
                delay = _delay_for_status(cfg, result.status)
            except Exception:  # pragma: no cover - defensive guard for daemon thread
                logger.exception("Unexpected error during scheduled GTFS update check.")
                delay = _delay_for_status(cfg, "error")

    thread = threading.Thread(target=_loop, name="headway-gtfs-updater", daemon=True)
    thread.start()
    return stop_event, thread


def main() -> int:
    parser = argparse.ArgumentParser(description="Manually check and refresh the DART GTFS feed.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Download and validate even if ETag, Last-Modified, or hash matches.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    result = update_gtfs_feed(force=args.force)
    print(f"Status: {result.status}")
    print(f"Message: {result.message}")
    meta = result.metadata
    if meta.get("coverage_start") and meta.get("coverage_end"):
        print(f"Coverage: {meta['coverage_start']} through {meta['coverage_end']}")
    if meta.get("sha256"):
        print(f"SHA-256: {meta['sha256']}")
    return 0 if result.status != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
