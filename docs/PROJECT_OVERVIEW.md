# Project overview

SmartRoute Karachi is an academic demonstration of graph search and route
planning over a corridor-focused, directed OpenStreetMap road graph. It
preserves the existing Flask dashboard, route planner, closure controls, and
search-visualization features.

## Objectives

- Demonstrate common graph-search strategies on a real road-geometry network.
- Show how route alternatives and road closures affect searches.
- Make search behavior inspectable through traces, playback, reports, and
  algorithm comparisons.
- Clearly distinguish OSM road facts from estimated travel times and costs.

## Main features

- Interactive MapLibre map with a 2D/3D camera and OSM road geometry.
- Exactly 40 named Karachi landmarks, snapped to nearby drivable road nodes.
- Breadth-first, depth-first, uniform-cost, greedy best-first, and A* search.
- Directed route alternatives that preserve OSM one-way restrictions.
- Road-closure management that applies to all available directions of a
  physical road segment.
- Search trace playback, step explanations, and route/node statistics.
- Searchable network table and comparison charts.

## Scope and limitations

The routing graph is a selected study network around 40 landmarks; it is not
the complete Karachi road network or turn-by-turn navigation. OSM place
coordinates can resolve to area centroids or POIs, so the build reports
nearest-road snap distances. Class-based speeds and the PKR cost formula are
estimates. There is no live traffic feed or navigation guarantee.

The implementation used by the application is Python. The file
`algorithms/main.cpp` is empty and is not invoked by Flask. See
[System architecture](SYSTEM_ARCHITECTURE.md), [Algorithms](ALGORITHMS.md),
[Data documentation](DATA_DOCUMENTATION.md), and
[OSM data sources](OSM_DATA_SOURCES.md).
