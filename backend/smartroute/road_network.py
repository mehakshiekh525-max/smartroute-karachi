"""OSM-backed road graph, route metrics, and hand-written search algorithms."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import heapq
import itertools
import json
import math
from pathlib import Path
from time import perf_counter_ns
from typing import Any, Iterable


NETWORK_DATA_FILE = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "processed"
    / "road_network.json"
)

ALGORITHMS = {
    "bfs": "Breadth-First Search",
    "dfs": "Depth-First Search",
    "ucs": "Uniform Cost Search",
    "greedy": "Greedy Best-First Search",
    "astar": "A* Search",
}
WEIGHTS = {
    "distance": "distance_km",
    "time": "travel_minutes",
    "cost": "estimated_cost_pkr",
}
MAX_ASSUMED_SPEED_KMH = 80.0


@dataclass(frozen=True)
class Location:
    id: str
    name: str
    area: str
    latitude: float
    longitude: float
    snapped_node_id: str | None
    snap_distance_m: float
    snap_reliable: bool
    connected: bool


@dataclass(frozen=True)
class RoadNode:
    node_id: str
    latitude: float
    longitude: float
    label: str


@dataclass(frozen=True)
class Road:
    road_id: str
    name: str
    highway: str
    start_node_id: str
    end_node_id: str
    start: str
    end: str
    length_m: float
    distance_km: float
    travel_minutes: float
    estimated_cost_pkr: int
    geometry: tuple[tuple[float, float], ...]
    verification_status: str = "schematic"


@dataclass(frozen=True)
class Arc:
    road_id: str
    start_node_id: str
    end_node_id: str


@dataclass(frozen=True)
class SearchResult:
    algorithm: str
    path: tuple[str, ...]
    road_ids: tuple[str, ...]
    discovered_nodes: tuple[str, ...]
    expanded_nodes: tuple[str, ...]
    trace: tuple[dict[str, Any], ...]
    search_cost: float | None
    execution_time_ms: float


@dataclass(frozen=True)
class _Path:
    nodes: tuple[str, ...]
    road_ids: tuple[str, ...]
    cost: float


class UnknownLocationError(ValueError):
    """Raised when a requested landmark is not in the dataset."""


class UnknownAlgorithmError(ValueError):
    """Raised when a requested algorithm is unsupported."""


class LocationNotConnectedError(ValueError):
    """Raised when a landmark did not snap to the processed road graph."""


class RoadNetwork:
    """In-memory routing view of the processed OSM graph."""

    def __init__(self, payload: dict[str, Any]):
        self.metadata = dict(payload["metadata"])
        self.locations = tuple(
            Location(
                id=item["id"],
                name=item["name"],
                area=item["area"],
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                snapped_node_id=item.get("snapped_node_id"),
                snap_distance_m=float(item["snap_distance_m"]),
                snap_reliable=bool(item["snap_reliable"]),
                connected=bool(item["connected"]),
            )
            for item in payload["locations"]
        )
        self.location_by_name = {location.name: location for location in self.locations}
        self.location_by_id = {location.id: location for location in self.locations}
        self.road_nodes = {
            item["node_id"]: RoadNode(
                node_id=item["node_id"],
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                label=item["label"],
            )
            for item in payload["road_nodes"]
        }
        self.roads = {
            item["road_id"]: Road(
                road_id=item["road_id"],
                name=item["name"],
                highway=item["highway"],
                start_node_id=item["start_node_id"],
                end_node_id=item["end_node_id"],
                start=item["start"],
                end=item["end"],
                length_m=float(item["length_m"]),
                distance_km=float(item["distance_km"]),
                travel_minutes=float(item["travel_minutes"]),
                estimated_cost_pkr=int(item["estimated_cost_pkr"]),
                geometry=tuple(
                    (float(coordinate[0]), float(coordinate[1]))
                    for coordinate in item["geometry"]
                ),
                verification_status=item.get("verification_status", "schematic"),
            )
            for item in payload["roads"]
        }
        self.arcs = tuple(
            Arc(
                road_id=item["road_id"],
                start_node_id=item["start_node_id"],
                end_node_id=item["end_node_id"],
            )
            for item in payload["arcs"]
        )
        for location in self.locations:
            if not math.isfinite(location.latitude) or not math.isfinite(location.longitude):
                raise ValueError(f"Invalid coordinates for {location.name}.")
            if not -90 <= location.latitude <= 90 or not -180 <= location.longitude <= 180:
                raise ValueError(f"Coordinates outside WGS84 bounds for {location.name}.")
        for road in self.roads.values():
            if road.distance_km <= 0 or road.travel_minutes < 0 or road.estimated_cost_pkr < 0:
                raise ValueError(f"Invalid metrics for road {road.road_id}.")
            if len(road.geometry) < 2:
                raise ValueError(f"Road {road.road_id} has invalid geometry.")
            if len({tuple(point) for point in road.geometry}) < 2:
                raise ValueError(f"Road {road.road_id} has degenerate geometry.")
        self.adjacency: dict[str, list[Arc]] = {
            node_id: [] for node_id in self.road_nodes
        }
        for arc in self.arcs:
            if arc.road_id not in self.roads:
                raise ValueError(f"Arc references unknown road {arc.road_id}.")
            if arc.start_node_id not in self.adjacency or arc.end_node_id not in self.road_nodes:
                raise ValueError(f"Arc {arc.road_id} references a missing road node.")
            self.adjacency[arc.start_node_id].append(arc)
        for arcs in self.adjacency.values():
            arcs.sort(key=lambda arc: (arc.end_node_id, arc.road_id))

    def node_label(self, node_id: str | None) -> str:
        if node_id is None:
            return "—"
        road_node = self.road_nodes.get(node_id)
        if road_node is not None:
            return road_node.label
        for location in self.locations:
            if location.snapped_node_id == node_id:
                return location.name
        return node_id

    def node_coordinates(self, node_id: str) -> tuple[float, float]:
        node = self.road_nodes[node_id]
        return node.longitude, node.latitude

    def location_node(self, name: str) -> str:
        location = self.location_by_name.get(name)
        if location is None:
            raise UnknownLocationError(f"Unknown location: {name}")
        if not location.connected or location.snapped_node_id is None:
            raise LocationNotConnectedError(
                f"{name} could not be connected reliably to a drivable OSM road."
            )
        if location.snapped_node_id not in self.road_nodes:
            raise LocationNotConnectedError(
                f"{name} is mapped to a road node missing from the processed graph."
            )
        return location.snapped_node_id


def load_network(path: Path = NETWORK_DATA_FILE) -> RoadNetwork:
    if not path.is_file():
        raise FileNotFoundError(
            f"Processed OSM network not found at {path}. "
            "Run `python scripts\\build_karachi_network.py` first."
        )
    with path.open(encoding="utf-8") as file:
        network = RoadNetwork(json.load(file))
    if len(network.locations) != 40:
        raise ValueError("The runtime AI graph must contain exactly 40 locations.")
    if len({location.id for location in network.locations}) != 40:
        raise ValueError("Runtime location identifiers must be unique.")
    if len({location.name for location in network.locations}) != 40:
        raise ValueError("Runtime location names must be unique.")
    if len(network.road_nodes) != 40:
        raise ValueError("The runtime AI graph must contain exactly 40 road nodes.")
    for arc in network.arcs:
        if arc.start_node_id not in network.road_nodes or arc.end_node_id not in network.road_nodes:
            raise ValueError(f"Arc {arc.road_id} references an unknown road node.")
    return network


NETWORK = load_network()
LOCATIONS = NETWORK.locations
ROADS = tuple(NETWORK.roads.values())
ROAD_BY_ID = NETWORK.roads


def _validate_locations(
    start: str, goal: str, network: RoadNetwork
) -> tuple[str, str]:
    if start not in network.location_by_name:
        raise UnknownLocationError(f"Unknown starting location: {start}")
    if goal not in network.location_by_name:
        raise UnknownLocationError(f"Unknown destination: {goal}")
    return network.location_node(start), network.location_node(goal)


def _weight_value(road: Road, weight: str) -> float:
    return float(getattr(road, WEIGHTS[weight]))


def _neighbors(
    node: str,
    closed_roads: set[str],
    network: RoadNetwork,
    banned_roads: set[str] | None = None,
    banned_nodes: set[str] | None = None,
) -> Iterable[tuple[str, Road]]:
    forbidden_roads = banned_roads or set()
    forbidden_nodes = banned_nodes or set()
    return (
        (arc.end_node_id, network.roads[arc.road_id])
        for arc in network.adjacency[node]
        if arc.road_id not in closed_roads
        and arc.road_id not in forbidden_roads
        and arc.end_node_id not in forbidden_nodes
    )


def _haversine_km(network: RoadNetwork, node: str, goal: str) -> float:
    first = network.road_nodes[node]
    second = network.road_nodes[goal]
    latitude_1 = math.radians(first.latitude)
    latitude_2 = math.radians(second.latitude)
    delta_latitude = latitude_2 - latitude_1
    delta_longitude = math.radians(second.longitude - first.longitude)
    value = (
        math.sin(delta_latitude / 2) ** 2
        + math.cos(latitude_1)
        * math.cos(latitude_2)
        * math.sin(delta_longitude / 2) ** 2
    )
    return 6_371.0 * 2 * math.asin(math.sqrt(value))


def _heuristic(network: RoadNetwork, node: str, goal: str, weight: str) -> float:
    distance_km = _haversine_km(network, node, goal)
    if weight == "distance":
        return distance_km
    if weight == "time":
        return distance_km / MAX_ASSUMED_SPEED_KMH * 60
    return 0.0


def _cost_label(value: float | None, weight: str) -> str:
    if value is None:
        return "—"
    unit = {"time": "min", "distance": "km", "cost": "PKR"}[weight]
    formatted = f"{value:.2f}" if weight == "distance" else f"{value:.1f}"
    return f"{formatted} {unit}"


def _search_explanation(
    algorithm: str,
    action: str,
    label: str,
    weight: str,
    g_cost: float | None,
    h_cost: float | None,
    f_cost: float | None,
    parent_label: str | None,
) -> str:
    if action == "start":
        return "Initialize the frontier at the nearest drivable road node for the selected landmark."
    if action == "destination_found":
        return "The destination road node was removed from the frontier; the search is complete."
    if action == "no_path":
        return "The frontier is empty. No directed path is reachable on the open OSM roads."
    if action == "discovered":
        return f"Add {label} to the frontier from {parent_label} along an open road segment."
    if action == "frontier_updated":
        return f"Update {label} with a lower accumulated OSM road cost."
    if algorithm == "bfs":
        return f"Explore {label} before moving to the next breadth level."
    if algorithm == "dfs":
        return f"Explore {label}, following the current branch before backtracking."
    if algorithm == "ucs":
        return f"Expand the lowest-cost frontier node: g({label})={_cost_label(g_cost, weight)}."
    if algorithm == "greedy":
        return (
            f"Choose {label} by its remaining straight-line geographical distance: "
            f"h={_cost_label(h_cost, weight)}."
        )
    return (
        f"Expand the lowest f-cost node: f({label})=g+h="
        f"{_cost_label(g_cost, weight)}+{_cost_label(h_cost, weight)}="
        f"{_cost_label(f_cost, weight)}."
    )


def _record_trace_event(
    trace: list[dict[str, Any]],
    *,
    action: str,
    node: str | None,
    current_node: str | None,
    frontier_nodes: list[str],
    discovered_nodes: list[str],
    expanded_nodes: list[str],
    algorithm: str,
    weight: str,
    network: RoadNetwork,
    g_cost: float | None = None,
    h_cost: float | None = None,
    f_cost: float | None = None,
    parent: str | None = None,
    road_id: str | None = None,
    available_neighbors: list[dict[str, Any]] | None = None,
    path: tuple[str, ...] = (),
    road_ids: tuple[str, ...] = (),
) -> None:
    status_by_action = {
        "start": "Started",
        "expanded": "Visited",
        "discovered": "Frontier",
        "frontier_updated": "Frontier updated",
        "destination_found": "Found",
        "no_path": "No path",
    }
    trace.append({
        "step": len(trace) + 1,
        "node": node,
        "node_label": network.node_label(node),
        "current_node": current_node,
        "action": action,
        "status": status_by_action[action],
        "frontier": len(frontier_nodes),
        "frontier_nodes": list(frontier_nodes),
        "discovered_nodes": list(discovered_nodes),
        "expanded_nodes": list(expanded_nodes),
        "available_neighbors": list(available_neighbors or ()),
        "g_cost": g_cost,
        "h_cost": h_cost,
        "f_cost": f_cost,
        "parent": parent,
        "road_id": road_id,
        "path": list(path),
        "road_ids": list(road_ids),
        "explanation": _search_explanation(
            algorithm,
            action,
            network.node_label(node),
            weight,
            g_cost,
            h_cost,
            f_cost,
            network.node_label(parent) if parent else None,
        ),
    })


def _path_from_parents(
    parents: dict[str, tuple[str, str] | None],
    start: str,
    goal: str,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if goal not in parents:
        return (), ()
    nodes = [goal]
    road_ids = []
    current = goal
    while current != start:
        parent = parents[current]
        if parent is None:
            return (), ()
        current, road_id = parent
        nodes.append(current)
        road_ids.append(road_id)
    nodes.reverse()
    road_ids.reverse()
    return tuple(nodes), tuple(road_ids)


def _search_result(
    algorithm: str,
    path: tuple[str, ...],
    road_ids: tuple[str, ...],
    discovered: list[str],
    expanded: list[str],
    trace: list[dict[str, Any]],
    weight: str,
    started_at: int,
    network: RoadNetwork,
) -> SearchResult:
    return SearchResult(
        algorithm=algorithm,
        path=path,
        road_ids=road_ids,
        discovered_nodes=tuple(discovered),
        expanded_nodes=tuple(expanded),
        trace=tuple(trace),
        search_cost=(
            sum(_weight_value(network.roads[road_id], weight) for road_id in road_ids)
            if path
            else None
        ),
        execution_time_ms=(perf_counter_ns() - started_at) / 1_000_000,
    )


def search(
    start: str,
    goal: str,
    algorithm: str = "astar",
    closed_roads: set[str] | None = None,
    weight: str = "time",
    network: RoadNetwork = NETWORK,
    *,
    _banned_roads: set[str] | None = None,
    _banned_nodes: set[str] | None = None,
) -> SearchResult:
    """Run one of the five manual searches over directed OSM road arcs."""
    started_at = perf_counter_ns()
    start_node, goal_node = _validate_locations(start, goal, network)
    if algorithm not in ALGORITHMS:
        raise UnknownAlgorithmError(f"Unknown algorithm: {algorithm}")
    if weight not in WEIGHTS:
        raise ValueError(f"Unknown route weight: {weight}")
    closed = set(closed_roads or ())
    banned_roads = set(_banned_roads or ())
    banned_nodes = set(_banned_nodes or ())
    trace: list[dict[str, Any]] = []
    discovered_order = [start_node]
    discovered = {start_node}
    expanded: list[str] = []
    parents: dict[str, tuple[str, str] | None] = {start_node: None}
    cost_to_node: dict[str, float] = {start_node: 0.0}
    initial_h = _heuristic(network, start_node, goal_node, weight)

    _record_trace_event(
        trace,
        action="start",
        node=start_node,
        current_node=start_node,
        frontier_nodes=[start_node],
        discovered_nodes=discovered_order,
        expanded_nodes=expanded,
        algorithm=algorithm,
        weight=weight,
        network=network,
        g_cost=0.0,
        h_cost=initial_h,
        f_cost=None if algorithm == "greedy" else initial_h,
    )

    path: tuple[str, ...] = ()
    path_roads: tuple[str, ...] = ()
    if algorithm in {"bfs", "dfs"}:
        frontier: deque[str] | list[str]
        frontier = deque([start_node]) if algorithm == "bfs" else [start_node]
        while frontier:
            current = frontier.popleft() if algorithm == "bfs" else frontier.pop()
            expanded.append(current)
            neighbors = list(
                _neighbors(current, closed, network, banned_roads, banned_nodes)
            )
            available = [
                {
                    "node": neighbor,
                    "label": network.node_label(neighbor),
                    "road_id": road.road_id,
                    "travel_minutes": road.travel_minutes,
                }
                for neighbor, road in neighbors
            ]
            _record_trace_event(
                trace,
                action="expanded",
                node=current,
                current_node=current,
                frontier_nodes=list(frontier),
                discovered_nodes=discovered_order,
                expanded_nodes=expanded,
                algorithm=algorithm,
                weight=weight,
                network=network,
                g_cost=cost_to_node[current],
                available_neighbors=available,
            )
            if current == goal_node:
                path, path_roads = _path_from_parents(parents, start_node, goal_node)
                _record_trace_event(
                    trace,
                    action="destination_found",
                    node=goal_node,
                    current_node=goal_node,
                    frontier_nodes=list(frontier),
                    discovered_nodes=discovered_order,
                    expanded_nodes=expanded,
                    algorithm=algorithm,
                    weight=weight,
                    network=network,
                    g_cost=cost_to_node[goal_node],
                    path=path,
                    road_ids=path_roads,
                )
                break
            if algorithm == "dfs":
                neighbors.reverse()
            for neighbor, road in neighbors:
                if neighbor in discovered:
                    continue
                discovered.add(neighbor)
                discovered_order.append(neighbor)
                parents[neighbor] = (current, road.road_id)
                cost_to_node[neighbor] = (
                    cost_to_node[current] + _weight_value(road, weight)
                )
                frontier.append(neighbor)
                _record_trace_event(
                    trace,
                    action="discovered",
                    node=neighbor,
                    current_node=current,
                    frontier_nodes=list(frontier),
                    discovered_nodes=discovered_order,
                    expanded_nodes=expanded,
                    algorithm=algorithm,
                    weight=weight,
                    network=network,
                    g_cost=cost_to_node[neighbor],
                    parent=current,
                    road_id=road.road_id,
                    available_neighbors=available,
                )
    else:
        counter = itertools.count()
        start_h = _heuristic(network, start_node, goal_node, weight)
        start_priority = start_h if algorithm == "greedy" else start_h
        frontier_heap: list[tuple[float, int, float, str]] = [
            (start_priority, next(counter), 0.0, start_node)
        ]
        best_cost = {start_node: 0.0}
        settled: set[str] = set()
        frontier_order = {start_node: (start_priority, 0)}

        def ordered_frontier() -> list[str]:
            return [
                node
                for node, _ in sorted(
                    frontier_order.items(),
                    key=lambda item: (item[1][0], item[1][1]),
                )
            ]

        while frontier_heap:
            _, _, current_cost, current = heapq.heappop(frontier_heap)
            if current in settled or current_cost != best_cost.get(current):
                continue
            settled.add(current)
            frontier_order.pop(current, None)
            expanded.append(current)
            neighbors = list(
                _neighbors(current, closed, network, banned_roads, banned_nodes)
            )
            available = [
                {
                    "node": neighbor,
                    "label": network.node_label(neighbor),
                    "road_id": road.road_id,
                    "travel_minutes": road.travel_minutes,
                }
                for neighbor, road in neighbors
            ]
            heuristic = _heuristic(network, current, goal_node, weight)
            _record_trace_event(
                trace,
                action="expanded",
                node=current,
                current_node=current,
                frontier_nodes=ordered_frontier(),
                discovered_nodes=discovered_order,
                expanded_nodes=expanded,
                algorithm=algorithm,
                weight=weight,
                network=network,
                g_cost=current_cost,
                h_cost=heuristic,
                f_cost=(
                    None if algorithm == "greedy" else current_cost + heuristic
                ),
                available_neighbors=available,
            )
            if current == goal_node:
                path, path_roads = _path_from_parents(
                    parents, start_node, goal_node
                )
                _record_trace_event(
                    trace,
                    action="destination_found",
                    node=goal_node,
                    current_node=goal_node,
                    frontier_nodes=ordered_frontier(),
                    discovered_nodes=discovered_order,
                    expanded_nodes=expanded,
                    algorithm=algorithm,
                    weight=weight,
                    network=network,
                    g_cost=current_cost,
                    h_cost=heuristic,
                    f_cost=(
                        None if algorithm == "greedy" else current_cost + heuristic
                    ),
                    path=path,
                    road_ids=path_roads,
                )
                break
            for neighbor, road in neighbors:
                if neighbor in settled:
                    continue
                next_cost = current_cost + _weight_value(road, weight)
                is_new = neighbor not in discovered
                if algorithm == "greedy" and not is_new:
                    continue
                if next_cost >= best_cost.get(neighbor, float("inf")):
                    continue
                best_cost[neighbor] = next_cost
                parents[neighbor] = (current, road.road_id)
                if is_new:
                    discovered.add(neighbor)
                    discovered_order.append(neighbor)
                heuristic = _heuristic(network, neighbor, goal_node, weight)
                priority = (
                    heuristic
                    if algorithm == "greedy"
                    else next_cost + (heuristic if algorithm == "astar" else 0.0)
                )
                sequence = next(counter)
                frontier_order[neighbor] = (priority, sequence)
                heapq.heappush(
                    frontier_heap,
                    (priority, sequence, next_cost, neighbor),
                )
                _record_trace_event(
                    trace,
                    action="discovered" if is_new else "frontier_updated",
                    node=neighbor,
                    current_node=current,
                    frontier_nodes=ordered_frontier(),
                    discovered_nodes=discovered_order,
                    expanded_nodes=expanded,
                    algorithm=algorithm,
                    weight=weight,
                    network=network,
                    g_cost=next_cost,
                    h_cost=heuristic,
                    f_cost=(
                        None if algorithm == "greedy" else next_cost + heuristic
                    ),
                    parent=current,
                    road_id=road.road_id,
                    available_neighbors=available,
                )

    if not path:
        _record_trace_event(
            trace,
            action="no_path",
            node=None,
            current_node=None,
            frontier_nodes=[],
            discovered_nodes=discovered_order,
            expanded_nodes=expanded,
            algorithm=algorithm,
            weight=weight,
            network=network,
        )
    return _search_result(
        algorithm,
        path,
        path_roads,
        discovered_order,
        expanded,
        trace,
        weight,
        started_at,
        network,
    )


def route_metrics(
    road_ids: tuple[str, ...] | list[str],
    network: RoadNetwork = NETWORK,
) -> dict[str, float | int]:
    roads = [network.roads[road_id] for road_id in road_ids]
    return {
        "distance_km": round(sum(road.distance_km for road in roads), 2),
        "travel_minutes": round(sum(road.travel_minutes for road in roads), 1),
        "estimated_cost_pkr": sum(road.estimated_cost_pkr for road in roads),
        "segments": len(roads),
    }


def _shortest_path(
    start: str,
    goal: str,
    weight: str,
    closed_roads: set[str],
    network: RoadNetwork,
    *,
    banned_roads: set[str] | None = None,
    banned_nodes: set[str] | None = None,
) -> _Path | None:
    counter = itertools.count()
    frontier = [(0.0, next(counter), start)]
    best_cost = {start: 0.0}
    parents: dict[str, tuple[str, str] | None] = {start: None}
    settled: set[str] = set()
    while frontier:
        cost, _, current = heapq.heappop(frontier)
        if current in settled or cost != best_cost.get(current):
            continue
        settled.add(current)
        if current == goal:
            nodes, road_ids = _path_from_parents(parents, start, goal)
            return _Path(nodes, road_ids, cost)
        for neighbor, road in _neighbors(
            current,
            closed_roads,
            network,
            banned_roads,
            banned_nodes,
        ):
            if neighbor in settled:
                continue
            candidate = cost + _weight_value(road, weight)
            if candidate >= best_cost.get(neighbor, float("inf")):
                continue
            best_cost[neighbor] = candidate
            parents[neighbor] = (current, road.road_id)
            heapq.heappush(frontier, (candidate, next(counter), neighbor))
    return None


def _yen_paths(
    start: str,
    goal: str,
    weight: str,
    closed_roads: set[str],
    network: RoadNetwork,
    limit: int = 3,
) -> list[_Path]:
    first = _shortest_path(start, goal, weight, closed_roads, network)
    if first is None:
        return []
    accepted = [first]
    accepted_ids = {(first.nodes, first.road_ids)}
    candidates: list[tuple[float, int, _Path]] = []
    candidate_ids: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    counter = itertools.count()

    for _ in range(1, limit):
        previous = accepted[-1]
        for index in range(len(previous.nodes) - 1):
            root_nodes = previous.nodes[: index + 1]
            root_roads = previous.road_ids[:index]
            banned_roads = set()
            for route in accepted:
                if (
                    len(route.nodes) > index
                    and route.nodes[: index + 1] == root_nodes
                    and route.road_ids[:index] == root_roads
                ):
                    banned_roads.add(route.road_ids[index])
            spur = _shortest_path(
                root_nodes[-1],
                goal,
                weight,
                closed_roads,
                network,
                banned_roads=banned_roads,
                banned_nodes=set(root_nodes[:-1]),
            )
            if spur is None:
                continue
            candidate_nodes = root_nodes[:-1] + spur.nodes
            candidate_roads = root_roads + spur.road_ids
            identity = (candidate_nodes, candidate_roads)
            if identity in accepted_ids or identity in candidate_ids:
                continue
            cost = sum(
                _weight_value(network.roads[road_id], weight)
                for road_id in candidate_roads
            )
            candidate = _Path(candidate_nodes, candidate_roads, cost)
            heapq.heappush(candidates, (cost, next(counter), candidate))
            candidate_ids.add(identity)
        if not candidates:
            break
        _, _, next_path = heapq.heappop(candidates)
        candidate_ids.discard((next_path.nodes, next_path.road_ids))
        accepted.append(next_path)
        accepted_ids.add((next_path.nodes, next_path.road_ids))
    return accepted


def alternative_routes(
    start: str,
    goal: str,
    closed_roads: set[str] | None = None,
    network: RoadNetwork = NETWORK,
) -> list[dict[str, Any]]:
    """Return distinct fastest, shortest, and lowest-estimated-cost routes."""
    start_node, goal_node = _validate_locations(start, goal, network)
    closed = set(closed_roads or ())
    if start_node == goal_node:
        return [{
            "label": "Fastest",
            "path": [start],
            "node_path": [start_node],
            "road_ids": [],
            "distance_km": 0.0,
            "travel_minutes": 0.0,
            "estimated_cost_pkr": 0,
            "segments": 0,
        }]
    objective_paths = (
        ("Fastest", "time"),
        ("Shortest", "distance"),
        ("Lowest cost", "cost"),
    )
    selected: list[tuple[str, _Path]] = []
    seen: set[tuple[str, ...]] = set()
    for label, weight in objective_paths:
        paths = _yen_paths(start_node, goal_node, weight, closed, network, limit=1)
        if paths and paths[0].road_ids not in seen:
            selected.append((label, paths[0]))
            seen.add(paths[0].road_ids)

    if len(selected) < 3:
        for path in _yen_paths(start_node, goal_node, "time", closed, network):
            if path.road_ids in seen:
                continue
            selected.append(("Alternative", path))
            seen.add(path.road_ids)
            if len(selected) == 3:
                break

    name_by_node = {
        location.snapped_node_id: location.name
        for location in network.locations
        if location.snapped_node_id
    }
    return [
        {
            "label": label,
            "path": (
                [start]
                if start == goal
                else [name_by_node.get(node, network.node_label(node)) for node in path.nodes]
            ),
            "node_path": list(path.nodes),
            "road_ids": list(path.road_ids),
            **route_metrics(path.road_ids, network),
        }
        for label, path in selected
    ]


def network_payload(
    closed_roads: set[str] | None = None,
    network: RoadNetwork = NETWORK,
) -> dict[str, Any]:
    closed = set(closed_roads or ())
    return {
        "locations": [
            {
                "id": location.id,
                "name": location.name,
                "area": location.area,
                "latitude": location.latitude,
                "longitude": location.longitude,
                "snapped_node_id": location.snapped_node_id,
                "snap_distance_m": location.snap_distance_m,
                "snap_reliable": location.snap_reliable,
                "connected": location.connected,
            }
            for location in network.locations
        ],
        "road_nodes": [
            {
                "node_id": node.node_id,
                "latitude": node.latitude,
                "longitude": node.longitude,
                "label": node.label,
            }
            for node in network.road_nodes.values()
        ],
        "roads": [
            {
                "road_id": road.road_id,
                "name": road.name,
                "highway": road.highway,
                "start": road.start,
                "end": road.end,
                "start_node_id": road.start_node_id,
                "end_node_id": road.end_node_id,
                "length_m": road.length_m,
                "distance_km": road.distance_km,
                "travel_minutes": road.travel_minutes,
                "estimated_cost_pkr": road.estimated_cost_pkr,
                "geometry": [list(point) for point in road.geometry],
                "verification_status": road.verification_status,
                "status": "closed" if road.road_id in closed else "available",
            }
            for road in network.roads.values()
        ],
        "closed_road_ids": sorted(closed),
        "location_count": len(network.locations),
        "road_count": len(network.roads),
        "road_node_count": len(network.road_nodes),
        "directed_edge_count": len(network.arcs),
        "closed_count": len(closed),
        "metadata": {
            **network.metadata,
            "graph_version": network.metadata.get("graph_version", "osm-karachi-v1"),
        },
        "graph_version": network.metadata.get("graph_version", "osm-karachi-v1"),
        "source": "OpenStreetMap",
        "simulated": False,
    }
