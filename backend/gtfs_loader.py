from contextlib import contextmanager
from functools import lru_cache
import os
from os import fstat
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

import pandas as pd

_env_gtfs_dir = os.environ.get("HEADWAY_GTFS_DIR", "").strip()
GTFS_PATH = (
    Path(_env_gtfs_dir).expanduser().resolve() / "dart_gtfs.zip"
    if _env_gtfs_dir
    else Path(__file__).resolve().parent.parent / "dart_gtfs.zip"
)


class FeedVersion(NamedTuple):
    path: Path
    signature: tuple[int, int, int, int]


class FeedChangedError(RuntimeError):
    """The GTFS ZIP was replaced while a request was using it."""


def _signature(stat):
    # Exclude st_ctime_ns: on Windows, Path.stat() and os.fstat() can disagree on it.
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def get_feed_version():
    """Identify the current ZIP without reading its contents."""
    path = GTFS_PATH.resolve()
    return FeedVersion(path, _signature(path.stat()))


@contextmanager
def open_feed(version):
    """Keep one ZIP open for a read and reject a file that changed mid-read."""
    with version.path.open("rb") as file:
        if _signature(fstat(file.fileno())) != version.signature:
            raise FeedChangedError("GTFS ZIP changed during the request. Retry with the new feed.")
        with ZipFile(file) as archive:
            yield archive
        if _signature(fstat(file.fileno())) != version.signature:
            raise FeedChangedError("GTFS ZIP changed during the request. Retry with the new feed.")


def read_gtfs_table(archive, filename, **options):
    with archive.open(filename) as file:
        return pd.read_csv(file, dtype=str, **options)


@lru_cache(maxsize=8)
def _cached_table(version, filename):
    with open_feed(version) as archive:
        return read_gtfs_table(archive, filename)


def load_gtfs_table(filename):
    """Return an independent copy of a table from the current feed."""
    return _cached_table(get_feed_version(), filename).copy()


if __name__ == "__main__":
    routes = load_gtfs_table("routes.txt")

    rail_routes = routes[routes["route_type"].isin(["0", "1", "2"])]

    print("Rail routes:")
    print(
        rail_routes[
            ["route_id", "route_short_name", "route_long_name", "route_type"]
        ].to_string(index=False)
    )
