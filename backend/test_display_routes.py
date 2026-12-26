"""Regression tests for DART rail display geometry (build_display_routes.py)."""

from collections import defaultdict
import json
import math
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_display_routes as bdr

DISPLAY_PATH = ROOT / "frontend" / "public" / "rail_display.geojson"
STATIONS_PATH = ROOT / "frontend" / "public" / "rail_stations.geojson"


def _dist_m(a, b):
    cos_lat = math.cos(math.radians((a[1] + b[1]) / 2.0))
    return math.hypot((b[0] - a[0]) * 111_320.0 * cos_lat, (b[1] - a[1]) * 111_320.0)


def _turn_deg(a, b, c):
    cos_lat = math.cos(math.radians(b[1]))
    v1x, v1y = (b[0] - a[0]) * cos_lat, b[1] - a[1]
    v2x, v2y = (c[0] - b[0]) * cos_lat, c[1] - b[1]
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 == 0.0 or l2 == 0.0:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))))


class DisplayRoutesRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.geojson = json.loads(DISPLAY_PATH.read_text(encoding="utf-8"))
        cls.features = cls.geojson["features"]
        cls.stations = json.loads(STATIONS_PATH.read_text(encoding="utf-8"))["features"]
        with ZipFile(bdr.GTFS_ZIP) as archive:
            cls.raw_shapes = bdr._load_canonical_shapes(archive)
        cls.cleaned_shapes = {
            line: bdr._clean_raw_shape(pts) for line, pts in cls.raw_shapes.items()
        }

    def test_all_six_canonical_lines_and_colors(self):
        seen = {(f["properties"]["line"], f["properties"]["color"]) for f in self.features}
        expected = {(line, color) for line, (_, color) in bdr.CANONICAL_SHAPES.items()}
        self.assertEqual(seen, expected)

    def test_no_duplicate_features(self):
        seen = set()
        for f in self.features:
            p = f["properties"]
            key = (
                p["line"],
                p["offset_slot"],
                tuple(tuple(pt) for pt in f["geometry"]["coordinates"]),
            )
            self.assertNotIn(key, seen, f"Duplicate feature for {p['line']} slot={p['offset_slot']}")
            seen.add(key)

    def test_no_micro_reversal_spikes(self):
        for f in self.features:
            coords = f["geometry"]["coordinates"]
            for i in range(1, len(coords) - 1):
                ang = _turn_deg(coords[i - 1], coords[i], coords[i + 1])
                step = min(_dist_m(coords[i - 1], coords[i]), _dist_m(coords[i], coords[i + 1]))
                if ang >= 135.0 and step <= 10.0:
                    self.fail(
                        f"Micro-reversal in {f['properties']['line']} at {coords[i]}: "
                        f"{ang:.1f}deg step={step:.1f}m"
                    )

    def test_exact_gtfs_alignment_within_tolerance(self):
        # Every displayed vertex must stay close to its canonical GTFS shape
        # (BLUE may snap up to 120m along the raw GTFS Cedars shortcut bug B[260..280]).
        for f in self.features:
            line = f["properties"]["line"]
            ref = self.raw_shapes[line]
            limit = 125.0 if line == "BLUE" else 20.0
            for pt in f["geometry"]["coordinates"]:
                d = bdr._point_to_polyline_dist(pt, ref)
                self.assertLessEqual(
                    d,
                    limit,
                    f"{line} vertex {pt} drifted {d:.1f}m from raw GTFS shape",
                )

    def test_topology_green_only_east_and_silver_north(self):
        # Deep Ellum, Baylor, Fair Park: only GREEN serves the east branch.
        east_lines = set()
        for f in self.features:
            if any(x > -96.790 and 32.775 < y < 32.787 for x, y in f["geometry"]["coordinates"]):
                east_lines.add(f["properties"]["line"])
        self.assertEqual(east_lines, {"GREEN"})

        # Silver Line never appears near downtown Dallas.
        silver_min_lat = min(
            y
            for f in self.features
            if f["properties"]["line"] == "SILVER"
            for _, y in f["geometry"]["coordinates"]
        )
        self.assertGreater(silver_min_lat, 32.90)

    def test_west_end_wye_and_bachman_exact_shared_switches(self):
        trunk_4 = [f for f in self.features if f["properties"]["shared_count"] == 4]
        self.assertEqual(len(trunk_4), 4)
        # Exact shared switch coordinates from GTFS (no 22m curve chopping!).
        start_pt = trunk_4[0]["geometry"]["coordinates"][0]
        end_pt = trunk_4[0]["geometry"]["coordinates"][-1]
        self.assertLess(_dist_m(start_pt, (-96.80869, 32.780369)), 2.0)
        self.assertLess(_dist_m(end_pt, (-96.79318, 32.78757)), 2.0)

        # Bachman split: ORANGE+GREEN share exact switch (-96.87820, 32.85647).
        og = [
            f for f in self.features
            if tuple(f["properties"]["shared_lines"]) == ("ORANGE", "GREEN")
            and not f["properties"].get("is_taper")
        ]
        self.assertGreaterEqual(len(og), 2)
        self.assertTrue(
            any(_dist_m(f["geometry"]["coordinates"][0], (-96.87820, 32.85647)) < 2.0 for f in og)
        )

    def test_smooth_same_line_offset_transitions(self):
        by_line = defaultdict(list)
        for f in self.features:
            by_line[f["properties"]["line"]].append(f)

        for line, segs in by_line.items():
            for i in range(len(segs)):
                for j in range(i + 1, len(segs)):
                    sa = segs[i]["properties"]["offset_slot"]
                    sb = segs[j]["properties"]["offset_slot"]
                    if abs(sa - sb) <= 0.25:
                        continue
                    ca = segs[i]["geometry"]["coordinates"]
                    cb = segs[j]["geometry"]["coordinates"]
                    for pa in (ca[0], ca[-1]):
                        for pb in (cb[0], cb[-1]):
                            self.assertGreater(
                                _dist_m(pa, pb),
                                2.0,
                                f"Abrupt {line} offset jump {sa}->{sb} at {pa}",
                            )

    def test_all_stations_near_network_lines(self):
        by_line = defaultdict(list)
        for f in self.features:
            by_line[f["properties"]["line"]].append(f["geometry"]["coordinates"])

        for st in self.stations:
            pt = st["geometry"]["coordinates"]
            # Check station sits near at least one displayed line polyline.
            min_d = min(
                bdr._point_to_polyline_dist(pt, coords)
                for coords_list in by_line.values()
                for coords in coords_list
            )
            self.assertLessEqual(
                min_d,
                60.0,
                f"Station {st['properties']['name']} is {min_d:.1f}m from nearest track",
            )


if __name__ == "__main__":
    unittest.main()
