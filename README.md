
<p align="center">
  <img src="frontend/public/brand/headway-symbol.svg" alt="Headway logo" width="84" height="84" />
</p>

<h1 align="center">HEADWAY</h1>

<p align="center">An interactive observatory for exploring DART's rail network, service frequency, gaps, and daily patterns across Dallas–Fort Worth.</p>

<p align="center">
  <a href="#run-locally">Run locally</a>
  · <a href="#a-note-on-the-data">Data notes</a>
  · <a href="#testing">Testing</a>
</p>

![Headway overview showing all six DART rail lines across Dallas–Fort Worth with the Network index sidebar open](docs/screenshots/headway-overview.png)

## Explore the network

Pan across 83 mapped stations and all six DART rail lines, including Red, Blue, Green, Orange, Silver, and Trinity Railway Express (TRE). You can search stations, filter individual lines, switch between light and dark themes, or step back from the default **Lines** map into two analytical views.

**Frequency** maps scheduled trips per hour along each corridor and typical wait times at each station across weekdays, weekends, custom dates, and times of day. Toggle **vs. Weekday** on Saturday or Sunday to see where scheduled service drops, holds steady, or stops.

![Headway Frequency lens showing AM Peak scheduled corridor frequency and station typical wait times](docs/screenshots/headway-frequency.png)

**Gaps** highlights irregular holes relative to each corridor's normal rhythm. Steady hourly commuter rail stays calm while uneven stretches stand out.

![Headway Gaps lens highlighting AM Peak schedule gap severity across the DART rail network](docs/screenshots/headway-gaps.png)

## Watch the network move

Play, pause, scrub, jump between service periods, and speed up time from `1×` to `10×` to watch a full day of scheduled trains move across DFW along their GTFS route shapes.

![Animated recording of scheduled trains moving across the DART rail network during 24-hour playback](docs/screenshots/headway-playback.gif)

## Explore individual stations

Click any station to check upcoming scheduled departures. The departure display refreshes every 30 seconds using the installed schedule. Open **Service profile** to compare directions, inspect individual departures on the timeline, and review median wait times, trips per hour, maximum gaps, and peak versus off-peak patterns.

![Akard Station Service profile panel showing scheduled AM Peak departure rhythm and headway metrics alongside downtown Dallas rail lines](docs/screenshots/headway-station.png)

## Why I built it

Apps like Google Maps are great for telling you when the next train leaves, but they don't show how a transit network actually behaves as a system. I wanted to step back and see where DART runs frequently, where service thins out on weekends or off-peak hours, and how the whole rail network moves over the course of a day. That idea became Headway.

## Built with

**React** · **TypeScript** · **Vite** · **Tailwind CSS** · **MapLibre GL JS** · **OpenFreeMap** · **Python** · **FastAPI** · **pandas** · **Pydantic** · **httpx**

Headway reads DART's published static GTFS schedule feed, downloads and validates it automatically when missing, and serves compressed JSON and GeoJSON from the FastAPI backend to the map.

## Run locally

Headway runs as two small services on your computer. A Python backend reads the DART schedule, and a React frontend displays the map.

### What you'll need

- **Git** to download the project files.
- **Python 3.11 or newer** to run the backend API and read schedule data.
- **Node.js 20.19+ or 22.12+** (which includes `npm`) to run the frontend map.
- An internet connection the first time you start the backend so it can download DART's schedule automatically, plus map tiles from OpenFreeMap.

### 1. Download the project

Open a terminal and clone the repository.

```bash
git clone https://github.com/rahemans/Headway.git
cd Headway
```

### 2. Start the backend (Terminal 1)

Follow the steps for your operating system to create a Python virtual environment, install dependencies, and start the API.

#### Windows (PowerShell)

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

#### macOS

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

#### Linux

```bash
python3 -m venv backend/.venv
source backend/.venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m uvicorn api:app --app-dir backend --reload --reload-dir backend
```

You don't need to download `dart_gtfs.zip` yourself. If no valid local copy exists, the backend fetches the latest DART schedule automatically on startup and saves it locally outside of Git. Keep this terminal window open.

### 3. Start the frontend (Terminal 2)

Open a **second terminal window**. Make sure it is in the Headway repository root, then run these commands.

#### Windows (PowerShell)

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

If PowerShell blocks `npm.ps1`, run `npm.cmd` in place of `npm`.

#### macOS and Linux

```bash
npm --prefix frontend ci
npm --prefix frontend run dev
```

Keep this terminal window open too.

### 4. Open Headway

Once both terminals are running, open **http://localhost:5173** in your browser to use the map.

If you want to browse the interactive API docs, they are available at `http://127.0.0.1:8000/docs`.

<details>
<summary>Advanced GTFS configuration</summary>

By default, Headway downloads DART's static GTFS feed from `https://www.dart.org/transitdata/latest/google_transit.zip` into the repository root as `dart_gtfs.zip`, along with a local `gtfs_metadata.json` file. Both files are ignored by Git.

To save bandwidth, the backend checks for an updated schedule every 30 days. If a download or validation check fails, it keeps the previous working schedule intact and retries after 1 hour. Once a retry succeeds or confirms the file hasn't changed, it goes back to the 30-day cycle. You can inspect the current feed status at `http://127.0.0.1:8000/gtfs/status`.

You can customize this behavior with environment variables.

| Variable | Default | Purpose |
| --- | --- | --- |
| `HEADWAY_GTFS_URL` | `https://www.dart.org/transitdata/latest/google_transit.zip` | Source URL for the static GTFS ZIP feed |
| `HEADWAY_GTFS_DIR` | Repository root | Folder used to store `dart_gtfs.zip` and `gtfs_metadata.json` |
| `HEADWAY_GTFS_UPDATE_INTERVAL_SECONDS` | `2592000` (30 days) | Seconds between scheduled update checks (`0` disables polling) |
| `HEADWAY_GTFS_RETRY_INTERVAL_SECONDS` | `3600` (1 hour) | Seconds to wait before retrying after a failed check |
| `HEADWAY_DISABLE_AUTO_UPDATE` | Unset | Set to `1` to skip startup downloads and background checks |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000` | Backend URL used by the frontend (set in `frontend/.env.local`) |

To trigger a manual refresh with the virtual environment activated, run one of these commands from the repository root.

Windows (PowerShell)

```powershell
python backend\gtfs_updater.py
```

macOS and Linux

```bash
python backend/gtfs_updater.py
```

Add `--force` to download and validate even when the local file matches the remote hash.

</details>

## A note on the data

Everything in Headway comes from **static GTFS schedule data** published by DART. It shows **scheduled service**, not live train positions, actual arrival times, delays, or real-time reliability. Playback trains follow raw GTFS route shapes rather than offset parallel lanes to illustrate scheduled trips across the day.

Coverage dates are read directly from whichever GTFS feed is installed rather than hardcoded. The feed checked when this README was last updated covers `2026-12-21` through `2027-01-31`. Selecting a date outside the active feed clears analytical overlays and playback instead of displaying zero service. Newly covered dates unlock automatically after a feed update.

## Testing

The backend test suite runs completely offline using mocked GTFS archives and HTTP responses.

Windows (PowerShell)

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend -v
```

macOS and Linux

```bash
./backend/.venv/bin/python -m unittest discover -s backend -v
```

For the frontend, run the type check, production build, and dependency audit from the repository root.

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend audit
```

## License

No open-source license has been declared for this repository. All rights are reserved by the repository owner unless a license file is added.

---

<sub>Independent project built with public DART GTFS schedule data. Not affiliated with or endorsed by Dallas Area Rapid Transit.</sub>
