# Karachi landmark coordinates

The application exposes 40 named locations defined in
`data/karachi_locations.json`. Each record contains WGS84 longitude/latitude
source coordinates and the corresponding OSM Nominatim result reference and
query. The list preserves the user-requested location names and order.

These are geocoded place or area coordinates, not field-surveyed intersections
or GPS positions. Some administrative areas resolve to a centroid; a landmark
may therefore be displayed at its source coordinate while routing begins from
the nearest drivable road node. The API and node popup expose the snap distance
and whether the snap is reliable.

The build report marks snaps over 500 m as needing review and excludes snaps
over 2 km from routing. Review `data/processed/location_node_mapping.json`
and `data/processed/network_report.json` after each graph build. To correct a
landmark, update its source coordinates/query and OSM reference in
`data/karachi_locations.json`, then rerun:

```powershell
python scripts/build_karachi_network.py
```

Coordinates and route geometries are separate: route searches use the snapped
directed OSM graph, and the map renders the downloaded OSM road geometries.
