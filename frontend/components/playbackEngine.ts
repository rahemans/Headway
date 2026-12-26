import type { Feature, FeatureCollection, Point } from "geojson";
import type {
  NetworkPlaybackResponse,
  PlaybackShape,
  PlaybackTrip,
  TimeWindowKey
} from "./api";
import { lineById, lines } from "./railMap";
import type { LineId } from "./railMap";

export interface ActiveTrainProperties {
  trip_id: string;
  line: string;
  color: string;
  direction_id: string;
  headsign: string | null;
  pattern_type: "standard" | "short_turn" | "extended";
  status: "moving" | "dwelling";
  bearing: number;
}

export type ActiveTrainFeature = Feature<Point, ActiveTrainProperties>;
export type ActiveTrainCollection = FeatureCollection<Point, ActiveTrainProperties>;

export const EMPTY_TRAINS: ActiveTrainCollection = {
  type: "FeatureCollection",
  features: []
};

export interface ServicePeriodInfo {
  key: Exclude<TimeWindowKey, "all_day"> | "early_am";
  label: string;
  departuresKey: TimeWindowKey;
}

export const PERIOD_JUMPS: { key: Exclude<TimeWindowKey, "all_day">; label: string; seconds: number }[] = [
  { key: "am_peak", label: "AM", seconds: 7 * 3600 + 30 * 60 },
  { key: "midday", label: "Mid", seconds: 12 * 3600 },
  { key: "pm_peak", label: "PM", seconds: 17 * 3600 },
  { key: "evening", label: "Eve", seconds: 20 * 3600 + 30 * 60 },
  { key: "late_night", label: "Late", seconds: 23 * 3600 + 15 * 60 }
];

// 1x = 60 simulated seconds per real second (22h service day in ~22 min at 1x, ~2.2 min at 10x).
export const BASE_SIM_SPEED = 60;
export const PLAYBACK_SPEEDS = [1, 2, 5, 10] as const;

export function getServicePeriod(seconds: number): ServicePeriodInfo {
  if (seconds < 6 * 3600) {
    return { key: "early_am", label: "Early AM", departuresKey: "all_day" };
  }
  if (seconds < 9 * 3600) {
    return { key: "am_peak", label: "AM Peak", departuresKey: "am_peak" };
  }
  if (seconds < 15 * 3600) {
    return { key: "midday", label: "Midday", departuresKey: "midday" };
  }
  if (seconds < 19 * 3600) {
    return { key: "pm_peak", label: "PM Peak", departuresKey: "pm_peak" };
  }
  if (seconds < 22 * 3600) {
    return { key: "evening", label: "Evening", departuresKey: "evening" };
  }
  return { key: "late_night", label: "Late Night", departuresKey: "late_night" };
}

export function formatPlaybackClock(seconds: number): { time: string; nextDay: boolean } {
  const total = Math.floor(Math.max(0, seconds));
  const nextDay = total >= 24 * 3600;
  const wrapped = total % (24 * 3600);
  const hour24 = Math.floor(wrapped / 3600);
  const minute = Math.floor((wrapped % 3600) / 60);
  const hour12 = hour24 % 12 === 0 ? 12 : hour24 % 12;
  const suffix = hour24 >= 12 ? "PM" : "AM";
  return {
    time: `${hour12}:${String(minute).padStart(2, "0")} ${suffix}`,
    nextDay
  };
}

function trainColor(lineId: string): string {
  // Slightly deepen Silver so moving trains stand out cleanly against light basemaps and grey rail.
  if (lineId === "SILVER") return "#6e7b86";
  return lineById[lineId as LineId]?.color ?? "#233744";
}

function computeBearing(
  lon1: number,
  lat1: number,
  lon2: number,
  lat2: number
): number {
  const cosLat = Math.cos(((lat1 + lat2) / 2) * (Math.PI / 180));
  const dx = (lon2 - lon1) * cosLat;
  const dy = lat2 - lat1;
  if (dx === 0 && dy === 0) return 0;
  // Bearing clockwise from north (MapLibre icon-rotate convention).
  const deg = (Math.atan2(dx, dy) * 180) / Math.PI;
  return (deg + 360) % 360;
}

function sampleShapeAtDistance(
  shape: PlaybackShape,
  distance: number
): { coord: [number, number]; bearing: number } | null {
  const { coords, dists } = shape;
  const n = dists.length;
  if (n < 2) return null;

  if (distance <= dists[0]) {
    return {
      coord: coords[0],
      bearing: computeBearing(coords[0][0], coords[0][1], coords[1][0], coords[1][1])
    };
  }
  if (distance >= dists[n - 1]) {
    return {
      coord: coords[n - 1],
      bearing: computeBearing(coords[n - 2][0], coords[n - 2][1], coords[n - 1][0], coords[n - 1][1])
    };
  }

  // Binary search for segment [lo, lo + 1] bracketing distance.
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (dists[mid] <= distance) lo = mid;
    else hi = mid;
  }

  const segStart = dists[lo];
  const segEnd = dists[hi];
  const segLen = segEnd - segStart;
  const t = segLen > 0 ? (distance - segStart) / segLen : 0;
  const a = coords[lo];
  const b = coords[hi];
  return {
    coord: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t],
    bearing: computeBearing(a[0], a[1], b[0], b[1])
  };
}

export function interpolateTripPosition(
  trip: PlaybackTrip,
  shape: PlaybackShape | undefined,
  simSeconds: number
): ActiveTrainFeature | null {
  if (!shape || simSeconds < trip.start_seconds || simSeconds > trip.end_seconds) {
    return null;
  }

  const stops = trip.stops;
  if (stops.length < 2) return null;

  let targetDist = stops[0][2];
  let status: "moving" | "dwelling" = "dwelling";

  // Binary search to locate the stop or inter-stop segment covering simSeconds.
  let lo = 0;
  let hi = stops.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    const [arrS, depS] = stops[mid];
    if (simSeconds < arrS) {
      hi = mid - 1;
    } else if (simSeconds > depS) {
      lo = mid + 1;
    } else {
      targetDist = stops[mid][2];
      status = "dwelling";
      lo = -1;
      break;
    }
  }

  if (lo !== -1) {
    const prevIdx = Math.max(0, hi);
    const nextIdx = Math.min(stops.length - 1, prevIdx + 1);
    const prev = stops[prevIdx];
    const next = stops[nextIdx];
    const travelSec = next[0] - prev[1];
    if (travelSec > 0 && nextIdx > prevIdx) {
      const ratio = Math.max(0, Math.min(1, (simSeconds - prev[1]) / travelSec));
      targetDist = prev[2] + (next[2] - prev[2]) * ratio;
      status = "moving";
    } else {
      targetDist = prev[2];
      status = "dwelling";
    }
  }

  const sampled = sampleShapeAtDistance(shape, targetDist);
  if (!sampled) return null;

  return {
    type: "Feature",
    geometry: {
      type: "Point",
      coordinates: sampled.coord
    },
    properties: {
      trip_id: trip.trip_id,
      line: trip.line,
      color: trainColor(trip.line),
      direction_id: trip.direction_id,
      headsign: trip.headsign,
      pattern_type: trip.pattern_type,
      status,
      bearing: sampled.bearing
    }
  };
}

const CANONICAL_LINE_INDEX: Record<string, number> = Object.fromEntries(
  lines.map((line, idx) => [line.id, idx])
);
const EMPTY_LINES: string[] = [];

export function buildActiveTrains(
  data: NetworkPlaybackResponse | null,
  simSeconds: number,
  selectedLines: Set<string>
): { collection: ActiveTrainCollection; activeLines: string[] } {
  if (!data || !data.has_service || selectedLines.size === 0) {
    return { collection: EMPTY_TRAINS, activeLines: EMPTY_LINES };
  }

  const features: ActiveTrainFeature[] = [];
  let lineMask = 0;
  const { trips, shapes } = data;

  for (let i = 0; i < trips.length; i++) {
    const trip = trips[i];
    // Trips are sorted by start_seconds; early-exit once trips start after simSeconds.
    if (trip.start_seconds > simSeconds) break;
    if (trip.end_seconds < simSeconds) continue;
    if (!selectedLines.has(trip.line)) continue;

    const feature = interpolateTripPosition(trip, shapes[trip.shape_id], simSeconds);
    if (feature) {
      features.push(feature);
      const bit = CANONICAL_LINE_INDEX[trip.line];
      if (bit !== undefined) lineMask |= 1 << bit;
    }
  }

  const activeLines: string[] = [];
  for (let i = 0; i < lines.length; i++) {
    if ((lineMask & (1 << i)) !== 0) activeLines.push(lines[i].id);
  }

  return {
    collection: { type: "FeatureCollection", features },
    activeLines
  };
}
