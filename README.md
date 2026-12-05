# SmartRoute Karachi

SmartRoute Karachi is a Python and Flask academic demonstration of road-network
search and route planning. It routes over a corridor-focused, directed graph
derived from OpenStreetMap roads around 40 Karachi landmarks.

OSM road geometry, road classes, and lengths are source data. Landmark
coordinates are Nominatim search results and are snapped to nearby drivable
road nodes. Travel times and estimated PKR costs use documented assumptions,
not live traffic. The graph is an academic study network, not verified
turn-by-turn navigation.

## Key features

- Interactive 2D/3D map with selected OSM road geometry and 40 selectable
  landmarks.
- Five selectable graph-search algorithms and up to three distinct alternative
  paths for different route objectives.
- Road-closure controls that block the selected physical OSM segment in every
  available direction.
- Search traces with playback controls, step explanations, and visit reports.
- Algorithm comparison tables and charts.
- Searchable road-segment listing with OSM lengths and estimated time/cost.

## Technologies

- Python 3.10 or later, Flask, NetworkX, OSMnx, and PyOsmium.
- Browser HTML, CSS, and JavaScript.
- Python `unittest` for the existing automated test suite.

The five hand-written route-search algorithms are in
`backend/smartroute/road_network.py`. `scripts/build_karachi_network.py`
downloads and processes the OSM road graph. `algorithms/main.cpp` is an empty
source file and is not used by the running application.

## Project structure

```text
airckstrx/
├── app.py
├── algorithms/
│   └── main.cpp
├── backend/
│   └── smartroute/
│       ├── __init__.py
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
├── scripts/
│   └── build_karachi_network.py
├── frontend/
│   ├── static/
│   │   ├── app.js
│   │   └── styles.css
│   └── templates/
│       └── index.html
├── tests/
│   └── test_road_network.py
├── docs/
├── README.md
└── requirements.txt
```

OSM source and processed graph data are cached under `data/`; the build script
reuses the original graph unless explicitly refreshed. Generated Python cache
directories are omitted from this source-oriented overview.

## Installation and local run

From the project root, install the declared dependencies, build the local OSM
graph once, and run the existing Flask entry point:

```powershell
python -m pip install -r requirements.txt
python scripts/build_karachi_network.py
python app.py
```

Open `http://127.0.0.1:5000`. The first graph build downloads the Geofabrik
Pakistan OSM extract and may take several minutes. Later builds reuse the
cached PBF and source graph; pass `--refresh` to download a current extract.
Road closures remain in process memory and reset when the application
restarts.

## Available algorithms

The application exposes Breadth-First Search (BFS), Depth-First Search (DFS),
Uniform Cost Search (UCS), Greedy Best-First Search, and A* Search. Flask runs
route searches using travel time as the objective. BFS and DFS prioritize
traversal structure; UCS and A* optimize the selected weighted objective.
Greedy prioritizes straight-line geographical distance and is not guaranteed
to find the lowest weighted-cost route.

A* uses great-circle distance for the distance objective and a maximum-speed
lower bound for time; estimated cost uses `h(n)=0`. Dijkstra is used internally
by the Yen-style alternative-route helper; it is not one of the selectable
algorithms. See
[docs/ALGORITHMS.md](docs/ALGORITHMS.md) for implementation details.

## Documentation

- [Project overview](docs/PROJECT_OVERVIEW.md)
- [Project structure](docs/PROJECT_STRUCTURE.md)
- [Installation](docs/INSTALLATION.md)
- [Algorithms](docs/ALGORITHMS.md)
- [System architecture](docs/SYSTEM_ARCHITECTURE.md)
- [User guide](docs/USER_GUIDE.md)
- [Data documentation](docs/DATA_DOCUMENTATION.md)
- [OSM data sources and graph build](docs/OSM_DATA_SOURCES.md)
- [Karachi landmark coordinates](docs/KARACHI_MAP_COORDINATES.md)
- [Testing](docs/TESTING.md)
- [Changelog](docs/CHANGELOG.md)

## Live search visualization

Start a search from the dashboard, route planner, or algorithm visualizer to
animate the backend's actual search trace. Pause, resume, step backward or
forward, reset, and change playback speed; selecting a timeline row seeks to
that search state. The visualizer reports discovered and expanded nodes, route
metrics, execution time, and chronological events. Comparison charts run all
five selectable algorithms against the same locations and active closures.
