import unittest
import networkx as nx

from app import create_app
from backend.smartroute.road_network import (
    ALGORITHMS,
    NETWORK,
    RoadNetwork,
    alternative_routes,
    route_metrics,
    search,
)


EXPECTED_LANDMARKS = (
    "Karachi Airport", "Malir Halt", "Malir", "Landhi", "Korangi",
    "Port Qasim", "DHA", "DHA Phase 5", "Sea View", "Clifton",
    "Boat Basin", "Teen Talwar", "Saddar", "Merewether Tower",
    "Burns Road", "Numaish", "M.A. Jinnah Road", "Garden", "PECHS",
    "Bahadurabad", "Shahrah-e-Faisal", "FTC", "Nursery", "Karsaz",
    "Drigh Road", "Gulshan-e-Iqbal", "Gulistan-e-Johar", "Safari Park",
    "University Road", "NIPA", "Hassan Square", "North Nazimabad",
    "Nazimabad", "Liaquatabad", "Federal B Area", "Gulberg",
    "Sohrab Goth", "Surjani Town", "SITE Area", "Lyari",
)


def small_directed_network():
    locations = [
        {
            "id": "start",
            "name": "Start",
            "area": "Test",
            "latitude": 24.9,
            "longitude": 67.0,
            "snapped_node_id": "osm:1",
            "snap_distance_m": 0.0,
            "snap_reliable": True,
            "connected": True,
        },
        {
            "id": "goal",
            "name": "Goal",
            "area": "Test",
            "latitude": 24.91,
            "longitude": 67.01,
            "snapped_node_id": "osm:3",
            "snap_distance_m": 0.0,
            "snap_reliable": True,
            "connected": True,
        },
    ]
    road_nodes = [
        {
            "node_id": f"osm:{node_id}",
            "latitude": 24.9 + (node_id - 1) * 0.005,
            "longitude": 67.0 + (node_id - 1) * 0.005,
            "label": f"Node {node_id}",
        }
        for node_id in (1, 2, 3)
    ]
    roads = []
    arcs = []
    for index, (start, end) in enumerate((("osm:1", "osm:2"), ("osm:2", "osm:3")), start=1):
        road_id = f"R-{index}"
        roads.append({
            "road_id": road_id,
            "name": f"Road {index}",
            "highway": "residential",
            "start_node_id": start,
            "end_node_id": end,
            "start": start,
            "end": end,
            "length_m": 500.0,
            "distance_km": 0.5,
            "travel_minutes": 1.5,
            "estimated_cost_pkr": 27,
            "geometry": [[67.0, 24.9], [67.005, 24.905]],
        })
        arcs.append({
            "road_id": road_id,
            "start_node_id": start,
            "end_node_id": end,
        })
    return RoadNetwork({
        "metadata": {"source": "OpenStreetMap"},
        "locations": locations,
        "road_nodes": road_nodes,
        "roads": roads,
        "arcs": arcs,
    })


def parallel_route_network():
    locations = [
        {
            "id": "start",
            "name": "Start",
            "area": "Test",
            "latitude": 24.9,
            "longitude": 67.0,
            "snapped_node_id": "osm:1",
            "snap_distance_m": 0.0,
            "snap_reliable": True,
            "connected": True,
        },
        {
            "id": "goal",
            "name": "Goal",
            "area": "Test",
            "latitude": 24.91,
            "longitude": 67.01,
            "snapped_node_id": "osm:2",
            "snap_distance_m": 0.0,
            "snap_reliable": True,
            "connected": True,
        },
    ]
    road_costs = (
        ("R-fast", 3.0, 2.0, 141),
        ("R-short", 1.0, 30.0, 135),
        ("R-cheap", 2.0, 5.0, 105),
    )
    roads = [
        {
            "road_id": road_id,
            "name": road_id,
            "highway": "primary",
            "start_node_id": "osm:1",
            "end_node_id": "osm:2",
            "start": "Node 1",
            "end": "Node 2",
            "length_m": distance_km * 1_000,
            "distance_km": distance_km,
            "travel_minutes": travel_minutes,
            "estimated_cost_pkr": cost,
            "geometry": [[67.0, 24.9], [67.01, 24.91]],
        }
        for road_id, distance_km, travel_minutes, cost in road_costs
    ]
    return RoadNetwork({
        "metadata": {"source": "OpenStreetMap"},
        "locations": locations,
        "road_nodes": [
            {"node_id": "osm:1", "latitude": 24.9, "longitude": 67.0, "label": "Node 1"},
            {"node_id": "osm:2", "latitude": 24.91, "longitude": 67.01, "label": "Node 2"},
        ],
        "roads": roads,
        "arcs": [
            {
                "road_id": road["road_id"],
                "start_node_id": "osm:1",
                "end_node_id": "osm:2",
            }
            for road in roads
        ],
    })


class OSMRoadNetworkTests(unittest.TestCase):
    def test_exactly_40_ordered_landmarks_are_loaded(self):
        self.assertEqual(tuple(location.name for location in NETWORK.locations), EXPECTED_LANDMARKS)

    def test_api_route_path_matches_the_calculated_node_sequence(self):
        client = create_app().test_client()
        response = client.post("/api/route", json={
            "start": "Saddar",
            "destination": "Karachi Airport",
            "algorithm": "astar",
        })
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertIsNone(payload["error"])
        self.assertEqual(payload["path"][0], "Saddar")
        self.assertEqual(payload["path"][-1], "Karachi Airport")
        self.assertTrue(payload["routes"])

    def test_runtime_graph_has_osm_geometry_and_directed_arcs(self):
        self.assertEqual(len(NETWORK.road_nodes), 40)
        self.assertGreater(len(NETWORK.roads), 40)
        self.assertGreater(len(NETWORK.arcs), 0)
        self.assertEqual(NETWORK.metadata["source"], "OpenStreetMap")
        for road in NETWORK.roads.values():
            self.assertGreater(road.length_m, 0)
            self.assertGreaterEqual(len(road.geometry), 2)
            for longitude, latitude in road.geometry:
                self.assertGreaterEqual(longitude, 66.0)
                self.assertLessEqual(longitude, 68.0)
                self.assertGreaterEqual(latitude, 24.0)
                self.assertLessEqual(latitude, 26.0)
        for arc in NETWORK.arcs:
            self.assertIn(arc.road_id, NETWORK.roads)
            self.assertIn(arc.end_node_id, NETWORK.road_nodes)
            self.assertIn(arc, NETWORK.adjacency[arc.start_node_id])

    def test_custom_graph_is_fully_connected(self):
        graph = nx.DiGraph()
        graph.add_nodes_from(NETWORK.road_nodes)
        for arc in NETWORK.arcs:
            graph.add_edge(arc.start_node_id, arc.end_node_id)
        self.assertEqual(nx.number_weakly_connected_components(graph), 1)
        for start in NETWORK.locations:
            for destination in NETWORK.locations:
                if start.snapped_node_id == destination.snapped_node_id:
                    continue
                self.assertTrue(
                    nx.has_path(graph, start.snapped_node_id, destination.snapped_node_id),
                    f"No directed path from {start.name} to {destination.name}",
                )

    def test_all_searches_follow_real_open_directed_arcs(self):
        network = small_directed_network()
        for algorithm in ALGORITHMS:
            with self.subTest(algorithm=algorithm):
                result = search("Start", "Goal", algorithm, network=network)
                self.assertEqual(result.path, ("osm:1", "osm:2", "osm:3"))
                self.assertEqual(result.road_ids, ("R-1", "R-2"))
                self.assertEqual(result.trace[0]["action"], "start")
                self.assertEqual(result.trace[-1]["action"], "destination_found")
                self.assertTrue(all(
                    event["step"] == index
                    for index, event in enumerate(result.trace, start=1)
                ))

    def test_one_way_direction_and_closures_are_enforced(self):
        network = small_directed_network()
        reverse = search("Goal", "Start", "ucs", network=network)
        self.assertEqual(reverse.path, ())
        blocked = search("Start", "Goal", "ucs", {"R-2"}, network=network)
        self.assertEqual(blocked.path, ())
        self.assertEqual(
            alternative_routes("Start", "Goal", {"R-1"}, network),
            [],
        )

    def test_route_metrics_sum_physical_road_segments(self):
        network = small_directed_network()
        result = search("Start", "Goal", "ucs", network=network)
        self.assertEqual(
            route_metrics(result.road_ids, network),
            {
                "distance_km": 1.0,
                "travel_minutes": 3.0,
                "estimated_cost_pkr": 54,
                "segments": 2,
            },
        )

    def test_alternatives_cover_each_route_objective(self):
        routes = alternative_routes(
            "Start",
            "Goal",
            network=parallel_route_network(),
        )
        self.assertEqual(
            [(route["label"], route["road_ids"]) for route in routes],
            [
                ("Fastest", ["R-fast"]),
                ("Shortest", ["R-short"]),
                ("Lowest cost", ["R-cheap"]),
            ],
        )

    def test_identical_origin_destination_is_a_zero_distance_result(self):
        routes = alternative_routes("Teen Talwar", "Teen Talwar")
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["path"], ["Teen Talwar"])
        self.assertEqual(routes[0]["road_ids"], [])
        self.assertEqual(routes[0]["distance_km"], 0.0)
        self.assertEqual(routes[0]["travel_minutes"], 0.0)
        self.assertEqual(routes[0]["estimated_cost_pkr"], 0)

    def test_alternatives_are_distinct_and_exclude_closed_segments(self):
        locations = ("Teen Talwar", "Boat Basin")
        routes = alternative_routes(*locations)
        self.assertGreaterEqual(len(routes), 1)
        self.assertLessEqual(len(routes), 3)
        self.assertEqual(len({tuple(route["road_ids"]) for route in routes}), len(routes))
        for route in routes:
            self.assertTrue(route["road_ids"])
            self.assertTrue(all(road_id in NETWORK.roads for road_id in route["road_ids"]))


class RoadNetworkApiTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_network_api_exposes_osm_sources_and_landmark_snaps(self):
        response = self.client.get("/api/network")
        self.assertEqual(response.status_code, 200)
        payload = response.json
        self.assertEqual(payload["location_count"], 40)
        self.assertEqual(payload["source"], "OpenStreetMap")
        self.assertEqual(len(payload["locations"]), 40)
        self.assertTrue(all("snap_distance_m" in location for location in payload["locations"]))
        self.assertTrue(all(len(road["geometry"]) >= 2 for road in payload["roads"]))

    def test_route_and_comparison_apis_return_search_traces(self):
        route_response = self.client.post(
            "/api/route",
            json={
                "start": "Teen Talwar",
                "destination": "Boat Basin",
                "algorithm": "astar",
            },
        )
        self.assertEqual(route_response.status_code, 200)
        route = route_response.json
        self.assertTrue(route["road_ids"])
        self.assertEqual(route["trace"][-1]["action"], "destination_found")
        self.assertEqual(route["source"], "OpenStreetMap")

        comparison = self.client.post(
            "/api/compare",
            json={"start": "Saddar", "destination": "Merewether Tower"},
        )
        self.assertEqual(comparison.status_code, 200)
        self.assertEqual(
            {result["algorithm"] for result in comparison.json["results"]},
            set(ALGORITHMS),
        )

    def test_closure_api_updates_map_payload_and_blocks_all_roads(self):
        road_id = next(iter(NETWORK.roads))
        close_response = self.client.post(
            "/api/closures",
            json={"operation": "close", "road_ids": [road_id]},
        )
        self.assertEqual(close_response.status_code, 200)
        self.assertEqual(close_response.json["closed_count"], 1)
        closed_road = next(
            road for road in close_response.json["network"]["roads"]
            if road["road_id"] == road_id
        )
        self.assertEqual(closed_road["status"], "closed")

        block_all = self.client.post(
            "/api/closures",
            json={"operation": "close", "road_ids": list(NETWORK.roads)},
        )
        self.assertEqual(block_all.status_code, 200)
        route_response = self.client.post(
            "/api/route",
            json={"start": "Saddar", "destination": "Merewether Tower"},
        )
        self.assertEqual(route_response.status_code, 200)
        self.assertEqual(route_response.json["road_ids"], [])
        self.assertEqual(route_response.json["trace"][-1]["action"], "no_path")

    def test_health_reports_generated_network(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["locations"], 40)
        self.assertEqual(response.json["road_nodes"], len(NETWORK.road_nodes))
        self.assertEqual(response.json["source"], "OpenStreetMap")


if __name__ == "__main__":
    unittest.main()
