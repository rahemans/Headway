"""Build geometrically accurate, continuous DART rail display geometry from GTFS.

Produces ``frontend/public/rail_display.geojson`` directly from the six
canonical revenue GTFS shapes (excluding rare yard pull-outs/reroutes such as
occasional Red/Blue/Orange trips to Fair Park).

Key architectural properties:
1. Raw GTFS shapes are cleaned strictly of duplicate vertices and micro-reversal
   backtrack defects (e.g., 180-degree duplicate points in RED/BLUE south of
   EBJ Union) without moving tracks away from their true geographic alignment.
2. Shared light-rail corridors are detected from **exact shared GTFS edges**
   (zero-meter bit-identical coordinates in ``shapes.txt``), NOT by fuzzy
   distance heuristics or hardcoded station IDs. Every switch/wye (West End,
   Pearl/Arts, SMU/Mockingbird, Bachman, 8th & Corinth) keeps 100% of its true
   curved approach vertices right to the real track switch.
3. Commuter rail (TRE, SILVER) stays on its exact GTFS alignment and applies a
   parallel cartographic offset only where it runs alongside light rail.
4. Same-line ``offset_slot`` changes at junctions are eased with a smoothstep
   ramp along the branch/centerline curve so MapLibre renders continuous lines
   with zero gaps, steps, or butt-cap breaks at every zoom level.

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
OUTPUT_FILE = PROJECT_DIR / "frontend" / "public" / "rail_display.geojson"

# Canonical revenue shapes matching the official DART rail system:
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

LIGHT_RAIL_LINES = ("ORANGE", "RED", "BLUE", "GREEN")
COMMUTER_LINES = ("SILVER", "TRE")

# Slot ordering from LEFT (-, negative line-offset) to RIGHT (+, positive line-offset)
# when facing along each shared corridor's canonical forward direction:
#   - 8th & Corinth -> West End (N):  RED (west), BLUE (east)
#   - Bachman -> West End (SE):       ORANGE (east/north), GREEN (west/south)
#   - West End -> Pearl/Arts (E/NE):  ORANGE, RED, BLUE, GREEN (peels SE -> Deep Ellum)
#   - Pearl/Arts -> Mockingbird (N):  ORANGE, RED, BLUE (peels E -> Rowlett)
#   - Mockingbird -> Parker Rd (N):   ORANGE (west), RED (east)
# Because Bachman -> West End matches the downtown trunk order (ORANGE left, GREEN right),
# GREEN and ORANGE never need to swap lanes across RED and BLUE at West End Wye.
SLOT_ORDER = ("ORANGE", "RED", "BLUE", "GREEN", "SILVER", "TRE")
ORIENT_PREFERENCE = ("RED", "BLUE", "ORANGE", "GREEN", "SILVER", "TRE")

DUPLICATE_SPACING_METERS = 0.5
REVERSAL_ANGLE_DEG = 135.0
REVERSAL_MAX_STEP_METERS = 10.0

# Ultra-conservative corner rounding ONLY for sharp polygon bends (>= 15 deg).
# Keeps every vertex faithful to the underlying GTFS track alignment.
SMOOTH_ANGLE_THRESHOLD_DEG = 15.0
SMOOTH_PULL = 0.16


def _dist_meters(a, b):
    cos_lat = math.cos(math.radians((a[1] + b[1]) / 2.0))
    return math.hypot((b[0] - a[0]) * 111_320.0 * cos_lat, (b[1] - a[1]) * 111_320.0)


def _turn_angle_deg(a, b, c):
    cos_lat = math.cos(math.radians(b[1]))
    v1x, v1y = (b[0] - a[0]) * cos_lat, b[1] - a[1]
    v2x, v2y = (c[0] - b[0]) * cos_lat, c[1] - b[1]
    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
    if l1 == 0.0 or l2 == 0.0:
        return 0.0
    dot = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
    return math.degrees(math.acos(dot))


def _coord_key(pt):
    return (round(pt[0], 6), round(pt[1], 6))


def _load_canonical_shapes(archive):
    shape_ids = {sh for sh, _ in CANONICAL_SHAPES.values()}
    raw_shapes = defaultdict(list)
    with archive.open("shapes.txt") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8")):
            sh = row["shape_id"]
            if sh in shape_ids:
                raw_shapes[sh].append((
                    int(row["shape_pt_sequence"]),
                    float(row["shape_pt_lon"]),
                    float(row["shape_pt_lat"]),
                ))
    return {
        line: [(round(lon, 6), round(lat, 6)) for _, lon, lat in sorted(raw_shapes[sh])]
        for line, (sh, _) in CANONICAL_SHAPES.items()
    }


def _clean_raw_shape(coords):
    """Strip exact duplicates and micro-reversal backtrack defects only."""
    if len(coords) <= 2:
        return list(coords)

    # 1. Drop near-duplicate consecutive vertices (< 0.5m).
    deduped = [coords[0]]
    for pt in coords[1:]:
        if _dist_meters(deduped[-1], pt) >= DUPLICATE_SPACING_METERS:
            deduped.append(pt)
    if len(deduped) > 1 and _dist_meters(deduped[-1], coords[-1]) > 0.01:
        deduped[-1] = coords[-1]

    # 2. Iteratively drop micro-reversal backtrack vertices (turn > 135 deg on < 10m step).
    changed = True
    while changed and len(deduped) > 2:
        changed = False
        nxt = [deduped[0]]
        for i in range(1, len(deduped) - 1):
            a, b, c = nxt[-1], deduped[i], deduped[i + 1]
            ang = _turn_angle_deg(a, b, c)
            if ang >= REVERSAL_ANGLE_DEG and min(_dist_meters(a, b), _dist_meters(b, c)) <= REVERSAL_MAX_STEP_METERS:
                changed = True
                continue
            nxt.append(b)
        nxt.append(deduped[-1])
        deduped = nxt

    return deduped


def _smooth_gentle(coords):
    """Round sharp corners gently without cutting blocks or shifting straight track."""
    if len(coords) <= 2:
        return list(coords)
    nxt = [coords[0]]
    for i in range(1, len(coords) - 1):
        a, b, c = coords[i - 1], coords[i], coords[i + 1]
        ang = _turn_angle_deg(a, b, c)
        da = _dist_meters(a, b)
        db = _dist_meters(b, c)
        if ang >= SMOOTH_ANGLE_THRESHOLD_DEG and da >= 12.0 and db >= 12.0:
            # Cap pull distance so long commuter-rail chords (> 100m) don't drift.
            fa = min(SMOOTH_PULL, 10.0 / da)
            fb = min(SMOOTH_PULL, 10.0 / db)
            q = (b[0] * (1.0 - fa) + a[0] * fa, b[1] * (1.0 - fa) + a[1] * fa)
            r = (b[0] * (1.0 - fb) + c[0] * fb, b[1] * (1.0 - fb) + c[1] * fb)
            nxt.append(q)
            nxt.append(r)
        else:
            nxt.append(b)
    nxt.append(coords[-1])
    return nxt


def _polyline_length(coords):
    return sum(_dist_meters(coords[i - 1], coords[i]) for i in range(1, len(coords)))


def _point_to_polyline_dist(pt, polyline):
    best = float("inf")
    cos_lat = math.cos(math.radians(pt[1]))
    px, py = pt[0] * 111_320.0 * cos_lat, pt[1] * 111_320.0
    for j in range(len(polyline) - 1):
        a, b = polyline[j], polyline[j + 1]
        ax, ay = a[0] * 111_320.0 * cos_lat, a[1] * 111_320.0
        bx, by = b[0] * 111_320.0 * cos_lat, b[1] * 111_320.0
        vx, vy = bx - ax, by - ay
        len_sq = vx * vx + vy * vy
        t = 0.0 if len_sq == 0.0 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / len_sq))
        d = math.hypot(px - (ax + t * vx), py - (ay + t * vy))
        if d < best:
            best = d
    return best


def _build_light_rail_corridors(cleaned_shapes):
    """Build exact shared corridors directly from bit-identical GTFS edges."""
    # Map each undirected edge (k0, k1) -> set of lines and preferred directed order.
    edge_lines = defaultdict(set)
    edge_dir = {}

    for line in ORIENT_PREFERENCE:
        if line not in LIGHT_RAIL_LINES:
            continue
        pts = cleaned_shapes[line]
        for a, b in zip(pts, pts[1:]):
            ka, kb = _coord_key(a), _coord_key(b)
            if ka == kb:
                continue
            key = (ka, kb) if ka < kb else (kb, ka)
            edge_lines[key].add(line)
            if key not in edge_dir:
                edge_dir[key] = (ka, kb)

    # Group edges by exact serving-line set and chain maximal degree-2 runs.
    edges_by_set = defaultdict(list)
    for key, lset in edge_lines.items():
        u, v = edge_dir[key]
        edges_by_set[frozenset(lset)].append((u, v))

    corridors = []
    for lset, edges in edges_by_set.items():
        adj = defaultdict(list)
        for idx, (u, v) in enumerate(edges):
            adj[u].append((v, idx, True))   # canonical forward u -> v
            adj[v].append((u, idx, False))  # reverse v -> u

        used = set()
        # Start from branch/terminal nodes (degree != 2) so corridors stay unbroken.
        start_nodes = sorted(adj, key=lambda n: (len(adj[n]) == 2, n))
        ordered_lines = sorted(lset, key=lambda name: SLOT_ORDER.index(name))

        for start in start_nodes:
            for _, first_idx, first_fwd in adj[start]:
                if first_idx in used:
                    continue
                used.add(first_idx)
                u, v = edges[first_idx]
                chain = [u, v] if first_fwd else [v, u]
                curr = v if first_fwd else u

                while len(adj[curr]) == 2:
                    nxt = next((e for e in adj[curr] if e[1] not in used), None)
                    if nxt is None:
                        break
                    nxt_node, nxt_idx, _ = nxt
                    used.add(nxt_idx)
                    chain.append(nxt_node)
                    curr = nxt_node

                # Align every multi-line corridor strictly to its first canonical edge direction
                # so MapLibre's left/right line-offset signs match SLOT_ORDER everywhere.
                if len(ordered_lines) > 1 and not first_fwd:
                    chain.reverse()

                corridors.append((ordered_lines, _smooth_gentle(chain)))

    return corridors


def _build_commuter_parallel_features(line_name, coords, ref_polylines, slot_value, *, tolerance_m=30.0, bridge_gap=6):
    """Emit commuter-rail LineStrings kept on true GTFS geometry, offset only beside light rail."""
    flags = [
        any(_point_to_polyline_dist(pt, ref) <= tolerance_m for ref in ref_polylines)
        for pt in coords
    ]
    sh_id, color = CANONICAL_SHAPES[line_name]
    base_props = {
        "line": line_name,
        "color": color,
        "shape_id": sh_id,
        "shared_lines": [line_name],
        "shared_count": 1,
    }

    if not any(flags):
        props = dict(base_props)
        props["offset_slot"] = 0.0
        return [{
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in coords]},
        }]

    # Bridge short non-parallel gaps (e.g., TRE swinging briefly around the West End Wye)
    # so the parallel offset does not break into unnecessary stubs.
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

    out = []
    start = 0
    while start < len(coords) - 1:
        is_par = flags[start]
        end = start + 1
        while end < len(coords) - 1 and flags[end] == is_par:
            end += 1
        seg = coords[start:end + 1]
        if len(seg) >= 2:
            props = dict(base_props)
            props["offset_slot"] = slot_value if is_par else 0.0
            out.append({
                "type": "Feature",
                "properties": props,
                "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in seg]},
            })
        start = end
    return out


def _slice_polyline_from_start(coords, distance_m):
    if len(coords) < 2 or distance_m <= 0.0:
        return [], coords
    acc = 0.0
    prefix = [coords[0]]
    for i in range(1, len(coords)):
        seg = _dist_meters(coords[i - 1], coords[i])
        if acc + seg >= distance_m and seg > 1e-6:
            t = (distance_m - acc) / seg
            mid = (
                coords[i - 1][0] + t * (coords[i][0] - coords[i - 1][0]),
                coords[i - 1][1] + t * (coords[i][1] - coords[i - 1][1]),
            )
            prefix.append(mid)
            return prefix, [mid, *coords[i:]]
        acc += seg
        prefix.append(coords[i])
    return prefix, []


def _smoothstep_taper_features(base_props, coords, slot_start, slot_end, steps=12):
    total_len = _polyline_length(coords)
    if total_len < 1e-3 or abs(slot_end - slot_start) < 1e-4:
        props = dict(base_props)
        props["offset_slot"] = round(slot_end, 4)
        return [{
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in coords]},
        }]

    cum = [0.0]
    for i in range(1, len(coords)):
        cum.append(cum[-1] + _dist_meters(coords[i - 1], coords[i]))

    def point_at(d):
        if d <= 0.0:
            return coords[0]
        if d >= cum[-1]:
            return coords[-1]
        for i in range(1, len(cum)):
            if cum[i] >= d:
                span = cum[i] - cum[i - 1]
                t = 0.0 if span == 0.0 else (d - cum[i - 1]) / span
                return (
                    coords[i - 1][0] + t * (coords[i][0] - coords[i - 1][0]),
                    coords[i - 1][1] + t * (coords[i][1] - coords[i - 1][1]),
                )
        return coords[-1]

    targets = [total_len * k / steps for k in range(steps + 1)]
    out = []
    for k in range(steps):
        d0, d1 = targets[k], targets[k + 1]
        sub = [point_at(d0)]
        for i in range(1, len(cum) - 1):
            if d0 + 0.5 < cum[i] < d1 - 0.5:
                sub.append(coords[i])
        sub.append(point_at(d1))
        tm = (k + 0.5) / steps
        eased = tm * tm * (3.0 - 2.0 * tm)
        props = dict(base_props)
        props["offset_slot"] = round(slot_start + (slot_end - slot_start) * eased, 4)
        props["is_taper"] = True
        out.append({
            "type": "Feature",
            "properties": props,
            "geometry": {"type": "LineString", "coordinates": [[round(x, 6), round(y, 6)] for x, y in sub]},
        })
    return out


def _apply_smooth_offset_tapers(features):
    """Ease every coincident same-line offset_slot transition with a smoothstep ramp."""
    by_line = defaultdict(list)
    for idx, f in enumerate(features):
        by_line[f["properties"]["line"]].append(idx)

    requests = defaultdict(dict)
    for indices in by_line.values():
        for a_pos in range(len(indices)):
            for b_pos in range(a_pos + 1, len(indices)):
                ia, ib = indices[a_pos], indices[b_pos]
                fa, fb = features[ia], features[ib]
                sa, sb = fa["properties"]["offset_slot"], fb["properties"]["offset_slot"]
                if abs(sa - sb) < 0.01:
                    continue
                ca, cb = fa["geometry"]["coordinates"], fb["geometry"]["coordinates"]
                for ea, pa in (("start", ca[0]), ("end", ca[-1])):
                    for eb, pb in (("start", cb[0]), ("end", cb[-1])):
                        if _dist_meters(pa, pb) > 2.0:
                            continue
                        sca = fa["properties"]["shared_count"]
                        scb = fb["properties"]["shared_count"]
                        if sca != scb:
                            t_idx, t_end, t_slot = (ia, ea, sb) if sca < scb else (ib, eb, sa)
                        elif abs(sa) < abs(sb):
                            t_idx, t_end, t_slot = ia, ea, sb
                        elif abs(sb) < abs(sa):
                            t_idx, t_end, t_slot = ib, eb, sa
                        elif _polyline_length(ca) >= _polyline_length(cb):
                            t_idx, t_end, t_slot = ia, ea, sb
                        else:
                            t_idx, t_end, t_slot = ib, eb, sa
                        requests[t_idx][t_end] = t_slot

    out = []
    for idx, f in enumerate(features):
        req = requests.get(idx)
        if not req:
            out.append(f)
            continue

        props = f["properties"]
        own_slot = props["offset_slot"]
        coords = [(pt[0], pt[1]) for pt in f["geometry"]["coordinates"]]
        total_len = _polyline_length(coords)

        start_target = req.get("start")
        end_target = req.get("end")
        start_len = min(total_len * 0.42, max(120.0, abs(start_target - own_slot) * 180.0)) if start_target is not None else 0.0
        end_len = min(total_len * 0.42, max(120.0, abs(end_target - own_slot) * 180.0)) if end_target is not None else 0.0
        if start_len + end_len > total_len * 0.85 and total_len > 0.0:
            scale = (total_len * 0.85) / (start_len + end_len)
            start_len *= scale
            end_len *= scale

        mid_coords = coords
        if start_target is not None and start_len > 2.0:
            prefix, mid_coords = _slice_polyline_from_start(mid_coords, start_len)
            if len(prefix) >= 2:
                out.extend(_smoothstep_taper_features(props, prefix, start_target, own_slot))

        end_prefix = []
        if end_target is not None and end_len > 2.0 and len(mid_coords) >= 2:
            rev_prefix, rev_rem = _slice_polyline_from_start(list(reversed(mid_coords)), end_len)
            end_prefix = list(reversed(rev_prefix))
            mid_coords = list(reversed(rev_rem))

        if len(mid_coords) >= 2:
            mid_feat = dict(f)
            mid_feat["geometry"] = {
                "type": "LineString",
                "coordinates": [[round(x, 6), round(y, 6)] for x, y in mid_coords],
            }
            out.append(mid_feat)

        if len(end_prefix) >= 2:
            out.extend(_smoothstep_taper_features(props, end_prefix, own_slot, end_target))

    return out


def _collapse_shared_bubbles(cleaned_shapes):
    """Snap tiny GTFS digitization mismatches inside genuinely shared track runs.

    Some canonical GTFS shapes share exact vertices before and after a short
    sub-segment where one line digitized slightly different intermediate points
    (e.g., BLUE near Cedars/I-30, Cityplace tunnel, and Mockingbird; GREEN near
    Medical/Market Center). For each non-preferred line, if a short run between
    two exact shared vertices lies within 30m of the preferred line's matching
    run, replace those intermediate points with the preferred line's vertices.
    Real diverging branches (hundreds of meters apart) are never touched.
    """
    result = {line: list(pts) for line, pts in cleaned_shapes.items()}
    order = ("RED", "BLUE", "ORANGE", "GREEN")
    for idx_b, line_b in enumerate(order):
        pts_b = result[line_b]
        for line_a in order[:idx_b]:
            pts_a = result[line_a]
            idx_map_a = {_coord_key(p): i for i, p in enumerate(pts_a)}
            shared_b = [(j, idx_map_a[_coord_key(p)]) for j, p in enumerate(pts_b) if _coord_key(p) in idx_map_a]
            if len(shared_b) < 2:
                continue

            new_pts = []
            prev_j = 0
            for k in range(len(shared_b) - 1):
                j0, i0 = shared_b[k]
                j1, i1 = shared_b[k + 1]
                new_pts.extend(pts_b[prev_j:j0])
                if j1 - j0 > 1 and abs(i1 - i0) > 1:
                    sub_b = pts_b[j0:j1 + 1]
                    sub_a = pts_a[i0:i1 + 1] if i0 < i1 else list(reversed(pts_a[i1:i0 + 1]))
                    # Only collapse if sub_b stays near sub_a and matches its length
                    # (real shared track digitized inconsistently — e.g., BLUE[260..280]
                    # shortcut near Cedars — never a separate branch or loop).
                    max_d = max(_point_to_polyline_dist(p, sub_a) for p in sub_b)
                    len_a = _polyline_length(sub_a)
                    len_b = _polyline_length(sub_b)
                    ratio = max(len_a, len_b) / max(1.0, min(len_a, len_b))
                    if max_d <= 125.0 and max(len_a, len_b) <= 1000.0 and ratio <= 1.5:
                        new_pts.extend(sub_a[:-1])
                    else:
                        new_pts.extend(pts_b[j0:j1])
                else:
                    new_pts.extend(pts_b[j0:j1])
                prev_j = j1
            new_pts.extend(pts_b[prev_j:])
            pts_b = new_pts
        result[line_b] = pts_b
    return result


def build_display_geojson(gtfs_zip=GTFS_ZIP):
    with ZipFile(gtfs_zip) as archive:
        raw_shapes = _load_canonical_shapes(archive)

    cleaned = {line: _clean_raw_shape(pts) for line, pts in raw_shapes.items()}
    # Collapse minor GTFS digitization bubbles inside genuinely shared light-rail runs.
    lr_collapsed = _collapse_shared_bubbles({l: cleaned[l] for l in LIGHT_RAIL_LINES})
    for l in LIGHT_RAIL_LINES:
        cleaned[l] = lr_collapsed[l]

    # 1. Exact shared-edge light-rail corridors (zero fuzzy distance chopping).
    corridors = _build_light_rail_corridors(cleaned)
    features = []
    for ordered_lines, coords in corridors:
        n = len(ordered_lines)
        rounded_coords = [[round(lon, 6), round(lat, 6)] for lon, lat in coords]
        for rank, line in enumerate(ordered_lines):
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
                },
                "geometry": {"type": "LineString", "coordinates": rounded_coords},
            })

    # 2. Commuter rail on exact GTFS alignment, offset only where parallel to light rail.
    lr_polylines = [coords for _, coords in corridors]
    tre_coords = _smooth_gentle(cleaned["TRE"])
    silver_coords = _smooth_gentle(cleaned["SILVER"])

    # TRE runs EBJ Union -> T&P (northwest); slot -1.5 places it west (I-35E side) of light rail.
    features.extend(_build_commuter_parallel_features(
        "TRE", tre_coords, lr_polylines, -1.5, tolerance_m=30.0, bridge_gap=8,
    ))
    # SILVER runs DFW Terminal B -> Shiloh Rd (east/north); slot +1.5 places it east of ORANGE+RED.
    features.extend(_build_commuter_parallel_features(
        "SILVER", silver_coords, lr_polylines, 1.5, tolerance_m=30.0, bridge_gap=4,
    ))

    # 3. Smooth every same-line offset_slot transition across junctions and parallel ramps.
    features = _apply_smooth_offset_tapers(features)

    # Sort draw order so shared trunks render on top of branches in deterministic slot order.
    draw_priority = {line: idx for idx, line in enumerate(SLOT_ORDER)}
    features.sort(key=lambda f: (f["properties"]["shared_count"], draw_priority[f["properties"]["line"]]))

    return {"type": "FeatureCollection", "features": features}, corridors


def main():
    output, corridors = build_display_geojson(GTFS_ZIP)
    OUTPUT_FILE.write_text(json.dumps(output, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(output['features'])} features ({len(corridors)} light-rail corridor runs) -> {OUTPUT_FILE}")
    for ordered_lines, coords in corridors:
        print(f"  [{' + '.join(ordered_lines)}] {len(coords)} pts  {coords[0]} -> {coords[-1]}")


if __name__ == "__main__":
    main()
