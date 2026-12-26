<h1 align="center">Headway</h1>

<p align="center">An interactive look at the Dallas–Fort Worth (DART) rail network — its lines, frequency, service gaps, and daily rhythm.</p>

<p align="center">
  <a href="https://github.com/rahemans/Headway">Source code</a>
</p>

![Headway overview showing all six DART rail lines across Dallas–Fort Worth with the Network index sidebar open](docs/screenshots/headway-overview.png)

## Explore the network

Pan across 83 mapped stations and all six DART rail lines — Red, Blue, Green, Orange, Silver, and Trinity Railway Express (TRE). Search stations, filter lines, switch between light and dark themes, or step back from the standard **Lines** view into two analytical lenses.

**Frequency** maps scheduled trips per hour along each corridor and typical wait times at each station, with filters for Weekday, Saturday, Sunday, custom dates, and time of day. Toggle **vs. Weekday** on weekends to see where scheduled service drops, stays steady, or stops.

![Headway Frequency lens showing AM Peak scheduled corridor frequency and station typical wait times](docs/screenshots/headway-frequency.png)

**Gaps** highlights irregular holes relative to each corridor’s normal rhythm, so steady hourly commuter rail stays calm while uneven stretches stand out.

![Headway Gaps lens highlighting AM Peak schedule gap severity across the DART rail network](docs/screenshots/headway-gaps.png)

## Watch the network move

Play, pause, scrub, jump between service periods, and speed up time (`1×` to `10×`) to watch a full day of scheduled trains move across DFW along their GTFS route shapes.

![Animated recording of scheduled trains moving across the DART rail network during 24-hour playback](docs/screenshots/headway-playback.gif)

## Explore individual stations

Click any station for upcoming scheduled departures (refreshed every 30 seconds), or open **Service profile** to compare directions, inspect individual departures on the timeline, and review median wait times, trips per hour, maximum gaps, and peak vs. off-peak patterns.

![Akard Station Service profile panel showing scheduled AM Peak departure rhythm and headway metrics alongside downtown Dallas rail lines](docs/screenshots/headway-station.png)

## Why I built it

Apps like Google Maps are great for telling you when the next train leaves, but they don't show how a transit network actually behaves as a system. I wanted to step back and see where DART runs frequently, where service thins out on weekends or off-peak hours, and how the whole rail network moves over the course of a day. That idea became Headway.

## Built with

**React** · **TypeScript** · **Vite** · **Tailwind CSS** · **MapLibre GL JS** · **OpenFreeMap** · **Python** · **FastAPI** · **pandas** · **Pydantic** · **httpx**

Headway reads DART’s published static GTFS schedule feed, downloads and validates it automatically when missing, and serves compressed JSON and GeoJSON from the FastAPI backend to the interactive map.

## Run locally

Prerequisites: **Git**, **Python 3.11+**, and **Node.js 20.19+ or 22.12+**.

```powershell
git clone https://github.com/rahemans/Headway.git
cd Headway

# Set up and start the backend
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

In a second PowerShell terminal from the repository root:

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

*(If PowerShell blocks `npm.ps1`, use `npm.cmd` instead.)*

Open `http://localhost:5173` for the app, `http://127.0.0.1:8000/docs` for interactive API docs, and `http://127.0.0.1:8000/gtfs/status` to inspect the active feed status. To point the frontend at a different API URL, copy `frontend\.env.example` to `frontend\.env.local` and set `VITE_API_BASE_URL`.

You don't need to download `dart_gtfs.zip` manually. On startup, if no valid local feed is present, the backend fetches DART's latest static GTFS archive, validates it, and replaces it safely. By default it checks for updates every 30 days (`HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS=2592000`) and retries failed checks after 1 hour (`HEADWAY_GTFS_RETRY_INTERVAL_SECONDS=3600`). You can also override `HEADWAY_GTFS_URL` or `HEADWAY_GTFS_DIR`, disable automatic checks with `HEADWAY_DISABLE_AUTO_UPDATE=1`, or refresh manually:

```powershell
python backend\gtfs_updater.py
```

## A note on the data

Everything in Headway comes from **static GTFS schedule data** published by DART. It does **not** include live vehicle positions, actual arrival times, delays, or real-time reliability measurements. Playback trains follow raw GTFS route shapes (rather than offset parallel lanes) to represent scheduled trips over time.

Coverage is derived dynamically from the installed GTFS feed rather than hardcoded dates. The feed verified for this README covers `2026-12-21` through `2027-01-31`. Selecting a date outside the active feed’s coverage clears analytical overlays and playback rather than showing zero service, and newly covered dates unlock automatically after a feed update.

## Testing

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend -v
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend audit
```

Backend tests run offline using mocked GTFS archives and HTTP responses.

## License

No open-source license has been declared for this repository. All rights are reserved by the repository owner unless a license file is added.

---

<sub>Independent project built with public DART GTFS schedule data. Not affiliated with or endorsed by Dallas Area Rapid Transit.</sub>
