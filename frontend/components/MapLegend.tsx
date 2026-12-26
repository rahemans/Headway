import type { MapLens } from "./api";
import { COMPARE_BUCKETS, FREQUENCY_BUCKETS, GAP_BUCKETS, HEADWAY_STATION_BUCKETS } from "./railMap";

export default function MapLegend({
  lens,
  raised,
  comparing
}: {
  lens: MapLens;
  raised?: boolean;
  comparing?: boolean;
}) {
  if (lens === "lines") return null;

  const isCompare = lens === "frequency" && Boolean(comparing);

  return (
    <aside
      className={raised ? "map-legend is-raised" : "map-legend"}
      aria-label={`${isCompare ? "Weekday comparison" : lens === "frequency" ? "Frequency" : "Gap severity"} legend`}
    >
      {isCompare ? (
        <div className="legend-group">
          <span className="legend-title">Change vs. Weekday (scheduled)</span>
          <ul className="legend-list">
            {COMPARE_BUCKETS.map((bucket) => (
              <li key={bucket.key} className="legend-item">
                <span
                  className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                  style={{
                    backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                    borderColor: bucket.color
                  }}
                />
                <span>{bucket.label}</span>
              </li>
            ))}
            <li className="legend-item">
              <span className="legend-dot is-pass-through" />
              <span>Pass-through only</span>
            </li>
          </ul>
          <p className="legend-caption">
            Compares scheduled trips/hr and typical headways separately.
          </p>
        </div>
      ) : lens === "frequency" ? (
        <>
          <div className="legend-group">
            <span className="legend-title">Corridors (both directions)</span>
            <ul className="legend-list">
              {FREQUENCY_BUCKETS.map((bucket) => (
                <li key={bucket.label} className="legend-item">
                  <span
                    className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                    style={{
                      backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                      borderColor: bucket.color,
                      height: Math.max(2, Math.round(bucket.width * 0.8))
                    }}
                  />
                  <span>{bucket.label}</span>
                </li>
              ))}
            </ul>
          </div>
          <div className="legend-group">
            <span className="legend-title">Stations (typical wait)</span>
            <div className="legend-swatches">
              {HEADWAY_STATION_BUCKETS.map((bucket) => (
                <span key={bucket.label} className="legend-chip">
                  <span className="legend-dot" style={{ backgroundColor: bucket.color }} />
                  {bucket.label}
                </span>
              ))}
              <span className="legend-chip">
                <span className="legend-dot is-mode-ring" />
                Commuter rail
              </span>
              <span className="legend-chip">
                <span className="legend-dot is-pass-through" />
                Pass-through
              </span>
            </div>
          </div>
        </>
      ) : (
        <div className="legend-group">
          <span className="legend-title">Schedule gap severity</span>
          <ul className="legend-list">
            {GAP_BUCKETS.map((bucket) => (
              <li key={bucket.key} className="legend-item">
                <span
                  className={"dashed" in bucket && bucket.dashed ? "legend-line is-dashed" : "legend-line"}
                  style={{
                    backgroundColor: "dashed" in bucket && bucket.dashed ? "transparent" : bucket.color,
                    borderColor: bucket.color
                  }}
                />
                <span>{bucket.label}</span>
              </li>
            ))}
            <li className="legend-item">
              <span className="legend-dot is-pass-through" />
              <span>Pass-through only</span>
            </li>
          </ul>
          <p className="legend-caption">
            Highlights irregular holes relative to a corridor’s own rhythm. Steady hourly rail stays calm.
          </p>
        </div>
      )}
    </aside>
  );
}
