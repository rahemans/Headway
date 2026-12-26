import { memo, useMemo } from "react";
import type { ScheduledDeparturePoint, TimeWindowKey } from "./api";
import { lineById } from "./railMap";
import type { LineId } from "./railMap";
import { parseHeadsign } from "./transitLabels";

interface DepartureTimelineProps {
  departures: ScheduledDeparturePoint[];
  lines: string[];
  windowKey: TimeWindowKey;
  activeDeparture: ScheduledDeparturePoint | null;
  onSelectDeparture: (dep: ScheduledDeparturePoint | null) => void;
}

const WINDOW_BOUNDS: Record<Exclude<TimeWindowKey, "all_day">, [number, number, number]> = {
  am_peak: [6 * 3600, 9 * 3600, 3600],
  midday: [9 * 3600, 15 * 3600, 2 * 3600],
  pm_peak: [15 * 3600, 19 * 3600, 3600],
  evening: [19 * 3600, 22 * 3600, 3600],
  late_night: [22 * 3600, 26 * 3600, 3600]
};

export function formatServiceClock(seconds: number, includePeriod = true): string {
  const overnight = seconds >= 24 * 3600;
  const wrapped = ((seconds % (24 * 3600)) + 24 * 3600) % (24 * 3600);
  const hour24 = Math.floor(wrapped / 3600);
  const minute = Math.floor((wrapped % 3600) / 60);
  const hour12 = hour24 % 12 === 0 ? 12 : hour24 % 12;
  const suffix = hour24 >= 12 ? "p" : "a";
  const base = includePeriod
    ? `${hour12}:${String(minute).padStart(2, "0")}${suffix}`
    : `${hour12}${suffix}`;
  return overnight && includePeriod ? `${base} (+1d)` : base;
}

function tickColor(lineId: string): string {
  if (lineId === "SILVER") return "var(--silver-tick)";
  if (lineId === "TRE") return "var(--tre-tick)";
  if (lineId === "GREEN") return "var(--green-tick)";
  return lineById[lineId as LineId]?.color ?? "var(--accent-ink)";
}

function shortLineTag(lineId: string): string {
  if (lineId === "ORANGE") return "ORG";
  if (lineId === "SILVER") return "SLV";
  if (lineId === "GREEN") return "GRN";
  if (lineId === "BLUE") return "BLU";
  return lineId;
}

const DepartureTimeline = memo(function DepartureTimeline({
  departures,
  lines,
  windowKey,
  activeDeparture,
  onSelectDeparture
}: DepartureTimelineProps) {
  const { startSec, endSec, axisTicks, visibleDepartures } = useMemo(() => {
    if (windowKey === "all_day") {
      const minDep = departures.length > 0 ? Math.min(...departures.map((d) => d.seconds)) : 4 * 3600;
      const maxDep = departures.length > 0 ? Math.max(...departures.map((d) => d.seconds)) : 26 * 3600;
      const start = Math.min(4 * 3600, Math.floor(minDep / 3600) * 3600);
      const end = Math.max(26 * 3600, Math.ceil(maxDep / 3600) * 3600);
      const step = end - start > 20 * 3600 ? 4 * 3600 : 3 * 3600;
      const ticks: number[] = [];
      for (let t = start; t <= end; t += step) ticks.push(t);
      if (ticks[ticks.length - 1] !== end) ticks.push(end);
      return { startSec: start, endSec: end, axisTicks: ticks, visibleDepartures: departures };
    }

    const [start, end, step] = WINDOW_BOUNDS[windowKey];
    const ticks: number[] = [];
    for (let t = start; t <= end; t += step) ticks.push(t);
    const filtered = departures.filter((d) => d.seconds >= start && d.seconds < end);
    return { startSec: start, endSec: end, axisTicks: ticks, visibleDepartures: filtered };
  }, [departures, windowKey]);

  const span = Math.max(1, endSec - startSec);
  const trackOrder = lines.length > 0 ? lines : Array.from(new Set(visibleDepartures.map((d) => d.line)));
  const multiTrack = trackOrder.length > 1;
  const svgWidth = 340;
  const labelWidth = multiTrack ? 32 : 0;
  const padRight = 6;
  const padLeft = labelWidth + (multiTrack ? 4 : 2);
  const plotWidth = svgWidth - padLeft - padRight;
  const trackHeight = multiTrack ? 16 : 28;
  const trackGap = multiTrack ? 5 : 0;
  const topPad = 4;
  const tracksHeight = trackOrder.length * trackHeight + Math.max(0, trackOrder.length - 1) * trackGap;
  const axisY = topPad + tracksHeight + 6;
  const svgHeight = axisY + 18;

  const xFor = (seconds: number) => padLeft + ((seconds - startSec) / span) * plotWidth;
  const tickWidth = visibleDepartures.length > 120 ? 1.35 : visibleDepartures.length > 60 ? 1.75 : 2.3;

  const byLine = useMemo(() => {
    const map = new Map<string, ScheduledDeparturePoint[]>();
    for (const lineId of trackOrder) map.set(lineId, []);
    for (const dep of visibleDepartures) {
      const list = map.get(dep.line);
      if (list) list.push(dep);
      else map.set(dep.line, [dep]);
    }
    return map;
  }, [trackOrder, visibleDepartures]);

  const parsedActive = activeDeparture
    ? parseHeadsign(activeDeparture.headsign, lineById[activeDeparture.line as LineId]?.id)
    : null;

  return (
    <div className="timeline-wrap">
      <div className="timeline-header-row">
        <span className="timeline-eyebrow">
          {windowKey === "all_day" ? "24-hour departure rhythm" : "Window departure rhythm"}
        </span>
        <span className="timeline-count">{visibleDepartures.length} scheduled</span>
      </div>

      <svg
        className="departure-timeline-svg"
        viewBox={`0 0 ${svgWidth} ${svgHeight}`}
        role="img"
        aria-label={`Scheduled departure timeline showing ${visibleDepartures.length} departures`}
        onMouseLeave={() => onSelectDeparture(null)}
      >
        {axisTicks.map((t) => {
          const x = xFor(t);
          return (
            <line
              key={`grid-${t}`}
              x1={x}
              x2={x}
              y1={topPad}
              y2={axisY - 2}
              className="timeline-grid-line"
            />
          );
        })}

        {trackOrder.map((lineId, idx) => {
          const y = topPad + idx * (trackHeight + trackGap);
          const deps = byLine.get(lineId) ?? [];
          const color = tickColor(lineId);
          return (
            <g key={lineId}>
              {multiTrack && (
                <text
                  x={labelWidth - 4}
                  y={y + trackHeight / 2 + 3}
                  textAnchor="end"
                  className="timeline-track-label"
                  fill={lineId === "SILVER" ? "var(--silver-label)" : lineId === "TRE" ? "var(--tre-tick)" : lineId === "GREEN" ? "var(--green-tick)" : color}
                >
                  {shortLineTag(lineId)}
                </text>
              )}
              <rect
                x={padLeft}
                y={y}
                width={plotWidth}
                height={trackHeight}
                rx={3}
                className="timeline-track-bg"
              />
              {deps.map((dep, depIdx) => {
                const x = xFor(dep.seconds);
                const isSelected =
                  activeDeparture !== null &&
                  activeDeparture.seconds === dep.seconds &&
                  activeDeparture.line === dep.line &&
                  activeDeparture.headsign === dep.headsign;
                return (
                  <g
                    key={`${dep.line}-${dep.seconds}-${depIdx}`}
                    className="timeline-tick-group"
                    tabIndex={0}
                    role="button"
                    aria-label={`${formatServiceClock(dep.seconds)} ${dep.line}${dep.headsign ? ` ${dep.headsign}` : ""}`}
                    onMouseEnter={() => onSelectDeparture(dep)}
                    onFocus={() => onSelectDeparture(dep)}
                    onClick={() => onSelectDeparture(isSelected ? null : dep)}
                  >
                    <title>
                      {formatServiceClock(dep.seconds)} · {dep.line}
                      {dep.headsign ? ` · ${dep.headsign}` : ""}
                      {dep.pattern_type !== "standard" ? ` (${dep.pattern_type.replace("_", "-")})` : ""}
                    </title>
                    <rect
                      x={x - Math.max(tickWidth, 3.6) / 2}
                      y={y - 1}
                      width={Math.max(tickWidth, 3.6)}
                      height={trackHeight + 2}
                      fill="transparent"
                    />
                    {isSelected && (
                      <rect
                        x={x - Math.max(tickWidth, 2.4) / 2 - 1.2}
                        y={y - 1.2}
                        width={Math.max(tickWidth, 2.4) + 2.4}
                        height={trackHeight + 2.4}
                        rx={1.5}
                        fill="#FEC006"
                      />
                    )}
                    <rect
                      x={x - (isSelected ? Math.max(tickWidth, 2.4) : tickWidth) / 2}
                      y={y + (isSelected ? 0 : 1.5)}
                      width={isSelected ? Math.max(tickWidth, 2.4) : tickWidth}
                      height={isSelected ? trackHeight : trackHeight - 3}
                      rx={0.75}
                      fill={color}
                      opacity={activeDeparture && !isSelected ? 0.36 : 0.96}
                    />
                  </g>
                );
              })}
            </g>
          );
        })}

        <line
          x1={padLeft}
          x2={padLeft + plotWidth}
          y1={axisY}
          y2={axisY}
          className="timeline-axis-line"
        />
        {axisTicks.map((t, i) => {
          const x = Math.min(Math.max(xFor(t), padLeft), svgWidth - padRight);
          const anchor = i === 0 ? "start" : i === axisTicks.length - 1 ? "end" : "middle";
          return (
            <text key={`lbl-${t}`} x={x} y={axisY + 13} textAnchor={anchor} className="timeline-axis-label">
              {formatServiceClock(t, false)}
            </text>
          );
        })}
      </svg>

      <div className="timeline-readout" role="status">
        {activeDeparture ? (
          <>
            <span className="timeline-readout-time">{formatServiceClock(activeDeparture.seconds)}</span>
            <span
              className="service-swatch"
              style={{ backgroundColor: lineById[activeDeparture.line as LineId]?.color ?? "#50616d" }}
            />
            <span className="timeline-readout-dest">
              {parsedActive?.destination ?? activeDeparture.line}
            </span>
            {activeDeparture.pattern_type !== "standard" && (
              <span className="pattern-pill">
                {activeDeparture.pattern_type === "short_turn" ? "Short-turn" : "Extended"}
              </span>
            )}
          </>
        ) : (
          <span className="timeline-readout-hint">
            {visibleDepartures.length === 0
              ? "No scheduled departures in this window."
              : "Hover or tap a mark to inspect a departure"}
          </span>
        )}
      </div>
    </div>
  );
});

export default DepartureTimeline;
