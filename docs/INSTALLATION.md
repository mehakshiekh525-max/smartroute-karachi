# Installation

## Requirements

- Python 3.10 or later.
- Network access for the initial Geofabrik OSM data download.
- Python dependencies declared in the root `requirements.txt`: Flask,
  NetworkX, OSMnx, and PyOsmium.

No separate C++ build or JavaScript package installation is used.

## Install and build network data

From the project root:

```powershell
python -m pip install -r requirements.txt
python scripts/build_karachi_network.py
```

The first build downloads and caches the Geofabrik Pakistan PBF extract and
builds the drivable OSM graph. It may take several minutes. The script writes
the processed files under `data/processed/`. Re-run it to rebuild from the
cached PBF and clipped graph. Use `--refresh` to download a new source extract. See
[OSM data sources](OSM_DATA_SOURCES.md) for graph construction, attribution,
and data-refresh details.

## Run locally

Start the existing Flask entry point:

```powershell
python app.py
```

Open `http://127.0.0.1:5000` in a browser. Stop Flask with Ctrl+C in the
terminal.

The application serves templates and static files from `frontend/`. Road
closure state is held in memory and resets when the process restarts. The
runtime requires `data/processed/road_network.json`; if it is missing, build
the network before starting Flask.
