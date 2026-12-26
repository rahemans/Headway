from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from gtfs_loader import get_feed_version, open_feed, read_gtfs_table


DALLAS_TIMEZONE = ZoneInfo("America/Chicago")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class FeedDateError(ValueError):
    """The requested date is outside the feed's schedule coverage."""


@dataclass(frozen=True)
class FeedCoverage:
    start_date: date
    end_date: date

    def includes(self, service_date):
        return self.start_date <= service_date <= self.end_date

    def validate(self, service_date):
        if not self.includes(service_date):
            raise FeedDateError(
                f"GTFS does not cover {service_date}. "
                f"Schedule coverage is {self.start_date} through {self.end_date} (inclusive)."
            )


def _optional_table(archive, filename):
    if filename in archive.namelist():
        return read_gtfs_table(archive, filename)
    return None


def _parse_date(value):
    return datetime.strptime(value, "%Y%m%d").date()


def _declared_date(info, field):
    if info is None or info.empty or field not in info:
        return None

    value = info[field].dropna()
    return _parse_date(value.iloc[0]) if not value.empty else None


def compute_feed_coverage(calendar, exceptions, info) -> FeedCoverage:
    """Derive inclusive coverage dates from feed_info, calendar, and calendar_dates."""
    starts, ends = [], []
    if calendar is not None and not calendar.empty:
        starts.append(_parse_date(calendar["start_date"].min()))
        ends.append(_parse_date(calendar["end_date"].max()))
    if exceptions is not None and not exceptions.empty:
        added_dates = exceptions.loc[exceptions["exception_type"] == "1", "date"]
        if not added_dates.empty:
            starts.append(_parse_date(added_dates.min()))
            ends.append(_parse_date(added_dates.max()))

    start = _declared_date(info, "feed_start_date") or min(starts, default=None)
    end = _declared_date(info, "feed_end_date") or max(ends, default=None)
    if start is None or end is None or start > end:
        raise ValueError("GTFS feed does not have a valid schedule coverage period.")
    return FeedCoverage(start, end)


@lru_cache(maxsize=1)
def _calendar_data(version):
    with open_feed(version) as archive:
        calendar = _optional_table(archive, "calendar.txt")
        exceptions = _optional_table(archive, "calendar_dates.txt")
        info = _optional_table(archive, "feed_info.txt")

    return calendar, exceptions, compute_feed_coverage(calendar, exceptions, info)


def get_feed_coverage(version=None):
    """Use publisher dates when supplied, otherwise infer them from service dates."""
    return _calendar_data(version or get_feed_version())[2]


@lru_cache(maxsize=128)
def _active_services(version, service_date):
    calendar, exceptions, coverage = _calendar_data(version)
    coverage.validate(service_date)
    date_string = service_date.strftime("%Y%m%d")
    weekday = WEEKDAYS[service_date.weekday()]
    service_ids = set()

    if calendar is not None:
        regular = (
            (calendar["start_date"] <= date_string)
            & (calendar["end_date"] >= date_string)
            & (calendar[weekday] == "1")
        )
        service_ids.update(calendar.loc[regular, "service_id"])

    if exceptions is not None:
        daily = exceptions.loc[exceptions["date"] == date_string]
        service_ids.update(daily.loc[daily["exception_type"] == "1", "service_id"])
        service_ids.difference_update(daily.loc[daily["exception_type"] == "2", "service_id"])

    return frozenset(service_ids)


def get_active_services(service_date):
    return set(_active_services(get_feed_version(), service_date))


if __name__ == "__main__":
    today = datetime.now(DALLAS_TIMEZONE).date()
    print("Date:", today)
    print("Day:", today.strftime("%A"))
    try:
        print("Active services:", sorted(get_active_services(today)))
    except FeedDateError as error:
        raise SystemExit(str(error)) from None
