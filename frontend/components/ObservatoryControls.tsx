import { memo } from "react";
import type { DayType, FeedMeta, MapLens, TimeWindowKey } from "./api";

interface ObservatoryControlsProps {
  lens: MapLens;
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
  isDateOutOfCoverage: boolean;
  isPartialLineSelection: boolean;
  isNoLineSelection: boolean;
}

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

const ObservatoryControls = memo(function ObservatoryControls({
  lens,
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
  isDateOutOfCoverage,
  isPartialLineSelection,
  isNoLineSelection
}: ObservatoryControlsProps) {
  if (lens === "lines") return null;

  const windowOptions = meta
    ? [...meta.time_windows].sort(
        (a, b) => WINDOW_ORDER.indexOf(a.key) - WINDOW_ORDER.indexOf(b.key)
      )
    : FALLBACK_WINDOWS;

  return (
    <div className="observatory-hud" role="region" aria-label="Schedule filter controls">
      <div className="hud-primary-row">
        <div className="hud-seg-group" role="group" aria-label="Service day">
          {DAY_OPTIONS.map((option) => (
            <button
              key={option.key}
              type="button"
              className="hud-seg-btn"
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
            value={activeDate}
            onChange={(event) => {
              if (event.target.value) onCustomDateChange(event.target.value);
            }}
          />
        )}

        <span className="hud-divider" aria-hidden="true" />

        <div className="hud-window-strip" role="group" aria-label="Time window">
          {windowOptions.map((option) => (
            <button
              key={option.key}
              type="button"
              className="hud-window-btn"
              aria-pressed={windowKey === option.key}
              onClick={() => onWindowChange(option.key)}
            >
              {option.label}
            </button>
          ))}
        </div>

        {canCompareWeekday && (
          <>
            <span className="hud-divider" aria-hidden="true" />
            <button
              type="button"
              className="hud-compare-btn"
              aria-pressed={compareToWeekday}
              onClick={() => onCompareToWeekdayChange(!compareToWeekday)}
            >
              vs. Weekday
            </button>
          </>
        )}

        {loading && (
          <span className="hud-status" role="status">Updating…</span>
        )}
      </div>

      {(isPartialLineSelection || isNoLineSelection || error) && (
        <div className="hud-feedback-row">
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
              <span>
                {error}
                {isDateOutOfCoverage && meta
                  ? ` Active feed coverage: ${meta.coverage.start_date} – ${meta.coverage.end_date}.`
                  : ""}
              </span>
              <button type="button" className="text-button" onClick={onRetry}>
                Retry
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
});

export default ObservatoryControls;
