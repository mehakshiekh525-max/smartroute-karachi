# OpenStreetMap data sources and network build

## Data sources and attribution

Road geometry, road classes, directionality, and lengths come from the
[Geofabrik Pakistan OpenStreetMap PBF extract](https://download.geofabrik.de/asia/pakistan.html)
and are parsed with PyOsmium.
Landmark coordinates are search results from OpenStreetMap Nominatim and are
stored with their OSM object references in `data/karachi_locations.json`.
OSMnx simplifies and projects the local graph and locates the nearest road
nodes.

© [OpenStreetMap contributors](https://www.openstreetmap.org/copyright). Data
is available under the Open Database License (ODbL). OSM attribution is also
shown by the interactive MapLibre basemap and in the visible map footer.
The application does not include credentials or require a private API token.

## Build and refresh

Install dependencies and build the local routing data from the project root:

```powershell
python -m pip install -r requirements.txt
python scripts/build_karachi_network.py
```

The initial build needs network access and downloads the Pakistan PBF extract,
which can take several minutes. It is cached at
`data/raw/pakistan-latest.osm.pbf`; the clipped drivable source graph is cached
at `data/raw/karachi_osm_original.graphml`. Re-run the builder to regenerate
the custom graph from those caches. To fetch a fresh PBF and rebuild, run:

```powershell
python scripts/build_karachi_network.py --refresh
```

Optional `--corridor-buffer-m` and `--routes-per-direction` parameters adjust
how many neighboring roads are retained. The defaults retain 200 m around
selected route corridors and up to three candidate routes in each direction.
The generated report must be reviewed after changing these values.

## Graph construction

The builder creates a bounding box around all 40 landmarks, extracts drivable
road ways and directionality from the regional PBF, simplifies the local graph,
then snaps each landmark to its nearest simplified road node. A distance over
500 m is reported as an unreliable snap; over 2 km is not connected.

It selects the three geographically nearest landmark neighbors per location
and adds a minimum spanning set to connect the landmark groups. For each
pair, the builder searches for up to three shortest simple routes in each
direction on directed OSM edges, then retains nearby drivable edges within the
corridor buffer. OSM one-way restrictions remain part of the routing graph.
No synthetic straight-line road links are added.

The output `data/processed/network_report.json` reports source graph size,
custom graph size, corridor counts, connected components, successful snaps,
unreliable snaps, and failed snaps. Confirm all desired landmarks are
connected and investigate unreliable snaps before treating the graph as a
representative local network.

## Limits

This is a corridor-focused study graph, not the complete Karachi road
network. OpenStreetMap coverage and tagging can vary, and a place search result
may point to an area centroid or POI rather than a road entrance. Assumed
class-based speeds and the displayed PKR formula are illustrative; there is
no live traffic source, turn-cost model, or navigation guarantee.
