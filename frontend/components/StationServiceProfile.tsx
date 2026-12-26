import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  fetchStationHeadways,
  getCachedStationHeadways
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
  { key: "all_day", label: "All day" },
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
  if (mode === "commuter_rail") return "Commuter rail";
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

export default function StationServiceProfile({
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

  useEffect(() => {
    setSelectedDeparture(null);
    if (!serviceDate) {
      setLoading(!meta);
      setError(meta ? "Schedule date is unavailable." : "");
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
        setError(err instanceof ApiError ? err.message : "Could not load scheduled service profile.");
      });

    return () => controller.abort();
  }, [meta, retryCount, serviceDate, stationId]);

  const activeDirection = useMemo(() => {
    if (!data || data.combined_by_direction.length === 0) return null;
    return (
      data.combined_by_direction.find((d) => d.direction_key === directionKey) ??
      data.combined_by_direction[0]
    );
  }, [data, directionKey]);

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

  return (
    <div className="service-profile" aria-label="Scheduled service profile">
      <div className="profile-control-bar">
        <div className="pill-group" role="group" aria-label="Service day profile">
          {DAY_PILLS.map((pill) => (
            <button
              key={pill.key}
              type="button"
              className="pill-button profile-pill"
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
        {loading && <span className="profile-loading" role="status">Loading…</span>}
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
        <p className="departure-status" role="status">Loading scheduled service profile…</p>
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
          {/* Direction selector — never merges opposite directions or modes */}
          <div className="profile-directions" role="group" aria-label="Travel direction">
            {data.combined_by_direction.map((dir) => {
              const isSelected = dir.direction_key === activeDirection.direction_key;
              return (
                <button
                  key={dir.direction_key}
                  type="button"
                  className="direction-chip"
                  aria-pressed={isSelected}
                  onClick={() => {
                    setDirectionKey(dir.direction_key);
                    setSelectedDeparture(null);
                  }}
                >
                  <span className="direction-chip-top">
                    <span className="direction-mode-tag">{modeLabel(dir.service_mode)}</span>
                    <span className="direction-dots" aria-hidden="true">
                      {dir.lines.map((lineId) => (
                        <span
                          key={lineId}
                          className="direction-dot"
                          style={{ backgroundColor: lineById[lineId as LineId]?.color ?? "#50616d" }}
                        />
                      ))}
                    </span>
                  </span>
                  <span className="direction-chip-dest">
                    {dir.toward_station_name
                      ? `→ ${formatTransitName(dir.toward_station_name)}`
                      : dir.compass}
                  </span>
                </button>
              );
            })}
          </div>

          {/* Window selector */}
          <div className="profile-window-row" role="group" aria-label="Time window">
            {WINDOW_PILLS.map((pill) => (
              <button
                key={pill.key}
                type="button"
                className="pill-button profile-window-pill"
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

          {/* Pure SVG chronological departure timeline */}
          <DepartureTimeline
            departures={activeDirection.departures}
            lines={activeDirection.lines}
            windowKey={windowKey}
            activeDeparture={selectedDeparture}
            onSelectDeparture={setSelectedDeparture}
          />

          {/* Headline scheduled metrics directly from backend */}
          <div className="profile-metrics">
            <div className="profile-metric">
              <span className="profile-metric-label">Median headway</span>
              <strong>{fmtNum(activeMetrics.median_headway_minutes, " min")}</strong>
            </div>
            <div className="profile-metric">
              <span className="profile-metric-label">
                Trips / hr
                {activeMetrics.rate_basis === "service_span" && <span className="metric-sub"> (span)</span>}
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
              <strong>First / last:</strong>{" "}
              {fmtSpan(activeMetrics.first_departure_seconds, activeMetrics.last_departure_seconds)}
            </span>
            {activeMetrics.departures === 1 && (
              <span className="profile-hint-inline">1 departure (spacing n/a)</span>
            )}
          </div>

          {/* Peak vs. Off-Peak comparison strip */}
          <div className="profile-compare">
            <div className="profile-section-label">Peak vs. off-peak (selected direction)</div>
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
          </div>

          {/* Per-line breakdown for the active direction */}
          {matchingLines.length > 0 && (
            <div className="profile-lines">
              <div className="profile-section-label">
                By line ({WINDOW_PILLS.find((w) => w.key === windowKey)?.label ?? "All day"})
              </div>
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
            </div>
          )}
        </div>
      )}

      <footer className="departure-footer">
        <span>Scheduled GTFS service · not live</span>
        {data && <span>{data.service_date}</span>}
      </footer>
    </div>
  );
}
