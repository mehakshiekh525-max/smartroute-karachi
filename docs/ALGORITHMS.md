# Algorithms

The selectable route-search algorithms are implemented in
`backend/smartroute/road_network.py`. They traverse the generated directed OSM
graph. The Flask route endpoint uses travel time as its objective; distance
and estimated cost are also supported by the search module.

## Selectable algorithms

### Breadth-First Search (BFS)

Uses a FIFO queue and explores road nodes by connection depth. It returns a
route with the fewest road segments, not necessarily the least distance,
travel time, or estimated cost.

### Depth-First Search (DFS)

Uses a stack and follows a branch before backtracking. It demonstrates
depth-first traversal and does not guarantee an optimal weighted route.

### Uniform Cost Search (UCS)

Prioritizes the frontier node with the lowest accumulated route weight. With
positive edge weights, it finds a minimum-cost route for the selected weight.

### Greedy Best-First Search

Prioritizes nodes by great-circle distance to the destination. This guides
exploration but does not minimize the selected weighted route objective in
general.

### A* Search

Ranks the frontier by accumulated cost plus a lower-bound heuristic. It uses
great-circle distance for the distance objective and great-circle distance
divided by the maximum assumed road speed for the time objective. Estimated
cost uses `h(n)=0`. These heuristics are admissible for the documented positive
edge weights.

## Route alternatives and Dijkstra

The alternative-route helper is separate from the selectable search list. It
uses Dijkstra shortest-path searches inside a Yen-style loopless-path
enumeration to return up to three distinct directed routes: fastest,
shortest, and lowest estimated cost. Duplicate paths are removed, with
additional fastest alternatives used when objectives share a path. All
alternatives respect closures and OSM one-way directionality.

## Search trace

Each search result includes the ordered discovered and expanded road nodes,
trace events, road-node path, physical road IDs, selected-weight cost, and
measured execution time. Trace events expose frontier and neighbor state for
the frontend playback and visit report.

The Python module is the active search implementation.
`algorithms/main.cpp` is empty and is not used by Flask.
