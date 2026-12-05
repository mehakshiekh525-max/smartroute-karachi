# System architecture

SmartRoute Karachi keeps its existing Flask application and browser frontend.
The routing graph is built from OSM source data and loaded as an in-memory
directed graph when the Python backend starts.

## Components

1. **Browser UI** — `frontend/templates/index.html` declares the existing
   views and controls. `frontend/static/styles.css` retains the application
   theme and layouts. `frontend/static/app.js` fetches the API, renders the
   MapLibre basemap and OSM overlays, and manages routes, closures, and trace
   playback.
2. **Flask application** — `app.py` serves the UI, validates API requests,
   calls the graph package, and stores the closed-road set in process memory.
3. **Graph and search package** — `backend/smartroute/road_network.py` loads
   `data/processed/road_network.json` and provides the five search algorithms,
   trace generation, route alternatives, and API serialization.
4. **OSM build pipeline** — `scripts/build_karachi_network.py` downloads and
   caches the regional PBF, parses it with PyOsmium, snaps landmarks, selects
   directed road corridors, and exports GraphML, JSON, GeoJSON, and quality
   reports.

## Request flow

- On load, the browser requests `/api/network` and `/api/algorithms`, then
  populates selectors and renders geographic road features.
- Route requests go to `/api/route`. Flask runs the selected search and
  alternative-route helper, then returns road IDs, node paths, metrics, and
  trace events.
- Closure changes go to `/api/closures`. All route searches exclude closed
  physical road IDs and thus their represented directed arcs.
- Comparisons go to `/api/compare`, which runs all selectable algorithms
  against the same endpoints and closures.
- `/api/health` reports service and graph counts.

## Data and persistence

Build the OSM data with `python scripts/build_karachi_network.py` before
starting Flask. The regional PBF and clipped source graph are cached under
`data/raw/`; runtime and report outputs are under `data/processed/`. Closures
are process-local and reset on restart.

## Scope boundary

OSM road geometry and classification are source data. Estimated speeds, time,
and costs are assumptions; the application does not use live traffic. The
corridor graph is not a complete navigation network.
