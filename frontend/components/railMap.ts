import type { Feature, FeatureCollection, Point } from "geojson";
import type { FitBoundsOptions, LngLatBoundsLike, Map } from "maplibre-gl";

export const LIBERTY_STYLE = "https://tiles.openfreemap.org/styles/liberty";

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

interface StationProperties {
  stop_id: string;
  name: string;
  lines?: string[] | string;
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

export function addRailLayers(map: Map, routes: FeatureCollection, stations: StationCollection) {
  map.addSource("rail-routes", { type: "geojson", data: routes });
  map.addSource("rail-stations", { type: "geojson", data: stations });

  map.addLayer({
    id: "rail-casing",
    type: "line",
    source: "rail-routes",
    layout: { "line-join": "round", "line-cap": "round" },
    paint: {
      "line-color": ["match", ["get", "line"], "SILVER", "#626970", "#ffffff"],
      "line-width": ["interpolate", ["linear"], ["zoom"], 8, 4.8, 12, 6, 16, 8.5]
    }
  });

  map.addLayer({
    id: "rail-routes",
    type: "line",
    source: "rail-routes",
    layout: { "line-join": "round", "line-cap": "round" },
    paint: {
      "line-color": ["get", "color"],
      "line-width": ["interpolate", ["linear"], ["zoom"], 8, 2.7, 12, 3.8, 16, 5.8]
    }
  });

  map.addLayer({
    id: "rail-stations",
    type: "circle",
    source: "rail-stations",
    paint: {
      "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 3.9, 13, 6],
      "circle-color": "#ffffff",
      "circle-stroke-color": "#243643",
      "circle-stroke-width": 1.5
    }
  });

  map.addLayer({
    id: "rail-station-selection",
    type: "circle",
    source: "rail-stations",
    filter: ["==", ["get", "stop_id"], ""],
    paint: {
      "circle-radius": 8,
      "circle-color": "#223c50",
      "circle-stroke-color": "#ffffff",
      "circle-stroke-width": 2
    }
  });

  map.addLayer({
    id: "rail-station-targets",
    type: "circle",
    source: "rail-stations",
    paint: { "circle-radius": 12, "circle-opacity": 0 }
  });
}
