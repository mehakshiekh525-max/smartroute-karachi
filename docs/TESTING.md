# Testing

The project has an existing Python `unittest` suite in
`tests/test_road_network.py`.

## Build the graph and run the suite

From the project root:

```powershell
python scripts/build_karachi_network.py
python -m unittest discover -s tests -v
```

The tests cover all 40 landmarks, OSM road geometries, directed traversal,
one-way restrictions, route objectives, closure behavior, route metrics,
search traces, comparison output, and Flask network/route/closure APIs.
The graph build requires network access only when the original OSM graph is
not already cached.

## Manual application check

Start the app using its existing command:

```powershell
python app.py
```

Open `http://127.0.0.1:5000`. The JSON health endpoint is available at
`/api/health`. Other application endpoints include `/api/network`,
`/api/algorithms`, `/api/route`, `/api/compare`, and `/api/closures`.

The test suite is Python-only; it does not compile or test
`algorithms/main.cpp`, which is empty. It also does not replace browser-based
manual checks of the interactive frontend.
