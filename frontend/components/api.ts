import type { Feature, FeatureCollection, LineString, Point } from "geojson";

export const apiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined)
  ?.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";

export type MapLens = "lines" | "frequency" | "gaps";
export type DayType = "weekday" | "saturday" | "sunday" | "custom";
export type TimeWindowKey = "all_day" | "am_peak" | "midday" | "pm_peak" | "evening" | "late_night";
export type StationStatus = "active" | "pass_through_only" | "no_service";
export type GapSeverity =
  | "none"
  | "moderate"
  | "high"
  | "severe"
  | "insufficient_data"
  | "no_service"
  | "pass_through";
export type ServiceMode = "light_rail" | "metro" | "commuter_rail" | "rail";

export interface RepresentativeDate {
  service_date: string;
  trip_count: number;
  matching_days: number;
}

export interface TimeWindowInfo {
  key: TimeWindowKey;
  label: string;
  start_time: string | null;
  end_time: string | null;
  duration_hours: number | null;
}

export interface StationMeta {
  active_lines: string[];
  status: StationStatus;
  pass_through_trips: number;
}

export interface FeedMeta {
  coverage: {
    start_date: string;
    end_date: string;
  };
  representative_dates: {
    weekday: RepresentativeDate | null;
    saturday: RepresentativeDate | null;
    sunday: RepresentativeDate | null;
  };
  lines: string[];
  stations: Record<string, StationMeta>;
  time_windows: TimeWindowInfo[];
}

export interface StationDirectionMetric {
  direction_key: string;
  compass: string;
  route_type: string;
  service_mode: ServiceMode;
  toward_station_name: string | null;
  lines: string[];
  departures: number;
  trips_per_hour: number | null;
  rate_basis: "window_duration" | "service_span";
  window_hours: number | null;
  span_minutes: number | null;
  first_departure_time: string | null;
  last_departure_time: string | null;
  min_headway_minutes: number | null;
  median_headway_minutes: number | null;
  p90_headway_minutes: number | null;
  max_gap_minutes: number | null;
  gap_ratio: number | null;
  irregular_gaps: number;
  gap_severity: GapSeverity;
}

export interface AnalyticsStationProperties {
  station_id: string;
  name: string;
  status: StationStatus;
  pass_through_trips: number;
  active_lines: string[];
  direction_count: number;
  directions: StationDirectionMetric[];
  trips_total: number;
  trips_per_hour_best_direction: number | null;
  median_headway_minutes: number | null;
  max_gap_minutes: number | null;
  gap_ratio: number | null;
  gap_severity: GapSeverity;
  has_short_turns: boolean;
}

export interface SegmentDirectionMetric {
  from_station_id: string;
  to_station_id: string;
  departures: number;
  trips_per_hour: number | null;
  median_headway_minutes: number | null;
  max_gap_minutes: number | null;
  gap_ratio: number | null;
  gap_severity: GapSeverity;
}

export interface AnalyticsSegmentProperties {
  segment_id: string;
  from_station_id: string;
  to_station_id: string;
  from_name: string;
  to_name: string;
  lines: string[];
  line_count: number;
  dominant_line: string | null;
  trips_total: number;
  trips_per_hour_total: number | null;
  trips_per_hour_best_direction: number | null;
  median_headway_minutes: number | null;
  max_gap_minutes: number | null;
  gap_ratio: number | null;
  gap_severity: GapSeverity;
  by_line: Record<string, number>;
  by_direction: Record<string, SegmentDirectionMetric>;
}

export type AnalyticsStationFeature = Feature<Point, AnalyticsStationProperties>;
export type AnalyticsStationCollection = FeatureCollection<Point, AnalyticsStationProperties>;
export type AnalyticsSegmentFeature = Feature<LineString, AnalyticsSegmentProperties>;
export type AnalyticsSegmentCollection = FeatureCollection<LineString, AnalyticsSegmentProperties>;

export interface NetworkFrequencyResponse {
  service_date: string;
  window: {
    key: TimeWindowKey;
    label: string;
    duration_hours: number | null;
  };
  line_filter: string | null;
  summary: {
    station_count: number;
    active_stations: number;
    pass_through_stations: number;
    no_service_stations: number;
    segment_count: number;
  };
  stations: AnalyticsStationCollection;
  segments: AnalyticsSegmentCollection;
}

export interface WindowMetrics {
  departures: number;
  trips_per_hour: number | null;
  rate_basis: "window_duration" | "service_span";
  window_hours: number | null;
  span_minutes: number | null;
  first_departure_seconds: number | null;
  last_departure_seconds: number | null;
  first_departure_time: string | null;
  last_departure_time: string | null;
  min_headway_minutes: number | null;
  median_headway_minutes: number | null;
  p90_headway_minutes: number | null;
  max_gap_minutes: number | null;
  gap_ratio: number | null;
  irregular_gaps: number;
  gap_severity: GapSeverity;
}

export interface ScheduledDeparturePoint {
  seconds: number;
  time: string;
  line: string;
  direction_id: string;
  headsign: string | null;
  pattern_type: "standard" | "short_turn" | "extended";
}

export interface StationCombinedDirection {
  direction_key: string;
  compass: string;
  route_type: string;
  service_mode: ServiceMode;
  toward_station_id: string | null;
  toward_station_name: string | null;
  lines: string[];
  short_turn_departures: number;
  extended_departures: number;
  windows: Record<TimeWindowKey, WindowMetrics>;
  departures: ScheduledDeparturePoint[];
}

export interface StationLineBreakdown {
  line: string;
  direction_id: string;
  direction_label: string;
  short_turn_departures: number;
  extended_departures: number;
  headsigns: { headsign: string; departures: number }[];
  windows: Record<TimeWindowKey, WindowMetrics>;
}

export interface StationHeadwaysResponse {
  station_id: string;
  station_name: string;
  service_date: string;
  line_filter: string | null;
  status: StationStatus;
  pass_through_trips: number;
  active_lines: string[];
  combined_by_direction: StationCombinedDirection[];
  by_line: StationLineBreakdown[];
}

export interface PlaybackShape {
  coords: [number, number][];
  dists: number[];
}

export interface PlaybackTrip {
  trip_id: string;
  line: string;
  direction_id: string;
  headsign: string | null;
  shape_id: string;
  pattern_type: "standard" | "short_turn" | "extended";
  start_seconds: number;
  end_seconds: number;
  // Each stop tuple: [arrival_seconds, departure_seconds, shape_distance]
  stops: [number, number, number][];
}

export interface NetworkPlaybackResponse {
  service_date: string;
  has_service: boolean;
  time_range: {
    start_seconds: number;
    end_seconds: number;
  };
  trip_count: number;
  period_departures: Record<TimeWindowKey, number>;
  shapes: Record<string, PlaybackShape>;
  trips: PlaybackTrip[];
}

export const OUT_OF_COVERAGE_MESSAGE =
  "Schedule data unavailable for this date. Waiting for the next DART GTFS update.";

export function isDateInCoverage(
  dateStr: string,
  coverage?: { start_date: string; end_date: string } | null
): boolean {
  if (!dateStr || !coverage) return true;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return false;
  return dateStr >= coverage.start_date && dateStr <= coverage.end_date;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  coverageStart?: string;
  coverageEnd?: string;

  constructor(
    message: string,
    status: number,
    code?: string,
    coverageStart?: string,
    coverageEnd?: string
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.coverageStart = coverageStart;
    this.coverageEnd = coverageEnd;
  }
}

const DEFAULT_TIMEOUT_MS = 12_000;
let cachedMeta: FeedMeta | null = null;
let inflightMeta: Promise<FeedMeta> | null = null;
const frequencyCache = new Map<string, NetworkFrequencyResponse>();
const stationHeadwaysCache = new Map<string, StationHeadwaysResponse>();
const playbackCache = new Map<string, NetworkPlaybackResponse>();

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);
  const onExternalAbort = () => controller.abort();
  signal?.addEventListener("abort", onExternalAbort, { once: true });

  try {
    const response = await fetch(url, { signal: controller.signal, cache: "no-store" });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      const code = payload?.detail?.code as string | undefined;
      const coverageStart = payload?.detail?.coverage_start as string | undefined;
      const coverageEnd = payload?.detail?.coverage_end as string | undefined;
      const message =
        code === "gtfs_out_of_coverage"
          ? OUT_OF_COVERAGE_MESSAGE
          : payload?.detail?.message || "The analytics server could not respond.";
      throw new ApiError(message, response.status, code, coverageStart, coverageEnd);
    }
    return payload as T;
  } finally {
    window.clearTimeout(timeout);
    signal?.removeEventListener("abort", onExternalAbort);
  }
}

export function clearFeedCaches() {
  cachedMeta = null;
  frequencyCache.clear();
  stationHeadwaysCache.clear();
  playbackCache.clear();
}

export async function refreshFeedMeta(): Promise<FeedMeta> {
  const prevCoverage = cachedMeta
    ? `${cachedMeta.coverage.start_date}|${cachedMeta.coverage.end_date}`
    : null;
  const fresh = await fetchJson<FeedMeta>(`${apiBase}/meta`);
  const nextCoverage = `${fresh.coverage.start_date}|${fresh.coverage.end_date}`;
  if (prevCoverage !== null && prevCoverage !== nextCoverage) {
    frequencyCache.clear();
    stationHeadwaysCache.clear();
    playbackCache.clear();
  }
  cachedMeta = fresh;
  return fresh;
}

export async function fetchFeedMeta(_signal?: AbortSignal): Promise<FeedMeta> {
  if (cachedMeta) return cachedMeta;
  if (!inflightMeta) {
    // Do not tie the shared singleton request to one caller's abort signal
    // (React StrictMode mounts/unmounts twice in development).
    inflightMeta = fetchJson<FeedMeta>(`${apiBase}/meta`)
      .then((meta) => {
        cachedMeta = meta;
        return meta;
      })
      .finally(() => {
        inflightMeta = null;
      });
  }
  return inflightMeta;
}

export function getFrequencyCacheKey(
  serviceDate: string,
  windowKey: TimeWindowKey,
  lineFilter: string | null
): string {
  return `${serviceDate}|${windowKey}|${lineFilter ?? "ALL"}`;
}

export function getCachedNetworkFrequency(
  serviceDate: string,
  windowKey: TimeWindowKey,
  lineFilter: string | null
): NetworkFrequencyResponse | undefined {
  return frequencyCache.get(getFrequencyCacheKey(serviceDate, windowKey, lineFilter));
}

export async function fetchNetworkFrequency(
  serviceDate: string,
  windowKey: TimeWindowKey,
  lineFilter: string | null,
  signal?: AbortSignal
): Promise<NetworkFrequencyResponse> {
  const key = getFrequencyCacheKey(serviceDate, windowKey, lineFilter);
  const cached = frequencyCache.get(key);
  if (cached) return cached;

  const params = new URLSearchParams({ date: serviceDate, window: windowKey });
  if (lineFilter) params.set("line", lineFilter);
  const data = await fetchJson<NetworkFrequencyResponse>(`${apiBase}/network/frequency?${params}`, signal);
  frequencyCache.set(key, data);
  return data;
}

export function getStationHeadwaysCacheKey(
  stationId: string,
  serviceDate: string,
  lineFilter: string | null = null
): string {
  return `${stationId}|${serviceDate}|${lineFilter ?? "ALL"}`;
}

export function getCachedStationHeadways(
  stationId: string,
  serviceDate: string,
  lineFilter: string | null = null
): StationHeadwaysResponse | undefined {
  return stationHeadwaysCache.get(getStationHeadwaysCacheKey(stationId, serviceDate, lineFilter));
}

export async function fetchStationHeadways(
  stationId: string,
  serviceDate: string,
  signal?: AbortSignal,
  lineFilter: string | null = null
): Promise<StationHeadwaysResponse> {
  const key = getStationHeadwaysCacheKey(stationId, serviceDate, lineFilter);
  const cached = stationHeadwaysCache.get(key);
  if (cached) return cached;

  const params = new URLSearchParams({ date: serviceDate });
  if (lineFilter) params.set("line", lineFilter);
  const data = await fetchJson<StationHeadwaysResponse>(
    `${apiBase}/stations/${encodeURIComponent(stationId)}/headways?${params}`,
    signal
  );
  stationHeadwaysCache.set(key, data);
  return data;
}

export function getCachedNetworkPlayback(serviceDate: string): NetworkPlaybackResponse | undefined {
  return playbackCache.get(serviceDate);
}

export async function fetchNetworkPlayback(
  serviceDate: string,
  signal?: AbortSignal
): Promise<NetworkPlaybackResponse> {
  const cached = playbackCache.get(serviceDate);
  if (cached) return cached;

  const params = new URLSearchParams({ date: serviceDate });
  const data = await fetchJson<NetworkPlaybackResponse>(`${apiBase}/network/playback?${params}`, signal);
  playbackCache.set(serviceDate, data);
  return data;
}
