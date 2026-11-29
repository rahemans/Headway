import { useEffect, useMemo, useRef, useState } from "react";
import type { FeatureCollection } from "geojson";
import { Map as LibreMap, NavigationControl, Popup, setWorkerUrl } from "maplibre-gl";
import {
  addRailLayers, LIBERTY_STYLE, lines, networkBounds, networkView, stationLines
} from "./railMap";
import type { LineId, Station, StationCollection } from "./railMap";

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
  const popupRef = useRef<Popup | null>(null);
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

  useEffect(() => {
    const breakpoint = matchMedia(mobileLayout);
    const onLayoutChange = () => setSidebarOpen(!breakpoint.matches);
    breakpoint.addEventListener("change", onLayoutChange);
    return () => breakpoint.removeEventListener("change", onLayoutChange);
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    const options = { signal: abort.signal };

    async function loadRailData() {
      try {
        const [routesResponse, stationsResponse] = await Promise.all([
          fetch(`${assetBase}rail_main_services.geojson`, options),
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
      popupRef.current = null;
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !styleReady || !railData || map.getSource("rail-routes")) return;

    try {
      addRailLayers(map, railData.routes, railData.stations);
    } catch {
      setMapError("The rail layers could not be added to the map.");
      return;
    }
    setLayersReady(true);

    const stationById = new Map(railData.stations.features.map((station) =>
      [station.properties.stop_id, station]
    ));

    map.on("click", "rail-station-targets", (event) => {
      let station: Station | undefined;
      let nearestDistance = Infinity;
      for (const feature of event.features ?? []) {
        const candidate = stationById.get(feature.properties.stop_id);
        if (!candidate) continue;
        const point = map.project(candidate.geometry.coordinates as [number, number]);
        const distance = point.dist(event.point);
        if (distance < nearestDistance) {
          station = candidate;
          nearestDistance = distance;
        }
      }
      if (!station) return;

      popupRef.current?.remove();
      const label = document.createElement("div");
      label.className = "map-popup";
      const name = document.createElement("strong");
      name.textContent = station.properties.name;
      const services = document.createElement("span");
      services.textContent = stationLines(station.properties.lines).map((line) => line.label).join(", ");
      label.append(name, services);
      popupRef.current = new Popup({ offset: 14 })
        .setLngLat(station.geometry.coordinates as [number, number])
        .setDOMContent(label)
        .addTo(map);
      setActiveStation(station);
    });

    map.on("mouseenter", "rail-station-targets", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "rail-station-targets", () => { map.getCanvas().style.cursor = ""; });
  }, [railData, styleReady]);

  const filteredStations = useMemo(() => railData?.stations.features.filter((station) =>
    station.geometry?.type === "Point" &&
    stationLines(station.properties.lines).some((line) => selected.includes(line.id))
  ) ?? [], [railData, selected]);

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
      popupRef.current?.remove();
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
    popupRef.current?.remove();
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
    popupRef.current?.remove();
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
            <h1>Transit Reliability Lab</h1>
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
                        <span className="station-name">{station.properties.name}</span>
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
          <footer className="sidebar-footer">Source: scheduled GTFS data</footer>
        </aside>

        <section className="map-panel" aria-label="Dallas–Fort Worth rail map">
          <div className="map-container" ref={hostRef} />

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

          {(mapError || dataError) && (
            <div className="map-error" role="status">
              {mapError && <p>{mapError}</p>}
              {dataError && <p>{dataError}</p>}
            </div>
          )}

          {activeStation && (
            <section className="station-detail" aria-labelledby="selected-station">
              <div className="detail-heading">
                <h2 id="selected-station">{activeStation.properties.name}</h2>
                <button className="icon-button" type="button" onClick={dismissStation}
                  aria-label="Dismiss station details">
                  <Icon name="close" />
                </button>
              </div>
              <ServiceLabels station={activeStation} />
            </section>
          )}
        </section>
      </main>
    </div>
  );
}
