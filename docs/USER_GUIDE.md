# User guide

Start the application with `python app.py` after building the network data
once, then open `http://127.0.0.1:5000`.

## Dashboard and map

The map displays the selected OSM road graph and 40 landmark markers. Use the
map-only controls to switch between 2D and 3D camera modes, zoom, reset the
camera, rotate, and tilt. Click a landmark to set the destination or
Shift-click it to set the start. In 3D mode, building extrusions appear where
the basemap provides building height data. If that data is unavailable, the
map still displays the road graph and route overlays.

The legend distinguishes selected routes, alternatives, closures, and search
nodes. Landmark popups show the distance from the source coordinate to its
snapped drivable road node; a snap marked for review may not identify the
exact entrance or intersection.

## Route planner

Choose endpoints and an algorithm, then start a search. The results can show
up to three distinct directed OSM road paths. Select a route card to highlight
that path on the map. Route cards show OSM segment lengths and estimated
travel time/cost.

## Road network and closures

The **Road Network** page lists OSM road segments. Search by road name, class,
ID, or endpoint. The table shows source road length and estimated time/cost.

On **Road Closures**, select one or more physical road segments and close or
reopen them. A closure removes all represented directed arcs for that segment
from subsequent searches and alternatives. Closure state is in memory and
resets when Flask restarts.

## Algorithms and search visualization

**AI Algorithms** describes the five selectable search methods.
**Algorithm Visualizer** lets you inspect the search trace on the map and
timeline. Playback supports pause, resume, stepping, reset, and speed control.
The report shows expanded/discovered road-node counts, completion state,
route metrics, and execution time.

The comparison action and **Comparison** page run all five methods against the
same endpoints and active closures.

## About and limitations

The network is a corridor-focused academic graph, not the complete Karachi
road network or verified navigation. Road geometry is sourced from OSM;
travel speeds, time, and PKR cost are estimates, and no live traffic is used.
See [OSM data sources](OSM_DATA_SOURCES.md) for attribution and data details.
