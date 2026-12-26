"""Build clean, continuous, parallel rail display geometry from DART GTFS.

Produces ``frontend/public/rail_display.geojson`` using one canonical revenue
shape per rail line (excluding rare yard pull-outs/reroutes such as the handful
of Red/Blue/Orange trips to Fair Park). Shared corridors snap to a single
deduplicated, gently smoothed centerline oriented consistently in the forward
trunk direction so MapLibre's ``line-offset`` produces smooth, equidistant
parallel tracks without flipping, z-fighting, or angular corner spikes.

Uses only the Python standard library.
"""

from collections import defaultdict
import csv
import io
import json
import math
from pathlib import Path
from zipfile import ZipFile


PROJECT_DIR = Path(__file__).resolve().parent
GTFS_ZIP = PROJECT_DIR / "dart_gtfs.zip"
STATIONS_PATH = PROJECT_DIR / "frontend" / "public" / "rail_stations.geojson"
OUTPUT_FILE = PROJECT_DIR / "frontend" / "public" / "rail_display.geojson"

# Canonical revenue shapes representing the official DART rail topology:
# - Red, Blue, and Orange serve Pearl/Arts -> Cityplace/Uptown (not Deep Ellum).
# - Orange includes the regular weekday peak extension north to Parker Road.
# - Green is the sole line on Pearl/Arts -> Deep Ellum -> Baylor -> Fair Park -> Buckner.
# - Silver runs DFW Terminal B <-> Shiloh Rd; TRE runs EBJ Union <-> T&P Station.
CANONICAL_SHAPES = {
    "RED": ("149290", "#FD3E3E"),
    "BLUE": ("149219", "#198BC3"),
    "GREEN": ("149237", "#006F38"),
    "ORANGE": ("149265", "#F68B1F"),
    "SILVER": ("149306", "#C0C0C0"),
    "TRE": ("149318", "#112458"),
}

# Slot ordering from LEFT (-, negative line-offset) to RIGHT (+, positive line-offset)
# when facing along each shared corridor's canonical forward direction.
# This matches the official DART map topology and eliminates unnecessary crossings:
#   - 8th & Corinth -> West End (north): RED (west -> Westmoreland), BLUE (east -> UNT)
#   - Bachman -> West End (southeast):   GREEN (NE -> Carrollton), ORANGE (SW -> DFW)
#   - West End -> Pearl/Arts (east/NE):  ORANGE, RED, BLUE, GREEN (peels SE -> Deep Ellum)
#   - Pearl/Arts -> Mockingbird (north): ORANGE, RED, BLUE (peels E -> Rowlett)
#   - Mockingbird -> Parker Rd (north):  ORANGE (west), RED (east)
SLOT_ORDER = ("ORANGE", "RED", "BLUE", "GREEN", "SILVER", "TRE")
CORRIDOR_ORDER_OVERRIDES = {
    frozenset(("GREEN", "ORANGE")): ("GREEN", "ORANGE"),
}

# Minimum vertex spacing in meters to strip micro-duplicate GTFS points that
# cause sharp MapLibre line-offset spikes.
MIN_POINT_SPACING_METERS = 8.0
# Light Chaikin corner smoothing only on vertices bent more than ~12 degrees.
SMOOTH_ANGLE_THRESHOLD_DEG = 12.0
SMOOTH_PASSES = 1
SAME_NAME_RADIUS_METERS = 300.0


def _dist_meters(a, b):
    cos_lat = math.cos(math.radians((a[1] + b[1]) / 2.0))
    return math.hypot((b[0] - a[0]) * 111_320.0 * cos_lat, (b[1] - a[1]) * 111_320.0)


def _name_key(name):
    return " ".join(name.casefold().split())


def _load_station_lookup(archive):
    features = json.loads(STATIONS_PATH.read_text(encoding="utf-8"))["features"]
    catalog = {}
    for feat in features:
        props = feat["properties"]
        lon, lat = feat["geometry"]["coordinates"]
        catalog[props["stop_id"]] = (props["name"], float(lon), float(lat))

    with archive.open("stops.txt") as raw:
        stops = list(csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8")))

    by_name = defaultdict(list)
    for stop in stops:
        by_name[_name_key(stop.get("stop_name", ""))].append(stop)

    stop_to_station = {}
    for sid, (name, slon, slat) in catalog.items():
        stop_to_station[sid] = sid
        for stop in by_name[_name_key(name)]:
            if not stop.get("stop_lat") or not stop.get("stop_lon"):
                continue
            lat, lon = float(stop["stop_lat"]), float(stop["stop_lon"])
            if _dist_meters((slon, slat), (lon, lat)) <= SAME_NAME_RADIUS_METERS:
                stop_to_station[stop["stop_id"]] = sid
    return catalog, stop_to_station


def _load_canonical_data(archive, catalog, stop_to_station):
    shape_ids = {sh for sh, _ in CANONICAL_SHAPES.values()}

    # Load one representative trip per canonical shape.
    trip_by_shape = {}
    with archive.open("trips.txt") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8")):
            sh = row.get("shape_id", "")
            if sh in shape_ids and sh not in trip_by_shape:
                trip_by_shape[sh] = row["trip_id"]

    needed_trips = set(trip_by_shape.values())
    stop_seq = defaultdict(list)
    with archive.open("stop_times.txt") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8")):
            tid = row["trip_id"]
            if tid in needed_trips:
                sid = stop_to_station.get(row["stop_id"])
                if sid:
                    stop_seq[tid].append((int(row["stop_sequence"]), sid))

    shapes = defaultdict(list)
    with archive.open("shapes.txt") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8")):
            sh = row["shape_id"]
            if sh in shape_ids:
                shapes[sh].append((
                    int(row["shape_pt_sequence"]),
                    float(row["shape_pt_lon"]),
                    float(row["shape_pt_lat"]),
                ))

    line_stations = {}
    line_shapes = {}
    for line, (sh, _) in CANONICAL_SHAPES.items():
        tid = trip_by_shape[sh]
        ordered_stops = [sid for _, sid in sorted(stop_seq[tid])]
        # Remove consecutive duplicates if any.
        deduped = []
        for sid in ordered_stops:
            if not deduped or deduped[-1] != sid:
                deduped.append(sid)
        line_stations[line] = deduped
        line_shapes[line] = [(lon, lat) for _, lon, lat in sorted(shapes[sh])]

    return line_stations, line_shapes


def _remove_micro_segments(coords, min_spacing=MIN_POINT_SPACING_METERS):
    if len(coords) <= 2:
        return coords
    cleaned = [coords[0]]
    for pt in coords[1:-1]:
        if _dist_meters(cleaned[-1], pt) >= min_spacing:
            cleaned.append(pt)
    if _dist_meters(cleaned[-1], coords[-1]) < 1.0 and len(cleaned) > 1:
        cleaned[-1] = coords[-1]
    else:
        cleaned.append(coords[-1])
    return cleaned


def _clip_segment(shape_pts, a_coord, b_coord):
    start_idx = min(range(len(shape_pts)), key=lambda i: _dist_meters(shape_pts[i], a_coord))
    end_idx = min(range(len(shape_pts)), key=lambda i: _dist_meters(shape_pts[i], b_coord))
    if start_idx == end_idx:
        return [a_coord, b_coord]
    if start_idx < end_idx:
        interior = shape_pts[start_idx + 1:end_idx]
    else:
        interior = list(reversed(shape_pts[end_idx + 1:start_idx]))
    return _remove_micro_segments([a_coord, *interior, b_coord])


def _turn_angle_deg(a, b, c):
    cos_lat = math.cos(math.radians(b[1]))
    v1x, v1y = (b[0] - a[0]) * cos_lat, b[1] - a[1]
    v2x, v2y = (c[0] - b[0]) * cos_lat, c[1] - b[1]
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 == 0 or l2 == 0:
        return 0.0
    dot = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
    return math.degrees(math.acos(dot))


def _smooth_gentle(coords, passes=SMOOTH_PASSES):
    """Apply selective Chaikin corner rounding while preserving endpoints & alignment."""
    result = list(coords)
    for _ in range(passes):
        if len(result) <= 2:
            break
        nxt = [result[0]]
        for i in range(1, len(result) - 1):
            a, b, c = result[i - 1], result[i], result[i + 1]
            angle = _turn_angle_deg(a, b, c)
            seg_a = _dist_meters(a, b)
            seg_b = _dist_meters(b, c)
            if angle >= SMOOTH_ANGLE_THRESHOLD_DEG and seg_a > 12.0 and seg_b > 12.0:
                # Subtle 20% pull from each neighbor rounds angular corners without cutting blocks.
                q = (b[0] * 0.80 + a[0] * 0.20, b[1] * 0.80 + a[1] * 0.20)
                r = (b[0] * 0.80 + c[0] * 0.20, b[1] * 0.80 + c[1] * 0.20)
                nxt.append(q)
                nxt.append(r)
            else:
                nxt.append(b)
        nxt.append(result[-1])
        result = _remove_micro_segments(nxt, min_spacing=6.0)
    return result


def _orient_edge(a, b, line_stations):
    """Orient each shared edge in a consistent forward flow across all serving lines."""
    # Prefer the exact travel order of RED, BLUE, ORANGE, GREEN (in that order).
    # For our canonical shapes, RED/BLUE/ORANGE all run S/W -> downtown -> N/E!
    for pref in ("RED", "BLUE", "ORANGE", "GREEN", "SILVER", "TRE"):
        seq = line_stations[pref]
        for u, v in zip(seq, seq[1:]):
            if u == a and v == b:
                return (a, b)
            if u == b and v == a:
                return (b, a)
    return tuple(sorted((a, b)))


def _ordered_lines(line_set):
    frozen = frozenset(line_set)
    if frozen in CORRIDOR_ORDER_OVERRIDES:
        return list(CORRIDOR_ORDER_OVERRIDES[frozen])
    return sorted(line_set, key=lambda name: SLOT_ORDER.index(name))


def _point_to_polyline_closest(pt, polyline):
    best_dist = float("inf")
    best_seg = 0
    cos_lat = math.cos(math.radians(pt[1]))
    px, py = pt[0] * 111_320.0 * cos_lat, pt[1] * 111_320.0
    for j in range(len(polyline) - 1):
        a, b = polyline[j], polyline[j + 1]
        ax, ay = a[0] * 111_320.0 * cos_lat, a[1] * 111_320.0
        bx, by = b[0] * 111_320.0 * cos_lat, b[1] * 111_320.0
        vx, vy = bx - ax, by - ay
        len_sq = vx * vx + vy * vy
        t = 0.0 if len_sq == 0 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / len_sq))
        d = math.hypot(px - (ax + t * vx), py - (ay + t * vy))
        if d < best_dist:
            best_dist = d
            best_seg = j
    return best_dist, best_seg


def _extend_y_junctions(corridors, tolerance_m=22.0):
    """Extend each shared trunk past its station dot to the true rail switch/wye.

    At West End, Pearl/Arts, SMU/Mockingbird, Bachman, and 8th & Corinth, the
    two departing branches physically share track for 150-360 m beyond the
    station marker before diverging. Extending the trunk to that split point
    keeps all parallel lines visible instead of stacking one branch over another.
    """
    def find_corridor(lines_key, station_id, must_be_start):
        for idx, (lines, start_id, end_id, _) in enumerate(corridors):
            if tuple(lines) != lines_key:
                continue
            if must_be_start and start_id == station_id:
                return idx
            if not must_be_start and end_id == station_id:
                return idx
        return None

    junctions = [
        # (trunk_lines, station_id, branch_a_lines, branch_a_is_start, branch_b_lines, branch_b_is_start, extend_at_trunk_start)
        (("ORANGE", "RED", "BLUE", "GREEN"), "22749", ("GREEN", "ORANGE"), False, ("RED", "BLUE"), False, True),
        (("ORANGE", "RED", "BLUE", "GREEN"), "22752", ("ORANGE", "RED", "BLUE"), True, ("GREEN",), True, False),
        (("ORANGE", "RED", "BLUE"), "22938", ("ORANGE", "RED"), True, ("BLUE",), True, False),
        (("GREEN", "ORANGE"), "29821", ("ORANGE",), True, ("GREEN",), False, True),
        (("RED", "BLUE"), "15262", ("RED",), True, ("BLUE",), True, True),
    ]

    for trunk_key, station_id, key_a, a_at_start, key_b, b_at_start, at_trunk_start in junctions:
        ti = find_corridor(trunk_key, station_id, at_trunk_start)
        ai = find_corridor(key_a, station_id, a_at_start)
        bi = find_corridor(key_b, station_id, b_at_start)
        if ti is None or ai is None or bi is None:
            continue

        tl, ts, te, tc = corridors[ti]
        al, a_s, a_e, ac = corridors[ai]
        bl, b_s, b_e, bc = corridors[bi]

        # Orient temporary views so index 0 starts at the station marker.
        va = list(ac if a_at_start else reversed(ac))
        vb = list(bc if b_at_start else reversed(bc))

        # Walk outward from the station while branch A stays on branch B's track.
        split_a = 0
        split_b = 0
        for i in range(1, len(va)):
            dist, seg_j = _point_to_polyline_closest(va[i], vb)
            if dist <= tolerance_m and seg_j >= split_b:
                split_a = i
                split_b = seg_j
            else:
                break

        if split_a < 1:
            continue

        shared_tail = va[:split_a + 1]
        split_pt = shared_tail[-1]

        # Trim branch A and branch B back from split_pt so neither overshoots
        # and hooks sharply back into the trunk merge point.
        new_va = [split_pt, *va[split_a + 1:]]
        tail_b = vb[split_b + 1:]
        while len(tail_b) > 1 and _dist_meters(tail_b[0], split_pt) < tolerance_m * 1.15:
            tail_b = tail_b[1:]
        new_vb = [split_pt, *tail_b]
        corridors[ai] = (al, a_s, a_e, new_va if a_at_start else list(reversed(new_va)))
        corridors[bi] = (bl, b_s, b_e, new_vb if b_at_start else list(reversed(new_vb)))

        # Prepend or append the shared tail onto the trunk while keeping trunk flow intact.
        if at_trunk_start:
            new_tc = [*reversed(shared_tail), *tc[1:]]
        else:
            new_tc = [*tc[:-1], *shared_tail]
        corridors[ti] = (tl, ts, te, _smooth_gentle(new_tc))


def _split_commuter_parallel(features, tolerance_m=30.0):
    """Offset TRE and Silver cleanly beside parallel light-rail corridors.

    Without this, commuter rail (drawn at slot 0) paints directly on top of
    Orange/Red/Green/Blue along Victory/Stemmons, EBJ Union, and Cityline/Bush.
    """
    def find_feature(line_name, shared_key, from_id=None):
        for f in features:
            p = f["properties"]
            if p["line"] == line_name and tuple(p["shared_lines"]) == shared_key:
                if from_id is None or p["from_station_id"] == from_id:
                    return f
        return None

    def split_and_offset(commuter_feat, ref_coords_list, slot_value, *, bridge_gap=5, keep_under=False):
        coords = commuter_feat["geometry"]["coordinates"]
        # Tag each vertex by whether it runs parallel to any reference corridor.
        flags = [
            any(_point_to_polyline_closest(pt, rc)[0] <= tolerance_m for rc in ref_coords_list)
            for pt in coords
        ]
        if not any(flags):
            return [commuter_feat]

        # Fill short non-parallel gaps (e.g., TRE briefly swinging past the West End Wye)
        # so the offset line stays completely continuous instead of breaking into stubs.
        i = 0
        while i < len(flags):
            if not flags[i]:
                j = i
                while j < len(flags) and not flags[j]:
                    j += 1
                if i > 0 and j < len(flags) and (j - i) <= bridge_gap:
                    for k in range(i, j):
                        flags[k] = True
                i = j
            else:
                i += 1

        # Build maximal contiguous runs with identical parallel flag.
        out = []
        start = 0
        while start < len(coords) - 1:
            is_par = flags[start]
            end = start + 1
            while end < len(coords) - 1 and flags[end] == is_par:
                end += 1
            seg_coords = coords[start:end + 1]
            if len(seg_coords) >= 2:
                props = dict(commuter_feat["properties"])
                props["offset_slot"] = slot_value if is_par else 0.0
                if is_par and not keep_under:
                    props["shared_count"] = max(props["shared_count"], 2)
                out.append({
                    "type": "Feature",
                    "properties": props,
                    "geometry": {"type": "LineString", "coordinates": seg_coords},
                })
            start = end
        return out

    # 1. TRE alongside RED+BLUE (EBJ Union -> Wye) and GREEN+ORANGE (Wye -> Victory/Stemmons).
    # TRE travels EBJ -> T&P (northwest), so slot -1.5 shifts it LEFT (west / I-35E side),
    # flush alongside Orange and Red without covering either line.
    tre_feat = find_feature("TRE", ("TRE",))
    go_feat = find_feature("GREEN", ("GREEN", "ORANGE"))
    rb_feat = find_feature("RED", ("RED", "BLUE"))
    new_features = list(features)
    if tre_feat and go_feat and rb_feat:
        new_features.remove(tre_feat)
        new_features.extend(split_and_offset(
            tre_feat,
            [rb_feat["geometry"]["coordinates"], go_feat["geometry"]["coordinates"]],
            -1.5,
            bridge_gap=8,
        ))

    # 2. SILVER alongside ORANGE+RED between Cityline/Bush and 12th Street (~1.3 km).
    # Keep SILVER continuous and drawn under the Cityline/Bush station marker so the
    # transition from west (UT Dallas) to the east side (Shiloh Rd) stays clean.
    sil_feat = find_feature("SILVER", ("SILVER",))
    orr_feat = find_feature("ORANGE", ("ORANGE", "RED"))
    if sil_feat and orr_feat:
        new_features.remove(sil_feat)
        new_features.extend(split_and_offset(
            sil_feat,
            [orr_feat["geometry"]["coordinates"]],
            1.5,
            bridge_gap=4,
            keep_under=True,
        ))

    return new_features


def main():
    with ZipFile(GTFS_ZIP) as archive:
        catalog, stop_to_station = _load_station_lookup(archive)
        line_stations, line_shapes = _load_canonical_data(archive, catalog, stop_to_station)

    # Map each undirected station pair to the lines traversing it.
    pair_lines = defaultdict(set)
    pair_shape_source = {}
    for line, seq in line_stations.items():
        for a, b in zip(seq, seq[1:]):
            pair = tuple(sorted((a, b)))
            pair_lines[pair].add(line)
            if pair not in pair_shape_source:
                pair_shape_source[pair] = line

    # Orient every edge canonically and clip ONE shared centerline per edge.
    edge_coords = {}
    for pair, src_line in pair_shape_source.items():
        u, v = _orient_edge(pair[0], pair[1], line_stations)
        u_coord = (catalog[u][1], catalog[u][2])
        v_coord = (catalog[v][1], catalog[v][2])
        edge_coords[pair] = (u, v, _clip_segment(line_shapes[src_line], u_coord, v_coord))

    # Build maximal contiguous runs of edges with the exact same serving-line set.
    # Merging contiguous edges lets MapLibre draw continuous curves with zero seams.
    edges_by_lineset = defaultdict(list)
    for pair, lines_here in pair_lines.items():
        u, v, coords = edge_coords[pair]
        edges_by_lineset[frozenset(lines_here)].append((u, v, coords))

    corridors = []
    for lineset, edge_list in edges_by_lineset.items():
        adj = defaultdict(list)
        for idx, (u, v, _) in enumerate(edge_list):
            adj[u].append((v, idx, True))   # forward u -> v
            adj[v].append((u, idx, False))  # reverse v -> u

        used = set()
        # Start chains from degree != 2 nodes first so open corridors stay whole.
        start_nodes = sorted(adj, key=lambda n: (len(adj[n]) == 2, n))
        for start in start_nodes:
            for _, first_idx, first_fwd in adj[start]:
                if first_idx in used:
                    continue
                # Walk forward along degree-2 chain.
                used.add(first_idx)
                u, v, coords = edge_list[first_idx]
                chain_coords = list(coords if first_fwd else reversed(coords))
                curr = v if first_fwd else u
                chain_start = start

                while len(adj[curr]) == 2:
                    nxt_entry = next((e for e in adj[curr] if e[1] not in used), None)
                    if nxt_entry is None:
                        break
                    nxt_node, nxt_idx, nxt_fwd = nxt_entry
                    used.add(nxt_idx)
                    _, _, nxt_coords = edge_list[nxt_idx]
                    directed = nxt_coords if nxt_fwd else list(reversed(nxt_coords))
                    chain_coords.extend(directed[1:])
                    curr = nxt_node

                # Ensure chain orientation matches canonical edge flow of its first edge.
                ordered_lines = _ordered_lines(lineset)
                if len(ordered_lines) > 1:
                    # Check whether the chain agrees with the preferred forward line order.
                    ref_line = ordered_lines[0] if ordered_lines[0] in lineset else ordered_lines[0]
                    # Use the first shared edge's canonical orientation so offset sign stays exact.
                    if not first_fwd:
                        chain_coords.reverse()
                        chain_start, curr = curr, chain_start

                smoothed = _smooth_gentle(chain_coords)
                corridors.append((ordered_lines, chain_start, curr, smoothed))

    # Extend shared trunks through station-adjacent wyes/splits (e.g., West End Wye).
    _extend_y_junctions(corridors)

    # Emit ONE continuous GeoJSON LineString per (corridor run, line).
    features = []
    for ordered_lines, start_id, end_id, coords in corridors:
        n = len(ordered_lines)
        rounded_coords = [[round(lon, 6), round(lat, 6)] for lon, lat in coords]
        for rank, line in enumerate(ordered_lines):
            # MapLibre positive line-offset shifts RIGHT of line direction,
            # negative shifts LEFT — matching SLOT_ORDER (left -> right).
            slot = rank - (n - 1) / 2.0 if n > 1 else 0.0
            sh_id, color = CANONICAL_SHAPES[line]
            features.append({
                "type": "Feature",
                "properties": {
                    "line": line,
                    "color": color,
                    "shape_id": sh_id,
                    "shared_lines": ordered_lines,
                    "shared_count": n,
                    "offset_slot": slot,
                    "from_station_id": start_id,
                    "to_station_id": end_id,
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": rounded_coords,
                },
            })

    # Offset commuter rail (TRE, SILVER) cleanly beside parallel light-rail corridors.
    features = _split_commuter_parallel(features)

    # Sort draw order so higher shared_count trunks render ON TOP of lower-count branches,
    # keeping split junctions (Pearl/Arts, West End, Mockingbird) crisp with no poking stubs.
    draw_priority = {line: idx for idx, line in enumerate(SLOT_ORDER)}
    features.sort(key=lambda f: (f["properties"]["shared_count"], draw_priority[f["properties"]["line"]]))

    output = {"type": "FeatureCollection", "features": features}
    OUTPUT_FILE.write_text(json.dumps(output, separators=(",", ":")), encoding="utf-8")

    print(f"Wrote {len(features)} continuous display features ({len(corridors)} corridor runs) -> {OUTPUT_FILE}")
    for ordered_lines, start_id, end_id, coords in corridors:
        sn = catalog[start_id][0]
        en = catalog[end_id][0]
        print(f"  [{' + '.join(ordered_lines)}] {sn} -> {en} ({len(coords)} pts)")


if __name__ == "__main__":
    main()
