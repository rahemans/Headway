import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  fetchStationHeadways,
  getCachedStationHeadways,
  isDateInCoverage,
  OUT_OF_COVERAGE_MESSAGE,
  refreshFeedMeta
} from "./api";
import type {
  DayType,
  FeedMeta,
  ScheduledDeparturePoint,
  StationHeadwaysResponse,
  TimeWindowKey
} from "./api";
import DepartureTimeline, { formatServiceClock } from "./DepartureTimeline";
import { lineById } from "./railMap";
import type { LineId } from "./railMap";
import { formatTransitName } from "./transitLabels";

interface StationServiceProfileProps {
  stationId: string;
  meta: FeedMeta | null;
  initialDate: string;
  initialDayType: DayType;
  initialWindowKey: TimeWindowKey;
}

const DAY_PILLS: { key: Exclude<DayType, "custom">; label: string }[] = [
  { key: "weekday", label: "Weekday" },
  { key: "saturday", label: "Sat" },
  { key: "sunday", label: "Sun" }
];

const WINDOW_PILLS: { key: TimeWindowKey; label: string }[] = [
  { key: "all_day", label: "All" },
  { key: "am_peak", label: "AM" },
  { key: "midday", label: "Mid" },
  { key: "pm_peak", label: "PM" },
  { key: "evening", label: "Eve" },
  { key: "late_night", label: "Late" }
];

const COMPARE_WINDOWS: { key: TimeWindowKey; label: string }[] = [
  { key: "am_peak", label: "AM Peak" },
  { key: "midday", label: "Midday" },
  { key: "pm_peak", label: "PM Peak" },
  { key: "evening", label: "Evening" }
];

const SEVERITY_LABELS: Record<string, string> = {
  moderate: "Moderate gap",
  high: "High gap",
  severe: "Severe gap"
};

function fmtNum(value: number | null | undefined, suffix = ""): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const rounded = Number.isInteger(value) ? value.toString() : value.toFixed(1).replace(/\.0$/, "");
  return `${rounded}${suffix}`;
}

function fmtSpan(firstSec: number | null, lastSec: number | null): string {
  if (firstSec === null || lastSec === null) return "—";
  return `${formatServiceClock(firstSec)} – ${formatServiceClock(lastSec)}`;
}

function modeLabel(mode: string): string {
  if (mode === "commuter_rail") return "Commuter";
  if (mode === "light_rail") return "Light rail";
  if (mode === "metro") return "Metro";
  return "Rail";
}

function resolveDateForDay(meta: FeedMeta | null, dayType: DayType, fallbackDate: string): string {
  if (!meta) return fallbackDate;
  if (dayType === "custom" && fallbackDate) return fallbackDate;
  if (dayType === "saturday" && meta.representative_dates.saturday) {
    return meta.representative_dates.saturday.service_date;
  }
  if (dayType === "sunday" && meta.representative_dates.sunday) {
    return meta.representative_dates.sunday.service_date;
  }
  return (
    meta.representative_dates.weekday?.service_date ??
    meta.representative_dates.saturday?.service_date ??
    meta.representative_dates.sunday?.service_date ??
    fallbackDate
  );
}

function DisclosureChevron() {
  return (
    <svg className="profile-chevron" aria-hidden="true" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
      <path d="m4 6 4 4 4-4" />
    </svg>
  );
}

const StationServiceProfile = memo(function StationServiceProfile({
  stationId,
  meta,
  initialDate,
  initialDayType,
  initialWindowKey
}: StationServiceProfileProps) {
  const [dayType, setDayType] = useState<DayType>(initialDayType);
  const [windowKey, setWindowKey] = useState<TimeWindowKey>(initialWindowKey);
  const [directionKey, setDirectionKey] = useState<string>("");
  const [selectedDeparture, setSelectedDeparture] = useState<ScheduledDeparturePoint | null>(null);
  const [data, setData] = useState<StationHeadwaysResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retryCount, setRetryCount] = useState(0);
  const abortRef = useRef<AbortController | null>(null);

  const serviceDate = useMemo(
    () => resolveDateForDay(meta, dayType, initialDate),
    [dayType, initialDate, meta]
  );

  const isOutOfCoverage = Boolean(
    meta && serviceDate && !isDateInCoverage(serviceDate, meta.coverage)
  );

  useEffect(() => {
    setSelectedDeparture(null);
    if (!serviceDate) {
      setLoading(!meta);
      setError(meta ? "Schedule date is unavailable." : "");
      return;
    }

    if (isOutOfCoverage) {
      abortRef.current?.abort();
      setData(null);
      setLoading(false);
      setError(
        `${OUT_OF_COVERAGE_MESSAGE}${meta ? ` Feed coverage: ${meta.coverage.start_date} – ${meta.coverage.end_date}.` : ""}`
      );
      return;
    }

    const cached = getCachedStationHeadways(stationId, serviceDate);
    if (cached) {
      abortRef.current?.abort();
      setData(cached);
      setLoading(false);
      setError("");
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError("");

    fetchStationHeadways(stationId, serviceDate, controller.signal)
      .then((response) => {
        if (!controller.signal.aborted) {
          setData(response);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setLoading(false);
        if (err instanceof ApiError && err.code === "gtfs_out_of_coverage") {
          setData(null);
          const start = err.coverageStart ?? meta?.coverage.start_date;
          const end = err.coverageEnd ?? meta?.coverage.end_date;
          const range = start && end ? ` Feed coverage: ${start} – ${end}.` : "";
          setError(`${OUT_OF_COVERAGE_MESSAGE}${range}`);
          void refreshFeedMeta().catch(() => {});
          return;
        }
        setError(err instanceof ApiError ? err.message : "Could not load scheduled service profile.");
      });

    return () => controller.abort();
  }, [isOutOfCoverage, meta, retryCount, serviceDate, stationId]);

  const activeDirection = useMemo(() => {
    if (!data || data.combined_by_direction.length === 0) return null;
    return (
      data.combined_by_direction.find((d) => d.direction_key === directionKey) ??
      data.combined_by_direction[0]
    );
  }, [data, directionKey]);

  const hasMultipleModes = useMemo(() => {
    if (!data) return false;
    return new Set(data.combined_by_direction.map((d) => d.service_mode)).size > 1;
  }, [data]);

  // Match strictly the (line, direction_id) pairs belonging to the active direction
  // so light rail and commuter rail / opposite directions never mix in the breakdown.
  const matchingLines = useMemo(() => {
    if (!data || !activeDirection) return [];
    const pairs = new Set(activeDirection.departures.map((d) => `${d.line}|${d.direction_id}`));
    return data.by_line.filter((entry) => pairs.has(`${entry.line}|${entry.direction_id}`));
  }, [activeDirection, data]);

  const activeMetrics = activeDirection ? activeDirection.windows[windowKey] : null;
  const severityBadge =
    activeMetrics &&
    (activeMetrics.gap_severity === "moderate" ||
      activeMetrics.gap_severity === "high" ||
      activeMetrics.gap_severity === "severe")
      ? activeMetrics.gap_severity
      : null;

  const activeWindowLabel = WINDOW_PILLS.find((w) => w.key === windowKey)?.label ?? "All";

  return (
    <div className="service-profile" aria-label="Scheduled service profile">
      {/* Compact single-row Day + Window controls */}
      <div className="profile-control-bar">
        <div className="profile-seg-group" role="group" aria-label="Service day profile">
          {DAY_PILLS.map((pill) => (
            <button
              key={pill.key}
              type="button"
              className="profile-seg-btn"
              aria-pressed={dayType === pill.key}
              onClick={() => {
                setDayType(pill.key);
                setSelectedDeparture(null);
              }}
            >
              {pill.label}
            </button>
          ))}
        </div>
        {loading && <span className="profile-loading" role="status">Updating…</span>}
      </div>

      {error && (
        <div className="profile-error" role="status">
          <span>{error}</span>
          <button type="button" className="text-button" onClick={() => setRetryCount((n) => n + 1)}>
            Retry
          </button>
        </div>
      )}

      {!error && !data && loading && (
        <div className="profile-skeleton" role="status" aria-label="Loading scheduled service profile">
          <div className="skeleton-bar is-wide" />
          <div className="skeleton-bar is-chart" />
          <div className="skeleton-bar is-metrics" />
        </div>
      )}

      {data && data.status === "pass_through_only" && (
        <p className="departure-status" role="status">
          Trains pass through without boarding or alighting ({data.pass_through_trips} scheduled).
        </p>
      )}

      {data && data.status === "no_service" && (
        <p className="departure-status" role="status">
          No scheduled rail service on {data.service_date}. Try another service day above.
        </p>
      )}

      {data && data.status === "active" && activeDirection && activeMetrics && (
        <div className="profile-body">
          {/* Streamlined direction selector — calm pills instead of boxed cards */}
          <div className="profile-directions" role="group" aria-label="Travel direction">
            {data.combined_by_direction.map((dir) => {
              const isSelected = dir.direction_key === activeDirection.direction_key;
              return (
                <button
                  key={dir.direction_key}
                  type="button"
                  className={isSelected ? "direction-pill is-active" : "direction-pill"}
                  aria-pressed={isSelected}
                  onClick={() => {
                    setDirectionKey(dir.direction_key);
                    setSelectedDeparture(null);
                  }}
                >
                  <span className="direction-pill-dest">
                    {dir.toward_station_name
                      ? `→ ${formatTransitName(dir.toward_station_name)}`
                      : dir.compass}
                  </span>
                  <span className="direction-pill-meta">
                    <span className="direction-dots" aria-hidden="true">
                      {dir.lines.map((lineId) => (
                        <span
                          key={lineId}
                          className="direction-dot"
                          style={{ backgroundColor: lineById[lineId as LineId]?.color ?? "#50616d" }}
                        />
                      ))}
                    </span>
                    {hasMultipleModes && (
                      <span className="direction-mode-tag">{modeLabel(dir.service_mode)}</span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Quiet text-tab window filter */}
          <div className="profile-window-row" role="group" aria-label="Time window">
            {WINDOW_PILLS.map((pill) => (
              <button
                key={pill.key}
                type="button"
                className="profile-window-btn"
                aria-pressed={windowKey === pill.key}
                onClick={() => {
                  setWindowKey(pill.key);
                  setSelectedDeparture(null);
                }}
              >
                {pill.label}
              </button>
            ))}
          </div>

          {/* Hero visual: generous unboxed SVG departure timeline */}
          <DepartureTimeline
            departures={activeDirection.departures}
            lines={activeDirection.lines}
            windowKey={windowKey}
            activeDeparture={selectedDeparture}
            onSelectDeparture={setSelectedDeparture}
          />

          {/* Cohesive headline metrics strip (typographic, zero nested boxes) */}
          <div className="profile-metrics-strip">
            <div className="profile-metric">
              <span className="profile-metric-label">Median wait</span>
              <strong>{fmtNum(activeMetrics.median_headway_minutes, " min")}</strong>
            </div>
            <div className="profile-metric">
              <span className="profile-metric-label">
                Trips / hr
                {activeMetrics.rate_basis === "service_span" && (
                  <span className="metric-sub" title="Computed across active service span"> (span)</span>
                )}
              </span>
              <strong>{fmtNum(activeMetrics.trips_per_hour)}</strong>
            </div>
            <div className="profile-metric">
              <span className="profile-metric-label">
                Max gap
                {severityBadge && (
                  <span className={`severity-dot is-${severityBadge}`} title={SEVERITY_LABELS[severityBadge]} />
                )}
              </span>
              <strong>{fmtNum(activeMetrics.max_gap_minutes, " min")}</strong>
            </div>
          </div>

          <div className="profile-span-row">
            <span>
              Service span: <strong>{fmtSpan(activeMetrics.first_departure_seconds, activeMetrics.last_departure_seconds)}</strong>
            </span>
            {activeMetrics.departures === 1 && (
              <span className="profile-hint-inline">1 departure</span>
            )}
          </div>

          {/* Secondary collapsible sections keep primary view breathable */}
          <div className="profile-disclosures">
            <details className="profile-disclosure">
              <summary className="profile-disclosure-summary">
                <span>Peak vs. off-peak</span>
                <span className="profile-disclosure-hint">
                  AM {fmtNum(activeDirection.windows.am_peak.median_headway_minutes, "m")} · PM{" "}
                  {fmtNum(activeDirection.windows.pm_peak.median_headway_minutes, "m")}
                </span>
                <DisclosureChevron />
              </summary>
              <div className="compare-grid">
                {COMPARE_WINDOWS.map((cw) => {
                  const m = activeDirection.windows[cw.key];
                  const isActive = windowKey === cw.key;
                  return (
                    <button
                      key={cw.key}
                      type="button"
                      className={isActive ? "compare-cell is-active" : "compare-cell"}
                      onClick={() => {
                        setWindowKey(cw.key);
                        setSelectedDeparture(null);
                      }}
                    >
                      <span className="compare-label">{cw.label}</span>
                      <strong>{fmtNum(m.median_headway_minutes, "m")}</strong>
                      <span className="compare-rate">{fmtNum(m.trips_per_hour, "/hr")}</span>
                    </button>
                  );
                })}
              </div>
            </details>

            {matchingLines.length > 0 && (
              <details className="profile-disclosure">
                <summary className="profile-disclosure-summary">
                  <span>By line ({activeWindowLabel})</span>
                  <span className="profile-disclosure-hint">
                    {matchingLines.length} {matchingLines.length === 1 ? "line" : "lines"}
                  </span>
                  <DisclosureChevron />
                </summary>
                <ul className="profile-line-list">
                  {matchingLines.map((entry) => {
                    const m = entry.windows[windowKey];
                    const lineMeta = lineById[entry.line as LineId];
                    return (
                      <li key={`${entry.line}-${entry.direction_id}`} className="profile-line-row">
                        <span className="profile-line-name">
                          <span
                            className="service-swatch"
                            style={{ backgroundColor: lineMeta?.color ?? "#50616d" }}
                          />
                          <span>{lineMeta?.label ?? entry.line}</span>
                          {(entry.short_turn_departures > 0 || entry.extended_departures > 0) && (
                            <span className="profile-pattern-note">
                              {entry.short_turn_departures > 0 ? `${entry.short_turn_departures} short` : ""}
                              {entry.short_turn_departures > 0 && entry.extended_departures > 0 ? " · " : ""}
                              {entry.extended_departures > 0 ? `${entry.extended_departures} ext` : ""}
                            </span>
                          )}
                        </span>
                        <span className="profile-line-stats">
                          <strong>{fmtNum(m.median_headway_minutes, "m")}</strong>
                          <span>{fmtNum(m.trips_per_hour, "/hr")}</span>
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </details>
            )}
          </div>
        </div>
      )}

      <footer className="departure-footer">
        <span>Scheduled GTFS service · not live</span>
        {data && <span>{data.service_date}</span>}
      </footer>
    </div>
  );
});

export default StationServiceProfile;
