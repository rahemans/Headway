import type {
  AnalyticsSegmentCollection,
  AnalyticsStationCollection,
  NetworkFrequencyResponse
} from "./api";

export type CompareStatus =
  | "unchanged"
  | "reduced"
  | "no_service"
  | "increased"
  | "pass_through";

export interface CompareFields {
  cmp_status: CompareStatus;
  cmp_day_label: string;
  cmp_wk_tph: number | null;
  cmp_tph: number | null;
  cmp_delta_tph: number | null;
  cmp_pct_tph: number | null;
  cmp_wk_med: number | null;
  cmp_med: number | null;
  cmp_wk_max_gap: number | null;
  cmp_max_gap: number | null;
}

const CHANGE_EPSILON_TPH = 0.05;
const CHANGE_EPSILON_PCT = 1;

function classifyDelta(
  wkRate: number | null,
  otherRate: number | null,
  isPassThrough: boolean
): { status: CompareStatus; delta: number | null; pct: number | null } {
  if (isPassThrough) return { status: "pass_through", delta: null, pct: null };
  if (wkRate === null && otherRate === null) return { status: "unchanged", delta: null, pct: null };

  const base = wkRate ?? 0;
  const target = otherRate ?? 0;
  const delta = Math.round((target - base) * 100) / 100;
  const pct = base > 0 ? Math.round(((target - base) / base) * 100) : null;

  if (base > 0 && target <= 0) {
    return { status: "no_service", delta, pct: -100 };
  }
  if (Math.abs(delta) < CHANGE_EPSILON_TPH && (pct === null || Math.abs(pct) < CHANGE_EPSILON_PCT)) {
    return { status: "unchanged", delta: 0, pct: 0 };
  }
  if (delta < 0) {
    return { status: "reduced", delta, pct };
  }
  return { status: "increased", delta, pct };
}

/**
 * Pure side-by-side subtraction between two already-fetched backend
 * `/network/frequency` payloads. Does not recompute headways or gaps.
 */
export function buildFrequencyComparison(
  target: NetworkFrequencyResponse,
  weekdayBaseline: NetworkFrequencyResponse,
  targetDayLabel: string
): {
  stations: AnalyticsStationCollection;
  segments: AnalyticsSegmentCollection;
  stationCompareById: Map<string, CompareFields>;
  segmentCompareById: Map<string, CompareFields>;
} {
  const wkStations = new Map(
    weekdayBaseline.stations.features.map((f) => [f.properties.station_id, f.properties])
  );
  const wkSegments = new Map(
    weekdayBaseline.segments.features.map((f) => [f.properties.segment_id, f.properties])
  );

  const stationCompareById = new Map<string, CompareFields>();
  const stationFeatures = target.stations.features.map((feat) => {
    const p = feat.properties;
    const w = wkStations.get(p.station_id);
    const isPassThrough = p.status === "pass_through_only" || w?.status === "pass_through_only";
    const wkRate = w?.trips_per_hour_best_direction ?? null;
    const otherRate = p.trips_per_hour_best_direction ?? null;
    const { status, delta, pct } = classifyDelta(wkRate, otherRate, isPassThrough);
    const cmp: CompareFields = {
      cmp_status: status,
      cmp_day_label: targetDayLabel,
      cmp_wk_tph: wkRate,
      cmp_tph: otherRate,
      cmp_delta_tph: delta,
      cmp_pct_tph: pct,
      cmp_wk_med: w?.median_headway_minutes ?? null,
      cmp_med: p.median_headway_minutes ?? null,
      cmp_wk_max_gap: w?.max_gap_minutes ?? null,
      cmp_max_gap: p.max_gap_minutes ?? null
    };
    stationCompareById.set(p.station_id, cmp);
    return {
      ...feat,
      properties: {
        ...p,
        cmp_status: status
      }
    };
  });

  const segmentCompareById = new Map<string, CompareFields>();
  const seenSegIds = new Set<string>();
  const segmentFeatures = target.segments.features.map((feat) => {
    const p = feat.properties;
    seenSegIds.add(p.segment_id);
    const w = wkSegments.get(p.segment_id);
    const wkRate = w?.trips_per_hour_total ?? null;
    const otherRate = p.trips_per_hour_total ?? null;
    const { status, delta, pct } = classifyDelta(wkRate, otherRate, false);
    const cmp: CompareFields = {
      cmp_status: status,
      cmp_day_label: targetDayLabel,
      cmp_wk_tph: wkRate,
      cmp_tph: otherRate,
      cmp_delta_tph: delta,
      cmp_pct_tph: pct,
      cmp_wk_med: w?.median_headway_minutes ?? null,
      cmp_med: p.median_headway_minutes ?? null,
      cmp_wk_max_gap: w?.max_gap_minutes ?? null,
      cmp_max_gap: p.max_gap_minutes ?? null
    };
    segmentCompareById.set(p.segment_id, cmp);
    return {
      ...feat,
      properties: {
        ...p,
        cmp_status: status
      }
    };
  });

  // Include Weekday segments completely absent on Sunday (e.g., TRE corridor!)
  // so they appear cleanly on the map as "No weekend service".
  for (const wkFeat of weekdayBaseline.segments.features) {
    const p = wkFeat.properties;
    if (seenSegIds.has(p.segment_id)) continue;
    const wkRate = p.trips_per_hour_total ?? null;
    const cmp: CompareFields = {
      cmp_status: "no_service",
      cmp_day_label: targetDayLabel,
      cmp_wk_tph: wkRate,
      cmp_tph: 0,
      cmp_delta_tph: wkRate !== null ? Math.round(-wkRate * 100) / 100 : null,
      cmp_pct_tph: -100,
      cmp_wk_med: p.median_headway_minutes ?? null,
      cmp_med: null,
      cmp_wk_max_gap: p.max_gap_minutes ?? null,
      cmp_max_gap: null
    };
    segmentCompareById.set(p.segment_id, cmp);
    segmentFeatures.push({
      ...wkFeat,
      properties: {
        ...p,
        trips_total: 0,
        trips_per_hour_total: 0,
        trips_per_hour_best_direction: 0,
        median_headway_minutes: null,
        max_gap_minutes: null,
        gap_ratio: null,
        gap_severity: "no_service",
        by_line: {},
        by_direction: {},
        cmp_status: "no_service"
      } as typeof p & { cmp_status: CompareStatus }
    });
  }

  return {
    stations: { type: "FeatureCollection", features: stationFeatures },
    segments: { type: "FeatureCollection", features: segmentFeatures },
    stationCompareById,
    segmentCompareById
  };
}
