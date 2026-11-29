# Headway

A browser-based explorer for scheduled Dallas–Fort Worth rail routes and stations. The frontend uses React, TypeScript, Vite, Tailwind CSS v4, and MapLibre GL JS.

## Run locally

Use Node.js 22.12+ (Node.js 20.19 or later in the 20.x series also works). From this directory:

```sh
npm ci
npm run dev
```

Open the URL printed by Vite. The GeoJSON and MapLibre worker files are already in `public/`.

### Scheduled departures

Start the [FastAPI backend](../backend/README.md) from the repository root. The station panel uses `http://127.0.0.1:8000` by default. To change the address, copy `.env.example` to `.env.local` and set `VITE_API_BASE_URL` to the API base URL, then restart Vite. Set the same variable before `npm run build` for your production API. When the API is on a different origin, FastAPI must allow the frontend origin through CORS. The existing local API allows Vite at `localhost:5173` and `127.0.0.1:5173`.

The panel requests scheduled departures when you select a station and refreshes every 30 seconds while it stays selected. Times use the America/Chicago timezone.

## Check and preview a production build

```sh
npm run typecheck
npm run build
npm run preview
```

Vite writes the static site to `dist/`. Serve that directory over HTTP with JavaScript MIME types for `.mjs` files. If hosting under a subpath, build with `npm run build -- --base=/your-subpath/`. The GeoJSON requests and worker registration use Vite's base URL.

## Map and interface

- `src/main.tsx` mounts React. `src/styles.css` imports Tailwind and defines the desktop and mobile layouts.
- `components/TransitExplorer.tsx` owns the map lifecycle, line filters, station search and selection, and camera controls. `components/railMap.ts` defines the default view, service labels, and MapLibre overlay styling.
- The explorer reads `public/rail_main_services.geojson` and `public/rail_stations.geojson`. Route geometry and station assignments come from these files. Changing the visual map layers does not require regenerating the data.
- The Liberty basemap loads from OpenFreeMap and requires an internet connection. Use the **3D** control to tilt the map, then zoom in to see buildings where the style has building height data. **Reset view** fits the full rail network to the current viewport and keeps the current filters.
- The MapLibre dependency is pinned to the version of the local files in `public/maplibre/`. When upgrading it, update those files from the matching MapLibre distribution too.

## Original Next.js frontend

A source snapshot is saved in `../archive/frontend-nextjs/`, with its original lockfile and public assets. To run it independently, enter that directory, run `npm ci`, and run `npm run dev`. For a rollback, copy the snapshot to a clean frontend directory and reinstall from its lockfile. Generated files and installed dependencies can be recreated.
