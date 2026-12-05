# Changelog

## 2026-12-01

- Replaced the hand-authored schematic network with a cached, corridor-focused
  directed OpenStreetMap graph built from 40 Karachi landmark coordinates.
- Added OSM road geometries, one-way-aware search, physical-segment closures,
  route alternatives, map data, and snap/build reports while retaining the
  Flask application and existing frontend structure.
- Updated the dashboard's map data adapter to render OSM geometry and
  intermediate search nodes, and corrected the route alternatives to represent
  fastest, shortest, and lowest estimated-cost objectives.
- Added OSM attribution, coordinate, build, and refresh documentation.
- Added project overview, structure, installation, algorithm, architecture,
  user, data, and testing documentation under `docs/`.
- Improved the root README with project features, technologies, structure,
  installation/run instructions, available algorithms, and documentation
  links while retaining its useful visualization information.
