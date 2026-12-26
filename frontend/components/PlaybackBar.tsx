import type { DayType, FeedMeta } from "./api";
import {
  formatPlaybackClock,
  getServicePeriod,
  PERIOD_JUMPS,
  PLAYBACK_SPEEDS
} from "./playbackEngine";
import { lineById, lines } from "./railMap";
import type { LineId } from "./railMap";

interface PlaybackBarProps {
  meta: FeedMeta | null;
  dayType: DayType;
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

export default function PlaybackBar({
  meta,
  dayType,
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
  loading,
  error,
  onRetry,
  onClose
}: PlaybackBarProps) {
  const clock = formatPlaybackClock(simSeconds);
  const period = getServicePeriod(simSeconds);
  const orderedActiveLines = lines.filter((line) => activeLines.includes(line.id));

  return (
    <section className="playback-bar" aria-label="Scheduled network playback controls">
      <div className="playback-top-row">
        <div className="playback-transport">
          <button
            type="button"
            className="playback-btn is-primary"
            onClick={onTogglePlay}
            disabled={loading || !hasService || Boolean(error)}
            aria-label={playing ? "Pause playback" : "Play playback"}
          >
            {playing ? (
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
                <rect x="6" y="5" width="4" height="14" rx="1" />
                <rect x="14" y="5" width="4" height="14" rx="1" />
              </svg>
            ) : (
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
                <path d="M7 5.2v13.6a1 1 0 0 0 1.5.86l11.2-6.8a1 1 0 0 0 0-1.72L8.5 4.34A1 1 0 0 0 7 5.2Z" />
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
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 9a8 8 0 1 1 0 6M4 4v5h5" />
            </svg>
          </button>
          <div className="playback-clock">
            <span className="playback-time">
              {clock.time}
              {clock.nextDay && <span className="playback-next-day">+1d</span>}
            </span>
            <span className="playback-period-pill">{period.label}</span>
          </div>
        </div>

        <div className="playback-meta-right">
          <div className="playback-speeds" role="group" aria-label="Playback speed">
            {PLAYBACK_SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                className="pill-button playback-mini-pill"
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
            ×
          </button>
        </div>
      </div>

      <div className="playback-scrubber-row">
        <span className="playback-bound">
          {formatPlaybackClock(timeRange.start_seconds).time}
        </span>
        <input
          type="range"
          className="playback-scrubber"
          aria-label="Simulated time of day"
          min={timeRange.start_seconds}
          max={timeRange.end_seconds}
          step={15}
          value={Math.min(Math.max(simSeconds, timeRange.start_seconds), timeRange.end_seconds)}
          disabled={loading || !hasService}
          onChange={(event) => onScrub(Number(event.target.value))}
        />
        <span className="playback-bound">
          {formatPlaybackClock(timeRange.end_seconds).time}
          {timeRange.end_seconds >= 24 * 3600 ? "+" : ""}
        </span>
      </div>

      <div className="playback-bottom-row">
        <div className="playback-groups">
          <div className="pill-group" role="group" aria-label="Playback service day">
            {DAY_PILLS.map((pill) => (
              <button
                key={pill.key}
                type="button"
                className="pill-button playback-mini-pill"
                aria-pressed={dayType === pill.key}
                disabled={!meta}
                onClick={() => onDayTypeChange(pill.key)}
              >
                {pill.label}
              </button>
            ))}
          </div>

          <div className="pill-group" role="group" aria-label="Jump to service period">
            {PERIOD_JUMPS.map((jump) => (
              <button
                key={jump.key}
                type="button"
                className="pill-button playback-mini-pill"
                onClick={() => onScrub(jump.seconds)}
                disabled={loading || !hasService}
              >
                {jump.label}
              </button>
            ))}
          </div>
        </div>

        <div className="playback-activity" role="status">
          {error ? (
            <span className="playback-error-inline">
              {error}{" "}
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
                <span className="playback-active-dots" aria-label={`Active lines: ${orderedActiveLines.map((l) => l.id).join(", ")}`}>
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
