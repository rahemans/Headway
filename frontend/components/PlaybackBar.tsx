import { useMemo } from "react";
import type { DayType, FeedMeta } from "./api";
import {
  formatPlaybackClock,
  getServicePeriod,
  PERIOD_JUMPS,
  PLAYBACK_SPEEDS
} from "./playbackEngine";
import { lineById } from "./railMap";
import type { LineId } from "./railMap";

interface PlaybackBarProps {
  meta: FeedMeta | null;
  dayType: DayType;
  serviceDate?: string;
  onDayTypeChange: (dayType: Exclude<DayType, "custom">) => void;
  simSeconds: number;
  timeRange: { start_seconds: number; end_seconds: number };
  playing: boolean;
  onTogglePlay: () => void;
  onReset: () => void;
  onScrub: (seconds: number) => void;
  speed: number;
  onSpeedChange: (speed: number) => void;
  activeTrainCount: number;
  activeLines: string[];
  periodDepartures: number | null;
  hasService: boolean;
  outOfCoverage?: boolean;
  loading: boolean;
  error: string;
  onRetry: () => void;
  onClose: () => void;
}

const DAY_PILLS: { key: Exclude<DayType, "custom">; label: string }[] = [
  { key: "weekday", label: "Weekday" },
  { key: "saturday", label: "Sat" },
  { key: "sunday", label: "Sun" }
];

function formatServiceDateLabel(isoDate?: string): string | null {
  if (!isoDate) return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!match) return isoDate;
  const d = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
}

function formatAxisHour(seconds: number): string {
  const nextDay = seconds >= 24 * 3600;
  const wrapped = ((seconds % (24 * 3600)) + 24 * 3600) % (24 * 3600);
  const hour24 = Math.floor(wrapped / 3600);
  const hour12 = hour24 % 12 === 0 ? 12 : hour24 % 12;
  const suffix = hour24 >= 12 ? "p" : "a";
  return nextDay ? `${hour12}${suffix}+` : `${hour12}${suffix}`;
}

export default function PlaybackBar({
  meta,
  dayType,
  serviceDate,
  onDayTypeChange,
  simSeconds,
  timeRange,
  playing,
  onTogglePlay,
  onReset,
  onScrub,
  speed,
  onSpeedChange,
  activeTrainCount,
  activeLines,
  periodDepartures,
  hasService,
  outOfCoverage,
  loading,
  error,
  onRetry,
  onClose
}: PlaybackBarProps) {
  const clock = formatPlaybackClock(simSeconds);
  const period = getServicePeriod(simSeconds);
  const orderedActiveLines = activeLines
    .map((id) => lineById[id as LineId])
    .filter((line): line is NonNullable<typeof line> => Boolean(line));
  const dateLabel = formatServiceDateLabel(serviceDate);

  const clampedSim = Math.min(Math.max(simSeconds, timeRange.start_seconds), timeRange.end_seconds);
  const span = Math.max(1, timeRange.end_seconds - timeRange.start_seconds);
  const progressPct = ((clampedSim - timeRange.start_seconds) / span) * 100;

  const axisTicks = useMemo(() => {
    const step = 4 * 3600;
    const firstMultiple = Math.ceil(timeRange.start_seconds / step) * step;
    const ticks: { seconds: number; pct: number; label: string }[] = [];
    for (let t = firstMultiple; t <= timeRange.end_seconds; t += step) {
      const pct = ((t - timeRange.start_seconds) / span) * 100;
      if (pct >= 0 && pct <= 100) {
        ticks.push({ seconds: t, pct, label: formatAxisHour(t) });
      }
    }
    if (ticks.length === 0 || ticks[0].pct > 6) {
      ticks.unshift({
        seconds: timeRange.start_seconds,
        pct: 0,
        label: formatAxisHour(timeRange.start_seconds)
      });
    }
    if (ticks[ticks.length - 1].pct < 94) {
      ticks.push({
        seconds: timeRange.end_seconds,
        pct: 100,
        label: formatAxisHour(timeRange.end_seconds)
      });
    }
    return ticks;
  }, [span, timeRange.end_seconds, timeRange.start_seconds]);

  return (
    <section className="playback-bar" aria-label="Scheduled network playback controls">
      <div className="playback-top-row">
        <div className="playback-transport">
          <button
            type="button"
            className="playback-btn is-primary"
            onClick={onTogglePlay}
            disabled={loading || !hasService || outOfCoverage || Boolean(error)}
            aria-label={playing ? "Pause playback" : "Play playback"}
          >
            {playing ? (
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="5" width="4.2" height="14" rx="1" />
                <rect x="13.8" y="5" width="4.2" height="14" rx="1" />
              </svg>
            ) : (
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor" className="playback-play-icon">
                <path d="M7.5 5.2v13.6a1 1 0 0 0 1.5.86l11-6.8a1 1 0 0 0 0-1.72l-11-6.8a1 1 0 0 0-1.5.86Z" />
              </svg>
            )}
          </button>
          <button
            type="button"
            className="playback-btn"
            onClick={onReset}
            disabled={loading}
            aria-label="Reset playback"
            title="Reset to start of day"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 9a8 8 0 1 1 0 6M4 4v5h5" />
            </svg>
          </button>
          <div className="playback-clock">
            <span className="playback-time">
              {clock.time}
              {clock.nextDay && <span className="playback-next-day">+1d</span>}
            </span>
            <div className="playback-clock-meta">
              <span className="playback-period-pill">{period.label}</span>
              {dateLabel && (
                <span className="playback-date" title={`Representative schedule date: ${serviceDate}`}>
                  {dateLabel}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="playback-meta-right">
          <div className="playback-seg-group" role="group" aria-label="Playback speed">
            {PLAYBACK_SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                className="playback-seg-btn"
                aria-pressed={speed === s}
                onClick={() => onSpeedChange(s)}
              >
                {s}×
              </button>
            ))}
          </div>
          <button
            type="button"
            className="playback-close"
            onClick={onClose}
            aria-label="Close playback"
            title="Close playback"
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round">
              <path d="m6 6 12 12M18 6 6 18" />
            </svg>
          </button>
        </div>
      </div>

      <div className="playback-timeline">
        <div className="playback-scrubber-wrap">
          <input
            type="range"
            className="playback-scrubber"
            aria-label="Simulated time of day"
            min={timeRange.start_seconds}
            max={timeRange.end_seconds}
            step={15}
            value={clampedSim}
            disabled={loading || !hasService || outOfCoverage || Boolean(error)}
            style={{ ["--progress" as string]: `${progressPct.toFixed(2)}%` }}
            onChange={(event) => onScrub(Number(event.target.value))}
          />
        </div>
        <div className="playback-axis" aria-hidden="true">
          {axisTicks.map((tick, index) => {
            const isStart = index === 0;
            const isEnd = index === axisTicks.length - 1;
            const classes = isStart
              ? "playback-axis-tick is-start"
              : isEnd
              ? "playback-axis-tick is-end"
              : "playback-axis-tick";
            return (
              <span
                key={tick.seconds}
                className={classes}
                style={{ left: `${tick.pct.toFixed(2)}%` }}
              >
                <span className="playback-tick-mark" />
                <span className="playback-tick-label">{tick.label}</span>
              </span>
            );
          })}
        </div>
      </div>

      <div className="playback-bottom-row">
        <div className="playback-groups">
          <div className="playback-seg-group" role="group" aria-label="Playback service day">
            {DAY_PILLS.map((pill) => (
              <button
                key={pill.key}
                type="button"
                className="playback-seg-btn"
                aria-pressed={dayType === pill.key}
                disabled={!meta}
                onClick={() => onDayTypeChange(pill.key)}
              >
                {pill.label}
              </button>
            ))}
          </div>

          <div className="playback-jumps" role="group" aria-label="Jump to service period">
            {PERIOD_JUMPS.map((jump) => (
              <button
                key={jump.key}
                type="button"
                className="playback-jump-btn"
                onClick={() => onScrub(jump.seconds)}
                disabled={loading || !hasService || outOfCoverage || Boolean(error)}
              >
                {jump.label}
              </button>
            ))}
          </div>
        </div>

        <div className="playback-activity" role="status">
          {error ? (
            <span className="playback-error-inline">
              {error}
              {outOfCoverage && meta
                ? ` Feed coverage: ${meta.coverage.start_date} – ${meta.coverage.end_date}.`
                : ""}{" "}
              <button type="button" className="text-button" onClick={onRetry}>
                Retry
              </button>
            </span>
          ) : loading ? (
            <span>Loading schedule…</span>
          ) : !hasService ? (
            <span>No scheduled rail service</span>
          ) : (
            <>
              <span>
                <strong>{activeTrainCount}</strong> {activeTrainCount === 1 ? "train" : "trains"}
              </span>
              {orderedActiveLines.length > 0 && (
                <span
                  className="playback-active-dots"
                  aria-label={`Active lines: ${orderedActiveLines.map((l) => l.id).join(", ")}`}
                >
                  {orderedActiveLines.map((line) => (
                    <span
                      key={line.id}
                      className="playback-line-dot"
                      style={{ backgroundColor: lineById[line.id as LineId]?.color ?? "#50616d" }}
                      title={line.label}
                    />
                  ))}
                </span>
              )}
              {periodDepartures !== null && (
                <span className="playback-dep-count">
                  {periodDepartures.toLocaleString()} dep.
                </span>
              )}
            </>
          )}
        </div>
      </div>

      <div className="playback-disclaimer">
        Scheduled GTFS simulation · not live vehicle tracking
      </div>
    </section>
  );
}
