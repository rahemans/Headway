import { memo, useEffect, useRef, useState } from "react";
import { apiBase, OUT_OF_COVERAGE_MESSAGE } from "./api";
import { lineById } from "./railMap";
import type { LineId } from "./railMap";
import { parseHeadsign } from "./transitLabels";

const refreshInterval = 30_000;
const requestTimeout = 10_000;
const centralTime = new Intl.DateTimeFormat("en-US", {
  timeZone: "America/Chicago",
  hour: "numeric",
  minute: "2-digit",
  timeZoneName: "short"
});

interface Departure {
  route: string | null;
  destination: string | null;
  departure_time: string;
  minutes_until_departure: number;
}

type Schedule =
  | { status: "loading" }
  | { status: "ready"; departures: Departure[] }
  | { status: "error"; message: string };

function isDeparture(value: unknown): value is Departure {
  if (value === null || typeof value !== "object") return false;
  const row = value as Partial<Departure>;
  return (typeof row.route === "string" || row.route === null) &&
    (typeof row.destination === "string" || row.destination === null) &&
    typeof row.departure_time === "string" && Number.isFinite(Date.parse(row.departure_time)) &&
    typeof row.minutes_until_departure === "number" &&
    Number.isInteger(row.minutes_until_departure) && row.minutes_until_departure >= 0;
}

async function fetchSchedule(stationId: string, signal: AbortSignal): Promise<Schedule> {
  const response = await fetch(`${apiBase}/stations/${encodeURIComponent(stationId)}/departures`, {
    signal,
    cache: "no-store"
  });
  const payload = await response.json().catch(() => null);
  if (signal.aborted) throw signal.reason;

  if (!response.ok) {
    if (response.status === 503 && payload?.detail?.code === "gtfs_out_of_coverage") {
      const start = payload?.detail?.coverage_start as string | undefined;
      const end = payload?.detail?.coverage_end as string | undefined;
      const range = start && end ? ` Feed coverage: ${start} – ${end}.` : "";
      return {
        status: "error",
        message: `${OUT_OF_COVERAGE_MESSAGE}${range}`
      };
    }
    return { status: "error", message: "Scheduled departures are unavailable for this station." };
  }

  if (payload?.station_id !== stationId ||
      !Array.isArray(payload.departures) || !payload.departures.every(isDeparture)) {
    return { status: "error", message: "The departure server returned an invalid schedule." };
  }

  return { status: "ready", departures: payload.departures };
}

const StationDepartures = memo(function StationDepartures({ stationId }: { stationId: string }) {
  const [schedule, setSchedule] = useState<Schedule>({ status: "loading" });
  const listRef = useRef<HTMLUListElement>(null);
  const [moreBelow, setMoreBelow] = useState(false);

  useEffect(() => {
    let currentRequest: AbortController | undefined;
    let dismissed = false;

    async function refresh() {
      if (currentRequest) return;
      const request = new AbortController();
      currentRequest = request;
      const timeout = window.setTimeout(() => request.abort(), requestTimeout);

      try {
        const next = await fetchSchedule(stationId, request.signal);
        if (!dismissed) setSchedule(next);
      } catch {
        if (!dismissed) {
          setSchedule({ status: "error", message: "Could not connect to the departure server." });
        }
      } finally {
        window.clearTimeout(timeout);
        currentRequest = undefined;
      }
    }

    void refresh();
    const timer = window.setInterval(refresh, refreshInterval);
    return () => {
      dismissed = true;
      window.clearInterval(timer);
      currentRequest?.abort();
    };
  }, [stationId]);

  useEffect(() => {
    const list = listRef.current;
    if (!list) {
      setMoreBelow(false);
      return;
    }

    function updateScrollHint() {
      if (list) setMoreBelow(list.scrollHeight - list.clientHeight - list.scrollTop > 1);
    }

    const observer = new ResizeObserver(updateScrollHint);
    observer.observe(list);
    list.addEventListener("scroll", updateScrollHint);
    updateScrollHint();
    return () => {
      observer.disconnect();
      list.removeEventListener("scroll", updateScrollHint);
    };
  }, [schedule]);

  return (
    <section className="station-departures" aria-labelledby="scheduled-departures">
      <div className="departures-header">
        <h3 id="scheduled-departures">Scheduled departures</h3>
        <span className="departures-live-note">Timetable · not live</span>
      </div>
      {schedule.status === "loading" && (
        <div className="departure-skeleton" role="status" aria-label="Loading departures">
          <div className="skeleton-dep-row" />
          <div className="skeleton-dep-row" />
          <div className="skeleton-dep-row" />
        </div>
      )}
      {schedule.status === "error" && (
        <p className="departure-status" role="status">{schedule.message}</p>
      )}
      {schedule.status === "ready" && (
        schedule.departures.length === 0 ? (
          <p className="departure-status" role="status">No upcoming scheduled departures.</p>
        ) : (
          <ul className="departure-list" ref={listRef} aria-labelledby="scheduled-departures" tabIndex={0}>
            {schedule.departures.map((departure, index) => {
              const line = departure.route ? lineById[departure.route as LineId] : undefined;
              const { destination, direction } = parseHeadsign(departure.destination, line?.id);
              const route = line?.label ?? departure.route ?? "Line unavailable";
              return (
                <li className="departure-row" key={`${departure.departure_time}-${departure.route}-${index}`}>
                  <span className="departure-indicator" aria-hidden="true" style={{ backgroundColor: line?.color }} />
                  <div className="departure-info">
                    <div className="departure-destination">{destination}</div>
                    <div className="departure-route">{direction ? `${route} · ${direction}` : route}</div>
                  </div>
                  <div className="departure-timing">
                    <span className="departure-minutes">{departure.minutes_until_departure} min</span>
                    <time dateTime={departure.departure_time}>
                      {centralTime.format(new Date(departure.departure_time))}
                    </time>
                  </div>
                </li>
              );
            })}
          </ul>
        )
      )}
      <footer className="departure-footer">
        <span>Scheduled GTFS data</span>
        {moreBelow && <span className="departure-more" aria-hidden="true">Scroll for more</span>}
      </footer>
    </section>
  );
});

export default StationDepartures;
