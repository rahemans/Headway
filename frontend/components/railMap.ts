import type { Feature, FeatureCollection, Point } from "geojson";
import type {
  ExpressionSpecification,
  FitBoundsOptions,
  GeoJSONSource,
  LngLatBoundsLike,
  Map
} from "maplibre-gl";
import type {
  AnalyticsSegmentCollection,
  AnalyticsStationCollection,
  MapLens,
  StationStatus
} from "./api";

export type ThemeMode = "light" | "dark";

export const LIBERTY_STYLE = "https://tiles.openfreemap.org/styles/liberty";
export const DARK_STYLE = "https://tiles.openfreemap.org/styles/dark";

// Rounded outward from the public rail route and station extents.
export const networkBounds: LngLatBoundsLike = [[-97.33, 32.65], [-96.56, 33.04]];

export const networkView = {
  padding: 28,
  maxZoom: 9.3,
  bearing: 0,
  pitch: 0
} satisfies FitBoundsOptions;

export const lines = [
  { id: "RED", color: "#FD3E3E", label: "Red Line" },
  { id: "BLUE", color: "#198BC3", label: "Blue Line" },
  { id: "GREEN", color: "#006F38", label: "Green Line" },
  { id: "ORANGE", color: "#F68B1F", label: "Orange Line" },
  { id: "SILVER", color: "#C0C0C0", label: "Silver Line" },
  { id: "TRE", color: "#112458", label: "Trinity Railway Express" }
] as const;

export type LineId = (typeof lines)[number]["id"];

export const lineById = Object.fromEntries(lines.map((line) => [line.id, line])) as Record<
  LineId,
  (typeof lines)[number]
>;

export const COMMUTER_LINES = new Set<string>(["SILVER", "TRE"]);

export const FREQUENCY_BUCKETS = [
  { label: "20+ / hr", color: "#0d2f42", width: 7.4 },
  { label: "15–19 / hr", color: "#164d68", width: 6.1 },
  { label: "10–14 / hr", color: "#247291", width: 4.9 },
  { label: "5–9 / hr", color: "#5b9eb5", width: 3.7 },
  { label: "< 5 / hr", color: "#9dc3d1", width: 2.6 },
  { label: "No service", color: "#9aa8b2", width: 2.0, dashed: true }
] as const;

export const FREQUENCY_BUCKETS_DARK = [
  { label: "20+ / hr", color: "#dcf1f7", width: 7.4 },
  { label: "15–19 / hr", color: "#96cde0", width: 6.1 },
  { label: "10–14 / hr", color: "#63adc7", width: 4.9 },
  { label: "5–9 / hr", color: "#3c83a6", width: 3.7 },
  { label: "< 5 / hr", color: "#2a6280", width: 2.6 },
  { label: "No service", color: "#6c7f90", width: 2.0, dashed: true }
] as const;

export const HEADWAY_STATION_BUCKETS = [
  { label: "≤ 6 min", color: "#0d2f42" },
  { label: "7–12 min", color: "#164d68" },
  { label: "13–20 min", color: "#247291" },
  { label: "21–35 min", color: "#5b9eb5" },
  { label: "> 35 min", color: "#9dc3d1" }
] as const;

export const HEADWAY_STATION_BUCKETS_DARK = [
  { label: "≤ 6 min", color: "#dcf1f7" },
  { label: "7–12 min", color: "#96cde0" },
  { label: "13–20 min", color: "#63adc7" },
  { label: "21–35 min", color: "#3c83a6" },
  { label: "> 35 min", color: "#2a6280" }
] as const;

export const GAP_BUCKETS = [
  { key: "none", label: "Consistent rhythm", color: "#94a4af" },
  { key: "moderate", label: "Moderate gap", color: "#d99026" },
  { key: "high", label: "High gap", color: "#d45a1f" },
  { key: "severe", label: "Severe gap", color: "#a62626" },
  { key: "no_service", label: "No service", color: "#c4cdd3", dashed: true }
] as const;

export const GAP_BUCKETS_DARK = [
  { key: "none", label: "Consistent rhythm", color: "#6d8091" },
  { key: "moderate", label: "Moderate gap", color: "#e8a841" },
  { key: "high", label: "High gap", color: "#e87338" },
  { key: "severe", label: "Severe gap", color: "#e05252" },
  { key: "no_service", label: "No service", color: "#4d5e6d", dashed: true }
] as const;

export const COMPARE_BUCKETS = [
  { key: "unchanged", label: "Unchanged", color: "#94a4af" },
  { key: "reduced", label: "Reduced service", color: "#d99026" },
  { key: "no_service", label: "No weekend service", color: "#a62626", dashed: true },
  { key: "increased", label: "Increased service", color: "#1c6b5a" }
] as const;

export const COMPARE_BUCKETS_DARK = [
  { key: "unchanged", label: "Unchanged", color: "#6d8091" },
  { key: "reduced", label: "Reduced service", color: "#e8a841" },
  { key: "no_service", label: "No weekend service", color: "#e05252", dashed: true },
  { key: "increased", label: "Increased service", color: "#3ca58e" }
] as const;

interface StationProperties {
  stop_id: string;
  name: string;
  lines?: string[] | string;
  status?: StationStatus;
  pass_through_trips?: number;
}

export type Station = Feature<Point, StationProperties>;
export type StationCollection = FeatureCollection<Point, StationProperties>;

export function stationLines(value: StationProperties["lines"]) {
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return [];
    }
  }

  const ids = Array.isArray(value) ? value : [];
  return lines.filter((line) => ids.includes(line.id));
}

export const EMPTY_SEGMENTS: AnalyticsSegmentCollection = {
  type: "FeatureCollection",
  features: []
};

export const EMPTY_STATIONS: AnalyticsStationCollection = {
  type: "FeatureCollection",
  features: []
};

const LINE_LAYER_IDS = ["rail-casing", "rail-routes", "rail-stations", "rail-station-targets"] as const;
const ANALYTICS_LAYER_IDS = [
  "analytics-segment-casing",
  "analytics-segments",
  "analytics-segments-dashed",
  "analytics-segment-hover",
  "analytics-segment-targets",
  "analytics-station-mode-rings",
  "analytics-stations",
  "analytics-station-hover",
  "analytics-station-targets"
] as const;

// Exact match between line-width and line-offset step at every zoom stop
// keeps parallel shared-corridor lines flush edge-to-edge with zero wobble or gap.
const ROUTE_WIDTH_EXPRESSION: ExpressionSpecification = [
  "interpolate",
  ["linear"],
  ["zoom"],
  8,
  2.0,
  11,
  2.8,
  14,
  4.2,
  16,
  5.4
];

const ROUTE_CASING_WIDTH_EXPRESSION: ExpressionSpecification = [
  "interpolate",
  ["linear"],
  ["zoom"],
  8,
  4.0,
  11,
  5.2,
  14,
  7.2,
  16,
  8.8
];

const OFFSET_EXPRESSION: ExpressionSpecification = [
  "interpolate",
  ["linear"],
  ["zoom"],
  8,
  ["*", ["coalesce", ["get", "offset_slot"], 0], 2.0],
  11,
  ["*", ["coalesce", ["get", "offset_slot"], 0], 2.8],
  14,
  ["*", ["coalesce", ["get", "offset_slot"], 0], 4.2],
  16,
  ["*", ["coalesce", ["get", "offset_slot"], 0], 5.4]
];

const SEGMENT_FREQ_COLOR: ExpressionSpecification = [
  "case",
  ["<=", ["coalesce", ["get", "trips_per_hour_total"], 0], 0],
  "#9aa8b2",
  ["<", ["get", "trips_per_hour_total"], 5],
  "#9dc3d1",
  ["<", ["get", "trips_per_hour_total"], 10],
  "#5b9eb5",
  ["<", ["get", "trips_per_hour_total"], 15],
  "#247291",
  ["<", ["get", "trips_per_hour_total"], 20],
  "#164d68",
  "#0d2f42"
];

const SEGMENT_FREQ_COLOR_DARK: ExpressionSpecification = [
  "case",
  ["<=", ["coalesce", ["get", "trips_per_hour_total"], 0], 0],
  "#6c7f90",
  ["<", ["get", "trips_per_hour_total"], 5],
  "#2a6280",
  ["<", ["get", "trips_per_hour_total"], 10],
  "#3c83a6",
  ["<", ["get", "trips_per_hour_total"], 15],
  "#63adc7",
  ["<", ["get", "trips_per_hour_total"], 20],
  "#96cde0",
  "#dcf1f7"
];

const SEGMENT_FREQ_WIDTH: ExpressionSpecification = [
  "case",
  ["<=", ["coalesce", ["get", "trips_per_hour_total"], 0], 0],
  2.0,
  ["<", ["get", "trips_per_hour_total"], 5],
  2.8,
  ["<", ["get", "trips_per_hour_total"], 10],
  4.0,
  ["<", ["get", "trips_per_hour_total"], 15],
  5.3,
  ["<", ["get", "trips_per_hour_total"], 20],
  6.6,
  8.0
];

const GAP_COLOR: ExpressionSpecification = [
  "match",
  ["get", "gap_severity"],
  "severe",
  "#a62626",
  "high",
  "#d45a1f",
  "moderate",
  "#d99026",
  "insufficient_data",
  "#7d95a6",
  "no_service",
  "#c4cdd3",
  "#94a4af"
];

const GAP_COLOR_DARK: ExpressionSpecification = [
  "match",
  ["get", "gap_severity"],
  "severe",
  "#e05252",
  "high",
  "#e87338",
  "moderate",
  "#e8a841",
  "insufficient_data",
  "#7e96a8",
  "no_service",
  "#4d5e6d",
  "#6d8091"
];

const COMPARE_COLOR: ExpressionSpecification = [
  "match",
  ["get", "cmp_status"],
  "no_service",
  "#a62626",
  "reduced",
  "#d99026",
  "increased",
  "#1c6b5a",
  "pass_through",
  "#ffffff",
  "#94a4af"
];

const COMPARE_COLOR_DARK: ExpressionSpecification = [
  "match",
  ["get", "cmp_status"],
  "no_service",
  "#e05252",
  "reduced",
  "#e8a841",
  "increased",
  "#3ca58e",
  "pass_through",
  "#1a2b40",
  "#6d8091"
];

const SEGMENT_COMPARE_WIDTH: ExpressionSpecification = [
  "match",
  ["get", "cmp_status"],
  "no_service",
  2.8,
  "reduced",
  5.2,
  "increased",
  5.2,
  3.4
];

const STATION_COMPARE_RADIUS: ExpressionSpecification = [
  "match",
  ["get", "cmp_status"],
  "no_service",
  5.8,
  "reduced",
  6.4,
  "increased",
  6.4,
  "pass_through",
  5.0,
  4.8
];

const SEGMENT_GAP_WIDTH: ExpressionSpecification = [
  "match",
  ["get", "gap_severity"],
  "severe",
  6.5,
  "high",
  5.6,
  "moderate",
  4.8,
  "no_service",
  2.2,
  3.4
];

const STATION_FREQ_COLOR: ExpressionSpecification = [
  "case",
  ["==", ["get", "status"], "pass_through_only"],
  "#ffffff",
  ["==", ["get", "status"], "no_service"],
  "#c4cdd3",
  ["!", ["has", "median_headway_minutes"]],
  "#9aa8b2",
  ["==", ["get", "median_headway_minutes"], null],
  "#9aa8b2",
  ["<=", ["get", "median_headway_minutes"], 6],
  "#0d2f42",
  ["<=", ["get", "median_headway_minutes"], 12],
  "#164d68",
  ["<=", ["get", "median_headway_minutes"], 20],
  "#247291",
  ["<=", ["get", "median_headway_minutes"], 35],
  "#5b9eb5",
  "#9dc3d1"
];

const STATION_FREQ_COLOR_DARK: ExpressionSpecification = [
  "case",
  ["==", ["get", "status"], "pass_through_only"],
  "#1a2b40",
  ["==", ["get", "status"], "no_service"],
  "#4d5e6d",
  ["!", ["has", "median_headway_minutes"]],
  "#6c7f90",
  ["==", ["get", "median_headway_minutes"], null],
  "#6c7f90",
  ["<=", ["get", "median_headway_minutes"], 6],
  "#dcf1f7",
  ["<=", ["get", "median_headway_minutes"], 12],
  "#96cde0",
  ["<=", ["get", "median_headway_minutes"], 20],
  "#63adc7",
  ["<=", ["get", "median_headway_minutes"], 35],
  "#3c83a6",
  "#2a6280"
];

const STATION_FREQ_RADIUS: ExpressionSpecification = [
  "case",
  ["==", ["get", "status"], "pass_through_only"],
  5.0,
  ["==", ["get", "status"], "no_service"],
  4.0,
  ["!", ["has", "median_headway_minutes"]],
  4.5,
  ["==", ["get", "median_headway_minutes"], null],
  4.5,
  ["<=", ["get", "median_headway_minutes"], 6],
  7.2,
  ["<=", ["get", "median_headway_minutes"], 12],
  6.3,
  ["<=", ["get", "median_headway_minutes"], 20],
  5.6,
  ["<=", ["get", "median_headway_minutes"], 35],
  5.0,
  4.6
];

const STATION_GAP_COLOR: ExpressionSpecification = [
  "case",
  ["==", ["get", "status"], "pass_through_only"],
  "#ffffff",
  GAP_COLOR
];

const STATION_GAP_COLOR_DARK: ExpressionSpecification = [
  "case",
  ["==", ["get", "status"], "pass_through_only"],
  "#1a2b40",
  GAP_COLOR_DARK
];

const STATION_GAP_RADIUS: ExpressionSpecification = [
  "match",
  ["get", "gap_severity"],
  "severe",
  7.4,
  "high",
  6.6,
  "moderate",
  5.9,
  "no_service",
  4.2,
  "pass_through",
  5.0,
  4.8
];

const COMMUTER_STATION_FILTER: ExpressionSpecification = [
  "any",
  ["in", "SILVER", ["coalesce", ["get", "active_lines"], ["literal", []]]],
  ["in", "TRE", ["coalesce", ["get", "active_lines"], ["literal", []]]]
];

export function applyThemeMapColors(map: Map, theme: ThemeMode) {
  const dark = theme === "dark";
  if (map.getLayer("rail-casing")) {
    map.setPaintProperty("rail-casing", "line-color", [
      "match",
      ["get", "line"],
      "SILVER",
      dark ? "#546372" : "#626970",
      "TRE",
      dark ? "#8fa6c4" : "#ffffff",
      dark ? "#0b1420" : "#ffffff"
    ]);
  }
  if (map.getLayer("rail-stations")) {
    map.setPaintProperty("rail-stations", "circle-color", [
      "case",
      ["==", ["get", "status"], "pass_through_only"],
      dark ? "#1e3044" : "#e7ecef",
      dark ? "#0d1a29" : "#ffffff"
    ]);
    map.setPaintProperty("rail-stations", "circle-stroke-color", [
      "case",
      ["==", ["get", "status"], "pass_through_only"],
      dark ? "#8ca0b5" : "#687883",
      dark ? "#d8e3ee" : "#243643"
    ]);
  }
  if (map.getLayer("analytics-segment-casing")) {
    map.setPaintProperty("analytics-segment-casing", "line-color", dark ? "#0b1420" : "#ffffff");
  }
  if (map.getLayer("analytics-segment-hover")) {
    map.setPaintProperty("analytics-segment-hover", "line-color", dark ? "#e8f0f7" : "#172731");
  }
  if (map.getLayer("analytics-station-mode-rings")) {
    map.setPaintProperty("analytics-station-mode-rings", "circle-stroke-color", dark ? "#9bb4d0" : "#112458");
  }
  if (map.getLayer("analytics-stations")) {
    map.setPaintProperty("analytics-stations", "circle-stroke-color", [
      "case",
      ["==", ["get", "status"], "pass_through_only"],
      dark ? "#95a8bc" : "#50616d",
      dark ? "#0b1420" : "#ffffff"
    ]);
  }
  if (map.getLayer("analytics-station-hover")) {
    map.setPaintProperty("analytics-station-hover", "circle-stroke-color", dark ? "#e8f0f7" : "#172731");
  }
  if (map.getLayer("rail-station-selection")) {
    map.setPaintProperty("rail-station-selection", "circle-stroke-color", dark ? "#FEC006" : "#12638c");
  }
  if (map.getLayer("playback-train-halo")) {
    map.setPaintProperty("playback-train-halo", "circle-color", dark ? "#0b1420" : "#ffffff");
    map.setPaintProperty("playback-train-halo", "circle-stroke-color", dark ? "#dce7f2" : "#172731");
    map.setPaintProperty("playback-train-halo", "circle-stroke-opacity", dark ? 0.62 : 0.48);
  }
}

export function addRailLayers(
  map: Map,
  routes: FeatureCollection,
  stations: StationCollection,
  theme: ThemeMode = "light"
) {
  map.addSource("rail-routes", { type: "geojson", data: routes });
  map.addSource("rail-stations", { type: "geojson", data: stations });
  map.addSource("analytics-segments", { type: "geojson", data: EMPTY_SEGMENTS });
  map.addSource("analytics-stations", { type: "geojson", data: EMPTY_STATIONS });

  // --- Lines lens (default) ---
  map.addLayer({
    id: "rail-casing",
    type: "line",
    source: "rail-routes",
    layout: { "line-join": "round", "line-cap": "round" },
    paint: {
      "line-color": ["match", ["get", "line"], "SILVER", "#626970", "#ffffff"],
      "line-width": ROUTE_CASING_WIDTH_EXPRESSION,
      "line-offset": OFFSET_EXPRESSION
    }
  });

  map.addLayer({
    id: "rail-routes",
    type: "line",
    source: "rail-routes",
    layout: { "line-join": "round", "line-cap": "round" },
    paint: {
      "line-color": ["get", "color"],
      "line-width": ROUTE_WIDTH_EXPRESSION,
      "line-offset": OFFSET_EXPRESSION
    }
  });

  // --- Frequency & Gaps lenses (shared corridor sources) ---
  map.addLayer({
    id: "analytics-segment-casing",
    type: "line",
    source: "analytics-segments",
    layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
    paint: {
      "line-color": "#ffffff",
      "line-width": ["+", SEGMENT_FREQ_WIDTH, 2.4]
    }
  });

  map.addLayer({
    id: "analytics-segments",
    type: "line",
    source: "analytics-segments",
    filter: ["!=", ["get", "gap_severity"], "no_service"],
    layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
    paint: {
      "line-color": SEGMENT_FREQ_COLOR,
      "line-width": SEGMENT_FREQ_WIDTH
    }
  });

  map.addLayer({
    id: "analytics-segments-dashed",
    type: "line",
    source: "analytics-segments",
    filter: ["==", ["get", "gap_severity"], "no_service"],
    layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
    paint: {
      "line-color": "#9aa8b2",
      "line-width": 2.2,
      "line-dasharray": [2, 2]
    }
  });

  map.addLayer({
    id: "analytics-segment-hover",
    type: "line",
    source: "analytics-segments",
    filter: ["==", ["get", "segment_id"], ""],
    layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
    paint: {
      "line-color": "#172731",
      "line-width": 10,
      "line-opacity": 0.24
    }
  });

  map.addLayer({
    id: "analytics-segment-targets",
    type: "line",
    source: "analytics-segments",
    layout: { "line-join": "round", "line-cap": "round", visibility: "none" },
    paint: {
      "line-width": 16,
      "line-opacity": 0
    }
  });

  // --- Stations: Lines lens ---
  map.addLayer({
    id: "rail-stations",
    type: "circle",
    source: "rail-stations",
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 3.8, 11, 4.8, 14, 6.8],
      "circle-color": [
        "case",
        ["==", ["get", "status"], "pass_through_only"],
        "#e7ecef",
        "#ffffff"
      ],
      "circle-stroke-color": [
        "case",
        ["==", ["get", "status"], "pass_through_only"],
        "#687883",
        "#243643"
      ],
      "circle-stroke-width": [
        "case",
        ["==", ["get", "status"], "pass_through_only"],
        1.6,
        1.8
      ]
    }
  });

  // --- Stations: Frequency & Gaps lenses ---
  map.addLayer({
    id: "analytics-station-mode-rings",
    type: "circle",
    source: "analytics-stations",
    filter: COMMUTER_STATION_FILTER,
    layout: { visibility: "none" },
    paint: {
      "circle-radius": ["+", STATION_FREQ_RADIUS, 3.6],
      "circle-color": "transparent",
      "circle-stroke-color": "#112458",
      "circle-stroke-width": 1.6,
      "circle-stroke-opacity": 0.72
    }
  });

  map.addLayer({
    id: "analytics-stations",
    type: "circle",
    source: "analytics-stations",
    layout: { visibility: "none" },
    paint: {
      "circle-radius": STATION_FREQ_RADIUS,
      "circle-color": STATION_FREQ_COLOR,
      "circle-stroke-color": [
        "case",
        ["==", ["get", "status"], "pass_through_only"],
        "#50616d",
        "#ffffff"
      ],
      "circle-stroke-width": [
        "case",
        ["==", ["get", "status"], "pass_through_only"],
        2.0,
        1.6
      ]
    }
  });

  map.addLayer({
    id: "analytics-station-hover",
    type: "circle",
    source: "analytics-stations",
    filter: ["==", ["get", "station_id"], ""],
    layout: { visibility: "none" },
    paint: {
      "circle-radius": 11,
      "circle-color": "transparent",
      "circle-stroke-color": "#172731",
      "circle-stroke-width": 2,
      "circle-stroke-opacity": 0.65
    }
  });

  // --- Shared selection highlight across all lenses ---
  map.addLayer({
    id: "rail-station-selection",
    type: "circle",
    source: "rail-stations",
    filter: ["==", ["get", "stop_id"], ""],
    paint: {
      "circle-radius": 9.5,
      "circle-color": "transparent",
      "circle-stroke-color": "#12638c",
      "circle-stroke-width": 3
    }
  });

  map.addLayer({
    id: "rail-station-targets",
    type: "circle",
    source: "rail-stations",
    paint: { "circle-radius": 12, "circle-opacity": 0 }
  });

  map.addLayer({
    id: "analytics-station-targets",
    type: "circle",
    source: "analytics-stations",
    layout: { visibility: "none" },
    paint: { "circle-radius": 13, "circle-opacity": 0 }
  });

  applyThemeMapColors(map, theme);
}

export function applyLensStyling(map: Map, lens: MapLens, comparing = false, theme: ThemeMode = "light") {
  const dark = theme === "dark";
  const showLines = lens === "lines";
  for (const id of LINE_LAYER_IDS) {
    if (map.getLayer(id)) {
      map.setLayoutProperty(id, "visibility", showLines ? "visible" : "none");
    }
  }
  for (const id of ANALYTICS_LAYER_IDS) {
    if (map.getLayer(id)) {
      map.setLayoutProperty(id, "visibility", showLines ? "none" : "visible");
    }
  }

  applyThemeMapColors(map, theme);
  if (showLines) return;

  if (lens === "frequency" && comparing) {
    map.setPaintProperty("analytics-segments", "line-color", dark ? COMPARE_COLOR_DARK : COMPARE_COLOR);
    map.setPaintProperty("analytics-segments", "line-width", SEGMENT_COMPARE_WIDTH);
    map.setPaintProperty("analytics-segments-dashed", "line-color", dark ? "#e05252" : "#a62626");
    map.setPaintProperty("analytics-segment-casing", "line-width", ["+", SEGMENT_COMPARE_WIDTH, 2.4]);
    map.setPaintProperty("analytics-stations", "circle-color", dark ? COMPARE_COLOR_DARK : COMPARE_COLOR);
    map.setPaintProperty("analytics-stations", "circle-radius", STATION_COMPARE_RADIUS);
    map.setPaintProperty("analytics-station-mode-rings", "circle-radius", ["+", STATION_COMPARE_RADIUS, 3.6]);
  } else if (lens === "frequency") {
    map.setPaintProperty("analytics-segments", "line-color", dark ? SEGMENT_FREQ_COLOR_DARK : SEGMENT_FREQ_COLOR);
    map.setPaintProperty("analytics-segments", "line-width", SEGMENT_FREQ_WIDTH);
    map.setPaintProperty("analytics-segments-dashed", "line-color", dark ? "#6c7f90" : "#9aa8b2");
    map.setPaintProperty("analytics-segment-casing", "line-width", ["+", SEGMENT_FREQ_WIDTH, 2.4]);
    map.setPaintProperty("analytics-stations", "circle-color", dark ? STATION_FREQ_COLOR_DARK : STATION_FREQ_COLOR);
    map.setPaintProperty("analytics-stations", "circle-radius", STATION_FREQ_RADIUS);
    map.setPaintProperty("analytics-station-mode-rings", "circle-radius", ["+", STATION_FREQ_RADIUS, 3.6]);
  } else {
    map.setPaintProperty("analytics-segments", "line-color", dark ? GAP_COLOR_DARK : GAP_COLOR);
    map.setPaintProperty("analytics-segments", "line-width", SEGMENT_GAP_WIDTH);
    map.setPaintProperty("analytics-segments-dashed", "line-color", dark ? "#6c7f90" : "#9aa8b2");
    map.setPaintProperty("analytics-segment-casing", "line-width", ["+", SEGMENT_GAP_WIDTH, 2.4]);
    map.setPaintProperty("analytics-stations", "circle-color", dark ? STATION_GAP_COLOR_DARK : STATION_GAP_COLOR);
    map.setPaintProperty("analytics-stations", "circle-radius", STATION_GAP_RADIUS);
    map.setPaintProperty("analytics-station-mode-rings", "circle-radius", ["+", STATION_GAP_RADIUS, 3.6]);
  }
}

export function updateAnalyticsSources(
  map: Map,
  segments: AnalyticsSegmentCollection,
  stations: AnalyticsStationCollection
) {
  const segSource = map.getSource("analytics-segments") as GeoJSONSource | undefined;
  const stnSource = map.getSource("analytics-stations") as GeoJSONSource | undefined;
  segSource?.setData(segments);
  stnSource?.setData(stations);
}

const TRAIN_ICON_ID = "headway-train-arrow";

function ensureTrainIcon(map: Map) {
  if (map.hasImage(TRAIN_ICON_ID)) return;
  const size = 28;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  // Crisp SDF-compatible upward-pointing chevron/capsule so MapLibre colors it
  // by exact DART line color and rotates it cleanly to each train's bearing.
  ctx.clearRect(0, 0, size, size);
  ctx.beginPath();
  ctx.moveTo(14, 3);
  ctx.lineTo(24, 21);
  ctx.lineTo(14, 17);
  ctx.lineTo(4, 21);
  ctx.closePath();
  ctx.fillStyle = "#ffffff";
  ctx.fill();

  const imgData = ctx.getImageData(0, 0, size, size);
  map.addImage(TRAIN_ICON_ID, imgData, { sdf: true, pixelRatio: 2 });
}

export function addPlaybackLayer(map: Map, theme: ThemeMode = "light") {
  if (map.getSource("playback-trains")) return;
  ensureTrainIcon(map);
  const dark = theme === "dark";

  map.addSource("playback-trains", {
    type: "geojson",
    data: { type: "FeatureCollection", features: [] }
  });

  // Soft outer rim makes trains stand out sharply against colored rail lines and white stations.
  map.addLayer({
    id: "playback-train-halo",
    type: "circle",
    source: "playback-trains",
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 6.2, 11, 7.6, 14, 9.6],
      "circle-color": dark ? "#0b1420" : "#ffffff",
      "circle-stroke-color": dark ? "#dce7f2" : "#172731",
      "circle-stroke-width": 1.1,
      "circle-stroke-opacity": dark ? 0.62 : 0.48
    }
  });

  if (map.hasImage(TRAIN_ICON_ID)) {
    map.addLayer({
      id: "playback-train-icons",
      type: "symbol",
      source: "playback-trains",
      layout: {
        "icon-image": TRAIN_ICON_ID,
        "icon-size": ["interpolate", ["linear"], ["zoom"], 8, 0.72, 11, 0.88, 14, 1.12],
        "icon-rotate": ["get", "bearing"],
        "icon-rotation-alignment": "map",
        "icon-allow-overlap": true,
        "icon-ignore-placement": true
      },
      paint: {
        "icon-color": ["get", "color"]
      }
    });
  } else {
    map.addLayer({
      id: "playback-train-icons",
      type: "circle",
      source: "playback-trains",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 4.2, 14, 6.6],
        "circle-color": ["get", "color"]
      }
    });
  }

  map.addLayer({
    id: "playback-train-targets",
    type: "circle",
    source: "playback-trains",
    paint: {
      "circle-radius": 12,
      "circle-opacity": 0
    }
  });
}

export function updatePlaybackTrains(map: Map, collection: FeatureCollection<Point>) {
  const source = map.getSource("playback-trains") as GeoJSONSource | undefined;
  source?.setData(collection);
}
