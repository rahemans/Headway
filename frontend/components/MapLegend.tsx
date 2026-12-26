import { memo } from "react";
import type { MapLens } from "./api";
import {
  COMPARE_BUCKETS,
  COMPARE_BUCKETS_DARK,
  FREQUENCY_BUCKETS,
  FREQUENCY_BUCKETS_DARK,
  GAP_BUCKETS,
  GAP_BUCKETS_DARK,
  HEADWAY_STATION_BUCKETS,
  HEADWAY_STATION_BUCKETS_DARK
} from "./railMap";
import type { ThemeMode } from "./railMap";

const MapLegend = memo(function MapLegend({
  lens,
  raised,
  comparing,
  theme = "light"
}: {
  lens: MapLens;
  raised?: boolean;
  comparing?: boolean;
  theme?: ThemeMode;
}) {
  if (lens === "lines") return null;

  const isDark = theme === "dark";
  const freqBuckets = isDark ? FREQUENCY_BUCKETS_DARK : FREQUENCY_BUCKETS;
  const stationBuckets = isDark ? HEADWAY_STATION_BUCKETS_DARK : HEADWAY_STATION_BUCKETS;
  const gapBuckets = isDark ? GAP_BUCKETS_DARK : GAP_BUCKETS;
  const compareBuckets = isDark ? COMPARE_BUCKETS_DARK : COMPARE_BUCKETS;

  const isCompare = lens === "frequency" && Boolean(comparing);
  const title = isCompare
    ? "Weekday comparison"
    : lens === "frequency"
    ? "Service frequency"
    : "Schedule gap severity";

  return (
    <aside
      className={raised ? "map-legend is-raised" : "map-legend"}
      aria-label={`${title} legend`}
    >
      <header className="legend-header">
        <span className="legend-eyebrow">Map key</span>
        <span className="legend-title">{title}</span>
      </header>

      {isCompare ? (
        <>
          <div className="legend-section">
            <span className="legend-section-label">Change vs. Weekday (scheduled)</span>
            <ul className="legend-rows">
              {compareBuckets.map((bucket) => (
                <li key={bucket.key} className="legend-row">
                  <span className="legend-symbol-slot">
                    <span
                      className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                      style={{
                        backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                        borderColor: bucket.color
                      }}
                    />
                  </span>
                  <span className="legend-label">{bucket.label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="legend-footer-types">
            <div className="legend-type-item">
              <span className="legend-symbol-slot is-compact">
                <span className="legend-dot is-pass-through" />
              </span>
              <span>Pass-through only</span>
            </div>
          </div>

          <p className="legend-caption">
            Compares scheduled trips/hr and typical headways separately.
          </p>
        </>
      ) : lens === "frequency" ? (
        <>
          <div className="legend-section">
            <span className="legend-section-label">Corridors · both directions</span>
            <ul className="legend-rows">
              {freqBuckets.map((bucket) => (
                <li key={bucket.label} className="legend-row">
                  <span className="legend-symbol-slot">
                    <span
                      className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                      style={{
                        backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                        borderColor: bucket.color,
                        height: Math.max(2, Math.round(bucket.width * 0.85))
                      }}
                    />
                  </span>
                  <span className="legend-label">{bucket.label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="legend-section is-divided">
            <span className="legend-section-label">Stations · typical wait</span>
            <ul className="legend-station-grid">
              {stationBuckets.map((bucket) => (
                <li key={bucket.label} className="legend-grid-item">
                  <span className="legend-symbol-slot is-compact">
                    <span className="legend-dot" style={{ backgroundColor: bucket.color }} />
                  </span>
                  <span className="legend-label">{bucket.label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="legend-footer-types">
            <div className="legend-type-item">
              <span className="legend-symbol-slot is-compact">
                <span className="legend-dot is-mode-ring" />
              </span>
              <span>Commuter rail</span>
            </div>
            <div className="legend-type-item">
              <span className="legend-symbol-slot is-compact">
                <span className="legend-dot is-pass-through" />
              </span>
              <span>Pass-through</span>
            </div>
          </div>
        </>
      ) : (
        <>
          <div className="legend-section">
            <span className="legend-section-label">Gap relative to corridor rhythm</span>
            <ul className="legend-rows">
              {gapBuckets.map((bucket) => (
                <li key={bucket.key} className="legend-row">
                  <span className="legend-symbol-slot">
                    <span
                      className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                      style={{
                        backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                        borderColor: bucket.color
                      }}
                    />
                  </span>
                  <span className="legend-label">{bucket.label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="legend-footer-types">
            <div className="legend-type-item">
              <span className="legend-symbol-slot is-compact">
                <span className="legend-dot is-pass-through" />
              </span>
              <span>Pass-through only</span>
            </div>
          </div>

          <p className="legend-caption">
            Highlights irregular holes relative to each corridor’s normal rhythm. Steady hourly rail stays calm.
          </p>
        </>
      )}
    </aside>
  );
});

export default MapLegend;
