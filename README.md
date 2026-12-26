# Headway

Headway is an interactive transit observatory for exploring and understanding the **Dallas–Fort Worth (DART)** rail network. Built around a full-screen geographic map, it combines scheduled passenger departures with system-wide frequency, headway, gap, and playback analysis derived directly from DART’s published GTFS schedule feed.

> **Scheduled data only:** Headway uses static GTFS schedule feeds. It does **not** provide live vehicle tracking, actual arrival times, delays, or real-time reliability measurements.

---

## Features

- **Interactive DART rail map** built with MapLibre GL JS and OpenFreeMap basemaps across **83 mapped stations** and smooth, GTFS-aligned corridor geometry.
- **Six rail lines:** `RED`, `BLUE`, `GREEN`, `ORANGE`, `SILVER`, and `TRE` (Trinity Railway Express).
- **Three map lenses:**
  - **Lines** *(default)* — Geographic rail network with official line colors and station badges.
  - **Frequency** — Corridor and station service frequency based on backend `/network/frequency` calculations, with commuter rail ring distinction.
  - **Gaps** — Schedule gap severity calibrated relative to each corridor’s median headway so steady hourly rail stays calm while irregular service holes stand out.
- **Service date & time-window filters** — Switch between representative `Weekday`, `Saturday`, and `Sunday` profiles (or any date within feed coverage) and time windows (`AM Peak`, `Midday`, `PM Peak`, `Evening`, `Late Night`, `All Day`).
- **Weekday vs. weekend comparisons** — Toggle `vs. Weekday` in the Frequency lens to highlight unchanged, reduced, increased, and suspended weekend corridors with before-and-after hover metrics.
- **Scheduled 24-hour network playback** — Play, pause, reset, scrub, jump to service periods, and adjust playback speed (`1×`, `2×`, `5×`, `10×`) to watch scheduled trains interpolate along GTFS route shapes.
- **Station departures & service profiles** — Click any station for upcoming scheduled departures (refreshed every 30 seconds) or switch to **Service profile** for direction-separated metrics, a compact SVG departure timeline, peak vs. off-peak summaries, and per-line breakdowns.
- **Network exploration sidebar** — Search stations, filter by rail line, and inspect active GTFS station metadata from a responsive sliding panel (overlay drawer on mobile).
- **Light & dark themes** — Light mode is the default for first-time visitors; a header toggle switches immediately to an engineered dark theme and persists the user’s selection in `localStorage`.

---

## Screenshots

Screenshots have not been added to the repository yet. Once captured from your local build, place them under `docs/screenshots/` and link them here:

| View | Placeholder |
| --- | --- |
| Desktop — Lines & Explore (Light) | _Screenshot placeholder_ |
| Desktop — Frequency & Map Key (Dark) | _Screenshot placeholder_ |
| Desktop — Gaps Lens (Light) | _Screenshot placeholder_ |
| Desktop — 24-Hour Scheduled Playback | _Screenshot placeholder_ |
| Mobile — Layout & PlaybackBar | _Screenshot placeholder_ |

---

## Technology Stack

### Frontend (`frontend/`)
- **React** `^19.2.0` and **React DOM** `^19.2.0`
- **TypeScript** `^5.9.0`
- **Vite** `8.4.6`
- **Tailwind CSS** `^4.1.0` (`@tailwindcss/postcss`)
- **MapLibre GL JS** `6.16.0` (with bundled worker files in `frontend/public/maplibre/`)
- **OpenFreeMap** basemap styles (`liberty` for light mode, `dark` for dark mode)

### Backend (`backend/`)
- **Python** (3.11+ recommended; tested locally on Python 3.14)
- **FastAPI** `0.165.0`
- **Uvicorn** `0.55.0`
- **pandas** `3.1.1`
- **Pydantic** `2.14.4`
- **httpx** `0.29.0` (used for GTFS downloads and in-process API tests)

---

## Architecture

### Overview

- **Frontend (`frontend/`):** Single-page React application centered on `TransitExplorer.tsx`. MapLibre manages route/station layers, analytical choropleths, hover/pin inspection, and 60fps client-interpolated playback trains. Theme initialization runs via a small inline `<head>` script in `index.html` to prevent flash of wrong theme while defaulting new visitors to light mode.
- **Backend (`backend/`):** Read-only FastAPI service (`api.py`) serving compressed JSON and GeoJSON payloads with strict parameter validation, security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`), and localhost CORS defaults.
- **GTFS ingestion (`backend/gtfs_updater.py` + `backend/gtfs_loader.py`):** Downloads DART’s static ZIP feed automatically on first startup when missing, checks periodically in a daemon thread, validates archive integrity and rail schedule parseability in a temporary file, and atomically replaces `dart_gtfs.zip`. Every downstream `lru_cache` keys on the feed’s `(path, (st_dev, st_ino, st_size, st_mtime_ns))` signature, so updates invalidate caches safely on the next request without restarting Python.
- **Analytics & playback pipeline (`departures.py`, `headways.py`, `playback.py`, `service_calendar.py`, `stations.py`):** Separates light rail and commuter rail by GTFS `route_type`, preserves physical travel direction, handles overnight (`> 24:00`) trips and DST transitions using Dallas local noon minus 12 elapsed hours, and distinguishes `trips_per_hour`, `median_headway_minutes`, and `max_gap_minutes`.

### Directory Overview

```text
Headway/
├── backend/
│   ├── api.py                 # FastAPI app, endpoints, lifespan auto-updater, security headers
│   ├── departures.py          # Rail trip indexing and upcoming departure lookup
│   ├── gtfs_loader.py         # Version-fingerprinted ZIP reader and table cache
│   ├── gtfs_updater.py        # Automatic download, validation, metadata, and atomic replace
│   ├── headways.py            # Frequency, gap severity, and station profile analytics
│   ├── playback.py            # Prepared 24-hour scheduled trip & shape payloads
│   ├── service_calendar.py    # GTFS calendar/exception rules and coverage validation
│   ├── stations.py            # Public station catalog -> GTFS stop ID resolver
│   ├── requirements.txt       # Pinned Python dependencies
│   └── test_*.py              # Unit, API, analytics, playback, geometry, and updater tests
├── frontend/
│   ├── components/            # Map, masthead, HUD, legend, station panels, PlaybackBar, API client
│   ├── public/                # Rail GeoJSON, brand SVGs, MapLibre worker assets
│   ├── src/                   # React entrypoint and design-token stylesheet (styles.css)
│   ├── index.html             # Zero-FOUC light-default theme initializer
│   └── package.json           # Frontend dependencies and scripts
├── build_display_routes.py    # Script to rebuild rail_display.geojson from GTFS shapes
├── .gitignore                 # Excludes GTFS ZIPs, metadata, .env, .venv, and node_modules
└── README.md
```

---

## Installation and Local Development (Windows PowerShell)

### Prerequisites

- **Git**
- **Python 3.11+**
- **Node.js 20.19+ or 22.12+** (includes `npm`)
- Internet access for initial DART GTFS download and OpenFreeMap basemap tiles

### 1. Clone the repository

```powershell
git clone https://github.com/rahemans/Headway.git
cd Headway
```

### 2. Set up the Python virtual environment and backend dependencies

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

### 3. Install frontend dependencies

```powershell
npm --prefix frontend ci
```

*(On Windows with strict PowerShell script policies, use `npm.cmd` instead of `npm`.)*

### 4. Start the backend

From the repository root (with `backend\.venv` activated):

```powershell
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

If `dart_gtfs.zip` is not yet present locally, the backend will automatically download, validate, and store the latest DART static GTFS feed on startup before serving schedule requests.

### 5. Start the frontend

In a second PowerShell terminal from the repository root:

```powershell
npm --prefix frontend run dev
```

*(Optional)* To point the frontend at a different API base URL, copy `frontend\.env.example` to `frontend\.env.local` and update `VITE_API_BASE_URL`.

### 6. Open the application

- **Frontend:** `http://localhost:5173`
- **Backend API:** `http://127.0.0.1:8000`
- **Interactive API docs:** `http://127.0.0.1:8000/docs`
- **Health check:** `http://127.0.0.1:8000/health`
- **GTFS feed status:** `http://127.0.0.1:8000/gtfs/status`

---

## GTFS Data Management

### Automatic download & periodic updates

Headway uses DART’s official static GTFS feed (`http://www.dart.org/transitdata/latest/google_transit.zip`, which redirects to `https://www.dart.org/transitdata/latest/google_transit.zip`).

- **Initial startup:** If a valid `dart_gtfs.zip` already exists locally, Headway loads it immediately. If missing or invalid, it downloads and validates the latest feed automatically—a fresh clone requires no manual ZIP setup.
- **Periodic checks:** A background daemon thread checks for updates on a configurable interval (default: **30 days / `2592000` seconds**, aligned with DART’s typical monthly schedule cycle without assuming an exact publish date). If a recent successful check is already recorded in `gtfs_metadata.json`, restarts wait the remaining time instead of performing redundant checks.
- **Avoids wasted downloads:** Uses streaming `GET` *(never `HEAD`, as DART returns `404` on `HEAD`)* with `If-None-Match` (`ETag`) and `If-Modified-Since` (`Last-Modified`) headers when provided, and falls back to **SHA-256** content hashing when HTTP validators are absent.
- **Concurrency protection:** A non-blocking process lock prevents overlapping downloads.
- **Safe atomic replacement:** Downloads stream to a temporary file (100 MiB safety cap) in the same directory, verify ZIP CRC integrity, required files (`routes.txt`, `trips.txt`, `stops.txt`, `stop_times.txt`, and `calendar.txt` or `calendar_dates.txt`), rail route/trip parseability, and valid coverage dates before atomically replacing `dart_gtfs.zip`.
- **Failure handling:** If DART is unreachable, returns a non-200 response, or serves a corrupt/invalid archive, the previous working feed and its coverage metadata are preserved untouched, the error is recorded in `gtfs_metadata.json` (and surfaced safely via `GET /gtfs/status`), and the updater retries after `HEADWAY_GTFS_RETRY_INTERVAL_SECONDS` (default: **1 hour / `3600` seconds**) instead of waiting 30 days. Once a retry succeeds or confirms the feed is unchanged, it resumes the 30-day schedule.

### Dynamic service coverage

Headway never hardcodes expiration dates. It derives inclusive service coverage directly from the installed GTFS feed (`feed_info.txt` when supplied, otherwise inferred from `calendar.txt` and added `calendar_dates.txt` exceptions).

- **Within coverage, genuine zero service:** Returns HTTP `200` with empty departures / `has_service: false` / `status: "no_service"` (for example, a holiday removed via `calendar_dates.txt`).
- **Outside coverage:** Backend endpoints return HTTP `503` with `code: "gtfs_out_of_coverage"`, `coverage_start`, and `coverage_end`. The frontend clears analytical overlays, disables playback for that date, shows the active feed coverage range, and displays:
  > *"Schedule data unavailable for this date. Waiting for the next DART GTFS update."*
- **After a feed update:** Caches automatically refresh via the feed’s version fingerprint, `/meta` and `/gtfs/status` expose the new coverage range, and the frontend automatically unlocks newly covered dates on retry or when returning to the tab.

### Storage location

Downloaded GTFS files and updater metadata are excluded from Git via `.gitignore`:

- Active feed: `dart_gtfs.zip` (in the repository root by default, or inside `HEADWAY_GTFS_DIR`)
- Metadata record: `gtfs_metadata.json` (source URL, download/check timestamps, ETag, Last-Modified, SHA-256, coverage start/end dates, status, and last error)

### Configuration environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `HEADWAY_GTFS_URL` | `https://www.dart.org/transitdata/latest/google_transit.zip` | Source URL for DART’s static GTFS ZIP feed (`http` or `https` only). |
| `HEADWAY_GTFS_DIR` | Repository root | Directory where `dart_gtfs.zip` and `gtfs_metadata.json` are stored. |
| `HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS` | `2592000` (30 days) | Periodic update check interval in seconds (`0` disables background polling). |
| `HEADWAY_GTFS_RETRY_INTERVAL_SECONDS` | `3600` (1 hour) | Retry delay in seconds after a failed download or validation check. |
| `HEADWAY_DISABLE_AUTO_UPDATE` | *(unset)* | Set to `1` to skip startup download and background update checks. |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Backend API base URL consumed by the Vite frontend. |

### Manual refresh command

From the repository root with `backend\.venv` activated:

```powershell
# Check for updates using ETag / Last-Modified / SHA-256
python backend\gtfs_updater.py

# Force a full download and validation check
python backend\gtfs_updater.py --force
```

---

## Data Limitations

- **Scheduled GTFS only:** All departure times, headways, gap severities, weekday/weekend comparisons, and 24-hour playback positions represent **published schedules**, not live vehicle locations, actual delays, or historical reliability performance.
- **Feed coverage:** The verified local DART GTFS feed inspected during development covers **`2026-12-21` through `2027-01-31`** (inclusive). Requests outside the active feed’s coverage return HTTP `503` with code `gtfs_out_of_coverage`.
- **Playback geometry:** During scheduled playback, trains interpolate along raw GTFS route shapes (or stop-to-stop fallback polylines if a shape is unavailable) rather than the cartographically offset parallel lanes drawn in `rail_display.geojson`.
- **Known GTFS quirks:** DART’s current rail feed leaves dwell times at `0s` and includes occasional pull-out/non-revenue trips at certain stations.
- **Deployment note:** Default CORS origins are restricted to `http://localhost:5173` and `http://127.0.0.1:5173`. Public deployment should configure CORS, HTTPS/HSTS, Content Security Policy, rate limiting, and DDoS/WAF protection at the hosting/CDN layer.

---

## Testing

### Backend unit tests

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend -v
```

Includes offline tests for departures, calendar/DST handling, headway analytics, playback payloads, display-route geometry regression checks, API security headers/bounds, and mocked GTFS auto-updater scenarios (no live DART dependency).

### Frontend typecheck, build, and audit

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend audit
```

---

## License

No open-source license has been declared for this repository. All rights are reserved by the repository owner unless a license file is added.
