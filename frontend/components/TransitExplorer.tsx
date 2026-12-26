import { useEffect, useMemo, useRef, useState } from "react";
import type { FeatureCollection } from "geojson";
import { Map as LibreMap, NavigationControl, setWorkerUrl } from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import type { DayType, MapLens, NetworkPlaybackResponse } from "./api";
import { ApiError, fetchNetworkPlayback, getCachedNetworkPlayback } from "./api";
import { buildFrequencyComparison } from "./frequencyCompare";
import type { CompareFields } from "./frequencyCompare";
import MapHoverCard from "./MapHoverCard";
import type { HoverTarget } from "./MapHoverCard";
import MapLegend from "./MapLegend";
import ObservatoryControls from "./ObservatoryControls";
import PlaybackBar from "./PlaybackBar";
import {
  BASE_SIM_SPEED,
  buildActiveTrains,
  EMPTY_TRAINS,
  getServicePeriod
} from "./playbackEngine";
import type { ActiveTrainProperties } from "./playbackEngine";
import {
  addPlaybackLayer,
  addRailLayers,
  applyLensStyling,
  EMPTY_SEGMENTS,
  EMPTY_STATIONS,
  LIBERTY_STYLE,
  lines,
  networkBounds,
  networkView,
  stationLines,
  updateAnalyticsSources,
  updatePlaybackTrains
} from "./railMap";
import type { LineId, Station, StationCollection } from "./railMap";
import StationDepartures from "./StationDepartures";
import StationServiceProfile from "./StationServiceProfile";
import { formatTransitName } from "./transitLabels";
import { useNetworkObservatory } from "./useNetworkObservatory";

const assetBase = import.meta.env.BASE_URL;
const mobileLayout = "(max-width: 720px)";

setWorkerUrl(`${assetBase}maplibre/maplibre-gl-worker.mjs`);

type IconName = "train" | "panel" | "search" | "close" | "reset";

const iconPaths: Record<IconName, string> = {
  train: "M7 17l-2 3m12-3 2 3M6 10h12M9 14h.01m5.99 0h.01M9 3h6a4 4 0 0 1 4 4v7a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V7a4 4 0 0 1 4-4Z",
  panel: "M4 5h16v14H4zM9 5v14",
  search: "m20 20-4-4m2-5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z",
  close: "m6 6 12 12M18 6 6 18",
  reset: "M4 9a8 8 0 1 1 0 6M4 4v5h5"
};

function Icon({ name }: { name: IconName }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d={iconPaths[name]} />
    </svg>
  );
}

function ServiceLabels({ station }: { station: Station }) {
  if (station.properties.status === "pass_through_only") {
    return <span className="station-status-note">Pass-through only · no boarding</span>;
  }
  return (
    <span className="service-labels">
      {stationLines(station.properties.lines).map((line) => (
        <span className="service-label" key={line.id}>
          <span className="service-swatch" style={{ backgroundColor: line.color }} />
          {line.label}
        </span>
      ))}
    </span>
  );
}

export default function TransitExplorer() {
  const hostRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<LibreMap | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const explorerToggleRef = useRef<HTMLButtonElement>(null);

  const [railData, setRailData] = useState<{
    routes: FeatureCollection;
    stations: StationCollection;
  } | null>(null);
  const [styleReady, setStyleReady] = useState(false);
  const [layersReady, setLayersReady] = useState(false);
  const [selected, setSelected] = useState<LineId[]>(lines.map((line) => line.id));
  const [query, setQuery] = useState("");
  const [activeStation, setActiveStation] = useState<Station | null>(null);
  const [dataError, setDataError] = useState("");
  const [mapError, setMapError] = useState("");
  const [tilted, setTilted] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(() => !matchMedia(mobileLayout).matches);
  const [mobileView, setMobileView] = useState<"stations" | "lines">("stations");
  const [hoverTarget, setHoverTarget] = useState<HoverTarget | null>(null);
  const [pinnedTarget, setPinnedTarget] = useState<HoverTarget | null>(null);
  const [stationTab, setStationTab] = useState<"departures" | "profile">("departures");

  // Phase 2: Scheduled 24-hour network playback state (completely client-interpolated).
  const [playbackOpen, setPlaybackOpen] = useState(false);
  const [playbackPlaying, setPlaybackPlaying] = useState(false);
  const [playbackSpeed, setPlaybackSpeed] = useState<number>(2);
  const [playbackDayType, setPlaybackDayType] = useState<DayType>("weekday");
  const [playbackData, setPlaybackData] = useState<NetworkPlaybackResponse | null>(null);
  const [playbackLoading, setPlaybackLoading] = useState(false);
  const [playbackError, setPlaybackError] = useState("");
  const [playbackRetry, setPlaybackRetry] = useState(0);
  const [simSeconds, setSimSeconds] = useState(7 * 3600 + 30 * 60);
  const [activeTrainCount, setActiveTrainCount] = useState(0);
  const [activeTrainLines, setActiveTrainLines] = useState<string[]>([]);

  const observatory = useNetworkObservatory(selected);

  const lensRef = useRef<MapLens>(observatory.lens);
  const stationsRef = useRef<Station[]>([]);
  const networkRef = useRef(observatory.networkData);
  const stationCompareRef = useRef<Map<string, CompareFields>>(new Map());
  const segmentCompareRef = useRef<Map<string, CompareFields>>(new Map());
  const displayedSegmentsRef = useRef(EMPTY_SEGMENTS);
  const metaRef = useRef(observatory.meta);
  const playbackDataRef = useRef<NetworkPlaybackResponse | null>(null);
  const playbackOpenRef = useRef(false);
  const playbackSpeedRef = useRef(2);
  const simSecondsRef = useRef(7 * 3600 + 30 * 60);
  const selectedSetRef = useRef<Set<string>>(new Set(selected));
  const trainFeaturesRef = useRef<Map<string, ActiveTrainProperties>>(new Map());
  const playbackAbortRef = useRef<AbortController | null>(null);

  lensRef.current = observatory.lens;
  networkRef.current = observatory.networkData;
  metaRef.current = observatory.meta;
  playbackDataRef.current = playbackData;
  playbackOpenRef.current = playbackOpen;
  playbackSpeedRef.current = playbackSpeed;
  selectedSetRef.current = new Set(selected);

  const comparedData = useMemo(() => {
    if (
      !observatory.isComparing ||
      !observatory.networkData ||
      !observatory.weekdayBaseline
    ) {
      return null;
    }
    const dayLabel = observatory.dayType === "saturday" ? "Saturday" : "Sunday";
    return buildFrequencyComparison(
      observatory.networkData,
      observatory.weekdayBaseline,
      dayLabel
    );
  }, [
    observatory.dayType,
    observatory.isComparing,
    observatory.networkData,
    observatory.weekdayBaseline
  ]);

  stationCompareRef.current = comparedData?.stationCompareById ?? new Map();
  segmentCompareRef.current = comparedData?.segmentCompareById ?? new Map();
  displayedSegmentsRef.current =
    comparedData?.segments ?? observatory.networkData?.segments ?? EMPTY_SEGMENTS;

  const isCompareReady = Boolean(comparedData);

  const playbackDate = useMemo(() => {
    const meta = observatory.meta;
    if (!meta) return "";
    if (playbackDayType === "saturday" && meta.representative_dates.saturday) {
      return meta.representative_dates.saturday.service_date;
    }
    if (playbackDayType === "sunday" && meta.representative_dates.sunday) {
      return meta.representative_dates.sunday.service_date;
    }
    return (
      meta.representative_dates.weekday?.service_date ??
      meta.representative_dates.saturday?.service_date ??
      meta.representative_dates.sunday?.service_date ??
      meta.coverage.start_date
    );
  }, [observatory.meta, playbackDayType]);

  function renderTrainsAt(seconds: number, syncHud: boolean) {
    const map = mapRef.current;
    const result = buildActiveTrains(playbackDataRef.current, seconds, selectedSetRef.current);
    const lookup = new Map<string, ActiveTrainProperties>();
    for (const f of result.collection.features) {
      lookup.set(f.properties.trip_id, f.properties);
    }
    trainFeaturesRef.current = lookup;
    if (map && map.getSource("playback-trains")) {
      updatePlaybackTrains(map, result.collection);
    }
    if (syncHud) {
      setSimSeconds(seconds);
      setActiveTrainCount(result.collection.features.length);
      setActiveTrainLines(result.activeLines);
    }
  }

  // Lazy-fetch prepared playback schedule once per service day when Playback is open.
  useEffect(() => {
    if (!playbackOpen) {
      playbackAbortRef.current?.abort();
      setPlaybackPlaying(false);
      setPlaybackLoading(false);
      setPlaybackError("");
      trainFeaturesRef.current = new Map();
      if (mapRef.current?.getSource("playback-trains")) {
        updatePlaybackTrains(mapRef.current, EMPTY_TRAINS);
      }
      return;
    }

    if (!playbackDate) {
      setPlaybackLoading(!observatory.meta);
      return;
    }

    const cached = getCachedNetworkPlayback(playbackDate);
    if (cached) {
      playbackAbortRef.current?.abort();
      setPlaybackData(cached);
      playbackDataRef.current = cached;
      setPlaybackLoading(false);
      setPlaybackError("");
      const clamped = Math.min(
        Math.max(simSecondsRef.current, cached.time_range.start_seconds),
        cached.time_range.end_seconds
      );
      simSecondsRef.current = clamped;
      renderTrainsAt(clamped, true);
      return;
    }

    playbackAbortRef.current?.abort();
    const controller = new AbortController();
    playbackAbortRef.current = controller;
    setPlaybackLoading(true);
    setPlaybackError("");

    fetchNetworkPlayback(playbackDate, controller.signal)
      .then((loaded) => {
        if (controller.signal.aborted) return;
        setPlaybackData(loaded);
        playbackDataRef.current = loaded;
        setPlaybackLoading(false);
        const startTarget =
          loaded.has_service
            ? Math.min(
                Math.max(7 * 3600 + 30 * 60, loaded.time_range.start_seconds),
                loaded.time_range.end_seconds
              )
            : loaded.time_range.start_seconds;
        simSecondsRef.current = startTarget;
        renderTrainsAt(startTarget, true);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setPlaybackLoading(false);
        setPlaybackPlaying(false);
        setPlaybackError(err instanceof ApiError ? err.message : "Could not load scheduled playback.");
      });

    return () => controller.abort();
  }, [observatory.meta, playbackDate, playbackOpen, playbackRetry]);

  // Smooth 60fps requestAnimationFrame loop driving MapLibre directly with throttled HUD updates.
  useEffect(() => {
    if (!playbackOpen || !playbackPlaying || !playbackData?.has_service) return;

    let rafId = 0;
    let lastTime = performance.now();
    let lastHudSync = 0;

    function tick(now: number) {
      const dt = Math.min(100, Math.max(0, now - lastTime)) / 1000;
      lastTime = now;
      const range = playbackDataRef.current?.time_range;
      if (!range) return;

      let next = simSecondsRef.current + dt * BASE_SIM_SPEED * playbackSpeedRef.current;
      const reachedEnd = next >= range.end_seconds;
      if (reachedEnd) next = range.end_seconds;
      simSecondsRef.current = next;

      const shouldSyncHud = reachedEnd || now - lastHudSync >= 120;
      renderTrainsAt(next, shouldSyncHud);
      if (shouldSyncHud) lastHudSync = now;

      if (reachedEnd) {
        setPlaybackPlaying(false);
        return;
      }
      rafId = window.requestAnimationFrame(tick);
    }

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [playbackData, playbackOpen, playbackPlaying]);

  // Re-filter visible trains immediately when line checkboxes change while paused.
  useEffect(() => {
    if (!playbackOpen || !playbackData) return;
    renderTrainsAt(simSecondsRef.current, true);
  }, [playbackData, playbackOpen, selected]);

  function handlePlaybackScrub(nextSeconds: number) {
    simSecondsRef.current = nextSeconds;
    renderTrainsAt(nextSeconds, true);
  }

  function handlePlaybackReset() {
    setPlaybackPlaying(false);
    const start = playbackData?.time_range.start_seconds ?? 4 * 3600;
    simSecondsRef.current = start;
    renderTrainsAt(start, true);
  }

  function handleTogglePlayback() {
    setPlaybackOpen((open) => {
      const next = !open;
      if (next && observatory.dayType !== "custom") {
        setPlaybackDayType(observatory.dayType);
      }
      return next;
    });
  }

  useEffect(() => {
    const breakpoint = matchMedia(mobileLayout);
    const onLayoutChange = () => setSidebarOpen(!breakpoint.matches);
    breakpoint.addEventListener("change", onLayoutChange);
    return () => breakpoint.removeEventListener("change", onLayoutChange);
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    const options: RequestInit = { signal: abort.signal, cache: "no-store" };

    async function loadRailData() {
      try {
        const [routesResponse, stationsResponse] = await Promise.all([
          fetch(`${assetBase}rail_display.geojson`, options),
          fetch(`${assetBase}rail_stations.geojson`, options)
        ]);
        if (!routesResponse.ok || !stationsResponse.ok) throw new Error("Rail data request failed");

        const [routes, stations]: [FeatureCollection, StationCollection] = await Promise.all([
          routesResponse.json(),
          stationsResponse.json()
        ]);
        if (!abort.signal.aborted) setRailData({ routes, stations });
      } catch {
        if (!abort.signal.aborted) setDataError("Rail routes and stations could not load.");
      }
    }

    void loadRailData();
    return () => abort.abort();
  }, []);

  useEffect(() => {
    if (!hostRef.current) return;
    let map: LibreMap;

    try {
      map = new LibreMap({
        container: hostRef.current,
        style: LIBERTY_STYLE,
        bounds: networkBounds,
        fitBoundsOptions: networkView
      });
    } catch {
      setMapError("The map could not start. Check that your browser supports WebGL.");
      return;
    }

    mapRef.current = map;
    map.addControl(new NavigationControl({ visualizePitch: true }), "top-right");

    let loaded = false;
    map.on("error", () => {
      if (!loaded) setMapError("The basemap could not load. Check your connection and reload the page.");
    });
    map.once("style.load", () => {
      loaded = true;
      setMapError("");
      setStyleReady(true);
    });
    map.on("pitchend", () => setTilted(map.getPitch() > 1));

    const observer = new ResizeObserver(() => map.resize());
    observer.observe(hostRef.current);

    return () => {
      observer.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Enrich station metadata with GTFS-derived active lines and status from /meta
  // so Lines view reflects accurate associations (e.g. Orange to Parker Rd, Convention Center).
  const enrichedStations = useMemo<StationCollection | null>(() => {
    if (!railData) return null;
    const metaStations = observatory.meta?.stations;
    if (!metaStations) return railData.stations;
    return {
      type: "FeatureCollection",
      features: railData.stations.features.map((station) => {
        const gtfs = metaStations[station.properties.stop_id];
        if (!gtfs) return station;
        return {
          ...station,
          properties: {
            ...station.properties,
            lines: gtfs.active_lines,
            status: gtfs.status,
            pass_through_trips: gtfs.pass_through_trips
          }
        };
      })
    };
  }, [observatory.meta, railData]);

  stationsRef.current = enrichedStations?.features ?? [];

  // Keep the active station panel synchronized when GTFS metadata finishes loading.
  useEffect(() => {
    if (!activeStation || !enrichedStations) return;
    const fresh = enrichedStations.features.find(
      (station) => station.properties.stop_id === activeStation.properties.stop_id
    );
    if (fresh && fresh !== activeStation) {
      setActiveStation(fresh);
    }
  }, [activeStation, enrichedStations]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady || !enrichedStations) return;
    const source = map.getSource("rail-stations") as GeoJSONSource | undefined;
    source?.setData(enrichedStations);
  }, [enrichedStations, layersReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady || !railData || map.getSource("rail-routes")) return;

    try {
      addRailLayers(map, railData.routes, enrichedStations ?? railData.stations);
      addPlaybackLayer(map);
    } catch {
      setMapError("The rail layers could not be added to the map.");
      return;
    }
    setLayersReady(true);

    const canHover = matchMedia("(hover: hover)").matches;

    function clearHoverVisuals() {
      if (map && map.getLayer("analytics-station-hover")) {
        map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], ""]);
      }
      if (map && map.getLayer("analytics-segment-hover")) {
        map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], ""]);
      }
      if (map) map.getCanvas().style.cursor = "";
    }

    map.on("click", (event) => {
      const currentLens = lensRef.current;
      const stationById = new Map(
        stationsRef.current.map((station) => [station.properties.stop_id, station])
      );

      // Station hit targets always take priority over corridors underneath.
      const stationLayer = currentLens === "lines" ? "rail-station-targets" : "analytics-station-targets";
      const stationHits = map.getLayer(stationLayer)
        ? map.queryRenderedFeatures(event.point, { layers: [stationLayer] })
        : [];

      if (stationHits.length > 0) {
        let station: Station | undefined;
        let nearestDistance = Infinity;
        for (const feature of stationHits) {
          const id = (feature.properties?.station_id ?? feature.properties?.stop_id) as string | undefined;
          if (!id) continue;
          const candidate = stationById.get(id);
          if (!candidate) continue;
          const point = map.project(candidate.geometry.coordinates as [number, number]);
          const distance = point.dist(event.point);
          if (distance < nearestDistance) {
            station = candidate;
            nearestDistance = distance;
          }
        }
        if (station) {
          setPinnedTarget(null);
          setActiveStation(station);
          return;
        }
      }

      // On touch/mobile or explicit corridor click in analytical lenses, pin segment details.
      if (currentLens !== "lines" && map.getLayer("analytics-segment-targets")) {
        const segmentHits = map.queryRenderedFeatures(event.point, {
          layers: ["analytics-segment-targets"]
        });
        const segId = segmentHits[0]?.properties?.segment_id as string | undefined;
        const segFeature = segId
          ? displayedSegmentsRef.current.features.find((f) => f.properties.segment_id === segId)
          : undefined;
        if (segFeature) {
          setPinnedTarget({
            kind: "analytics-segment",
            x: event.point.x,
            y: event.point.y,
            segment: segFeature.properties,
            compare: segmentCompareRef.current.get(segId!)
          });
          return;
        }
      }

      setPinnedTarget(null);
    });

    if (canHover) {
      map.on("mousemove", (event) => {
        const currentLens = lensRef.current;

        if (currentLens === "lines") {
          const hits = map.getLayer("rail-station-targets")
            ? map.queryRenderedFeatures(event.point, { layers: ["rail-station-targets"] })
            : [];
          if (hits.length > 0) {
            const stopId = hits[0].properties?.stop_id as string | undefined;
            const st = stationsRef.current.find((s) => s.properties.stop_id === stopId);
            if (st) {
              map.getCanvas().style.cursor = "pointer";
              setHoverTarget({
                kind: "line-station",
                x: event.point.x,
                y: event.point.y,
                stationId: st.properties.stop_id,
                name: st.properties.name,
                lineIds: stationLines(st.properties.lines).map((l) => l.id),
                meta: metaRef.current?.stations?.[st.properties.stop_id]
              });
              return;
            }
          }
          if (playbackOpenRef.current && map.getLayer("playback-train-targets")) {
            const trainHits = map.queryRenderedFeatures(event.point, {
              layers: ["playback-train-targets"]
            });
            const tripId = trainHits[0]?.properties?.trip_id as string | undefined;
            const train = tripId ? trainFeaturesRef.current.get(tripId) : undefined;
            if (train) {
              map.getCanvas().style.cursor = "pointer";
              setHoverTarget({
                kind: "train",
                x: event.point.x,
                y: event.point.y,
                train
              });
              return;
            }
          }
          clearHoverVisuals();
          setHoverTarget(null);
          return;
        }

        // Analytical lenses: prioritize stations over corridors underneath.
        const stHits = map.getLayer("analytics-station-targets")
          ? map.queryRenderedFeatures(event.point, { layers: ["analytics-station-targets"] })
          : [];
        if (stHits.length > 0) {
          const sid = stHits[0].properties?.station_id as string | undefined;
          const stFeature = sid
            ? networkRef.current?.stations.features.find((f) => f.properties.station_id === sid)
            : undefined;
          if (stFeature) {
            map.getCanvas().style.cursor = "pointer";
            map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], sid!]);
            map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], ""]);
            setHoverTarget({
              kind: "analytics-station",
              x: event.point.x,
              y: event.point.y,
              station: stFeature.properties,
              compare: stationCompareRef.current.get(sid!)
            });
            return;
          }
        }

        const segHits = map.getLayer("analytics-segment-targets")
          ? map.queryRenderedFeatures(event.point, { layers: ["analytics-segment-targets"] })
          : [];
        if (segHits.length > 0) {
          const segId = segHits[0].properties?.segment_id as string | undefined;
          const segFeature = segId
            ? displayedSegmentsRef.current.features.find((f) => f.properties.segment_id === segId)
            : undefined;
          if (segFeature) {
            map.getCanvas().style.cursor = "pointer";
            map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], segId!]);
            map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], ""]);
            setHoverTarget({
              kind: "analytics-segment",
              x: event.point.x,
              y: event.point.y,
              segment: segFeature.properties,
              compare: segmentCompareRef.current.get(segId!)
            });
            return;
          }
        }

        if (playbackOpenRef.current && map.getLayer("playback-train-targets")) {
          const trainHits = map.queryRenderedFeatures(event.point, {
            layers: ["playback-train-targets"]
          });
          const tripId = trainHits[0]?.properties?.trip_id as string | undefined;
          const train = tripId ? trainFeaturesRef.current.get(tripId) : undefined;
          if (train) {
            map.getCanvas().style.cursor = "pointer";
            setHoverTarget({
              kind: "train",
              x: event.point.x,
              y: event.point.y,
              train
            });
            return;
          }
        }

        clearHoverVisuals();
        setHoverTarget(null);
      });

      const onCanvasLeave = () => {
        clearHoverVisuals();
        setHoverTarget(null);
      };
      map.getCanvas().addEventListener("mouseleave", onCanvasLeave);
      return () => {
        map.getCanvas().removeEventListener("mouseleave", onCanvasLeave);
      };
    }
  }, [enrichedStations, railData, styleReady]);

  // Apply lens visibility & paint expressions whenever the active lens or compare state changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady) return;
    applyLensStyling(map, observatory.lens, isCompareReady);
    setHoverTarget(null);
    setPinnedTarget(null);
  }, [isCompareReady, layersReady, observatory.lens]);

  // Keep analytics GeoJSON sources synced with backend response, compare state, and line checkboxes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady) return;

    if (observatory.lens === "lines" || observatory.isNoLineSelection || !observatory.networkData) {
      updateAnalyticsSources(map, EMPTY_SEGMENTS, EMPTY_STATIONS);
      return;
    }

    const segments = comparedData?.segments ?? observatory.networkData.segments;
    const stations = comparedData?.stations ?? observatory.networkData.stations;
    if (!observatory.isPartialLineSelection) {
      updateAnalyticsSources(map, segments, stations);
      return;
    }

    const selectedSet = new Set<string>(selected);
    const filteredSegments = {
      type: "FeatureCollection" as const,
      features: segments.features.filter((f) =>
        f.properties.lines.some((lineId) => selectedSet.has(lineId))
      )
    };
    const filteredAnalyticsStations = {
      type: "FeatureCollection" as const,
      features: stations.features.filter(
        (f) =>
          f.properties.active_lines.some((lineId) => selectedSet.has(lineId)) ||
          f.properties.status === "pass_through_only"
      )
    };
    updateAnalyticsSources(map, filteredSegments, filteredAnalyticsStations);
  }, [comparedData, layersReady, observatory.isNoLineSelection, observatory.isPartialLineSelection, observatory.lens, observatory.networkData, selected]);

  const filteredStations = useMemo(() => (enrichedStations?.features ?? []).filter((station) => {
    if (station.geometry?.type !== "Point") return false;
    if (station.properties.status === "pass_through_only") return selected.length > 0;
    return stationLines(station.properties.lines).some((line) => selected.includes(line.id));
  }), [enrichedStations, selected]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady) return;

    const visibleIds = filteredStations.map((station) => station.properties.stop_id);
    for (const layer of ["rail-casing", "rail-routes"]) {
      map.setFilter(layer, ["in", ["get", "line"], ["literal", selected]]);
    }
    for (const layer of ["rail-stations", "rail-station-targets"]) {
      map.setFilter(layer, ["in", ["get", "stop_id"], ["literal", visibleIds]]);
    }

    const activeId = activeStation?.properties.stop_id;
    const visibleActiveId = activeId && visibleIds.includes(activeId) ? activeId : "";
    map.setFilter("rail-station-selection", ["==", ["get", "stop_id"], visibleActiveId]);
    if (activeId && !visibleActiveId) {
      setActiveStation(null);
    }
  }, [activeStation, filteredStations, layersReady, selected]);

  const visibleStations = useMemo(() => {
    const search = query.trim().toLocaleLowerCase();
    const seen = new Set<string>();

    return filteredStations.filter((station) => {
      const { name } = station.properties;
      const key = `${name}|${station.geometry.coordinates.join(",")}`;
      if (!name.toLocaleLowerCase().includes(search) || seen.has(key)) return false;
      seen.add(key);
      return true;
    }).sort((first, second) => first.properties.name.localeCompare(second.properties.name));
  }, [filteredStations, query]);

  function chooseStation(station: Station) {
    setActiveStation(station);
    if (matchMedia(mobileLayout).matches) {
      setSidebarOpen(false);
      (mapRef.current?.getCanvas() ?? explorerToggleRef.current)?.focus();
    }
    mapRef.current?.flyTo({
      center: station.geometry.coordinates as [number, number],
      zoom: 13
    });
  }

  function dismissStation() {
    setActiveStation(null);
    mapRef.current?.getCanvas().focus();
  }

  function closeExplorer() {
    setSidebarOpen(false);
    explorerToggleRef.current?.focus();
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark"><Icon name="train" /></div>
          <div>
            <h1>Headway</h1>
            <span>Dallas–Fort Worth rail</span>
          </div>
        </div>
        <button className="explorer-toggle" type="button" ref={explorerToggleRef}
          aria-expanded={sidebarOpen} aria-controls="network-explorer"
          onClick={() => setSidebarOpen((open) => !open)}>
          <Icon name="panel" />
          <span>Explore</span>
        </button>
      </header>

      <main className="workspace">
        <aside hidden={!sidebarOpen} id="network-explorer" className="sidebar" aria-label="Network explorer"
          data-mobile-view={mobileView}
          onKeyDown={(event) => {
            if (event.key === "Escape") closeExplorer();
          }}>
          <div className="panel-header">
            <h2>Network explorer</h2>
            <button className="icon-button" type="button" onClick={closeExplorer} aria-label="Close explorer">
              <Icon name="close" />
            </button>
          </div>

          <div className="mobile-switcher" role="group" aria-label="Explorer view">
            <button type="button" aria-pressed={mobileView === "stations"}
              onClick={() => setMobileView("stations")}>Stations</button>
            <button type="button" aria-pressed={mobileView === "lines"}
              onClick={() => setMobileView("lines")}>Rail lines</button>
          </div>

          <div className="sidebar-content">
            <section className="routes-section" aria-labelledby="routes-title">
              <div className="section-heading">
                <h3 id="routes-title">Rail lines</h3>
                <button className="text-button" type="button" onClick={() =>
                  setSelected(selected.length === lines.length ? [] : lines.map((line) => line.id))
                }>
                  {selected.length === lines.length ? "Clear all" : "Show all"}
                </button>
              </div>
              <div className="line-list">
                {lines.map((line) => (
                  <label className="line-option" key={line.id}>
                    <span className="line-swatch" style={{ backgroundColor: line.color }} />
                    <span>{line.label}</span>
                    <input type="checkbox" checked={selected.includes(line.id)} onChange={() =>
                      setSelected((current) => current.includes(line.id)
                        ? current.filter((id) => id !== line.id)
                        : [...current, line.id])
                    } />
                  </label>
                ))}
              </div>
            </section>

            <section className="stations-section" aria-labelledby="stations-title">
              <div className="section-heading">
                <h3 id="stations-title"><label htmlFor="station-search">Station search</label></h3>
                <span className="result-count" role="status">
                  {railData ? `${visibleStations.length} shown` : ""}
                </span>
              </div>
              <div className="search-field">
                <Icon name="search" />
                <input id="station-search" type="search" ref={searchRef} placeholder="Search by name"
                  value={query} onChange={(event) => setQuery(event.target.value)} />
                {query && (
                  <button className="icon-button" type="button" aria-label="Clear station search"
                    onClick={() => { setQuery(""); searchRef.current?.focus(); }}>
                    <Icon name="close" />
                  </button>
                )}
              </div>
              {visibleStations.length > 0 ? (
                <ul className="station-list">
                  {visibleStations.map((station) => (
                    <li key={station.properties.stop_id}>
                      <button type="button" className="station-item"
                        aria-current={activeStation?.properties.stop_id === station.properties.stop_id || undefined}
                        onClick={() => chooseStation(station)}>
                        <span className="station-name">{formatTransitName(station.properties.name)}</span>
                        <ServiceLabels station={station} />
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty-state">
                  {dataError || (!railData ? "Loading stations…" :
                    selected.length === 0 ? "Select a rail line to see its stations." : "No stations match your search.")}
                </p>
              )}
            </section>
          </div>
          <footer className="sidebar-footer">
            {observatory.meta
              ? `GTFS schedule: ${observatory.meta.coverage.start_date} – ${observatory.meta.coverage.end_date}`
              : "Source: scheduled GTFS data"}
          </footer>
        </aside>

        <section className="map-panel" aria-label="Dallas–Fort Worth rail map">
          <div className="map-container" ref={hostRef} />

          <ObservatoryControls
            lens={observatory.lens}
            onLensChange={observatory.setLens}
            playbackOpen={playbackOpen}
            onTogglePlayback={handleTogglePlayback}
            meta={observatory.meta}
            dayType={observatory.dayType}
            onDayTypeChange={observatory.selectDayType}
            activeDate={observatory.activeDate}
            onCustomDateChange={observatory.selectCustomDate}
            windowKey={observatory.windowKey}
            onWindowChange={observatory.setWindowKey}
            canCompareWeekday={observatory.canCompareWeekday}
            compareToWeekday={observatory.compareToWeekday}
            onCompareToWeekdayChange={observatory.setCompareToWeekday}
            loading={observatory.loading}
            error={observatory.error}
            onRetry={observatory.retry}
            isPartialLineSelection={observatory.isPartialLineSelection}
            isNoLineSelection={observatory.isNoLineSelection}
          />

          <div className="map-actions" aria-label="Map view controls" role="group">
            <button className="map-button" type="button" aria-label="Reset view" title="Reset view"
              disabled={!styleReady} onClick={() => mapRef.current?.fitBounds(networkBounds, networkView)}>
              <Icon name="reset" />
            </button>
            <button className="map-button" type="button" aria-label="3D view" title="3D view"
              aria-pressed={tilted} disabled={!styleReady}
              onClick={() => mapRef.current?.easeTo({ pitch: tilted ? 0 : 55 })}>
              3D
            </button>
          </div>

          <MapLegend lens={observatory.lens} raised={playbackOpen} comparing={isCompareReady} />

          {playbackOpen && (
            <PlaybackBar
              meta={observatory.meta}
              dayType={playbackDayType}
              onDayTypeChange={(next) => {
                setPlaybackPlaying(false);
                setPlaybackDayType(next);
              }}
              simSeconds={simSeconds}
              timeRange={
                playbackData?.time_range ?? {
                  start_seconds: 4 * 3600,
                  end_seconds: 26 * 3600
                }
              }
              playing={playbackPlaying}
              onTogglePlay={() => setPlaybackPlaying((prev) => !prev)}
              onReset={handlePlaybackReset}
              onScrub={handlePlaybackScrub}
              speed={playbackSpeed}
              onSpeedChange={setPlaybackSpeed}
              activeTrainCount={activeTrainCount}
              activeLines={activeTrainLines}
              periodDepartures={
                playbackData
                  ? playbackData.period_departures[getServicePeriod(simSeconds).departuresKey] ?? null
                  : null
              }
              hasService={playbackData?.has_service ?? true}
              loading={playbackLoading}
              error={playbackError}
              onRetry={() => setPlaybackRetry((n) => n + 1)}
              onClose={() => {
                setPlaybackPlaying(false);
                setPlaybackOpen(false);
              }}
            />
          )}

          {(pinnedTarget || hoverTarget) && (
            <MapHoverCard
              target={(pinnedTarget ?? hoverTarget)!}
              lens={observatory.lens}
              windowLabel={
                observatory.meta?.time_windows.find((w) => w.key === observatory.windowKey)?.label ??
                "AM Peak"
              }
              isPartialLineSelection={observatory.isPartialLineSelection}
              pinned={Boolean(pinnedTarget)}
              onDismiss={() => setPinnedTarget(null)}
            />
          )}

          {(mapError || dataError) && (
            <div className={observatory.lens === "lines" ? "map-error is-offset-sm" : "map-error is-offset"} role="status">
              {mapError && <p>{mapError}</p>}
              {dataError && <p>{dataError}</p>}
            </div>
          )}

          {activeStation && (
            <section className={stationTab === "profile" ? "station-detail is-profile" : "station-detail"} aria-labelledby="selected-station">
              <div className="detail-heading">
                <h2 id="selected-station">{formatTransitName(activeStation.properties.name)}</h2>
                <button className="icon-button" type="button" onClick={dismissStation}
                  aria-label="Dismiss station details">
                  <Icon name="close" />
                </button>
              </div>
              <ServiceLabels station={activeStation} />
              <div className="station-tabs" role="tablist" aria-label="Station view">
                <button
                  type="button"
                  role="tab"
                  className="station-tab"
                  aria-selected={stationTab === "departures"}
                  onClick={() => setStationTab("departures")}
                >
                  Departures
                </button>
                <button
                  type="button"
                  role="tab"
                  className="station-tab"
                  aria-selected={stationTab === "profile"}
                  onClick={() => setStationTab("profile")}
                >
                  Service profile
                </button>
              </div>
              {stationTab === "departures" ? (
                activeStation.properties.status === "pass_through_only" ? (
                  <p className="departure-status" role="status">
                    Trains pass through this station without boarding or alighting in the current GTFS schedule.
                  </p>
                ) : (
                  <StationDepartures key={activeStation.properties.stop_id} stationId={activeStation.properties.stop_id} />
                )
              ) : (
                <StationServiceProfile
                  key={activeStation.properties.stop_id}
                  stationId={activeStation.properties.stop_id}
                  meta={observatory.meta}
                  initialDate={observatory.activeDate}
                  initialDayType={observatory.dayType}
                  initialWindowKey={observatory.lens === "lines" ? "all_day" : observatory.windowKey}
                />
              )}
            </section>
          )}
        </section>
      </main>
    </div>
  );
}
