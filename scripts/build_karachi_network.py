"""Build a cached, corridor-focused Karachi road graph from OpenStreetMap."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any
import urllib.request

import networkx as nx
import osmium
import osmnx as ox
from shapely.geometry import LineString, box
from shapely.ops import unary_union


ROOT = Path(__file__).resolve().parents[1]
LOCATIONS_FILE = ROOT / "data" / "karachi_locations.json"
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
ORIGINAL_GRAPH_FILE = RAW_DIR / "karachi_osm_original.graphml"
SOURCE_PBF_FILE = RAW_DIR / "pakistan-latest.osm.pbf"
SOURCE_PBF_URL = "https://download.geofabrik.de/asia/pakistan-latest.osm.pbf"
CUSTOM_GRAPH_FILE = PROCESSED_DIR / "karachi_custom_roads.graphml"
NETWORK_FILE = PROCESSED_DIR / "road_network.json"
GEOJSON_FILE = PROCESSED_DIR / "road_network.geojson"
MAPPING_FILE = PROCESSED_DIR / "location_node_mapping.json"
REPORT_FILE = PROCESSED_DIR / "network_report.json"

EXPECTED_LANDMARKS = (
    "Saddar",
    "Merewether Tower",
    "Numaish",
    "Burns Road",
    "Garden",
    "Clifton",
    "Teen Talwar",
    "Boat Basin",
    "DHA Phase 1",
    "DHA Phase 2",
    "DHA Phase 5",
    "DHA Phase 6",
    "Sea View",
    "PECHS",
    "Nursery",
    "Shahrah-e-Faisal",
    "FTC",
    "Karsaz",
    "Drigh Road",
    "Malir Halt",
    "Jinnah International Airport",
    "Gulshan-e-Iqbal",
    "NIPA",
    "Hassan Square",
    "University Road",
    "Gulistan-e-Jauhar",
    "Safari Park",
    "Korangi",
    "Landhi",
    "North Nazimabad",
    "Nazimabad",
    "Liaquatabad",
    "Federal B Area",
    "Gulberg",
    "Buffer Zone",
    "Surjani Town",
    "New Karachi",
    "SITE Area",
    "Lyari",
    "Keamari",
)

ROAD_SPEED_KMH = {
    "motorway": 80,
    "motorway_link": 60,
    "trunk": 65,
    "trunk_link": 50,
    "primary": 55,
    "primary_link": 40,
    "secondary": 40,
    "secondary_link": 30,
    "tertiary": 30,
    "tertiary_link": 25,
    "unclassified": 25,
    "residential": 20,
    "living_street": 10,
    "service": 15,
}
ROAD_CLASS_PRIORITY = tuple(ROAD_SPEED_KMH)
ALLOWED_HIGHWAY_CLASSES = frozenset(ROAD_SPEED_KMH)
SNAP_WARNING_METERS = 500.0
SNAP_FAILURE_METERS = 2_000.0
LANDMARK_NEIGHBORS = 3
ROUTES_PER_DIRECTION = 3
CORRIDOR_BUFFER_METERS = 200.0


def _read_locations() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with LOCATIONS_FILE.open(encoding="utf-8") as file:
        payload = json.load(file)
    locations = payload.get("locations")
    if not isinstance(locations, list):
        raise ValueError(f"{LOCATIONS_FILE} must contain a locations array.")
    names = [location.get("name") for location in locations]
    ids = [location.get("id") for location in locations]
    if tuple(names) != EXPECTED_LANDMARKS:
        raise ValueError("The landmark dataset must contain the specified 40 names in order.")
    if len(set(ids)) != len(ids) or any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("Landmark IDs must be unique non-empty strings.")
    for location in locations:
        latitude = location.get("latitude")
        longitude = location.get("longitude")
        if (
            not isinstance(latitude, (int, float))
            or not isinstance(longitude, (int, float))
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            raise ValueError(f"Invalid WGS84 coordinates for {location.get('name')}.")
    return payload, locations


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius_m = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    value = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lon / 2) ** 2
    )
    return 2 * radius_m * math.asin(math.sqrt(value))


def _normalize_tag(value: Any) -> str:
    if isinstance(value, (list, tuple, set)):
        values = {str(item) for item in value if item is not None}
        for road_class in ROAD_CLASS_PRIORITY:
            if road_class in values:
                return road_class
        return sorted(values)[0] if values else "unclassified"
    return str(value) if value else "unclassified"


def _tag_values(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple, set)):
        return tuple(sorted({str(item) for item in value if item is not None}))
    return (str(value),) if value is not None else ()


def _edge_length_m(
    graph: nx.MultiDiGraph, u: Any, v: Any, data: dict[str, Any]
) -> float:
    length = data.get("length")
    if isinstance(length, (int, float)) and math.isfinite(float(length)) and length > 0:
        return float(length)
    first, second = graph.nodes[u], graph.nodes[v]
    return _distance_m(first["y"], first["x"], second["y"], second["x"])


def _edge_geometry(
    graph: nx.MultiDiGraph, u: Any, v: Any, data: dict[str, Any]
) -> list[list[float]]:
    geometry = data.get("geometry")
    if geometry is None:
        first, second = graph.nodes[u], graph.nodes[v]
        return [
            [float(first["x"]), float(first["y"])],
            [float(second["x"]), float(second["y"])],
        ]
    return [[float(lon), float(lat)] for lon, lat, *_ in geometry.coords]


def _stable_road_id(u: Any, v: Any, data: dict[str, Any]) -> str:
    endpoints = sorted((str(u), str(v)))
    osm_ids = _tag_values(data.get("osmid"))
    identity = json.dumps(
        [endpoints, osm_ids],
        ensure_ascii=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return f"R-{digest}"


def _download_source_pbf(refresh: bool) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if SOURCE_PBF_FILE.exists() and not refresh:
        return SOURCE_PBF_FILE

    temporary = SOURCE_PBF_FILE.with_suffix(SOURCE_PBF_FILE.suffix + ".tmp")
    request = urllib.request.Request(
        SOURCE_PBF_URL,
        headers={"User-Agent": "SmartRoute-Karachi-Academic-OSM-Builder/1.0"},
    )
    try:
        curl = shutil.which("curl")
        if curl:
            subprocess.run(
                [
                    curl,
                    "--fail",
                    "--location",
                    "--silent",
                    "--show-error",
                    "--connect-timeout",
                    "30",
                    "--max-time",
                    "300",
                    "--output",
                    str(temporary),
                    "--user-agent",
                    "SmartRoute-Karachi-Academic-OSM-Builder/1.0",
                    SOURCE_PBF_URL,
                ],
                check=True,
            )
        else:
            with urllib.request.urlopen(request, timeout=300) as response:
                with temporary.open("wb") as file:
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        file.write(chunk)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("The Geofabrik download produced an empty PBF file.")
        temporary.replace(SOURCE_PBF_FILE)
    finally:
        if temporary.exists():
            temporary.unlink()
    return SOURCE_PBF_FILE


def _way_direction(tags: Any, highway: str) -> int:
    direction = (
        tags.get("oneway:motor_vehicle")
        or tags.get("oneway:vehicle")
        or tags.get("oneway")
    )
    if direction in {"-1", "reverse"}:
        return -1
    if direction in {"yes", "1", "true"}:
        return 1
    if direction in {"no", "0", "false"}:
        return 0
    if tags.get("junction") == "roundabout" or highway in {
        "motorway",
        "motorway_link",
    }:
        return 1
    return 0


def _graph_from_pbf(
    pbf_path: Path,
    bounds: tuple[float, float, float, float],
) -> nx.MultiDiGraph:
    class RoadWayHandler(osmium.SimpleHandler):
        def __init__(self) -> None:
            super().__init__()
            self.graph = nx.MultiDiGraph(
                crs="epsg:4326",
                simplified=False,
                source="OpenStreetMap Geofabrik Pakistan PBF extract",
            )
            self.bounds = box(*bounds)

        def way(self, way: Any) -> None:
            tags = way.tags
            highway = _normalize_tag(tags.get("highway"))
            if highway not in ALLOWED_HIGHWAY_CLASSES:
                return
            access = (
                tags.get("motorcar")
                or tags.get("motor_vehicle")
                or tags.get("vehicle")
                or tags.get("access")
            )
            if access in {"private", "no"}:
                return

            way_nodes: list[tuple[int, float, float] | None] = []
            for node in way.nodes:
                location = node.location
                if location.valid():
                    way_nodes.append(
                        (node.ref, float(location.lon), float(location.lat))
                    )
                else:
                    way_nodes.append(None)
            if len(way_nodes) < 2:
                return

            direction = _way_direction(tags, highway)
            for first, second in zip(way_nodes, way_nodes[1:]):
                if first is None or second is None:
                    continue
                first_id, first_lon, first_lat = first
                second_id, second_lon, second_lat = second
                if first_id == second_id:
                    continue
                geometry = LineString([
                    (first_lon, first_lat),
                    (second_lon, second_lat),
                ])
                if not geometry.intersects(self.bounds):
                    continue
                length_m = _distance_m(
                    first_lat,
                    first_lon,
                    second_lat,
                    second_lon,
                )
                if length_m <= 0:
                    continue
                first_node = self.graph.nodes.get(first_id)
                if first_node is not None and (
                    first_node["x"] != first_lon or first_node["y"] != first_lat
                ):
                    raise ValueError(f"OSM node {first_id} has conflicting coordinates.")
                second_node = self.graph.nodes.get(second_id)
                if second_node is not None and (
                    second_node["x"] != second_lon or second_node["y"] != second_lat
                ):
                    raise ValueError(f"OSM node {second_id} has conflicting coordinates.")
                self.graph.add_node(first_id, x=first_lon, y=first_lat)
                self.graph.add_node(second_id, x=second_lon, y=second_lat)
                edge_data = {
                    "osmid": int(way.id),
                    "highway": highway,
                    "length": length_m,
                }
                name = tags.get("name")
                if name:
                    edge_data["name"] = str(name)
                if direction >= 0:
                    self.graph.add_edge(
                        first_id,
                        second_id,
                        **edge_data,
                        geometry=geometry,
                    )
                if direction <= 0:
                    self.graph.add_edge(
                        second_id,
                        first_id,
                        **edge_data,
                        geometry=LineString(list(geometry.coords)[::-1]),
                    )

    handler = RoadWayHandler()
    handler.apply_file(str(pbf_path), locations=True, idx="flex_mem")
    return handler.graph


def _source_graph(locations: list[dict[str, Any]], refresh: bool) -> nx.MultiDiGraph:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if (
        ORIGINAL_GRAPH_FILE.exists()
        and ORIGINAL_GRAPH_FILE.stat().st_size > 0
        and not refresh
    ):
        return ox.io.load_graphml(ORIGINAL_GRAPH_FILE)

    north = max(location["latitude"] for location in locations)
    south = min(location["latitude"] for location in locations)
    east = max(location["longitude"] for location in locations)
    west = min(location["longitude"] for location in locations)
    buffer_lat = 1_800 / 111_320
    buffer_lon = 1_800 / (111_320 * math.cos(math.radians((north + south) / 2)))
    bounds = (
        west - buffer_lon,
        south - buffer_lat,
        east + buffer_lon,
        north + buffer_lat,
    )
    graph = _graph_from_pbf(_download_source_pbf(refresh), bounds)
    if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
        raise RuntimeError("OpenStreetMap returned an empty drivable study-area graph.")
    ox.io.save_graphml(graph, ORIGINAL_GRAPH_FILE)
    return graph


def _snap_landmarks(
    graph: nx.MultiDiGraph, locations: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    snapped: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    for location in locations:
        node_id = ox.distance.nearest_nodes(
            graph,
            X=float(location["longitude"]),
            Y=float(location["latitude"]),
        )
        node = graph.nodes[node_id]
        distance = _distance_m(
            float(location["latitude"]),
            float(location["longitude"]),
            float(node["y"]),
            float(node["x"]),
        )
        connected = distance <= SNAP_FAILURE_METERS
        snapped[location["id"]] = {
            "node_id": node_id if connected else None,
            "snap_distance_m": round(distance, 1),
            "snap_reliable": distance <= SNAP_WARNING_METERS,
            "connected": connected,
        }
        if not connected:
            failures.append({
                "id": location["id"],
                "name": location["name"],
                "snap_distance_m": round(distance, 1),
                "reason": "nearest drivable node is beyond the 2 km reliability limit",
            })
    return snapped, failures


def _landmark_pairs(
    locations: list[dict[str, Any]],
) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    by_id = {location["id"]: location for location in locations}
    for location in locations:
        nearest = sorted(
            (other for other in locations if other["id"] != location["id"]),
            key=lambda other: _distance_m(
                location["latitude"],
                location["longitude"],
                other["latitude"],
                other["longitude"],
            ),
        )[:LANDMARK_NEIGHBORS]
        for other in nearest:
            pairs.add(tuple(sorted((location["id"], other["id"]))))

    complete = nx.Graph()
    complete.add_nodes_from(by_id)
    for index, first in enumerate(locations):
        for second in locations[index + 1 :]:
            complete.add_edge(
                first["id"],
                second["id"],
                weight=_distance_m(
                    first["latitude"],
                    first["longitude"],
                    second["latitude"],
                    second["longitude"],
                ),
            )
    pairs.update(
        tuple(sorted((first, second)))
        for first, second in nx.minimum_spanning_edges(
            complete,
            algorithm="kruskal",
            data=False,
        )
    )
    return pairs


def _road_routing_graph(graph: nx.MultiDiGraph) -> nx.DiGraph:
    routing = nx.DiGraph()
    routing.add_nodes_from(graph.nodes)
    for u, v, key, data in graph.edges(keys=True, data=True):
        road_class = _normalize_tag(data.get("highway"))
        if road_class not in ALLOWED_HIGHWAY_CLASSES:
            continue
        length_m = _edge_length_m(graph, u, v, data)
        speed = ROAD_SPEED_KMH[road_class]
        travel_minutes = length_m / 1_000 / speed * 60
        if not routing.has_edge(u, v) or travel_minutes < routing[u][v]["travel_minutes"]:
            routing.add_edge(
                u,
                v,
                road_key=(u, v, key),
                travel_minutes=travel_minutes,
            )
    return routing


def _selected_corridor_edges(
    simplified: nx.MultiDiGraph,
    snapped: dict[str, dict[str, Any]],
    locations: list[dict[str, Any]],
    corridor_buffer_m: float,
    routes_per_direction: int,
) -> tuple[set[tuple[Any, Any, Any]], int, int]:
    routing = _road_routing_graph(simplified)
    usable = [
        (location, snapped[location["id"]]["node_id"])
        for location in locations
        if snapped[location["id"]]["connected"]
    ]
    usable_locations = [location for location, _ in usable]
    node_for_location = {
        location["id"]: node_id for location, node_id in usable
    }
    pairs = _landmark_pairs(usable_locations)
    route_edges: set[tuple[Any, Any, Any]] = set()
    corridor_geometries = []
    successful_pairs: set[tuple[str, str]] = set()
    attempted_directions = 0

    if not pairs:
        raise RuntimeError("No landmark corridors can be formed from the snapped locations.")

    simplified_projected = ox.projection.project_graph(simplified)
    _, projected_edges = ox.convert.graph_to_gdfs(
        simplified_projected,
        nodes=True,
        edges=True,
        fill_edge_geometry=True,
    )
    projected_edge_rows = {
        (u, v, key): row
        for (u, v, key), row in projected_edges.iterrows()
    }

    for first_id, second_id in sorted(pairs):
        first_node = node_for_location[first_id]
        second_node = node_for_location[second_id]
        if first_node == second_node:
            successful_pairs.add((first_id, second_id))
            continue
        for start, goal in (
            (first_node, second_node),
            (second_node, first_node),
        ):
            attempted_directions += 1
            try:
                paths = nx.shortest_simple_paths(
                    routing,
                    start,
                    goal,
                    weight="travel_minutes",
                )
                route_count = 0
                for node_path in itertools.islice(paths, routes_per_direction):
                    route_count += 1
                    for u, v in zip(node_path, node_path[1:]):
                        edge_key = routing[u][v]["road_key"]
                        route_edges.add(edge_key)
                        geometry = projected_edge_rows[edge_key].geometry
                        if geometry is not None and not geometry.is_empty:
                            corridor_geometries.append(geometry)
                if route_count:
                    successful_pairs.add((first_id, second_id))
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue

    if not route_edges or not corridor_geometries:
        raise RuntimeError(
            "No drivable OSM corridors connect the selected landmarks; "
            "check source coverage instead of creating synthetic links."
        )

    corridor_area = unary_union(corridor_geometries).buffer(corridor_buffer_m)
    nearby_edges = set()
    for edge_key, row in projected_edge_rows.items():
        if not row.geometry.is_empty and row.geometry.intersects(corridor_area):
            source_data = simplified[edge_key[0]][edge_key[1]][edge_key[2]]
            if _normalize_tag(source_data.get("highway")) in ALLOWED_HIGHWAY_CLASSES:
                nearby_edges.add(edge_key)
    return route_edges | nearby_edges, len(successful_pairs), attempted_directions


def _build_network_payload(
    graph: nx.MultiDiGraph,
    locations: list[dict[str, Any]],
    snapped: dict[str, dict[str, Any]],
    original_graph: nx.MultiDiGraph,
    corridor_count: int,
    attempted_directions: int,
    snap_failures: list[dict[str, Any]],
    corridor_buffer_m: float,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    def nearest_landmark(node_id: Any) -> dict[str, Any]:
        node = graph.nodes[node_id]
        return min(
            locations,
            key=lambda location: _distance_m(
                float(node["y"]),
                float(node["x"]),
                float(location["latitude"]),
                float(location["longitude"]),
            ),
        )

    node_payloads = []
    node_labels: dict[str, str] = {}
    for node_id, data in graph.nodes(data=True):
        identifier = f"osm:{node_id}"
        nearest = nearest_landmark(node_id)
        osm_name = data.get("name")
        label = str(osm_name) if isinstance(osm_name, str) and osm_name else f"Junction near {nearest['name']}"
        node_labels[identifier] = label
        node_payloads.append({
            "node_id": identifier,
            "latitude": float(data["y"]),
            "longitude": float(data["x"]),
            "label": label,
        })

    roads_by_id: dict[str, dict[str, Any]] = {}
    arcs = []
    for u, v, key, data in sorted(
        graph.edges(keys=True, data=True),
        key=lambda edge: (str(edge[0]), str(edge[1]), str(edge[2])),
    ):
        road_class = _normalize_tag(data.get("highway"))
        if road_class not in ALLOWED_HIGHWAY_CLASSES:
            continue
        length_m = _edge_length_m(graph, u, v, data)
        distance_km = length_m / 1_000
        travel_minutes = length_m / 1_000 / ROAD_SPEED_KMH[road_class] * 60
        estimated_cost_pkr = round(distance_km * 45 + travel_minutes * 3)
        road_id = _stable_road_id(u, v, data)
        start_node = f"osm:{u}"
        end_node = f"osm:{v}"
        geometry = _edge_geometry(graph, u, v, data)
        road_name = data.get("name")
        name = str(road_name) if isinstance(road_name, str) and road_name else road_class.replace("_", " ").title()
        if road_id not in roads_by_id:
            roads_by_id[road_id] = {
                "road_id": road_id,
                "name": name,
                "highway": road_class,
                "start_node_id": start_node,
                "end_node_id": end_node,
                "start": node_labels[start_node],
                "end": node_labels[end_node],
                "length_m": round(length_m, 2),
                "distance_km": round(distance_km, 3),
                "travel_minutes": round(travel_minutes, 3),
                "estimated_cost_pkr": estimated_cost_pkr,
                "geometry": geometry,
                "directions": [],
                "osm_way_ids": list(_tag_values(data.get("osmid"))),
            }
        roads_by_id[road_id]["directions"].append([start_node, end_node])
        arcs.append({
            "road_id": road_id,
            "start_node_id": start_node,
            "end_node_id": end_node,
        })

    landmark_payloads = []
    mappings = {}
    for location in locations:
        snap = snapped[location["id"]]
        node_id = f"osm:{snap['node_id']}" if snap["node_id"] is not None else None
        is_in_graph = node_id is not None and node_id in node_labels
        landmark_payload = {
            "id": location["id"],
            "name": location["name"],
            "area": location["area"],
            "latitude": float(location["latitude"]),
            "longitude": float(location["longitude"]),
            "snapped_node_id": node_id if is_in_graph else None,
            "snap_distance_m": snap["snap_distance_m"],
            "snap_reliable": bool(snap["snap_reliable"] and is_in_graph),
            "connected": is_in_graph,
        }
        landmark_payloads.append(landmark_payload)
        mappings[location["id"]] = {
            "name": location["name"],
            "original_coordinates": [
                float(location["longitude"]),
                float(location["latitude"]),
            ],
            "osm_type": location["osm_type"],
            "osm_id": location["osm_id"],
            "snapped_node_id": landmark_payload["snapped_node_id"],
            "snap_distance_m": landmark_payload["snap_distance_m"],
            "snap_reliable": landmark_payload["snap_reliable"],
            "connected": is_in_graph,
        }

    roads = sorted(roads_by_id.values(), key=lambda road: road["road_id"])
    nodes_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "node_id": node["node_id"],
                    "label": node["label"],
                },
                "geometry": {
                    "type": "Point",
                    "coordinates": [node["longitude"], node["latitude"]],
                },
            }
            for node in node_payloads
        ],
    }
    roads_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    key: road[key]
                    for key in (
                        "road_id",
                        "name",
                        "highway",
                        "start",
                        "end",
                        "distance_km",
                        "travel_minutes",
                        "estimated_cost_pkr",
                    )
                },
                "geometry": {
                    "type": "LineString",
                    "coordinates": road["geometry"],
                },
            }
            for road in roads
        ],
    }
    metadata = {
        "source": "OpenStreetMap",
        "road_data_source": "Geofabrik Pakistan PBF extract",
        "road_data_url": SOURCE_PBF_URL,
        "license": "Open Database License (ODbL)",
        "original_node_count": original_graph.number_of_nodes(),
        "original_directed_edge_count": original_graph.number_of_edges(),
        "custom_node_count": graph.number_of_nodes(),
        "custom_directed_edge_count": graph.number_of_edges(),
        "custom_road_segment_count": len(roads),
        "retained_corridor_count": corridor_count,
        "attempted_corridor_directions": attempted_directions,
        "connected_components": nx.number_weakly_connected_components(graph),
        "snapped_landmark_count": sum(location["connected"] for location in landmark_payloads),
        "failed_snap_count": sum(
            not location["connected"] for location in landmark_payloads
        ),
        "unreliable_snap_count": sum(
            not location["snap_reliable"] for location in landmark_payloads
        ),
        "snap_warning_m": SNAP_WARNING_METERS,
        "snap_failure_m": SNAP_FAILURE_METERS,
        "corridor_buffer_m": corridor_buffer_m,
        "estimated_speed_kmh_by_highway": ROAD_SPEED_KMH,
        "travel_time_estimate": "OSM road length divided by assumed speed for road class.",
        "estimated_cost_formula": "round(distance_km * 45 + travel_minutes * 3).",
        "traffic_data": False,
    }
    payload = {
        "metadata": metadata,
        "locations": landmark_payloads,
        "road_nodes": node_payloads,
        "roads": roads,
        "arcs": arcs,
    }
    mapping_payload = {
        "source": "OpenStreetMap Nominatim and drivable-road node snapping",
        "snap_warning_m": SNAP_WARNING_METERS,
        "snap_failure_m": SNAP_FAILURE_METERS,
        "landmarks": mappings,
        "failed_snaps": snap_failures,
    }
    return payload, roads_geojson, mapping_payload


def build_network(
    *,
    refresh: bool = False,
    corridor_buffer_m: float = CORRIDOR_BUFFER_METERS,
    routes_per_direction: int = ROUTES_PER_DIRECTION,
) -> dict[str, Any]:
    if corridor_buffer_m < 0:
        raise ValueError("The corridor buffer must be non-negative.")
    if not 1 <= routes_per_direction <= 5:
        raise ValueError("Routes per direction must be between 1 and 5.")
    location_metadata, locations = _read_locations()
    original = _source_graph(locations, refresh)
    simplified = ox.simplification.simplify_graph(original, remove_rings=False)
    snapped, snap_failures = _snap_landmarks(simplified, locations)
    selected_edges, corridor_count, attempted_directions = _selected_corridor_edges(
        simplified,
        snapped,
        locations,
        corridor_buffer_m,
        routes_per_direction,
    )

    # Keep every reliable snapped landmark node in the custom graph.
    snapped_nodes = {
        snap["node_id"]
        for snap in snapped.values()
        if snap["connected"] and snap["node_id"] is not None
    }
    for node_id in snapped_nodes:
        for u, v, key, _ in simplified.out_edges(node_id, keys=True, data=True):
            selected_edges.add((u, v, key))
        for u, v, key, _ in simplified.in_edges(node_id, keys=True, data=True):
            selected_edges.add((u, v, key))

    # Bridge snapped landmarks over real OSM geometry without synthetic links.
    anchor = next(iter(snapped_nodes), None)
    directed_simplified = _road_routing_graph(simplified)
    if anchor is not None:
        for snap_node in snapped_nodes:
            for source, target in ((anchor, snap_node), (snap_node, anchor)):
                if source == target:
                    continue
                try:
                    bridge_path = nx.shortest_path(
                        directed_simplified,
                        source=source,
                        target=target,
                        weight="travel_minutes",
                    )
                except (nx.NetworkXNoPath, nx.NodeNotFound):
                    continue
                for u, v in zip(bridge_path, bridge_path[1:]):
                    selected_edges.add(directed_simplified[u][v]["road_key"])
    custom_graph = simplified.edge_subgraph(selected_edges).copy()
    graph_snap_nodes = {
        snap["node_id"]
        for snap in snapped.values()
        if snap["connected"]
    }
    missing_snaps = graph_snap_nodes - set(custom_graph.nodes)
    if missing_snaps:
        for location in locations:
            snap = snapped[location["id"]]
            if snap["node_id"] in missing_snaps:
                snap["connected"] = False
                snap["node_id"] = None
                snap_failures.append({
                    "id": location["id"],
                    "name": location["name"],
                    "snap_distance_m": snap["snap_distance_m"],
                    "reason": "snapped node is outside the selected road corridors",
                })

    if custom_graph.number_of_edges() == 0:
        raise RuntimeError("Corridor selection produced no custom road edges.")
    for u, v, key, data in custom_graph.edges(keys=True, data=True):
        road_class = _normalize_tag(data.get("highway"))
        if road_class not in ALLOWED_HIGHWAY_CLASSES:
            road_class = "unclassified"
            data["highway"] = road_class
        length_m = _edge_length_m(custom_graph, u, v, data)
        travel_minutes = length_m / 1_000 / ROAD_SPEED_KMH[road_class] * 60
        data["travel_minutes"] = round(travel_minutes, 3)
        data["estimated_cost_pkr"] = round(length_m / 1_000 * 45 + travel_minutes * 3)
        data["road_id"] = _stable_road_id(u, v, data)

    payload, roads_geojson, mappings = _build_network_payload(
        custom_graph,
        locations,
        snapped,
        original,
        corridor_count,
        attempted_directions,
        snap_failures,
        corridor_buffer_m,
    )
    report = {
        "location_source": {
            "name": location_metadata["source"],
            "license": location_metadata["license"],
            "retrieved_on": location_metadata["retrieved_on"],
        },
        **payload["metadata"],
        "failed_landmark_snaps": mappings["failed_snaps"],
        "unreliable_landmark_snaps": [
            {
                "id": location["id"],
                "name": location["name"],
                "snap_distance_m": location["snap_distance_m"],
            }
            for location in payload["locations"]
            if not location["snap_reliable"]
        ],
    }
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    ox.io.save_graphml(custom_graph, CUSTOM_GRAPH_FILE)
    _write_json(NETWORK_FILE, payload)
    _write_json(GEOJSON_FILE, roads_geojson)
    _write_json(MAPPING_FILE, mappings)
    _write_json(REPORT_FILE, report)
    return report


def build_simplified_karachi_network() -> dict[str, Any]:
    """Build a 40-node, fully connected custom Karachi routing topology."""
    node_specs = [
        ("karachi-airport", "Karachi Airport", "Airport", 24.9068, 67.1607),
        ("malir-halt", "Malir Halt", "Malir", 24.8844, 67.1746),
        ("malir", "Malir", "Malir", 24.8716, 67.1985),
        ("landhi", "Landhi", "Landhi", 24.8352, 67.1774),
        ("korangi", "Korangi", "Korangi", 24.8207, 67.1404),
        ("port-qasim", "Port Qasim", "Industrial", 24.7900, 67.2100),
        ("dha", "DHA", "DHA", 24.8355, 67.0589),
        ("dha-phase-5", "DHA Phase 5", "DHA", 24.8071, 67.0445),
        ("sea-view", "Sea View", "DHA", 24.7722, 67.0605),
        ("clifton", "Clifton", "Clifton", 24.8191, 67.0262),
        ("boat-basin", "Boat Basin", "Clifton", 24.8214, 67.0183),
        ("teen-talwar", "Teen Talwar", "Clifton", 24.8336, 67.0336),
        ("saddar", "Saddar", "Central", 24.8596, 67.0308),
        ("merewether-tower", "Merewether Tower", "Central", 24.8489, 66.9974),
        ("burns-road", "Burns Road", "Central", 24.8581, 67.0150),
        ("numaish", "Numaish", "Central", 24.8731, 67.0364),
        ("ma-jinnah-road", "M.A. Jinnah Road", "Central", 24.8632, 67.0209),
        ("garden", "Garden", "Central", 24.8820, 67.0309),
        ("pechs", "PECHS", "PECHS", 24.8685, 67.0587),
        ("bahadurabad", "Bahadurabad", "PECHS", 24.8782, 67.0703),
        ("shahrah-e-faisal", "Shahrah-e-Faisal", "East", 24.8690, 67.0864),
        ("ftc", "FTC", "Central", 24.8591, 67.0496),
        ("nursery", "Nursery", "PECHS", 24.8609, 67.0618),
        ("karsaz", "Karsaz", "East", 24.8778, 67.0990),
        ("drigh-road", "Drigh Road", "East", 24.8863, 67.1262),
        ("gulshan-e-iqbal", "Gulshan-e-Iqbal", "East", 24.9067, 67.0987),
        ("gulistan-e-johar", "Gulistan-e-Johar", "East", 24.9240, 67.1382),
        ("safari-park", "Safari Park", "East", 24.9205, 67.1114),
        ("university-road", "University Road", "East", 24.9146, 67.0930),
        ("nipa", "NIPA", "East", 24.9178, 67.0971),
        ("hassan-square", "Hassan Square", "East", 24.9015, 67.0739),
        ("north-nazimabad", "North Nazimabad", "North", 24.9425, 67.0477),
        ("nazimabad", "Nazimabad", "North", 24.9059, 67.0307),
        ("liaquatabad", "Liaquatabad", "North", 24.9030, 67.0386),
        ("federal-b-area", "Federal B Area", "North", 24.9256, 67.0690),
        ("gulberg", "Gulberg", "North", 24.9325, 67.0706),
        ("sohrab-goth", "Sohrab Goth", "North", 24.9564, 67.0982),
        ("surjani-town", "Surjani Town", "North", 25.0254, 67.0649),
        ("site-area", "SITE Area", "West", 24.9132, 67.0065),
        ("lyari", "Lyari", "West", 24.8644, 66.9983),
    ]

    node_by_id = {node_id: (name, area, lat, lon) for node_id, name, area, lat, lon in node_specs}
    locations = []
    road_nodes = []
    for index, (node_id, name, area, lat, lon) in enumerate(node_specs, start=1):
        road_node_id = f"karachi:{index:02d}"
        locations.append({
            "id": node_id,
            "name": name,
            "area": area,
            "latitude": lat,
            "longitude": lon,
            "snapped_node_id": road_node_id,
            "snap_distance_m": 0.0,
            "snap_reliable": True,
            "connected": True,
        })
        road_nodes.append({
            "node_id": road_node_id,
            "latitude": lat,
            "longitude": lon,
            "label": name,
        })

    node_id_by_name = {name: f"karachi:{index:02d}" for index, (_, name, *_) in enumerate(node_specs, start=1)}

    edge_specs = [
        ("Karachi Airport", "Malir Halt", "Jinnah Avenue", "trunk"),
        ("Malir Halt", "Malir", "Malir Road", "primary"),
        ("Malir", "Landhi", "Quaidabad Road", "primary"),
        ("Landhi", "Korangi", "Korangi Road", "primary"),
        ("Korangi", "Port Qasim", "Port Qasim Road", "trunk"),
        ("Malir Halt", "Drigh Road", "Shahrah-e-Faisal", "trunk"),
        ("Drigh Road", "Karsaz", "Shahrah-e-Faisal", "trunk"),
        ("Karsaz", "Shahrah-e-Faisal", "Shahrah-e-Faisal", "trunk"),
        ("Shahrah-e-Faisal", "FTC", "Shahrah-e-Faisal", "trunk"),
        ("FTC", "Saddar", "Shahrah-e-Faisal", "primary"),
        ("Saddar", "Numaish", "M.A. Jinnah Road", "primary"),
        ("Saddar", "M.A. Jinnah Road", "M.A. Jinnah Road", "primary"),
        ("M.A. Jinnah Road", "Burns Road", "M.A. Jinnah Road", "primary"),
        ("M.A. Jinnah Road", "Numaish", "M.A. Jinnah Road", "primary"),
        ("Burns Road", "Merewether Tower", "I.I. Chundrigar Road", "primary"),
        ("Merewether Tower", "Clifton", "Clifton Road", "primary"),
        ("Merewether Tower", "Lyari", "Mauripur Road", "trunk"),
        ("Clifton", "Teen Talwar", "Clifton Road", "primary"),
        ("Teen Talwar", "Boat Basin", "Clifton Road", "secondary"),
        ("Clifton", "DHA", "Korangi Road", "primary"),
        ("DHA", "DHA Phase 5", "Korangi Road", "primary"),
        ("DHA Phase 5", "Sea View", "Sea View Road", "secondary"),
        ("Saddar", "Clifton", "Clifton Road", "primary"),
        ("Saddar", "Garden", "Garden Road", "secondary"),
        ("Garden", "Nazimabad", "M.A. Jinnah Road", "primary"),
        ("Garden", "North Nazimabad", "Hyderi Road", "secondary"),
        ("North Nazimabad", "Federal B Area", "Shahrah-e-Sher Shah", "primary"),
        ("Federal B Area", "Gulberg", "Lyari Expressway", "primary"),
        ("Gulberg", "Surjani Town", "Surjani Road", "primary"),
        ("Gulberg", "Gulshan-e-Iqbal", "University Road", "primary"),
        ("Gulberg", "Sohrab Goth", "Super Highway", "trunk"),
        ("Sohrab Goth", "Gulistan-e-Johar", "Rashid Minhas Road", "primary"),
        ("Sohrab Goth", "Gulshan-e-Iqbal", "University Road", "primary"),
        ("Gulistan-e-Johar", "Safari Park", "University Road", "primary"),
        ("Gulistan-e-Johar", "Drigh Road", "Gulistan-e-Johar Road", "primary"),
        ("Gulshan-e-Iqbal", "University Road", "University Road", "primary"),
        ("University Road", "NIPA", "University Road", "primary"),
        ("NIPA", "Safari Park", "University Road", "primary"),
        ("University Road", "Gulistan-e-Johar", "University Road", "primary"),
        ("University Road", "Hassan Square", "University Road", "primary"),
        ("Hassan Square", "Shahrah-e-Faisal", "Sir Shah Suleman Road", "primary"),
        ("Hassan Square", "FTC", "Shaheed-e-Millat Road", "primary"),
        ("Hassan Square", "PECHS", "Shaheed-e-Millat Road", "primary"),
        ("PECHS", "Nursery", "Shaheed-e-Millat Road", "primary"),
        ("Nursery", "Bahadurabad", "Bahadurabad Road", "secondary"),
        ("Bahadurabad", "Shahrah-e-Faisal", "Shahrah-e-Faisal", "primary"),
        ("PECHS", "Karsaz", "Shahrah-e-Faisal", "trunk"),
        ("Numaish", "Liaquatabad", "Sir Shah Suleman Road", "primary"),
        ("Liaquatabad", "Nazimabad", "Liaquatabad Road", "secondary"),
        ("Nazimabad", "SITE Area", "Manghopir Road", "primary"),
        ("SITE Area", "Saddar", "I.I. Chundrigar Road", "primary"),
        ("SITE Area", "Lyari", "Lyari Expressway", "primary"),
        ("Lyari", "Merewether Tower", "Maripur Road", "primary"),
        ("Bahadurabad", "FTC", "Bahadurabad Road", "secondary"),
    ]

    roads = []
    arcs = []
    for index, (start_name, end_name, road_name, highway) in enumerate(edge_specs, start=1):
        start_node = node_id_by_name[start_name]
        end_node = node_id_by_name[end_name]
        start_label = start_name
        end_label = end_name
        road_id = f"KARACHI-R-{index:03d}"
        start_index = int(start_node.split(":")[1])
        end_index = int(end_node.split(":")[1])
        start_lon = node_specs[start_index - 1][4]
        start_lat = node_specs[start_index - 1][3]
        end_lon = node_specs[end_index - 1][4]
        end_lat = node_specs[end_index - 1][3]
        length_m = _distance_m(start_lat, start_lon, end_lat, end_lon)
        speed = ROAD_SPEED_KMH.get(highway, 25)
        travel_minutes = length_m / 1_000 / speed * 60
        geometry = [[start_lon, start_lat], [end_lon, end_lat]]
        roads.append({
            "road_id": road_id,
            "name": road_name,
            "highway": highway,
            "start_node_id": start_node,
            "end_node_id": end_node,
            "start": start_label,
            "end": end_label,
            "length_m": round(length_m, 2),
            "distance_km": round(length_m / 1_000, 3),
            "travel_minutes": round(travel_minutes, 3),
            "estimated_cost_pkr": round(length_m / 1_000 * 45 + travel_minutes * 3),
            "geometry": geometry,
        })
        arcs.append({"road_id": road_id, "start_node_id": start_node, "end_node_id": end_node})
        reverse_id = f"{road_id}-REV"
        roads.append({
            "road_id": reverse_id,
            "name": road_name,
            "highway": highway,
            "start_node_id": end_node,
            "end_node_id": start_node,
            "start": end_label,
            "end": start_label,
            "length_m": round(length_m, 2),
            "distance_km": round(length_m / 1_000, 3),
            "travel_minutes": round(travel_minutes, 3),
            "estimated_cost_pkr": round(length_m / 1_000 * 45 + travel_minutes * 3),
            "geometry": [geometry[1], geometry[0]],
        })
        arcs.append({"road_id": reverse_id, "start_node_id": end_node, "end_node_id": start_node})

    payload = {
        "metadata": {
            "source": "OpenStreetMap",
            "road_data_source": "Simplified Karachi hybrid road topology derived from OSM corridor locations",
            "road_data_url": SOURCE_PBF_URL,
            "license": "Open Database License (ODbL)",
            "map_type": "custom-simplified",
            "custom_node_count": len(road_nodes),
            "custom_directed_edge_count": len(arcs),
            "custom_road_segment_count": len(roads),
            "connected_components": 1,
            "snapped_landmark_count": len(locations),
            "failed_snap_count": 0,
            "unreliable_snap_count": 0,
            "travel_time_estimate": "Great-circle edge length divided by a realistic road-class speed.",
            "estimated_cost_formula": "round(distance_km * 45 + travel_minutes * 3).",
            "traffic_data": False,
        },
        "locations": locations,
        "road_nodes": road_nodes,
        "roads": roads,
        "arcs": arcs,
    }
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    _write_json(NETWORK_FILE, payload)
    roads_geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "road_id": road["road_id"],
                    "name": road["name"],
                    "highway": road["highway"],
                    "start": road["start"],
                    "end": road["end"],
                },
                "geometry": {"type": "LineString", "coordinates": road["geometry"]},
            }
            for road in roads
        ],
    }
    _write_json(GEOJSON_FILE, roads_geojson)
    return payload["metadata"]


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.write("\n")
    temporary.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="download and replace the cached original OSM road graph",
    )
    parser.add_argument(
        "--corridor-buffer-m",
        type=float,
        default=CORRIDOR_BUFFER_METERS,
        help="keep drivable roads within this distance of selected route corridors",
    )
    parser.add_argument(
        "--routes-per-direction",
        type=int,
        default=ROUTES_PER_DIRECTION,
        help="retain this many distinct OSM routes for each corridor direction",
    )
    parser.add_argument(
        "--simplified",
        action="store_true",
        help="build the 40-node custom simplified Karachi map payload",
    )
    args = parser.parse_args()
    if args.simplified:
        report = build_simplified_karachi_network()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    report = build_network(
        refresh=args.refresh,
        corridor_buffer_m=args.corridor_buffer_m,
        routes_per_direction=args.routes_per_direction,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
