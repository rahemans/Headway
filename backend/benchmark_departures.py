"""Time the same scheduled UT Dallas lookup in fresh and warmed processes."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch
from zoneinfo import ZoneInfo


STOP_IDS = ("33598", "34288")
NOW = datetime(2026, 11, 28, 12, 0, 15, tzinfo=ZoneInfo("America/Chicago"))


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def measure_worker(backend_dir, warm_runs):
    sys.path.insert(0, str(backend_dir))
    import departures

    timings = []
    with patch.object(departures, "datetime", FixedDatetime):
        for _ in range(warm_runs + 1):
            start = perf_counter()
            result = departures.get_upcoming_departures(STOP_IDS)
            timings.append(perf_counter() - start)

    schedule = departures.get_station_departures(STOP_IDS, NOW.date())
    digest = hashlib.sha256(
        result.to_json(orient="records", date_format="iso").encode()
    ).hexdigest()
    print(json.dumps({
        "cold": timings[0], "warm": timings[1:],
        "schedule_rows": len(schedule), "upcoming_rows": len(result),
        "result_sha256": digest,
    }))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-dir", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--processes", type=int, default=5)
    parser.add_argument("--warm-runs", type=int, default=5)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.processes < 1 or args.warm_runs < 1:
        parser.error("--processes and --warm-runs must be positive")
    if args.worker:
        measure_worker(args.backend_dir.resolve(), args.warm_runs)
        return

    cold, warm = [], []
    outputs = set()
    for _ in range(args.processes):
        result = subprocess.check_output([
            sys.executable, __file__, "--worker", "--warm-runs", str(args.warm_runs),
            "--backend-dir", str(args.backend_dir.resolve()),
        ], text=True)
        sample = json.loads(result)
        cold.append(sample["cold"])
        warm.extend(sample["warm"])
        outputs.add((sample["schedule_rows"], sample["upcoming_rows"], sample["result_sha256"]))

    if len(outputs) != 1:
        raise RuntimeError("Benchmark results differed between processes")
    schedule_rows, upcoming_rows, digest = outputs.pop()
    print(f"UT Dallas at {NOW.isoformat()} | {schedule_rows} scheduled | {upcoming_rows} upcoming")
    for label, samples in [("Cold", cold), ("Warm", warm)]:
        print(f"{label}: {median(samples):.6f} s median "
              f"({min(samples):.6f}–{max(samples):.6f} s, n={len(samples)})")
    print(f"Upcoming result SHA-256: {digest}")


if __name__ == "__main__":
    main()
