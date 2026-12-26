import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FeatureCollection } from "geojson";
import { Map as LibreMap, NavigationControl, setWorkerUrl } from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import type { DayType, MapLens, NetworkPlaybackResponse } from "./api";
import {
  ApiError,
  fetchNetworkPlayback,
  getCachedNetworkPlayback,
  isDateInCoverage,
  OUT_OF_COVERAGE_MESSAGE
} from "./api";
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
  DARK_STYLE,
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
import type { LineId, Station, StationCollection, ThemeMode } from "./railMap";
import StationDepartures from "./StationDepartures";
import StationServiceProfile from "./StationServiceProfile";
import { formatTransitName } from "./transitLabels";
import { useNetworkObservatory } from "./useNetworkObservatory";

const assetBase = import.meta.env.BASE_URL;
const mobileLayout = "(max-width: 720px)";

setWorkerUrl(`${assetBase}maplibre/maplibre-gl-worker.mjs`);

type IconName = "panel" | "search" | "close" | "reset" | "sun" | "moon";

const iconPaths: Record<IconName, string> = {
  panel: "M4 5h16v14H4zM9 5v14",
  search: "m20 20-4-4m2-5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z",
  close: "m6 6 12 12M18 6 6 18",
  reset: "M4 9a8 8 0 1 1 0 6M4 4v5h5",
  sun: "M12 4v2m0 12v2m8-8h-2M6 12H4m13.66-5.66-1.42 1.42M7.76 16.24l-1.42 1.42m11.32 0-1.42-1.42M7.76 7.76 6.34 6.34M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  moon: "M20 14.2A8 8 0 0 1 9.8 4a8.2 8.2 0 1 0 10.2 10.2Z"
};

const THEME_STORAGE_KEY = "headway-theme";

function readInitialTheme(): ThemeMode {
  if (typeof document !== "undefined" && document.documentElement.dataset.theme === "dark") {
    return "dark";
  }
  return "light";
}

function applyDocumentTheme(next: ThemeMode) {
  const root = document.documentElement;
  root.classList.add("theme-changing");
  root.dataset.theme = next;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", next === "dark" ? "#0B1726" : "#FFFFFF");
  window.requestAnimationFrame(() => {
    window.requestAnimationFrame(() => {
      root.classList.remove("theme-changing");
    });
  });
}

function Icon({ name }: { name: IconName }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">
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

function StationLineDots({ station }: { station: Station }) {
  if (station.properties.status === "pass_through_only") {
    return (
      <span className="station-pass-tag" title="Pass-through only · no boarding">
        Pass
      </span>
    );
  }
  const serving = stationLines(station.properties.lines);
  return (
    <span className="station-line-dots" aria-label={serving.map((l) => l.label).join(", ")}>
      {serving.map((line) => (
        <span
          key={line.id}
          className="station-line-bar"
          style={{ backgroundColor: line.color }}
          title={line.label}
          aria-hidden="true"
        />
      ))}
    </span>
  );
}

const EMPTY_COMPARE_MAP = new Map<string, CompareFields>();
const DEFAULT_TIME_RANGE = { start_seconds: 4 * 3600, end_seconds: 26 * 3600 };

const MASTHEAD_LENSES: { key: MapLens; label: string }[] = [
  { key: "lines", label: "Lines" },
  { key: "frequency", label: "Frequency" },
  { key: "gaps", label: "Gaps" }
];

function shortLineName(line: { id: LineId; label: string }): string {
  if (line.id === "TRE") return "TRE";
  return line.label.replace(/ Line$/, "");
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
  const [theme, setTheme] = useState<ThemeMode>(readInitialTheme);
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
  const [playbackOutOfCoverage, setPlaybackOutOfCoverage] = useState(false);
  const [playbackRetry, setPlaybackRetry] = useState(0);
  const [simSeconds, setSimSeconds] = useState(7 * 3600 + 30 * 60);
  const [activeTrainCount, setActiveTrainCount] = useState(0);
  const [activeTrainLines, setActiveTrainLines] = useState<string[]>([]);

  const observatory = useNetworkObservatory(selected);

  const lensRef = useRef<MapLens>(observatory.lens);
  const stationsRef = useRef<Station[]>([]);
  const stationsByIdRef = useRef<Map<string, Station>>(new Map());
  const networkRef = useRef(observatory.networkData);
  const analyticsStationByIdRef = useRef<Map<string, NonNullable<typeof observatory.networkData>["stations"]["features"][number]>>(new Map());
  const stationCompareRef = useRef<Map<string, CompareFields>>(EMPTY_COMPARE_MAP);
  const segmentCompareRef = useRef<Map<string, CompareFields>>(EMPTY_COMPARE_MAP);
  const displayedSegmentsRef = useRef(EMPTY_SEGMENTS);
  const displayedSegmentByIdRef = useRef<Map<string, (typeof EMPTY_SEGMENTS)["features"][number]>>(new Map());
  const metaRef = useRef(observatory.meta);
  const playbackDataRef = useRef<NetworkPlaybackResponse | null>(null);
  const playbackOpenRef = useRef(false);
  const playbackSpeedRef = useRef(2);
  const simSecondsRef = useRef(7 * 3600 + 30 * 60);
  const selectedSet = useMemo(() => new Set<string>(selected), [selected]);
  const selectedSetRef = useRef<Set<string>>(selectedSet);
  const trainFeaturesRef = useRef<Map<string, ActiveTrainProperties>>(new Map());
  const lastActiveLinesKeyRef = useRef("");
  const playbackAbortRef = useRef<AbortController | null>(null);
  const themeRef = useRef<ThemeMode>(theme);
  const appliedStyleThemeRef = useRef<ThemeMode>(theme);

  themeRef.current = theme;
  lensRef.current = observatory.lens;
  networkRef.current = observatory.networkData;
  metaRef.current = observatory.meta;
  playbackDataRef.current = playbackData;
  playbackOpenRef.current = playbackOpen;
  playbackSpeedRef.current = playbackSpeed;
  selectedSetRef.current = selectedSet;

  const analyticsStationById = useMemo(() => {
    const map = new Map<string, NonNullable<typeof observatory.networkData>["stations"]["features"][number]>();
    if (observatory.networkData) {
      for (const f of observatory.networkData.stations.features) {
        map.set(f.properties.station_id, f);
      }
    }
    return map;
  }, [observatory.networkData]);
  analyticsStationByIdRef.current = analyticsStationById;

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

  const displayedSegments = comparedData?.segments ?? observatory.networkData?.segments ?? EMPTY_SEGMENTS;
  const displayedSegmentById = useMemo(() => {
    const map = new Map<string, (typeof EMPTY_SEGMENTS)["features"][number]>();
    for (const f of displayedSegments.features) {
      map.set(f.properties.segment_id, f);
    }
    return map;
  }, [displayedSegments]);

  stationCompareRef.current = comparedData?.stationCompareById ?? EMPTY_COMPARE_MAP;
  segmentCompareRef.current = comparedData?.segmentCompareById ?? EMPTY_COMPARE_MAP;
  displayedSegmentsRef.current = displayedSegments;
  displayedSegmentByIdRef.current = displayedSegmentById;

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
      const nextKey = result.activeLines.join(",");
      if (nextKey !== lastActiveLinesKeyRef.current) {
        lastActiveLinesKeyRef.current = nextKey;
        setActiveTrainLines(result.activeLines);
      }
    }
  }

  // Lazy-fetch prepared playback schedule once per service day when Playback is open.
  useEffect(() => {
    if (!playbackOpen) {
      playbackAbortRef.current?.abort();
      setPlaybackPlaying(false);
      setPlaybackLoading(false);
      setPlaybackError("");
      setPlaybackOutOfCoverage(false);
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

    if (observatory.meta && !isDateInCoverage(playbackDate, observatory.meta.coverage)) {
      playbackAbortRef.current?.abort();
      setPlaybackData(null);
      playbackDataRef.current = null;
      setPlaybackPlaying(false);
      setPlaybackLoading(false);
      setPlaybackOutOfCoverage(true);
      setPlaybackError(OUT_OF_COVERAGE_MESSAGE);
      trainFeaturesRef.current = new Map();
      if (mapRef.current?.getSource("playback-trains")) {
        updatePlaybackTrains(mapRef.current, EMPTY_TRAINS);
      }
      return;
    }

    const cached = getCachedNetworkPlayback(playbackDate);
    if (cached) {
      playbackAbortRef.current?.abort();
      setPlaybackData(cached);
      playbackDataRef.current = cached;
      setPlaybackLoading(false);
      setPlaybackError("");
      setPlaybackOutOfCoverage(false);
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
    setPlaybackOutOfCoverage(false);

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
        if (err instanceof ApiError && err.code === "gtfs_out_of_coverage") {
          setPlaybackData(null);
          playbackDataRef.current = null;
          setPlaybackOutOfCoverage(true);
          setPlaybackError(OUT_OF_COVERAGE_MESSAGE);
          trainFeaturesRef.current = new Map();
          if (mapRef.current?.getSource("playback-trains")) {
            updatePlaybackTrains(mapRef.current, EMPTY_TRAINS);
          }
          observatory.retry();
          return;
        }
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

  const handlePlaybackScrub = useCallback((nextSeconds: number) => {
    simSecondsRef.current = nextSeconds;
    renderTrainsAt(nextSeconds, true);
  }, []);

  const handlePlaybackReset = useCallback(() => {
    setPlaybackPlaying(false);
    const start = playbackDataRef.current?.time_range.start_seconds ?? 4 * 3600;
    simSecondsRef.current = start;
    renderTrainsAt(start, true);
  }, []);

  const handlePlaybackTogglePlay = useCallback(() => {
    setPlaybackPlaying((prev) => !prev);
  }, []);

  const handlePlaybackDayTypeChange = useCallback((next: Exclude<DayType, "custom">) => {
    setPlaybackPlaying(false);
    setPlaybackDayType(next);
  }, []);

  const handlePlaybackRetry = useCallback(() => {
    observatory.retry();
    setPlaybackRetry((n) => n + 1);
  }, [observatory.retry]);

  const handlePlaybackClose = useCallback(() => {
    setPlaybackPlaying(false);
    setPlaybackOpen(false);
  }, []);

  const handleDismissPinned = useCallback(() => {
    setPinnedTarget(null);
  }, []);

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

  function handleToggleTheme() {
    const next: ThemeMode = theme === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Ignore storage errors (private browsing / restricted environments).
    }
    applyDocumentTheme(next);
    setTheme(next);
  }

  useEffect(() => {
    if (!hostRef.current) return;
    let map: LibreMap;
    const initialTheme = themeRef.current;
    appliedStyleThemeRef.current = initialTheme;

    try {
      map = new LibreMap({
        container: hostRef.current,
        style: initialTheme === "dark" ? DARK_STYLE : LIBERTY_STYLE,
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

    const canHover = matchMedia("(hover: hover)").matches;

    function clearHoverVisuals() {
      if (map.getLayer("analytics-station-hover")) {
        map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], ""]);
      }
      if (map.getLayer("analytics-segment-hover")) {
        map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], ""]);
      }
      map.getCanvas().style.cursor = "";
    }

    map.on("click", (event) => {
      const currentLens = lensRef.current;
      const stationById = stationsByIdRef.current;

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
        const segFeature = segId ? displayedSegmentByIdRef.current.get(segId) : undefined;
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

    const onCanvasLeave = () => {
      clearHoverVisuals();
      setHoverTarget(null);
    };

    if (canHover) {
      map.on("mousemove", (event) => {
        const currentLens = lensRef.current;
        const panelRect = map.getContainer().parentElement?.getBoundingClientRect();
        const hx = panelRect ? event.originalEvent.clientX - panelRect.left : event.point.x;
        const hy = panelRect ? event.originalEvent.clientY - panelRect.top : event.point.y;

        if (currentLens === "lines") {
          const hits = map.getLayer("rail-station-targets")
            ? map.queryRenderedFeatures(event.point, { layers: ["rail-station-targets"] })
            : [];
          if (hits.length > 0) {
            const stopId = hits[0].properties?.stop_id as string | undefined;
            const st = stopId ? stationsByIdRef.current.get(stopId) : undefined;
            if (st) {
              map.getCanvas().style.cursor = "pointer";
              setHoverTarget({
                kind: "line-station",
                x: hx,
                y: hy,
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
                x: hx,
                y: hy,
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
          const stFeature = sid ? analyticsStationByIdRef.current.get(sid) : undefined;
          if (stFeature) {
            map.getCanvas().style.cursor = "pointer";
            map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], sid!]);
            map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], ""]);
            setHoverTarget({
              kind: "analytics-station",
              x: hx,
              y: hy,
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
          const segFeature = segId ? displayedSegmentByIdRef.current.get(segId) : undefined;
          if (segFeature) {
            map.getCanvas().style.cursor = "pointer";
            map.setFilter("analytics-segment-hover", ["==", ["get", "segment_id"], segId!]);
            map.setFilter("analytics-station-hover", ["==", ["get", "station_id"], ""]);
            setHoverTarget({
              kind: "analytics-segment",
              x: hx,
              y: hy,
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
              x: hx,
              y: hy,
              train
            });
            return;
          }
        }

        clearHoverVisuals();
        setHoverTarget(null);
      });

      map.getCanvas().addEventListener("mouseleave", onCanvasLeave);
    }

    const observer = new ResizeObserver(() => map.resize());
    observer.observe(hostRef.current);

    return () => {
      if (canHover) map.getCanvas().removeEventListener("mouseleave", onCanvasLeave);
      observer.disconnect();
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Swap OpenFreeMap basemap style smoothly when switching between light and dark themes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || appliedStyleThemeRef.current === theme) return;
    appliedStyleThemeRef.current = theme;
    setStyleReady(false);
    setLayersReady(false);
    const onStyleLoad = () => {
      if (appliedStyleThemeRef.current === theme) {
        setStyleReady(true);
      }
    };
    map.once("style.load", onStyleLoad);
    map.setStyle(theme === "dark" ? DARK_STYLE : LIBERTY_STYLE);
    return () => {
      map.off("style.load", onStyleLoad);
    };
  }, [theme]);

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
  stationsByIdRef.current = useMemo(() => {
    const map = new Map<string, Station>();
    if (enrichedStations) {
      for (const st of enrichedStations.features) {
        map.set(st.properties.stop_id, st);
      }
    }
    return map;
  }, [enrichedStations]);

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
      addRailLayers(map, railData.routes, enrichedStations ?? railData.stations, themeRef.current);
      addPlaybackLayer(map, themeRef.current);
    } catch {
      setMapError("The rail layers could not be added to the map.");
      return;
    }
    setLayersReady(true);
    if (playbackOpenRef.current && playbackDataRef.current) {
      renderTrainsAt(simSecondsRef.current, false);
    }
  }, [enrichedStations, railData, styleReady]);

  // Apply lens visibility & paint expressions whenever the active lens, compare state, or theme changes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady) return;
    applyLensStyling(map, observatory.lens, isCompareReady, theme);
    setHoverTarget(null);
    setPinnedTarget(null);
  }, [isCompareReady, layersReady, observatory.lens, theme]);

  // Keep analytics GeoJSON sources synced with backend response, compare state, and line checkboxes.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !layersReady) return;

    if (
      observatory.lens === "lines" ||
      observatory.isNoLineSelection ||
      observatory.isDateOutOfCoverage ||
      !observatory.networkData
    ) {
      updateAnalyticsSources(map, EMPTY_SEGMENTS, EMPTY_STATIONS);
      return;
    }

    const segments = comparedData?.segments ?? observatory.networkData.segments;
    const stations = comparedData?.stations ?? observatory.networkData.stations;
    if (!observatory.isPartialLineSelection) {
      updateAnalyticsSources(map, segments, stations);
      return;
    }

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
  }, [comparedData, layersReady, observatory.isDateOutOfCoverage, observatory.isNoLineSelection, observatory.isPartialLineSelection, observatory.lens, observatory.networkData, selectedSet]);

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

  const chooseStation = useCallback((station: Station) => {
    setActiveStation(station);
    if (matchMedia(mobileLayout).matches) {
      setSidebarOpen(false);
      (mapRef.current?.getCanvas() ?? explorerToggleRef.current)?.focus();
    }
    mapRef.current?.flyTo({
      center: station.geometry.coordinates as [number, number],
      zoom: 13
    });
  }, []);

  const activeStopId = activeStation?.properties.stop_id ?? null;

  const stationListMarkup = useMemo(() => (
    <ul className="station-list">
      {visibleStations.map((station) => (
        <li key={station.properties.stop_id}>
          <button type="button" className="station-item"
            aria-current={activeStopId === station.properties.stop_id || undefined}
            onClick={() => chooseStation(station)}>
            <span className="station-name">{formatTransitName(station.properties.name)}</span>
            <StationLineDots station={station} />
          </button>
        </li>
      ))}
    </ul>
  ), [activeStopId, chooseStation, visibleStations]);

  const activeWindowLabel = useMemo(
    () =>
      observatory.meta?.time_windows.find((w) => w.key === observatory.windowKey)?.label ??
      "AM Peak",
    [observatory.meta, observatory.windowKey]
  );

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
        <div className="topbar-left">
          <div className="brand">
            <h1 className="brand-title">
              <img
                src={`${assetBase}brand/${theme === "dark" ? "headway-logo-dark.svg" : "headway-logo.svg"}`}
                alt="Headway"
                className="brand-logo"
                width="619"
                height="110"
              />
            </h1>
            <span className="brand-subtitle">DFW Rail Observatory</span>
          </div>
          <span className="topbar-divider" aria-hidden="true" />
          <button className="explorer-toggle" type="button" ref={explorerToggleRef}
            aria-expanded={sidebarOpen} aria-controls="network-explorer"
            onClick={() => setSidebarOpen((open) => !open)}>
            <Icon name="panel" />
            <span>Explore</span>
          </button>
        </div>

        <nav
          className="masthead-lenses"
          aria-label="Map lens"
          style={{ ["--active-index" as string]: Math.max(0, MASTHEAD_LENSES.findIndex((l) => l.key === observatory.lens)) }}
        >
          <span className="masthead-lens-track" aria-hidden="true">
            <span className="masthead-lens-underline" />
          </span>
          {MASTHEAD_LENSES.map((item) => (
            <button
              key={item.key}
              type="button"
              className="masthead-lens-btn"
              aria-pressed={observatory.lens === item.key}
              onClick={() => observatory.setLens(item.key)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="topbar-right">
          <span className="masthead-meta" aria-hidden="true">
            {railData ? `${lines.length} lines · ${railData.stations.features.length} stations` : "Scheduled GTFS"}
          </span>
          <button
            type="button"
            className="theme-toggle-btn"
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme"}
            onClick={handleToggleTheme}
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} />
          </button>
          <button
            type="button"
            className="playback-toggle-btn"
            aria-pressed={playbackOpen}
            onClick={handleTogglePlayback}
          >
            {playbackOpen ? (
              <span className="playback-live-dot" aria-hidden="true" />
            ) : (
              <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
                <path d="M7.5 5.2v13.6a1 1 0 0 0 1.5.86l11.2-6.8a1 1 0 0 0 0-1.72L9 4.34a1 1 0 0 0-1.5.86Z" />
              </svg>
            )}
            <span>Playback</span>
          </button>
        </div>
      </header>

      <main className="workspace" data-sidebar-open={sidebarOpen}>
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={closeExplorer}
        />
        <aside id="network-explorer" className="sidebar"
          aria-label="Network explorer"
          aria-hidden={!sidebarOpen}
          inert={!sidebarOpen ? true : undefined}
          data-mobile-view={mobileView}
          onKeyDown={(event) => {
            if (event.key === "Escape") closeExplorer();
          }}>
          <div className="panel-header">
            <div className="panel-header-titles">
              <h2>Network index</h2>
              <span className="panel-header-meta">
                {railData
                  ? `${selected.length} of ${lines.length} lines · ${visibleStations.length} stations`
                  : "Loading rail network…"}
              </span>
            </div>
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
                <h3 id="routes-title">Lines</h3>
                <button className="text-button" type="button" onClick={() =>
                  setSelected(selected.length === lines.length ? [] : lines.map((line) => line.id))
                }>
                  {selected.length === lines.length ? "Clear all" : "Show all"}
                </button>
              </div>
              <div className="line-grid">
                {lines.map((line) => {
                  const checked = selected.includes(line.id);
                  return (
                    <label
                      className={checked ? "line-chip is-active" : "line-chip"}
                      key={line.id}
                      style={{ ["--line-color" as string]: line.color }}
                    >
                      <input
                        className="sr-only"
                        type="checkbox"
                        checked={checked}
                        aria-label={line.label}
                        onChange={() =>
                          setSelected((current) => current.includes(line.id)
                            ? current.filter((id) => id !== line.id)
                            : [...current, line.id])
                        }
                      />
                      <span className="line-chip-bar" aria-hidden="true" />
                      <span className="line-chip-label">{shortLineName(line)}</span>
                      <span className="line-chip-check" aria-hidden="true">
                        {checked ? (
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                            <path d="M3.5 8.5 6.5 11.5 12.5 5" />
                          </svg>
                        ) : null}
                      </span>
                    </label>
                  );
                })}
              </div>
            </section>

            <section className="stations-section" aria-labelledby="stations-title">
              <div className="section-heading">
                <h3 id="stations-title"><label htmlFor="station-search">Stations</label></h3>
                <span className="result-count" role="status">
                  {railData ? `${visibleStations.length} shown` : ""}
                </span>
              </div>
              <div className="search-field">
                <Icon name="search" />
                <input id="station-search" type="search" ref={searchRef} placeholder="Search stations"
                  value={query} onChange={(event) => setQuery(event.target.value)} />
                {query && (
                  <button className="icon-button" type="button" aria-label="Clear station search"
                    onClick={() => { setQuery(""); searchRef.current?.focus(); }}>
                    <Icon name="close" />
                  </button>
                )}
              </div>
              {visibleStations.length > 0 ? stationListMarkup : (
                <p className="empty-state">
                  {dataError || (!railData ? "Loading stations…" :
                    selected.length === 0 ? "Select a rail line to see its stations." : "No stations match your search.")}
                </p>
              )}
            </section>
          </div>
          <footer className="sidebar-footer">
            {observatory.meta
              ? `GTFS schedule · ${observatory.meta.coverage.start_date} – ${observatory.meta.coverage.end_date}`
              : "Source · scheduled GTFS data"}
          </footer>
        </aside>

        <section className="map-panel" aria-label="Dallas–Fort Worth rail map">
          <div className="map-container" ref={hostRef} />

          <ObservatoryControls
            lens={observatory.lens}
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
            isDateOutOfCoverage={observatory.isDateOutOfCoverage}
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

          <MapLegend lens={observatory.lens} raised={playbackOpen} comparing={isCompareReady} theme={theme} />

          {playbackOpen && (
            <PlaybackBar
              meta={observatory.meta}
              dayType={playbackDayType}
              serviceDate={playbackDate}
              onDayTypeChange={handlePlaybackDayTypeChange}
              simSeconds={simSeconds}
              timeRange={playbackData?.time_range ?? DEFAULT_TIME_RANGE}
              playing={playbackPlaying}
              onTogglePlay={handlePlaybackTogglePlay}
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
              outOfCoverage={playbackOutOfCoverage}
              loading={playbackLoading}
              error={playbackError}
              onRetry={handlePlaybackRetry}
              onClose={handlePlaybackClose}
            />
          )}

          {(pinnedTarget || hoverTarget) && (
            <MapHoverCard
              target={(pinnedTarget ?? hoverTarget)!}
              lens={observatory.lens}
              windowLabel={activeWindowLabel}
              isPartialLineSelection={observatory.isPartialLineSelection}
              pinned={Boolean(pinnedTarget)}
              onDismiss={handleDismissPinned}
            />
          )}

          {(mapError || dataError) && (
            <div className={observatory.lens === "lines" ? "map-error" : "map-error is-offset-sm"} role="status">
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
              <div
                className="station-tabs"
                role="tablist"
                aria-label="Station view"
                style={{ ["--tab-index" as string]: stationTab === "departures" ? 0 : 1 }}
              >
                <span className="station-tab-underline" aria-hidden="true" />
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
