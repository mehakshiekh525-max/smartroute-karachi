# Data documentation

## Landmark source data

`data/karachi_locations.json` contains exactly 40 named Karachi landmarks in
the order consumed by the application. Each record stores WGS84 latitude and
longitude, area label, OSM object reference, and its Nominatim search query.
These coordinates identify the returned place or area; administrative-area
centroids and representative POIs are not necessarily exact intersections.

The build script snaps each coordinate to its nearest node on the simplified
drivable OSM graph. A snap within 500 m is marked reliable; a snap farther than
500 m is surfaced for review, and a snap beyond 2 km is not connected. The
generated mapping and report preserve snap distance and failures rather than
silently claiming a precise match.

## OSM road graph

The build script downloads the Geofabrik Pakistan PBF extract and parses
drivable OSM ways with PyOsmium. It caches that source at
`data/raw/pakistan-latest.osm.pbf`, clips the source ways to the study-area
bounds, and saves the clipped graph at
`data/raw/karachi_osm_original.graphml`. OSMnx simplifies and projects this
local graph. A custom road graph retains up to three distinct routes in each
direction between nearby landmark pairs, plus other drivable road edges within
200 m of those corridors. The pairs include each landmark's three nearest
landmarks and a minimum spanning set. OSM one-way restrictions are retained.
The process does not create straight-line or synthetic road links.

The generated files in `data/processed/` are:

- `karachi_custom_roads.graphml` — custom directed graph.
- `road_network.json` — runtime routing graph and geographic geometries.
- `road_network.geojson` — road line features.
- `location_node_mapping.json` — original-to-snapped landmark mapping and
  failed snaps.
- `network_report.json` — graph counts, corridor statistics, and snap report.

## Routing estimates

Road class speeds are fixed assumptions defined in
`scripts/build_karachi_network.py`; travel time is OSM road length divided by
the assumed speed:

| OSM highway class | Assumed speed (km/h) |
| --- | ---: |
| motorway | 80 |
| motorway_link | 60 |
| trunk | 65 |
| trunk_link | 50 |
| primary | 55 |
| primary_link | 40 |
| secondary | 40 |
| secondary_link | 30 |
| tertiary | 30 |
| tertiary_link | 25 |
| unclassified | 25 |
| residential | 20 |
| living_street | 10 |
| service | 15 |

Estimated PKR cost per road segment is calculated as:

```text
round(distance_km * 45 + travel_minutes * 3)
```

These are educational estimates, not live traffic or observed trip costs.
Route metrics sum the selected OSM segments. A road closure applies to the
physical road ID and excludes all directed arcs represented by that ID.
Closures are held in process memory and reset when Flask restarts.

## Attribution and license

The source road data is © OpenStreetMap contributors and is available under
the Open Database License (ODbL). The map and project documentation provide
source attribution. The landmark coordinate records are OSM Nominatim
search results. See [OSM data sources](OSM_DATA_SOURCES.md) for attribution and
refresh details.
