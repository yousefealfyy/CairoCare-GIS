# CairoCare GIS

**Smart Emergency Response & Healthcare Accessibility GIS for Greater Cairo**
IS 467 Geographical Information Systems · Course Project · Fall 2026 · MUST

A dynamic web GIS where citizens and dispatchers report emergencies on a live map. The system
finds the nearest ambulance or civil-defense station and a suitable hospital (free beds and the
right specialty), and draws the driving route. Planners can measure healthcare accessibility
(service-area coverage, Thiessen zones, beds per capita), detect incident hot spots (Getis-Ord Gi*)
and get optimal sites for new hospitals (Maximal Covering Location Problem).

![Live map](docs/screenshots/01_map_overview.png)

---

## 1. Run it in VS Code (Windows)

1. Install **Python 3.10 or newer** from https://www.python.org/downloads/ (tick *"Add python.exe to PATH"*).
2. Extract the RAR and open the `CairoCare-GIS` folder in VS Code (**File → Open Folder…**).
   Accept the recommended extensions (Python, Python Debugger).
3. Open the terminal (**Ctrl + `**) and run:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe run.py
```

4. Open **http://127.0.0.1:5000** in your browser.

Other ways to start it:

* **F5** in VS Code → choose *"CairoCare GIS: run web server"* (configured in `.vscode/launch.json`).
* **Terminal → Run Task…** → *"1. Setup"* once, then *"2. Run CairoCare GIS server"*.
* Double-click **`run_windows.bat`** (creates the virtual environment on first run and opens the browser).

The SQLite database (`instance/cairocare.db`) is created and seeded automatically on first run.
To start again from a clean database: `python run.py --reset`.

macOS / Linux: use `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`, `.venv/bin/python run.py`.

> An internet connection is needed only for the basemap tiles and for road routing (OSRM).
> All JavaScript libraries are bundled in `app/static/vendor`, so the app itself works offline;
> without internet the map shows the GIS layers on a blank background and routes fall back to
> straight-line estimates.

## 2. Run the tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```

67 automated tests (unit tests of the GIS engine and integration and validation tests of the REST API) all pass.

## 3. Features

| Page | What you can do |
|---|---|
| **Live Map** `/` | Basemaps (Esri light grey, OSM, satellite); layers for districts, hospitals (clustered), ambulance points, civil-defense stations, incidents (pulsing when active), heat map, buffers, Thiessen zones, hot spots and suggested sites; legend, scale, coordinates and search |
| ↳ Report tab | Pick a point on the map (or GPS) → report the incident → automatic dispatch recommendation |
| ↳ Nearest tab | k-nearest hospitals / ambulance / fire stations, filtered by specialty and free beds; road route and ETA (OSRM) |
| ↳ Analysis tab | Thematic maps (density, beds per 10k, incidents, coverage); service-area coverage for any radius; optimal new hospital sites (MCLP); Thiessen service zones; Gi* hot spots; heat map; GeoJSON and CSV export |
| ↳ Incidents tab | Live incident feed (refreshes every 10 s) with dispatch and resolve actions |
| **Dashboard** `/dashboard` | KPIs and 6 Chart.js charts, auto-refreshing every 15 s |
| **Facilities** `/facilities` | Update beds and status, add facilities with a mini-map picker |
| **About** `/about` | Problem, objectives, techniques, team |

## 4. Technology

Python 3 · Flask · SQLite · Jinja2 · GeoJSON · Leaflet 1.9 · Leaflet.markercluster · Leaflet.heat ·
Chart.js 4 · OSRM routing API · Esri / OpenStreetMap tiles · HTML5 Geolocation · pytest.

The GIS algorithms (haversine, projection, point-in-polygon, convex hull, buffers, Sutherland-Hodgman clipping,
Voronoi or Thiessen polygons, grid spatial index, dasymetric population surface, coverage analysis,
greedy MCLP and Getis-Ord Gi*) are implemented in pure Python in `app/spatial.py`, so no GDAL or PostGIS is needed.

## 5. Project structure

```
CairoCare-GIS/
├─ run.py                 entry point (python run.py [--reset] [--port 5000])
├─ run_windows.bat        one-click launcher
├─ requirements.txt
├─ app/
│  ├─ __init__.py         Flask application factory
│  ├─ spatial.py          GIS / computational-geometry engine
│  ├─ gis.py              spatial context (projection, boundary, Thiessen districts, population grid)
│  ├─ services.py         dispatch decision rules
│  ├─ db.py               SQLite schema, connections, seed data
│  ├─ api.py              REST API (JSON / GeoJSON), 21 endpoints
│  ├─ pages.py            HTML pages
│  ├─ data/               districts.json, facilities.json (seed data)
│  ├─ templates/          Jinja2 templates
│  └─ static/             css, js, img, vendor libraries
├─ tests/                 pytest suite (test_spatial.py, test_api.py)
├─ docs/                  report, presentation, diagrams, screenshots
└─ .vscode/               launch, tasks, settings, recommended extensions
```

## 6. REST API (selection)

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/facilities?type=hospital` | facilities as GeoJSON |
| POST / PATCH | `/api/facilities[/<id>]` | add / update a facility |
| GET | `/api/districts` | Thiessen district zones with statistics |
| GET / POST | `/api/incidents` | list (filters: status, type, days, since_id) / report |
| PATCH | `/api/incidents/<id>` | dispatch / resolve |
| GET | `/api/nearest?lat=&lon=&type=&k=&specialty=&min_beds=` | k-nearest facilities |
| GET | `/api/analysis/coverage?radius=5` | population within radius per district |
| GET | `/api/analysis/site-suggestions?radius=5&n=3` | MCLP optimal sites |
| GET | `/api/analysis/service-zones` | Thiessen zones of hospitals |
| GET | `/api/analysis/hotspots?cell_km=1.5` | Getis-Ord Gi* grid |
| GET | `/api/stats?days=30` | dashboard indicators |
| GET | `/api/export/<layer>.geojson`, `/api/export/incidents.csv` | data export |

## 7. Data disclaimer

Hospital names are real Greater Cairo hospitals, but their coordinates are approximate. **All bed
numbers, availability figures, populations and incidents are simulated for academic demonstration**
and must not be used for real emergency decisions. In a real emergency in Egypt call 123 (ambulance),
180 (fire) or 122 (police).

## 8. Team

| Name | ID |
|---|---|
| Omar Ashraf | 200036952 |
| Menna Mohamed Radad | 200044471 |
| Yousef Saeed | 200048004 |

Supervised by Dr. Yasser ALHABIBI and T.A/ Mayar Adel.
