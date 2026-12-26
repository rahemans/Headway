import type {
  AnalyticsSegmentProperties,
  AnalyticsStationProperties,
  GapSeverity,
  MapLens,
  StationMeta
} from "./api";
import type { CompareFields, CompareStatus } from "./frequencyCompare";
import type { ActiveTrainProperties } from "./playbackEngine";
import { lineById, lines } from "./railMap";
import type { LineId } from "./railMap";
import { formatTransitName, parseHeadsign } from "./transitLabels";

export type HoverTarget =
  | {
      kind: "analytics-station";
      x: number;
      y: number;
      station: AnalyticsStationProperties;
      compare?: CompareFields;
    }
  | {
      kind: "analytics-segment";
      x: number;
      y: number;
      segment: AnalyticsSegmentProperties;
      compare?: CompareFields;
    }
  | {
      kind: "line-station";
      x: number;
      y: number;
      stationId: string;
      name: string;
      lineIds: string[];
      meta?: StationMeta;
    }
  | {
      kind: "train";
      x: number;
      y: number;
      train: ActiveTrainProperties;
    };

interface MapHoverCardProps {
  target: HoverTarget;
  lens: MapLens;
  windowLabel: string;
  isPartialLineSelection: boolean;
  pinned?: boolean;
  onDismiss?: () => void;
}

const SEVERITY_LABEL: Record<GapSeverity, string> = {
  none: "Consistent rhythm",
  moderate: "Moderate gap",
  high: "High gap",
  severe: "Severe gap",
  insufficient_data: "Limited departures",
  no_service: "No service",
  pass_through: "Pass-through only"
};

const COMPARE_LABEL: Record<CompareStatus, string> = {
  unchanged: "Unchanged",
  reduced: "Reduced",
  no_service: "No weekend service",
  increased: "Increased",
  pass_through: "Pass-through only"
};

function CompareMetrics({ cmp, rateLabel }: { cmp: CompareFields; rateLabel: string }) {
  const pctText =
    cmp.cmp_pct_tph === null
      ? ""
      : cmp.cmp_pct_tph === 0
      ? " (0%)"
      : ` (${cmp.cmp_pct_tph > 0 ? "+" : ""}${cmp.cmp_pct_tph}%)`;
  return (
    <>
      <div className="hover-stats is-two-col">
        <div>
          <span className="hover-stat-label">{rateLabel}</span>
          <strong>
            {formatNumber(cmp.cmp_wk_tph)} → {formatNumber(cmp.cmp_tph)} / hr
          </strong>
          {cmp.cmp_status !== "pass_through" && (
            <span className="hover-delta-sub">{pctText.trim()}</span>
          )}
        </div>
        <div>
          <span className="hover-stat-label">Typical headway</span>
          <strong>
            {formatNumber(cmp.cmp_wk_med, "m")} → {formatNumber(cmp.cmp_med, "m")}
          </strong>
        </div>
      </div>
      {(cmp.cmp_wk_max_gap !== null || cmp.cmp_max_gap !== null) && (
        <p className="hover-note">
          Max gap: {formatNumber(cmp.cmp_wk_max_gap, " min")} → {formatNumber(cmp.cmp_max_gap, " min")}
        </p>
      )}
    </>
  );
}

function formatNumber(value: number | null | undefined, suffix = ""): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const rounded = Number.isInteger(value) ? value.toString() : value.toFixed(1).replace(/\.0$/, "");
  return `${rounded}${suffix}`;
}

function LinePills({ lineIds }: { lineIds: string[] }) {
  const ordered = lines.filter((line) => lineIds.includes(line.id));
  if (ordered.length === 0) return null;
  return (
    <div className="hover-lines">
      {ordered.map((line) => (
        <span key={line.id} className="hover-line-chip">
          <span className="service-swatch" style={{ backgroundColor: line.color }} />
          {line.id}
        </span>
      ))}
    </div>
  );
}

function describeGap(
  severity: GapSeverity,
  median: number | null,
  maxGap: number | null,
  gapRatio: number | null
): string {
  if (severity === "pass_through") return "Trains pass through without boarding or alighting in this feed.";
  if (severity === "no_service") return "No scheduled rail service during this window.";
  if (severity === "insufficient_data") return "Fewer than two departures in this window to measure spacing.";
  if (severity === "none") {
    if (median !== null && maxGap !== null) {
      return `Consistent spacing (${formatNumber(median, " min")} typical, ${formatNumber(maxGap, " min")} max).`;
    }
    return "No irregular gap inside this window.";
  }
  const ratioText = gapRatio !== null ? ` (${formatNumber(gapRatio, "×")} typical)` : "";
  return `${formatNumber(median, " min")} typical → ${formatNumber(maxGap, " min")} worst gap${ratioText}.`;
}

function modeLabel(mode: string): string {
  if (mode === "commuter_rail") return "Commuter rail";
  if (mode === "light_rail") return "Light rail";
  if (mode === "metro") return "Metro";
  return "Rail";
}

export default function MapHoverCard({
  target,
  lens,
  windowLabel,
  isPartialLineSelection,
  pinned,
  onDismiss
}: MapHoverCardProps) {
  const cardWidth = 280;
  const maxX = typeof window !== "undefined" ? Math.max(12, window.innerWidth - cardWidth - 16) : target.x;
  const left = pinned ? undefined : Math.min(Math.max(12, target.x + 14), maxX);
  const top = pinned ? undefined : Math.max(12, target.y - 16);

  return (
    <div
      className={pinned ? "map-hover-card is-pinned" : "map-hover-card"}
      style={pinned ? undefined : { left, top }}
      role={pinned ? "dialog" : "tooltip"}
      aria-label="Map feature details"
    >
      {pinned && onDismiss && (
        <button
          type="button"
          className="hover-dismiss"
          onClick={onDismiss}
          aria-label="Dismiss details"
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
            <path d="m6 6 12 12M18 6 6 18" />
          </svg>
        </button>
      )}

      {target.kind === "line-station" && (
        <>
          <div className="hover-title">{formatTransitName(target.name)}</div>
          {target.meta?.status === "pass_through_only" ? (
            <p className="hover-note">
              Pass-through only in current schedule ({target.meta.pass_through_trips} trains). No boarding.
            </p>
          ) : (
            <LinePills lineIds={target.lineIds} />
          )}
        </>
      )}

      {target.kind === "train" && (() => {
        const lineMeta = lineById[target.train.line as LineId];
        const parsed = parseHeadsign(target.train.headsign, lineMeta?.id);
        return (
          <>
            <div className="hover-header">
              <div className="hover-title">{parsed.destination}</div>
              {target.train.pattern_type !== "standard" && (
                <span className="pattern-pill">
                  {target.train.pattern_type === "short_turn" ? "Short-turn" : "Extended"}
                </span>
              )}
            </div>
            <div className="hover-lines">
              <span className="hover-line-chip">
                <span className="service-swatch" style={{ backgroundColor: lineMeta?.color ?? "#50616d" }} />
                {lineMeta?.label ?? target.train.line}
                {parsed.direction ? ` · ${parsed.direction}` : ""}
              </span>
            </div>
            <p className="hover-footnote">
              {target.train.status === "dwelling" ? "At station" : "Moving"} · Scheduled simulation
            </p>
          </>
        );
      })()}

      {target.kind === "analytics-station" && (
        <>
          <div className="hover-header">
            <div className="hover-title">{formatTransitName(target.station.name)}</div>
            {target.compare ? (
              <span className={`compare-badge is-${target.compare.cmp_status}`}>
                {COMPARE_LABEL[target.compare.cmp_status]}
              </span>
            ) : lens === "gaps" && (
              <span className={`severity-badge is-${target.station.gap_severity}`}>
                {SEVERITY_LABEL[target.station.gap_severity]}
              </span>
            )}
          </div>
          {target.station.active_lines.length > 0 && (
            <LinePills lineIds={target.station.active_lines} />
          )}

          {target.compare ? (
            target.compare.cmp_status === "pass_through" ? (
              <p className="hover-note">
                Trains pass through without boarding or alighting in this schedule.
              </p>
            ) : (
              <>
                <CompareMetrics cmp={target.compare} rateLabel="Best dir. rate" />
                <p className="hover-footnote">
                  Weekday → {target.compare.cmp_day_label} · {windowLabel}
                </p>
              </>
            )
          ) : target.station.status !== "active" ? (
            <p className="hover-note">
              {target.station.status === "pass_through_only"
                ? `Pass-through only (${target.station.pass_through_trips} trains) — no boarding or alighting.`
                : `No scheduled service during ${windowLabel}.`}
            </p>
          ) : lens === "frequency" ? (
            <>
              <div className="hover-stats">
                <div>
                  <span className="hover-stat-label">Best dir. rate</span>
                  <strong>{formatNumber(target.station.trips_per_hour_best_direction, " / hr")}</strong>
                </div>
                <div>
                  <span className="hover-stat-label">Typical wait</span>
                  <strong>{formatNumber(target.station.median_headway_minutes, " min")}</strong>
                </div>
                <div>
                  <span className="hover-stat-label">Departures</span>
                  <strong>{target.station.trips_total}</strong>
                </div>
              </div>
              <ul className="hover-dir-list">
                {target.station.directions.slice(0, 4).map((dir) => (
                  <li key={dir.direction_key} className="hover-dir-row">
                    <span>
                      <span className="hover-mode-tag">{modeLabel(dir.service_mode)}</span>
                      {dir.toward_station_name
                        ? ` → ${formatTransitName(dir.toward_station_name)}`
                        : ` ${dir.compass}`}
                    </span>
                    <span className="hover-dir-metric">
                      {formatNumber(dir.median_headway_minutes, "m")}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <>
              <p className="hover-note">
                {describeGap(
                  target.station.gap_severity,
                  target.station.median_headway_minutes,
                  target.station.max_gap_minutes,
                  target.station.gap_ratio
                )}
              </p>
              <div className="hover-stats">
                <div>
                  <span className="hover-stat-label">Typical</span>
                  <strong>{formatNumber(target.station.median_headway_minutes, " min")}</strong>
                </div>
                <div>
                  <span className="hover-stat-label">Max gap</span>
                  <strong>{formatNumber(target.station.max_gap_minutes, " min")}</strong>
                </div>
                <div>
                  <span className="hover-stat-label">Ratio</span>
                  <strong>{formatNumber(target.station.gap_ratio, "×")}</strong>
                </div>
              </div>
              <p className="hover-footnote">Gaps measured inside {windowLabel}.</p>
            </>
          )}
          {isPartialLineSelection && (
            <p className="hover-footnote">Full-corridor metrics across all serving lines.</p>
          )}
        </>
      )}

      {target.kind === "analytics-segment" && (
        <>
          <div className="hover-header">
            <div className="hover-title">
              {formatTransitName(target.segment.from_name)} ↔ {formatTransitName(target.segment.to_name)}
            </div>
            {target.compare ? (
              <span className={`compare-badge is-${target.compare.cmp_status}`}>
                {COMPARE_LABEL[target.compare.cmp_status]}
              </span>
            ) : lens === "gaps" && (
              <span className={`severity-badge is-${target.segment.gap_severity}`}>
                {SEVERITY_LABEL[target.segment.gap_severity]}
              </span>
            )}
          </div>
          {target.segment.lines.length > 0 && <LinePills lineIds={target.segment.lines} />}

          {target.compare ? (
            <>
              <CompareMetrics cmp={target.compare} rateLabel="Both ways" />
              <p className="hover-footnote">
                Weekday → {target.compare.cmp_day_label} · {windowLabel}
                {isPartialLineSelection ? " · Full-corridor metrics" : ""}
              </p>
            </>
          ) : lens === "frequency" ? (
            <div className="hover-stats">
              <div>
                <span className="hover-stat-label">Both ways</span>
                <strong>{formatNumber(target.segment.trips_per_hour_total, " / hr")}</strong>
              </div>
              <div>
                <span className="hover-stat-label">Typical wait</span>
                <strong>{formatNumber(target.segment.median_headway_minutes, " min")}</strong>
              </div>
              <div>
                <span className="hover-stat-label">Trips</span>
                <strong>{target.segment.trips_total}</strong>
              </div>
            </div>
          ) : (
            <p className="hover-note">
              {describeGap(
                target.segment.gap_severity,
                target.segment.median_headway_minutes,
                target.segment.max_gap_minutes,
                target.segment.gap_ratio
              )}
            </p>
          )}

          {Object.keys(target.segment.by_line).length > 0 && (
            <div className="hover-line-counts">
              {Object.entries(target.segment.by_line).map(([lineId, count]) => {
                const color = lineById[lineId as LineId]?.color ?? "#50616d";
                return (
                  <span key={lineId} className="hover-line-chip">
                    <span className="service-swatch" style={{ backgroundColor: color }} />
                    {lineId}: {count}
                  </span>
                );
              })}
            </div>
          )}
          <p className="hover-footnote">
            {windowLabel}
            {isPartialLineSelection ? " · Full-corridor metrics" : ""}
          </p>
        </>
      )}
    </div>
  );
}
