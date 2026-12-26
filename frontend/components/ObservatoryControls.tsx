import type { DayType, FeedMeta, MapLens, TimeWindowKey } from "./api";

interface ObservatoryControlsProps {
  lens: MapLens;
  onLensChange: (lens: MapLens) => void;
  playbackOpen: boolean;
  onTogglePlayback: () => void;
  meta: FeedMeta | null;
  dayType: DayType;
  onDayTypeChange: (dayType: DayType) => void;
  activeDate: string;
  onCustomDateChange: (date: string) => void;
  windowKey: TimeWindowKey;
  onWindowChange: (windowKey: TimeWindowKey) => void;
  canCompareWeekday: boolean;
  compareToWeekday: boolean;
  onCompareToWeekdayChange: (next: boolean) => void;
  loading: boolean;
  error: string;
  onRetry: () => void;
  isPartialLineSelection: boolean;
  isNoLineSelection: boolean;
}

const LENSES: { key: MapLens; label: string }[] = [
  { key: "lines", label: "Lines" },
  { key: "frequency", label: "Frequency" },
  { key: "gaps", label: "Gaps" }
];

const DAY_OPTIONS: { key: Exclude<DayType, "custom">; label: string }[] = [
  { key: "weekday", label: "Weekday" },
  { key: "saturday", label: "Sat" },
  { key: "sunday", label: "Sun" }
];

const FALLBACK_WINDOWS: { key: TimeWindowKey; label: string }[] = [
  { key: "am_peak", label: "AM Peak" },
  { key: "midday", label: "Midday" },
  { key: "pm_peak", label: "PM Peak" },
  { key: "evening", label: "Evening" },
  { key: "late_night", label: "Late Night" },
  { key: "all_day", label: "All Day" }
];

const WINDOW_ORDER: TimeWindowKey[] = [
  "am_peak",
  "midday",
  "pm_peak",
  "evening",
  "late_night",
  "all_day"
];

export default function ObservatoryControls({
  lens,
  onLensChange,
  playbackOpen,
  onTogglePlayback,
  meta,
  dayType,
  onDayTypeChange,
  activeDate,
  onCustomDateChange,
  windowKey,
  onWindowChange,
  canCompareWeekday,
  compareToWeekday,
  onCompareToWeekdayChange,
  loading,
  error,
  onRetry,
  isPartialLineSelection,
  isNoLineSelection
}: ObservatoryControlsProps) {
  const windowOptions = meta
    ? [...meta.time_windows].sort(
        (a, b) => WINDOW_ORDER.indexOf(a.key) - WINDOW_ORDER.indexOf(b.key)
      )
    : FALLBACK_WINDOWS;

  const isAnalytical = lens !== "lines";

  return (
    <div className="observatory-hud" role="region" aria-label="Map observatory controls">
      <div className="hud-primary-row">
        <div className="lens-switcher" role="group" aria-label="Map lens">
          {LENSES.map((item) => (
            <button
              key={item.key}
              type="button"
              className="lens-button"
              aria-pressed={lens === item.key}
              onClick={() => onLensChange(item.key)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <button
          type="button"
          className="playback-toggle-btn"
          aria-pressed={playbackOpen}
          onClick={onTogglePlayback}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
            <path d="M7 5.2v13.6a1 1 0 0 0 1.5.86l11.2-6.8a1 1 0 0 0 0-1.72L8.5 4.34A1 1 0 0 0 7 5.2Z" />
          </svg>
          <span>Playback</span>
        </button>
        {isAnalytical && loading && (
          <span className="hud-status" role="status">Updating…</span>
        )}
      </div>

      {isAnalytical && (
        <div className="hud-controls">
          <div className="hud-row">
            <div className="pill-group" role="group" aria-label="Service day">
              {DAY_OPTIONS.map((option) => (
                <button
                  key={option.key}
                  type="button"
                  className="pill-button"
                  aria-pressed={dayType === option.key}
                  onClick={() => onDayTypeChange(option.key)}
                >
                  {option.label}
                </button>
              ))}
            </div>
            {meta && (
              <input
                type="date"
                className="hud-date-input"
                aria-label="Service date"
                min={meta.coverage.start_date}
                max={meta.coverage.end_date}
                value={activeDate}
                onChange={(event) => {
                  if (event.target.value) onCustomDateChange(event.target.value);
                }}
              />
            )}
            {canCompareWeekday && (
              <button
                type="button"
                className="pill-button compare-toggle-pill"
                aria-pressed={compareToWeekday}
                onClick={() => onCompareToWeekdayChange(!compareToWeekday)}
              >
                vs. Weekday
              </button>
            )}
          </div>

          <div className="hud-row pill-group-scroll" role="group" aria-label="Time window">
            {windowOptions.map((option) => (
              <button
                key={option.key}
                type="button"
                className="pill-button"
                aria-pressed={windowKey === option.key}
                onClick={() => onWindowChange(option.key)}
              >
                {option.label}
              </button>
            ))}
          </div>

          {isPartialLineSelection && !isNoLineSelection && (
            <p className="hud-note" role="status">
              Showing full-network corridor metrics across all serving lines.
            </p>
          )}

          {isNoLineSelection && (
            <p className="hud-note" role="status">
              Select a rail line to display network metrics.
            </p>
          )}

          {error && (
            <div className="hud-error" role="status">
              <span>{error}</span>
              <button type="button" className="text-button" onClick={onRetry}>
                Retry
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
