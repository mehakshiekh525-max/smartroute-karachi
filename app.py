"""Flask entry point for the SmartRoute Karachi academic demo."""

from __future__ import annotations

from threading import RLock

from flask import Flask, jsonify, render_template, request

from backend.smartroute.road_network import (
    ALGORITHMS,
    LOCATIONS,
    NETWORK,
    ROAD_BY_ID,
    ROADS,
    UnknownAlgorithmError,
    UnknownLocationError,
    alternative_routes,
    network_payload,
    route_metrics,
    search,
)


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder="frontend/templates",
        static_folder="frontend/static",
    )
    app.config["ROAD_STATE"] = {"closed": set(), "lock": RLock()}
    app.config["ROAD_NETWORK"] = NETWORK

    def closed_snapshot() -> set[str]:
        state = app.config["ROAD_STATE"]
        with state["lock"]:
            return set(state["closed"])

    def report_for(result, active_closures: int):
        encountered = set(result.discovered_nodes) | set(result.expanded_nodes)
        metrics = route_metrics(result.road_ids, NETWORK)
        return {
            "visited_count": len(encountered),
            "discovered_count": len(set(result.discovered_nodes)),
            "expanded_count": len(set(result.expanded_nodes)),
            "unexplored_count": max(0, len(NETWORK.road_nodes) - len(encountered)),
            "search_steps": len(result.trace),
            "destination_found": bool(result.path),
            "execution_time_ms": result.execution_time_ms,
            "final_path_length": metrics["segments"],
            "distance_km": metrics["distance_km"],
            "travel_minutes": metrics["travel_minutes"],
            "estimated_cost_pkr": metrics["estimated_cost_pkr"],
            "active_road_closures": active_closures,
            "visited_nodes": list(result.discovered_nodes),
            "expanded_nodes": list(result.expanded_nodes),
        }

    def location_sequence(result) -> list[str]:
        if not result.path:
            return []
        names_by_node = {
            location.snapped_node_id: location.name
            for location in LOCATIONS
            if location.snapped_node_id
        }
        return [
            names_by_node.get(node, NETWORK.node_label(node))
            for node in result.path
        ]

    def route_sequence(start: str, destination: str, route: dict) -> list[str]:
        if start == destination:
            return [start]
        names_by_node = {
            location.snapped_node_id: location.name
            for location in LOCATIONS
            if location.snapped_node_id
        }
        return [
            names_by_node.get(node, NETWORK.node_label(node))
            for node in route["node_path"]
        ]

    @app.get("/")
    def dashboard():
        return render_template("index.html")

    @app.get("/api/network")
    def get_network():
        return jsonify(network_payload(closed_snapshot(), NETWORK))

    @app.post("/api/closures")
    def update_closures():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "A JSON object is required."}), 400
        operation = body.get("operation")
        road_ids = body.get("road_ids", [])
        if not isinstance(operation, str) or operation not in {"close", "open", "open_all", "reset"}:
            return jsonify({"error": "Choose close, open, open_all, or reset."}), 400
        if operation in {"close", "open"}:
            if not isinstance(road_ids, list) or not all(
                isinstance(road_id, str) for road_id in road_ids
            ):
                return jsonify({"error": "road_ids must be a list of road identifiers."}), 400
            unknown = sorted(set(road_ids) - ROAD_BY_ID.keys())
            if unknown:
                return jsonify({"error": f"Unknown road identifier(s): {', '.join(unknown)}"}), 400
        state = app.config["ROAD_STATE"]
        with state["lock"]:
            if operation == "close":
                state["closed"].update(road_ids)
            elif operation == "open":
                state["closed"].difference_update(road_ids)
            else:
                state["closed"].clear()
            snapshot = set(state["closed"])
        return jsonify({
            "closed_road_ids": sorted(snapshot),
            "closed_count": len(snapshot),
            "network": network_payload(snapshot),
        })

    @app.post("/api/route")
    def get_route():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "A JSON object is required."}), 400
        start = body.get("start")
        destination = body.get("destination")
        algorithm = body.get("algorithm", "astar")
        if not isinstance(start, str) or not isinstance(destination, str):
            return jsonify({"error": "Select both a start and a destination."}), 400
        if not isinstance(algorithm, str) or algorithm not in ALGORITHMS:
            return jsonify({"error": f"Unknown algorithm: {algorithm}"}), 400
        closed = closed_snapshot()
        try:
            result = search(
                start,
                destination,
                algorithm=algorithm,
                closed_roads=closed,
                weight="time",
                network=NETWORK,
            )
            routes = alternative_routes(start, destination, closed, NETWORK)
        except (UnknownLocationError, UnknownAlgorithmError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        metrics = route_metrics(result.road_ids, NETWORK)
        return jsonify({
            "start": start,
            "destination": destination,
            "algorithm": algorithm,
            "algorithm_name": ALGORITHMS[algorithm],
            "path": location_sequence(result),
            "node_path": list(result.path),
            "road_ids": list(result.road_ids),
            "metrics": metrics,
            "visit_report": report_for(result, len(closed)),
            "discovered_nodes": list(result.discovered_nodes),
            "expanded_nodes": list(result.expanded_nodes),
            "trace": list(result.trace),
            "routes": routes,
            "error": None if result.path else (
                f"No open route connects {start} to {destination}. Reopen roads or choose another destination."
            ),
            "source": "OpenStreetMap",
            "simulated": False,
        })

    @app.post("/api/compare")
    def compare_algorithms():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "A JSON object is required."}), 400
        start = body.get("start")
        destination = body.get("destination")
        if not isinstance(start, str) or not isinstance(destination, str):
            return jsonify({"error": "Select both a start and a destination."}), 400
        try:
            closed = closed_snapshot()
            results = []
            for key, name in ALGORITHMS.items():
                result = search(
                    start,
                    destination,
                    key,
                    closed,
                    weight="time",
                    network=NETWORK,
                )
                metrics = route_metrics(result.road_ids, NETWORK)
                results.append({
                    "algorithm": key,
                    "algorithm_name": name,
                    "path": location_sequence(result),
                    "node_path": list(result.path),
                    "road_ids": list(result.road_ids),
                    "metrics": metrics,
                    "visit_report": report_for(result, len(closed)),
                    "discovered_count": len(set(result.discovered_nodes)),
                    "expanded_count": len(set(result.expanded_nodes)),
                    "visited_count": len(set(result.discovered_nodes) | set(result.expanded_nodes)),
                    "search_steps": len(result.trace),
                    "execution_time_ms": result.execution_time_ms,
                    "expanded_nodes": list(result.expanded_nodes),
                    "discovered_nodes": list(result.discovered_nodes),
                    "trace": list(result.trace),
                    "error": None if result.path else "No route available with current closures.",
                })
        except (UnknownLocationError, UnknownAlgorithmError, ValueError) as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"results": results, "closed_road_ids": sorted(closed)})

    @app.get("/api/algorithms")
    def get_algorithms():
        return jsonify({
            "algorithms": [
                {
                    "id": key,
                    "name": name,
                    "description": descriptions[key],
                    "optimal": key in {"ucs", "astar"},
                }
                for key, name in ALGORITHMS.items()
            ],
            "astar_heuristic": (
                "A* uses great-circle distance (or distance divided by the maximum "
                "assumed speed for time) as an admissible lower bound; the cost "
                "objective uses h(n)=0."
            ),
        })

    @app.get("/api/health")
    def health():
        return jsonify({
            "status": "ok",
            "locations": len(LOCATIONS),
            "roads": len(ROADS),
            "road_nodes": len(NETWORK.road_nodes),
            "source": "OpenStreetMap",
        })

    return app


descriptions = {
    "bfs": "Explores the network by connection depth. Finds a route with the fewest road segments, not necessarily the lowest travel time.",
    "dfs": "Follows one branch before backtracking. Useful for demonstrating traversal; it does not guarantee an optimal route.",
    "ucs": "Expands the currently cheapest accumulated OSM road travel-time path. Optimal for the positive estimated edge weights.",
    "greedy": "Prioritizes road nodes by straight-line geographical distance to the destination. It guides exploration but does not guarantee an optimal route.",
    "astar": "Combines accumulated OSM road cost with an admissible great-circle lower bound for distance and time. The estimated-cost objective uses h(n)=0.",
}

app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
