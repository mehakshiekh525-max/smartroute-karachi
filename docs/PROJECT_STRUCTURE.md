# Project structure

The project keeps its existing Flask entry point and browser frontend. OSM
source and generated network data live in `data/`, and the repeatable graph
builder lives in `scripts/`.

```text
airckstrx/
├── app.py
├── backend/
│   └── smartroute/
│       └── road_network.py
├── data/
│   ├── karachi_locations.json
│   ├── raw/
│   │   ├── pakistan-latest.osm.pbf
│   │   └── karachi_osm_original.graphml
│   └── processed/
│       ├── karachi_custom_roads.graphml
│       ├── road_network.geojson
│       ├── road_network.json
│       ├── location_node_mapping.json
│       └── network_report.json
├── frontend/
│   ├── static/
│   │   ├── app.js
│   │   └── styles.css
│   └── templates/
│       └── index.html
├── scripts/
│   └── build_karachi_network.py
├── tests/
│   └── test_road_network.py
├── docs/
├── README.md
└── requirements.txt
```

## Important files and responsibilities

- `app.py` creates the Flask app, validates API requests, manages
  process-local closures, and serves the existing frontend.
- `backend/smartroute/road_network.py` loads the processed graph and implements
  road metrics, the five search algorithms, trace events, alternatives, and
  network serialization.
- `data/karachi_locations.json` records the 40 landmark source coordinates and
  OSM references.
- `scripts/build_karachi_network.py` downloads/caches OSM data, parses the
  regional PBF, snaps landmarks, selects road corridors, and exports the
  runtime graph/report.
- `frontend/templates/index.html`, `frontend/static/styles.css`, and
  `frontend/static/app.js` retain the dashboard structure while rendering and
  controlling the map and its route overlays.
- `tests/test_road_network.py` tests the graph/search behavior and Flask API.
- `requirements.txt` declares Flask, NetworkX, OSMnx, and PyOsmium.

Generated OSM graph files are runtime data, not application source code. See
[OSM data sources](OSM_DATA_SOURCES.md) for generation and refresh steps.
