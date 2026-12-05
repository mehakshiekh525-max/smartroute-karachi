(() => {
  "use strict";

  const state = {
    network: null,
    algorithms: [],
    selectedRoute: null,
    routes: [],
    result: null,
    comparison: [],
    mapMode: "3d",
    showingTrace: false,
    playback: {
      events: [],
      index: -1,
      timer: null,
      playing: false,
      finished: false,
      speed: 1,
    },
    mapTheme: "light",
    mapView: "geography",
    routeSignature: null,
  };
  const pageTitles = {
    dashboard: "Karachi overview",
    planner: "Route planner",
    network: "Road network",
    closures: "Road closure manager",
    algorithms: "AI algorithms",
    visualizer: "Algorithm visualizer",
    comparison: "Algorithm comparison",
    about: "About the project",
  };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const MAP_STYLE = "https://tiles.openfreemap.org/styles/bright";
  const DARK_MAP_STYLE = "https://tiles.openfreemap.org/styles/dark";
  const MAP_CENTER = [67.03, 24.94];
  const MAP_ZOOM = 10.6;
  const mapInstances = new Map();

  async function api(url, options = {}) {
    const response = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status})`);
    return payload;
  }

  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (character) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[character]);
  }

  let toastTimer;
  function notify(message, error = false) {
    const toast = $("#toast");
    toast.textContent = message;
    toast.classList.toggle("error", error);
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3300);
  }

  function setPage(name) {
    $$(".page-view").forEach((view) => view.classList.toggle("active", view.id === `${name}View`));
    $$(".nav-item").forEach((item) => {
      const active = item.dataset.nav === name;
      item.classList.toggle("active", active);
      if (active) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    $("#pageTitle").textContent = pageTitles[name] || pageTitles.dashboard;
    document.body.classList.remove("sidebar-collapsed");
    if (name === "comparison" && state.comparison.length === 0) runComparison();
    renderMaps();
    window.requestAnimationFrame(() => {
      mapInstances.forEach((mapEntry) => mapEntry.map.resize());
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function locationSelectMarkup(locations, selected) {
    return locations.map((location) => (
      `<option value="${escapeHtml(location.name)}"${location.name === selected ? " selected" : ""}>${escapeHtml(location.name)} · ${escapeHtml(location.area)}</option>`
    )).join("");
  }

  function setValueIfDifferent(element, value) {
    if (element && element.value !== value) element.value = value;
  }

  function populateSelects() {
    if (!state.network) return;
    const locations = state.network.locations;
    const startDefault = "Karachi Airport";
    const destinationDefault = "Port Qasim";
    const startIds = ["dashboardStart", "plannerStart", "visualizerStart", "compareStart"];
    const destinationIds = ["dashboardDestination", "plannerDestination", "visualizerDestination", "compareDestination"];
    startIds.forEach((id) => {
      const element = $(`#${id}`);
      if (element) {
        const previous = element.value;
        element.innerHTML = locationSelectMarkup(locations, previous || startDefault);
        const validPrevious = locations.some((location) => location.name === previous);
        element.value = validPrevious ? previous : startDefault;
      }
    });
    destinationIds.forEach((id) => {
      const element = $(`#${id}`);
      if (element) {
        const previous = element.value;
        element.innerHTML = locationSelectMarkup(locations, previous || destinationDefault);
        const validPrevious = locations.some((location) => location.name === previous);
        element.value = validPrevious ? previous : destinationDefault;
      }
    });
    const algorithmOptions = state.algorithms.map((item) =>
      `<option value="${escapeHtml(item.id)}"${item.id === "astar" ? " selected" : ""}>${escapeHtml(item.name)}</option>`
    ).join("");
    ["dashboardAlgorithm", "plannerAlgorithm", "visualizerAlgorithm"].forEach((id) => {
      const element = $(`#${id}`);
      if (element) {
        const previous = element.value;
        element.innerHTML = algorithmOptions;
        if (previous) element.value = previous;
      }
    });
    const closureSelect = $("#closureRoads");
    const selected = new Set([...closureSelect.selectedOptions].map((option) => option.value));
    closureSelect.innerHTML = state.network.roads.map((road) => (
      `<option value="${escapeHtml(road.road_id)}"${selected.has(road.road_id) ? " selected" : ""}>${escapeHtml(road.road_id)} · ${escapeHtml(road.name)} · ${escapeHtml(road.start)} → ${escapeHtml(road.end)}${road.status === "closed" ? " · CLOSED" : ""}</option>`
    )).join("");
  }

  function syncPlannerFields() {
    const start = $("#dashboardStart").value;
    const destination = $("#dashboardDestination").value;
    const algorithm = $("#dashboardAlgorithm").value;
    ["plannerStart", "visualizerStart", "compareStart"].forEach((id) => setValueIfDifferent($(`#${id}`), start));
    ["plannerDestination", "visualizerDestination", "compareDestination"].forEach((id) => setValueIfDifferent($(`#${id}`), destination));
    setValueIfDifferent($("#plannerAlgorithm"), algorithm);
    setValueIfDifferent($("#visualizerAlgorithm"), algorithm);
  }

  function updateStats() {
    const network = state.network;
    if (!network) return;
    $("#locationCount").textContent = network.location_count;
    $("#roadCount").textContent = network.road_count;
    $("#activeCount").textContent = network.closed_count;
    $("#navClosureCount").textContent = network.closed_count;
    $("#closurePageCount").textContent = network.closed_count;
    $("#closedRoadPill").textContent = network.closed_count;
    $("#closureStatHint").textContent = network.closed_count
      ? `${network.road_count - network.closed_count} connections open`
      : "All roads available";
    $("#availableCount").textContent = state.routes.length || "—";
    $("#networkSummary").textContent =
    `${network.location_count} landmarks · ${network.road_node_count.toLocaleString()} road nodes · ${network.road_count.toLocaleString()} OSM segments · ${network.closed_count} closed`;
  }

  function renderClosureLists() {
    if (!state.network) return;
    const closed = state.network.roads.filter((road) => road.status === "closed");
    const itemMarkup = (road, includeButton = false) => `
      <div class="${includeButton ? "active-closure-row" : "closure-preview-item"}">
        <span>${includeButton ? `<strong>${escapeHtml(road.name)}</strong><small>${escapeHtml(road.road_id)} · ${road.distance_km.toFixed(1)} km</small>` : `${escapeHtml(road.name)} · ${escapeHtml(road.start)} → ${escapeHtml(road.end)}`}</span>
        ${includeButton ? `<button type="button" class="reopen-one" data-reopen-road="${escapeHtml(road.road_id)}">Reopen</button>` : "<i></i>"}
      </div>`;
    $("#dashboardClosures").innerHTML = closed.length
      ? closed.slice(0, 4).map((road) => itemMarkup(road)).join("")
        + (closed.length > 4 ? `<p class="empty-note">and ${closed.length - 4} more closed roads</p>` : "")
      : '<p class="empty-note">No roads are currently closed.</p>';
    $("#activeClosures").innerHTML = closed.length
      ? closed.map((road) => itemMarkup(road, true)).join("")
      : '<p class="empty-note">No active closures. All selected OSM roads are open.</p>';
  }

  function renderNetworkRows(query = "") {
    if (!state.network) return;
    const normalized = query.trim().toLowerCase();
    const roads = state.network.roads.filter((road) =>
      !normalized
      || road.road_id.toLowerCase().includes(normalized)
      || road.name.toLowerCase().includes(normalized)
      || road.highway.toLowerCase().includes(normalized)
      || road.start.toLowerCase().includes(normalized)
      || road.end.toLowerCase().includes(normalized));
    const displayedRoads = roads.slice(0, 500);
    const note = $(".table-note");
    if (note) {
      note.textContent = roads.length > displayedRoads.length
        ? `Showing 500 of ${roads.length} matching OSM road segments. Refine the search to see others.`
        : "Road lengths are from OSM; time and cost are estimates.";
    }
    $("#networkRows").innerHTML = displayedRoads.length ? displayedRoads.map((road) => `
      <tr>
        <td class="road-id">${escapeHtml(road.road_id)}</td>
        <td class="connection-cell">${escapeHtml(road.name)} <span aria-hidden="true">·</span> ${escapeHtml(road.start)} <span aria-hidden="true">→</span> ${escapeHtml(road.end)}</td>
        <td>${road.distance_km.toFixed(1)} km</td>
        <td>${Number(road.travel_minutes).toFixed(1)} min</td>
        <td>PKR ${road.estimated_cost_pkr.toLocaleString()}</td>
        <td><span class="status-pill${road.status === "closed" ? " closed" : ""}"><i></i>${road.status === "closed" ? "Closed" : "Open"}</span></td>
      </tr>`).join("")
      : '<tr><td colspan="6" class="empty-table">No roads match this search.</td></tr>';
  }

  function renderAlgorithmCards(payload) {
    state.algorithms = payload.algorithms;
    $("#heuristicText").textContent = payload.astar_heuristic;
    const symbols = { bfs: "BFS", dfs: "DFS", ucs: "UCS", greedy: "GB", astar: "A*" };
    $("#algorithmCards").innerHTML = payload.algorithms.map((algorithm) => `
      <article class="surface algorithm-card">
        <div class="algorithm-card-head"><span class="algorithm-symbol">${symbols[algorithm.id]}</span><div><p class="eyebrow">SEARCH METHOD</p><h3>${escapeHtml(algorithm.name)}</h3></div></div>
        <p>${escapeHtml(algorithm.description)}</p>
        <span class="algorithm-badge${algorithm.optimal ? " optimal" : ""}">${algorithm.optimal ? "Optimal for weighted search" : "Traversal strategy"}</span>
      </article>`).join("");
  }

  function routeCardMarkup(route, index) {
    const selected = state.selectedRoute && state.selectedRoute.path.join("|") === route.path.join("|");
    const sequence = route.path.join("  →  ");
    return `
      <button type="button" class="route-option${selected ? " selected" : ""}" data-route-index="${index}" aria-pressed="${selected}">
        <span class="route-option-head"><span class="route-type">${escapeHtml(route.label)}</span><span class="route-index">0${index + 1}</span></span>
        <span class="route-sequence">${escapeHtml(sequence)}</span>
        <span class="route-metrics">
          <span><strong>${Number(route.distance_km).toFixed(1)} km</strong>Distance</span>
          <span><strong>${route.travel_minutes} min</strong>Est. time</span>
          <span><strong>PKR ${Number(route.estimated_cost_pkr).toLocaleString()}</strong>Est. cost</span>
        </span>
        <span class="route-sequence">${route.segments} road segments · select to highlight</span>
      </button>`;
  }

  function renderRoutes() {
    const containers = [$("#dashboardRoutes"), $("#plannerRoutes")];
    if (!state.routes.length) {
      const emptyMessage = state.playback.events.length && !state.playback.finished
        ? "Search is in progress. Valid route options appear when the destination is reached."
        : state.result?.error
          ? escapeHtml(state.result.error)
          : "No open route is available for these locations. Reopen roads or select different locations.";
      containers.forEach((container) => {
        if (container) container.innerHTML = `<div class="empty-state">${emptyMessage}</div>`;
      });
      $("#availableCount").textContent = state.playback.events.length && !state.playback.finished ? "—" : "0";
      const routeNote = state.playback.events.length && !state.playback.finished
        ? "Search in progress…"
        : state.result?.error || "No route available.";
      $("#dashboardRouteNote").textContent = routeNote;
      $("#plannerRouteNote").textContent = routeNote;
      return;
    }
    containers.forEach((container) => {
      if (container) container.innerHTML = state.routes.map(routeCardMarkup).join("");
    });
    const resultText = `${state.routes.length} distinct path${state.routes.length === 1 ? "" : "s"} · ${state.result?.algorithm_name || "route search"}`;
    $("#dashboardRouteNote").textContent = resultText;
    $("#plannerRouteNote").textContent = resultText;
    $("#availableCount").textContent = state.routes.length;
  }

  const actionLabels = {
    start: "Start search",
    expanded: "Explored",
    discovered: "Discovered",
    frontier_updated: "Frontier updated",
    destination_found: "Destination found",
    no_path: "Search ended",
  };
  const algorithmSymbols = { bfs: "BFS", dfs: "DFS", ucs: "UCS", greedy: "GB", astar: "A*" };
  const algorithmColors = {
    bfs: "#4588ce",
    dfs: "#9673d6",
    ucs: "#15936f",
    greedy: "#e99239",
    astar: "#40556f",
  };

  function formatExecutionTime(milliseconds) {
    if (milliseconds < 1) return `${(milliseconds * 1000).toFixed(1)} µs`;
    return `${milliseconds.toFixed(3)} ms`;
  }

  function renderTimeline() {
    const events = state.playback.events;
    $("#traceCount").textContent = events.length;
    if (!events.length) {
      $("#timelineRows").innerHTML = '<tr><td colspan="4" class="empty-table">Start a search to load actual trace events.</td></tr>';
      return;
    }
    $("#timelineRows").innerHTML = events.map((event, index) => `
      <tr data-timeline-step="${index}" tabindex="0" aria-current="${index === state.playback.index ? "step" : "false"}">
        <td class="timeline-step">${event.step}</td>
        <td class="timeline-node">${escapeHtml(event.node_label || event.node || "—")}</td>
        <td><span class="timeline-action ${escapeHtml(event.action)}">${escapeHtml(actionLabels[event.action] || event.action)}</span></td>
        <td><span class="timeline-status">${escapeHtml(event.status)}</span></td>
      </tr>`).join("");
    updateTimelineSelection();
  }

  function updateTimelineSelection() {
    $$("#timelineRows [data-timeline-step]").forEach((row) => {
      const active = Number(row.dataset.timelineStep) === state.playback.index;
      row.classList.toggle("active-row", active);
      row.setAttribute("aria-current", active ? "step" : "false");
    });
  }

  function renderVisitReport(event) {
    const report = state.result?.visit_report;
    if (!event || !report) {
      $("#visitReportGrid").innerHTML = '<div class="report-placeholder">Accurate node and route statistics will appear here.</div>';
      $("#reportCaption").textContent = "Run a search to generate a report.";
      return;
    }
    const discovered = new Set(event.discovered_nodes || []);
    const expanded = new Set(event.expanded_nodes || []);
    const visited = new Set([...discovered, ...expanded]);
    const ended = event.action === "destination_found" || event.action === "no_path";
    const pathFound = event.action === "destination_found";
    const metricsVisible = pathFound;
    const rows = [
      ["Nodes visited · unique", visited.size, ""],
      ["Nodes discovered", discovered.size, ""],
      ["Nodes expanded", expanded.size, ""],
      ["Remaining road nodes", Math.max(0, state.network.road_node_count - visited.size), ""],
      ["Total search steps", report.search_steps, ""],
      ["Destination found", pathFound ? "Yes" : event.action === "no_path" ? "No" : "In progress", pathFound ? "success" : event.action === "no_path" ? "warning" : ""],
      ["Execution time", ended ? formatExecutionTime(report.execution_time_ms) : "When complete", ""],
      ["Final path length", metricsVisible ? `${report.final_path_length} segments` : event.action === "no_path" ? "No path" : "—", ""],
      ["Total distance", metricsVisible ? `${Number(report.distance_km).toFixed(1)} km` : "—", ""],
      ["Estimated travel time", metricsVisible ? `${report.travel_minutes} min` : "—", ""],
      ["Estimated cost", metricsVisible ? `PKR ${Number(report.estimated_cost_pkr).toLocaleString()}` : "—", ""],
      ["Active road closures", report.active_road_closures, ""],
    ];
    $("#visitReportGrid").innerHTML = rows.map(([label, value, tone]) => `
      <div class="report-item ${tone}">
        <span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong>
      </div>`).join("");
    const currentStep = Math.max(1, state.playback.index + 1);
    const stateLabel = state.playback.playing
      ? "Playing"
      : ended ? "Search complete" : "Paused at trace step";
    $("#reportCaption").textContent =
      `${state.result.algorithm_name} · ${state.result.start} → ${state.result.destination} · ${stateLabel} · step ${currentStep}/${state.playback.events.length}`;
  }

  function renderStepExplanation(event) {
    const result = state.result;
    if (!event || !result) {
      $("#currentStepLabel").textContent = "SEARCH READY";
      $("#stepExplanation").textContent = "Choose an algorithm and start a search to see its decisions.";
      $("#stepCostDetails").textContent = "Cost and heuristic values will appear here when available.";
      $("#currentStepNumber").textContent = "—";
      $("#explanationSymbol").textContent = "AI";
      return;
    }
    $("#explanationSymbol").textContent = algorithmSymbols[result.algorithm] || "AI";
    $("#currentStepLabel").textContent =
      `STEP ${event.step} · ${actionLabels[event.action] || event.action}`;
    $("#stepExplanation").textContent = event.explanation;
    const details = [];
    if (["ucs", "astar"].includes(result.algorithm)) {
      if (event.g_cost !== null && event.g_cost !== undefined) details.push(`g = ${event.g_cost} min`);
      if (result.algorithm === "astar" && event.f_cost !== null && event.f_cost !== undefined) {
        details.push(`f = ${event.f_cost} min`);
      }
    } else if (result.algorithm === "greedy" && event.h_cost !== null && event.h_cost !== undefined) {
      details.push(`h = ${event.h_cost} road hops`);
    }
    if (event.available_neighbors?.length) details.push(`${event.available_neighbors.length} open neighbor(s)`);
    $("#stepCostDetails").textContent = details.length ? details.join(" · ") : "No weighted-cost value applies to this event.";
    $("#currentStepNumber").textContent = `${event.step} / ${state.playback.events.length}`;
  }

  function updatePlaybackControls() {
    const events = state.playback.events;
    const index = state.playback.index;
    const lastIndex = events.length - 1;
    $$("[data-playback='previous']").forEach((button) => { button.disabled = !events.length || index <= 0; });
    $$("[data-playback='next']").forEach((button) => { button.disabled = !events.length || index >= lastIndex; });
    $$("[data-playback='pause']").forEach((button) => { button.disabled = !state.playback.playing; });
    $$("[data-playback='resume']").forEach((button) => {
      button.disabled = !events.length || state.playback.playing || index >= lastIndex;
    });
    $$("[data-playback='reset']").forEach((button) => { button.disabled = !events.length; });
    $$("[data-playback-speed]").forEach((select) => {
      select.disabled = !events.length;
      select.value = String(state.playback.speed);
    });
    const status = state.playback.playing
      ? "Playing live trace"
      : !events.length ? "Ready to search"
        : index >= lastIndex ? "Search complete"
          : state.playback.finished ? "Replay paused"
            : "Paused";
    ["dashboardSearchStatus", "plannerSearchStatus", "visualizerSearchStatus"].forEach((id) => {
      $(`#${id}`).textContent = status;
    });
    const count = events.length ? `${Math.max(0, index + 1)} / ${events.length}` : "0 / 0";
    ["dashboardStepCount", "plannerStepCount", "visualizerStepCount"].forEach((id) => {
      $(`#${id}`).textContent = count;
    });
  }

  function renderPlaybackStep() {
    const event = state.playback.events[state.playback.index];
    renderStepExplanation(event);
    renderVisitReport(event);
    updateTimelineSelection();
    updatePlaybackControls();
    renderMaps();
  }

  function mapCoordinates(location) {
    if (state.network && location.snapped_node_id) {
      const snappedNode = state.network.road_nodes.find(
        (node) => node.node_id === location.snapped_node_id,
      );
      if (snappedNode) return [snappedNode.longitude, snappedNode.latitude];
    }
    if (location.node_id && state.network) {
      const roadNode = state.network.road_nodes.find(
        (node) => node.node_id === location.node_id,
      );
      if (roadNode) return [roadNode.longitude, roadNode.latitude];
    }
    return [location.longitude, location.latitude];
  }

  function networkBounds() {
    const coordinates = state.network.locations.map(mapCoordinates);
    const longitudes = coordinates.map(([longitude]) => longitude);
    const latitudes = coordinates.map(([, latitude]) => latitude);
    return [
      [Math.min(...longitudes), Math.min(...latitudes)],
      [Math.max(...longitudes), Math.max(...latitudes)],
    ];
  }

  function mapTraceState() {
    const traceEvent = state.showingTrace
      ? state.playback.events[state.playback.index]
      : null;
    const traceHasFinalPath = traceEvent?.action === "destination_found";
    const selectedIds = state.showingTrace
      ? (traceHasFinalPath ? new Set(state.result?.road_ids || []) : new Set())
      : new Set(state.selectedRoute?.road_ids || []);
    const alternativeIds = new Set();
    if (!state.showingTrace) {
      state.routes.forEach((route) => route.road_ids.forEach((id) => alternativeIds.add(id)));
    }
    return {
      traceEvent,
      traceHasFinalPath,
      selectedIds,
      alternativeIds,
      discovered: new Set(traceEvent?.discovered_nodes || []),
      expanded: new Set(traceEvent?.expanded_nodes || []),
      currentNode: traceEvent?.current_node || null,
      activeNeighbors: new Set((traceEvent?.available_neighbors || []).map((neighbor) =>
        typeof neighbor === "string" ? neighbor : neighbor.node)),
      finalPath: new Set(traceHasFinalPath ? traceEvent.path : []),
    };
  }

  function mapCollections() {
    const trace = mapTraceState();
    const roadNodes = new Map(state.network.road_nodes.map((node) => [node.node_id, node]));
    const landmarkNodeIds = new Set(
      state.network.locations.map((location) => location.snapped_node_id).filter(Boolean),
    );
    const roads = state.network.roads.map((road) => {
      let kind = "normal";
      if (road.status === "closed") kind = "closed";
      else if (trace.selectedIds.has(road.road_id)) kind = "selected";
      else if (trace.alternativeIds.has(road.road_id)) kind = "alternative";
      if (state.mapView === "navigation" && kind === "normal") {
        kind = "navigation-hidden";
      }
      return {
        type: "Feature",
        properties: { road_id: road.road_id, kind, highway: road.highway },
        geometry: { type: "LineString", coordinates: road.geometry },
      };
    });
    const start = $("#dashboardStart")?.value;
    const destination = $("#dashboardDestination")?.value;
    const nodes = state.network.locations.map((location) => {
      let nodeState = "unvisited";
      const nodeId = location.snapped_node_id;
      if (nodeId && trace.discovered.has(nodeId)) nodeState = "frontier";
      if (nodeId && trace.expanded.has(nodeId)) nodeState = "expanded";
      if (nodeId && trace.currentNode === nodeId) nodeState = "current";
      if (nodeId && trace.finalPath.has(nodeId)) nodeState = "final";
      return {
        type: "Feature",
        properties: {
          node_id: nodeId,
          name: location.name,
          area: location.area,
          state: nodeState,
          isStart: location.name === start,
          isDestination: location.name === destination,
          isNeighbor: Boolean(nodeId && trace.activeNeighbors.has(nodeId)),
        },
        geometry: { type: "Point", coordinates: mapCoordinates(location) },
      };
    });
    const visibleRoadNodeIds = new Set([
      ...trace.discovered,
      ...trace.expanded,
      ...trace.activeNeighbors,
      ...trace.finalPath,
      ...(trace.currentNode ? [trace.currentNode] : []),
    ]);
    const intermediateNodes = state.showingTrace
      ? [...visibleRoadNodeIds]
        .filter((nodeId) => roadNodes.has(nodeId) && !landmarkNodeIds.has(nodeId))
        .map((nodeId) => {
          let nodeState = "frontier";
          if (trace.expanded.has(nodeId)) nodeState = "expanded";
          if (trace.finalPath.has(nodeId)) nodeState = "final";
          if (trace.currentNode === nodeId) nodeState = "current";
          const node = roadNodes.get(nodeId);
          return {
            type: "Feature",
            properties: { node_id: nodeId, label: node.label, state: nodeState },
            geometry: { type: "Point", coordinates: mapCoordinates(node) },
          };
        })
      : [];
    return {
      trace,
      roads: { type: "FeatureCollection", features: roads },
      nodes: { type: "FeatureCollection", features: nodes },
      intermediateNodes: { type: "FeatureCollection", features: intermediateNodes },
    };
  }

  function renderFallbackMap(mapEntry) {
    const width = Math.max(320, mapEntry.element.clientWidth || 800);
    const height = Math.max(240, mapEntry.element.clientHeight || 390);
    const bounds = networkBounds();
    const longitudeSpan = Math.max(0.0001, bounds[1][0] - bounds[0][0]);
    const latitudeSpan = Math.max(0.0001, bounds[1][1] - bounds[0][1]);
    const padding = 42;
    const zoom = mapEntry.fallbackZoom || 1;
    const project = ([longitude, latitude]) => {
      const x = padding + ((longitude - bounds[0][0]) / longitudeSpan) * (width - padding * 2);
      const y = height - padding - ((latitude - bounds[0][1]) / latitudeSpan) * (height - padding * 2);
      return [
        width / 2 + (x - width / 2) * zoom,
        height / 2 + (y - height / 2) * zoom,
      ];
    };
    const collections = mapCollections();
    const roadMarkup = collections.roads.features.filter((feature) =>
      feature.properties.kind !== "navigation-hidden"
    ).map((feature) => {
      const coordinates = feature.geometry.coordinates.map(project);
      const kind = feature.properties.kind;
      const highway = feature.properties.highway;
      const color = kind === "closed"
        ? "#DC2626"
        : kind === "selected"
          ? "#059669"
          : kind === "alternative"
            ? "#2563EB"
            : ({ motorway: "#176B45", trunk: "#2448B5", primary: "#827523", secondary: "#E9A15B", tertiary: "#777777", residential: "#C5C5C5" }[highway] || "#777777");
      const widthValue = kind === "selected" ? 5 : kind === "closed" ? 4 : kind === "alternative" ? 3.5 : ({ motorway: 4.5, trunk: 4, primary: 3, secondary: 2, tertiary: 1.3, residential: 0.7 }[highway] || 1);
      const dash = kind === "closed" ? 'stroke-dasharray="9 7"' : "";
      return `<polyline points="${coordinates.map((point) => point.join(",")).join(" ")}" fill="none" stroke="${color}" stroke-width="${widthValue}" stroke-linecap="round" stroke-linejoin="round" ${dash}/>`;
    }).join("");
    const nodeMarkup = collections.nodes.features.map((feature) => {
      const [x, y] = project(feature.geometry.coordinates);
      const properties = feature.properties;
      const color = properties.isStart
        ? "#059669"
        : properties.isDestination
          ? "#2563EB"
          : properties.state === "current"
            ? "#F59E0B"
            : properties.state === "expanded"
              ? "#2563EB"
              : properties.state === "frontier"
                ? "#9333EA"
                : "#F8FAFC";
      const radius = properties.isStart || properties.isDestination ? 6 : 3.5;
      return `<g class="fallback-node" data-location="${escapeHtml(properties.name)}"><circle cx="${x}" cy="${y}" r="${radius}" fill="${color}" stroke="#334155" stroke-width="1.5"/><text x="${x + 8}" y="${y - 7}" class="fallback-label">${escapeHtml(properties.name)}</text></g>`;
    }).join("");
    mapEntry.element.innerHTML = `
      <svg class="fallback-map-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="Offline Karachi transportation network map">
        <rect width="100%" height="100%" fill="${state.mapTheme === "dark" ? "#111827" : "#FAFAF7"}"/>
        <g opacity="0.55"><path d="M0 ${height * 0.82} C${width * 0.35} ${height * 0.72}, ${width * 0.55} ${height * 0.9}, ${width} ${height * 0.68} L${width} ${height} L0 ${height}Z" fill="${state.mapTheme === "dark" ? "#254b63" : "#A9CDE3"}"/></g>
        <g class="fallback-roads">${roadMarkup}</g>
        <g class="fallback-nodes">${nodeMarkup}</g>
      </svg>`;
  }

  function setMapStatus(mapEntry, message = "") {
    const status = mapEntry.element.parentElement.querySelector("[data-map-status]");
    if (!status) return;
    status.textContent = message;
    status.hidden = !message;
  }

  function chooseMapLocation(location, event) {
    event.stopPropagation();
    const fieldIds = event.shiftKey
      ? ["dashboardStart", "plannerStart", "visualizerStart", "compareStart"]
      : ["dashboardDestination", "plannerDestination", "visualizerDestination", "compareDestination"];
    fieldIds.forEach((id) => setValueIfDifferent($(`#${id}`), location.name));
    state.showingTrace = false;
    renderMaps();
  }

  function addMapLayers(map) {
    const style = map.getStyle();
    const source = map.getSource("openmaptiles");
    const isDark = state.mapTheme === "dark";
    style.layers.forEach((layer) => {
      if (layer.type === "fill") {
        if (layer["source-layer"] === "landcover" || layer["source-layer"] === "landuse") {
          map.setPaintProperty(layer.id, "fill-color", isDark ? "#101923" : "#C8E6B0");
          map.setPaintProperty(layer.id, "fill-opacity", isDark ? 0.72 : 0.28);
        }
      }
      if (layer.type === "background") {
        map.setPaintProperty(layer.id, "background-color", isDark ? "#0b1118" : "#FAFAF7");
      }
      if (layer.type === "line" && layer["source-layer"] === "boundaries") {
        map.setPaintProperty(layer.id, "line-color", isDark ? "#263747" : "#A8B8B0");
        map.setPaintProperty(layer.id, "line-opacity", 0.38);
      }
      if (layer.type === "symbol") {
        map.setPaintProperty(layer.id, "text-color", isDark ? "#d4dde6" : "#334155");
        map.setPaintProperty(layer.id, "text-halo-color", isDark ? "#101923" : "#FAFAF7");
        map.setPaintProperty(layer.id, "text-halo-width", 1);
      }
    });
    style.layers.forEach((layer) => {
      if (layer.type === "line" && layer["source-layer"] === "transportation") {
        map.setLayoutProperty(layer.id, "visibility", "none");
      }
    });
    let buildingLayer = style.layers.find((layer) =>
      layer.type === "fill-extrusion" && layer["source-layer"] === "building");
    if (!buildingLayer && source) {
      const firstSymbolLayer = style.layers.find((layer) => layer.type === "symbol");
      buildingLayer = {
        id: "smartroute-building-extrusions",
        type: "fill-extrusion",
        source: "openmaptiles",
        "source-layer": "building",
        minzoom: 13,
        filter: [
          "all",
          ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], true, false],
          ["any", ["has", "render_height"], ["has", "height"]],
        ],
        paint: {
          "fill-extrusion-color": "#1c2a35",
          "fill-extrusion-height": [
            "coalesce", ["to-number", ["get", "render_height"]],
            ["to-number", ["get", "height"]], 0,
          ],
          "fill-extrusion-base": [
            "coalesce", ["to-number", ["get", "render_min_height"]],
            ["to-number", ["get", "min_height"]], 0,
          ],
          "fill-extrusion-opacity": 0.72,
        },
      };
      map.addLayer(buildingLayer, firstSymbolLayer?.id);
    }
    if (buildingLayer) {
      map.setFilter(buildingLayer.id, [
        "all",
        ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], true, false],
        ["any", ["has", "render_height"], ["has", "height"]],
      ]);
      map.setPaintProperty(buildingLayer.id, "fill-extrusion-height", [
        "coalesce", ["to-number", ["get", "render_height"]],
        ["to-number", ["get", "height"]], 0,
      ]);
      map.setPaintProperty(buildingLayer.id, "fill-extrusion-base", [
        "coalesce", ["to-number", ["get", "render_min_height"]],
        ["to-number", ["get", "min_height"]], 0,
      ]);
      map.setPaintProperty(buildingLayer.id, "fill-extrusion-color", "#1c2a35");
      map.setPaintProperty(buildingLayer.id, "fill-extrusion-opacity", 0.72);
      map.setLayoutProperty(buildingLayer.id, "visibility", state.mapMode === "3d" ? "visible" : "none");
      map.setLayerZoomRange(buildingLayer.id, Math.min(buildingLayer.minzoom ?? 12, 12), buildingLayer.maxzoom ?? 24);
    }

    map.addSource("smartroute-roads", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("smartroute-nodes", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    map.addSource("smartroute-road-nodes", {
      type: "geojson",
      data: { type: "FeatureCollection", features: [] },
    });
    const firstSymbolLayer = map.getStyle().layers.find((layer) => layer.type === "symbol")?.id;
    const lineLayers = [
      ["smartroute-road-base", "normal", 1.8, 0.84],
      ["smartroute-road-alternatives", "alternative", 3.8, 0.98],
      ["smartroute-road-closed", "closed", 4.5, 1],
      ["smartroute-road-selected-glow", "selected", 9.5, 0.18],
      ["smartroute-road-selected", "selected", 5.2, 1],
    ];
    lineLayers.forEach(([id, kind, width, opacity]) => {
      map.addLayer({
        id,
        type: "line",
        source: "smartroute-roads",
        filter: ["==", ["get", "kind"], kind],
        layout: { "line-cap": "round", "line-join": "round" },
        paint: {
          "line-color": kind === "normal"
            ? [
              "match", ["get", "highway"],
              "motorway", "#176B45",
              "trunk", "#2448B5",
              "primary", "#827523",
              "secondary", "#E9A15B",
              "tertiary", "#777777",
              "residential", "#C5C5C5",
              "service", "#C5C5C5",
              "#777777",
            ]
            : kind === "closed" ? "#DC2626"
              : kind === "selected" ? "#059669" : "#2563EB",
          "line-width": ["interpolate", ["linear"], ["zoom"], 8, width * 0.75, 13, width, 17, width * 1.5],
          "line-opacity": opacity,
        },
      }, firstSymbolLayer);
    });
    map.addLayer({
      id: "smartroute-road-node-state",
      type: "circle",
      source: "smartroute-road-nodes",
      paint: {
        "circle-color": [
          "match", ["get", "state"],
          "current", "#438ce1",
          "expanded", "#438ce1",
          "final", "#19a77a",
          "#ffd86a",
        ],
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 3, 14, 5, 18, 8],
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 1.5,
        "circle-opacity": 0.95,
      },
    }, firstSymbolLayer);
    return Boolean(buildingLayer);
  }

  function handleExtraMapControl(key, mapEntry) {
    if (key === "view") {
      state.mapView =
        state.mapView === "geography" ? "graph"
          : state.mapView === "graph" ? "navigation"
            : "geography";
      notify(`Map view: ${state.mapView === "geography" ? "Geographical road network" : state.mapView === "graph" ? "AI graph" : "Navigation and alternatives"}.`);
    } else if (key === "theme") {
      state.mapTheme = state.mapTheme === "light" ? "dark" : "light";
      if (!mapEntry.fallback) {
        mapEntry.map.setStyle(state.mapTheme === "light" ? MAP_STYLE : DARK_MAP_STYLE);
        mapEntry.map.once("style.load", () => {
          mapEntry.loaded = true;
          mapEntry.hasBuildings = addMapLayers(mapEntry.map);
          updateMap(mapEntry);
        });
      }
    } else if (key === "fullscreen") {
      const frame = mapEntry.element.closest(".map-frame");
      if (!document.fullscreenElement) frame?.requestFullscreen?.();
      else document.exitFullscreen?.();
    }
    mapInstances.forEach(updateMap);
  }

  function updateMap(mapEntry) {
    if (!state.network || !mapEntry.loaded) return;
    if (mapEntry.fallback) {
      renderFallbackMap(mapEntry);
      return;
    }
    const { trace, roads, nodes, intermediateNodes } = mapCollections();
    mapEntry.map.getSource("smartroute-roads")?.setData(roads);
    mapEntry.map.getSource("smartroute-nodes")?.setData(nodes);
    mapEntry.map.getSource("smartroute-road-nodes")?.setData(intermediateNodes);
    const visibleLandmarks = new Set(nodes.features.map((feature) => feature.properties.name));
    mapEntry.markers.forEach((marker, name) => {
      if (!visibleLandmarks.has(name)) {
        marker.instance.remove();
        mapEntry.markers.delete(name);
      }
    });
    const start = $("#dashboardStart")?.value;
    const destination = $("#dashboardDestination")?.value;
    const nodeByName = new Map(state.network.locations.map((location) => [location.name, location]));
    nodes.features.forEach((feature) => {
      const { name, area, state: nodeState, isStart, isDestination, isNeighbor } = feature.properties;
      let marker = mapEntry.markers.get(name);
      if (!marker) {
        const element = document.createElement("button");
        element.type = "button";
        element.className = "map-node-marker";
        const dot = document.createElement("i");
        dot.className = "map-node-dot";
        dot.setAttribute("aria-hidden", "true");
        const label = document.createElement("span");
        label.className = "map-node-label";
        element.append(dot, label);
        element.addEventListener("click", (event) => {
          const location = nodeByName.get(name);
          if (!location) return;
          chooseMapLocation(location, event);
          mapEntry.popup?.remove();
          mapEntry.popup = new maplibregl.Popup({ closeButton: true, closeOnClick: true, maxWidth: "220px" })
            .setLngLat(mapCoordinates(location))
            .setHTML(`<div class="map-node-popup"><strong>${escapeHtml(name)}</strong>${escapeHtml(area)} · OSM snap ${Math.round(location.snap_distance_m)} m${location.snap_reliable ? "" : " · verify snap"}</div>`)
            .addTo(mapEntry.map);
        });
        marker = {
          element,
          label,
          instance: new maplibregl.Marker({ element, anchor: "center" })
            .setLngLat(feature.geometry.coordinates)
            .addTo(mapEntry.map),
        };
        mapEntry.markers.set(name, marker);
      }
      marker.instance.setLngLat(feature.geometry.coordinates);
      marker.label.textContent = name;
      marker.element.setAttribute("aria-label", `${name}, ${area}. Click to set destination, Shift-click to set start.`);
      marker.element.classList.remove(
        "state-unvisited", "state-frontier", "state-current", "state-expanded", "state-final",
      );
      marker.element.classList.add(`state-${nodeState}`);
      marker.element.classList.toggle("is-start", isStart);
      marker.element.classList.toggle("is-destination", isDestination);
      marker.element.classList.toggle("is-neighbor", isNeighbor);
    });

    const modeButton = mapEntry.element.parentElement.querySelector("[data-map-control='mode']");
    if (modeButton) {
      modeButton.textContent = state.mapMode === "3d" ? "2D" : "3D";
      modeButton.setAttribute("aria-label", `Switch to ${state.mapMode === "3d" ? "2D" : "3D"} view`);
      modeButton.setAttribute("aria-pressed", String(state.mapMode === "3d"));
    }
    const controls = mapEntry.element.parentElement.querySelector(".map-controls");
    if (controls) {
      const ensureControl = (key, text, label) => {
        let button = controls.querySelector(`[data-map-control='${key}']`);
        if (!button) {
          button = document.createElement("button");
          button.type = "button";
          button.dataset.mapControl = key;
          button.addEventListener("click", () => handleExtraMapControl(key, mapEntry));
          controls.appendChild(button);
        }
        button.textContent = text;
        button.setAttribute("aria-label", label);
      };
      ensureControl("view", state.mapView === "geography" ? "GIS" : state.mapView === "graph" ? "AI" : "NAV", `Map view: ${state.mapView}. Click to change.`);
      ensureControl("theme", state.mapTheme === "light" ? "LIGHT" : "DARK", `Switch to ${state.mapTheme === "light" ? "dark" : "light"} map theme`);
      ensureControl("fullscreen", "⛶", "Enter fullscreen");
    }
    const visualizerIsActive = $("#visualizerView")?.classList.contains("active");
    if (
      mapEntry.element.hasAttribute("data-map-focus-trace") &&
      visualizerIsActive &&
      state.showingTrace &&
      trace.currentNode &&
      mapEntry.lastFocusedNode !== trace.currentNode
    ) {
      const location = nodeByName.get(trace.currentNode)
        || state.network.road_nodes.find((node) => node.node_id === trace.currentNode);
      if (location) {
        mapEntry.map.easeTo({ center: mapCoordinates(location), duration: 450 });
        mapEntry.lastFocusedNode = trace.currentNode;
      }
    }
  }

  function initializeMap(element) {
    if (mapInstances.has(element)) return;
    if (!window.maplibregl) {
      const fallback = {
        element,
        fallback: true,
        loaded: true,
        markers: new Map(),
        popup: null,
        lastFocusedNode: null,
      };
      mapInstances.set(element, fallback);
      setMapStatus(fallback, "Offline map mode — cached network geometry.");
      updateMap(fallback);
      return;
    }
    const map = new maplibregl.Map({
      container: element,
      style: MAP_STYLE,
      center: MAP_CENTER,
      zoom: MAP_ZOOM,
      pitch: state.mapMode === "3d" ? 52 : 0,
      bearing: 0,
      maxPitch: 70,
      minZoom: 8,
      maxZoom: 18,
      antialias: true,
      fadeDuration: 200,
      attributionControl: true,
    });
    map.on("zoom", () => {
      element.classList.toggle("map-zoomed", map.getZoom() >= 10.5);
    });
    const mapEntry = {
      element,
      map,
      loaded: false,
      hasBuildings: false,
      markers: new Map(),
      popup: null,
      lastFocusedNode: null,
    };
    mapInstances.set(element, mapEntry);
    map.on("error", () => {
      if (!mapEntry.loaded) {
        map.remove();
        mapEntry.fallback = true;
        mapEntry.loaded = true;
        setMapStatus(mapEntry, "Offline map fallback — cached network geometry.");
        renderFallbackMap(mapEntry);
      }
    });
    map.once("load", () => {
      try {
        mapEntry.hasBuildings = addMapLayers(map);
        mapEntry.loaded = true;
        if (!mapEntry.hasBuildings) {
          setMapStatus(mapEntry, "3D building data is unavailable for this map style.");
        } else {
          setMapStatus(mapEntry);
        }
        map.fitBounds(networkBounds(), {
          padding: 28,
          maxZoom: MAP_ZOOM,
          pitch: state.mapMode === "3d" ? 52 : 0,
          bearing: 0,
          duration: 0,
        });
        updateMap(mapEntry);
      } catch (error) {
        setMapStatus(mapEntry, `Map overlay could not be initialized: ${error.message}`);
      }
    });
  }

  function syncMapMode() {
    mapInstances.forEach((mapEntry) => {
      if (!mapEntry.loaded) return;
      const map = mapEntry.map;
      if (mapEntry.hasBuildings) {
        const buildingLayer = map.getStyle().layers.find((layer) =>
          layer.type === "fill-extrusion" && layer["source-layer"] === "building");
        if (buildingLayer) {
          map.setLayoutProperty(buildingLayer.id, "visibility", state.mapMode === "3d" ? "visible" : "none");
        }
      }
      map.easeTo({
        pitch: state.mapMode === "3d" ? 52 : 0,
        bearing: state.mapMode === "3d" ? map.getBearing() : 0,
        duration: 650,
      });
    });
    mapInstances.forEach(updateMap);
  }

  function renderMaps() {
    if (!state.network) return;
    $$("[data-map]").forEach((element) => {
      const page = element.closest(".page-view");
      if (!mapInstances.has(element) && page && !page.classList.contains("active")) return;
      initializeMap(element);
      const mapEntry = mapInstances.get(element);
      if (mapEntry) updateMap(mapEntry);
    });
  }

  async function loadNetwork() {
    state.network = await api("/api/network");
    populateSelects();
    updateStats();
    renderClosureLists();
    renderNetworkRows($("#networkSearch")?.value || "");
    renderMaps();
  }

  function stopPlaybackTimer() {
    if (state.playback.timer !== null) {
      window.clearTimeout(state.playback.timer);
      state.playback.timer = null;
    }
  }

  function algorithmRouteSelection(result) {
    if (!result.path.length) return null;
    return {
      label: `${result.algorithm_name} result`,
      path: result.path,
      road_ids: result.road_ids,
      ...result.metrics,
    };
  }

  async function requestRoute(start, destination, algorithm) {
    return api("/api/route", {
      method: "POST",
      body: JSON.stringify({ start, destination, algorithm }),
    });
  }

  function routeSignature(start, destination, algorithm) {
    const closures = (state.network?.roads || [])
      .filter((road) => road.status === "closed")
      .map((road) => road.road_id)
      .sort();
    return JSON.stringify({
      start,
      destination,
      algorithm,
      closures,
      graph: state.network?.metadata?.graph_version || "road-network-v1",
    });
  }

  function invalidateRoutesForCurrentInputs(start, destination, algorithm) {
    if (!state.result) return;
    const signature = routeSignature(start, destination, algorithm);
    if (signature !== state.routeSignature) {
      state.result = null;
      state.routes = [];
      state.selectedRoute = null;
      state.playback.events = [];
      state.playback.index = -1;
      state.playback.finished = false;
      state.showingTrace = false;
      renderRoutes();
      renderTimeline();
      updatePlaybackControls();
    }
  }

  function setPlaybackStep(index, pause = true) {
    const lastIndex = state.playback.events.length - 1;
    if (lastIndex < 0) return;
    if (pause) {
      stopPlaybackTimer();
      state.playback.playing = false;
    }
    state.playback.index = Math.max(0, Math.min(index, lastIndex));
    state.showingTrace = true;
    if (state.playback.index === lastIndex) {
      const hadFinished = state.playback.finished;
      state.playback.finished = true;
      state.playback.playing = false;
      stopPlaybackTimer();
      if (!hadFinished) {
        state.routes = state.result.routes;
        state.selectedRoute = algorithmRouteSelection(state.result);
        renderRoutes();
      }
    }
    renderPlaybackStep();
  }

  function schedulePlaybackStep() {
    stopPlaybackTimer();
    if (!state.playback.playing) return;
    const delay = Math.max(80, 650 / state.playback.speed);
    state.playback.timer = window.setTimeout(() => {
      state.playback.timer = null;
      if (!state.playback.playing) return;
      setPlaybackStep(state.playback.index + 1, false);
      if (state.playback.playing) schedulePlaybackStep();
    }, delay);
  }

  function pausePlayback() {
    stopPlaybackTimer();
    state.playback.playing = false;
    updatePlaybackControls();
  }

  async function startLiveSearch(start, destination, algorithm) {
    pausePlayback();
    state.routes = [];
    state.selectedRoute = null;
    state.showingTrace = true;
    try {
      notify(`Running ${algorithmSymbols[algorithm] || algorithm} search from ${start} to ${destination}.`);
      const result = await requestRoute(start, destination, algorithm);
      state.result = result;
      state.routeSignature = routeSignature(start, destination, algorithm);
      state.playback.events = result.trace;
      state.routeSignature = routeSignature(start, destination, algorithm);
      state.playback.index = 0;
      state.playback.finished = false;
      state.playback.playing = state.playback.events.length > 1;
      renderTimeline();
      renderRoutes();
      setPlaybackStep(0, false);
      if (state.playback.playing) schedulePlaybackStep();
      else if (result.error) notify(result.error, true);
      return result;
    } catch (error) {
      state.playback.events = [];
      state.playback.index = -1;
      state.playback.finished = false;
      state.playback.playing = false;
      renderTimeline();
      updatePlaybackControls();
      notify(error.message, true);
      throw error;
    }
  }

  async function loadRouteInstantly(start, destination, algorithm) {
    pausePlayback();
    try {
      const result = await requestRoute(start, destination, algorithm);
      state.result = result;
      state.routes = result.routes;
      state.selectedRoute = algorithmRouteSelection(result) || state.routes[0] || null;
      state.routeSignature = routeSignature(start, destination, algorithm);
      state.showingTrace = true;
      state.playback.events = result.trace;
      state.playback.index = result.trace.length - 1;
      state.playback.finished = result.trace.length > 0;
      renderTimeline();
      renderRoutes();
      renderPlaybackStep();
      if (result.error) notify(result.error, true);
      return result;
    } catch (error) {
      notify(error.message, true);
      throw error;
    }
  }

  async function changeClosures(operation, roadIds = []) {
    try {
      const response = await api("/api/closures", {
        method: "POST",
        body: JSON.stringify({ operation, road_ids: roadIds }),
      });
      state.network = response.network;
      populateSelects();
      updateStats();
      renderClosureLists();
      renderNetworkRows($("#networkSearch")?.value || "");
      if (state.result) {
        await loadRouteInstantly(
          state.result.start,
          state.result.destination,
          state.result.algorithm,
        );
      }
      clearComparison();
      renderMaps();
      const operationMessage = {
        close: `${roadIds.length} road${roadIds.length === 1 ? "" : "s"} closed. Routes updated.`,
        open: "Selected roads reopened. Routes updated.",
        open_all: "All roads reopened. Routes updated.",
        reset: "Simulation reset. All roads are open.",
      };
      notify(operationMessage[operation]);
    } catch (error) {
      notify(error.message, true);
    }
  }

  function clearComparison() {
    state.comparison = [];
    renderComparisonCharts([], $("#comparisonCharts"));
    renderComparisonCharts([], $("#visualizerCharts"));
    $("#comparisonRows").innerHTML = '<tr><td colspan="7" class="empty-table">Run a comparison to see results.</td></tr>';
    $("#comparisonContext").textContent = "All algorithms use the same selected route and active road closures.";
    $("#visualizerComparisonContext").textContent = "Run a comparison to chart the five algorithms on the current query.";
  }

  async function runComparison() {
    const start = $("#compareStart")?.value || $("#dashboardStart")?.value;
    const destination = $("#compareDestination")?.value || $("#dashboardDestination")?.value;
    if (!start || !destination) return;
    try {
      const response = await api("/api/compare", {
        method: "POST",
        body: JSON.stringify({ start, destination }),
      });
      state.comparison = response.results;
      renderComparisonCharts(response.results, $("#comparisonCharts"));
      renderComparisonCharts(response.results, $("#visualizerCharts"));
      const closureContext = `${response.closed_road_ids.length} active closure${response.closed_road_ids.length === 1 ? "" : "s"}`;
      const context = `${start} → ${destination} · same network state for all five algorithms · ${closureContext}`;
      $("#comparisonContext").textContent = context;
      $("#visualizerComparisonContext").textContent = context;
      $("#comparisonRows").innerHTML = response.results.map((result) => `
        <tr>
          <td class="connection-cell">${escapeHtml(result.algorithm_name)}</td>
          <td>${result.path.length ? `${Number(result.metrics.distance_km).toFixed(1)} km` : "—"}</td>
          <td>${result.path.length ? `${result.metrics.travel_minutes} min` : "—"}</td>
          <td>${result.path.length ? `PKR ${Number(result.metrics.estimated_cost_pkr).toLocaleString()}` : "—"}</td>
          <td>${result.path.length ? result.metrics.segments : "—"}</td>
          <td>${result.expanded_count}</td>
          <td class="comparison-path">${result.path.length ? escapeHtml(result.path.join(" → ")) : escapeHtml(result.error)}</td>
        </tr>`).join("");
    } catch (error) {
      notify(error.message, true);
    }
  }

  function renderComparisonCharts(results, target) {
    if (!results.length) {
      target.innerHTML = '<div class="chart-empty">Run a comparison to generate measured node and timing charts.</div>';
      return;
    }
    const measures = [
      { key: "visited_count", label: "Unique nodes visited", format: (value) => `${value}` },
      { key: "expanded_count", label: "Nodes expanded", format: (value) => `${value}` },
      { key: "search_steps", label: "Search trace events", format: (value) => `${value}` },
      { key: "execution_time_ms", label: "Execution time", format: (value) => formatExecutionTime(value) },
    ];
    target.innerHTML = measures.map((measure) => {
      const values = results.map((item) => measure.key === "execution_time_ms"
        ? item.execution_time_ms
        : item[measure.key]);
      const maximum = Math.max(0, ...values);
      return `
        <article class="metric-chart-card">
          <h4>${escapeHtml(measure.label)}</h4>
          ${results.map((item, index) => {
            const value = values[index];
            const width = maximum > 0 && value > 0 ? Math.max(2, value / maximum * 100) : 0;
            return `
              <div class="chart-row">
                <span class="chart-algorithm">${escapeHtml(item.algorithm_name)}</span>
                <span class="chart-track"><span class="chart-bar" style="width:${width.toFixed(2)}%;background:${algorithmColors[item.algorithm] || "#71818d"}"></span></span>
                <span class="chart-value">${escapeHtml(measure.format(value))}</span>
              </div>`;
          }).join("")}
        </article>`;
    }).join("");
  }

  async function runVisualizer() {
    setValueIfDifferent($("#dashboardStart"), $("#visualizerStart").value);
    setValueIfDifferent($("#dashboardDestination"), $("#visualizerDestination").value);
    setValueIfDifferent($("#dashboardAlgorithm"), $("#visualizerAlgorithm").value);
    syncPlannerFields();
    setPage("visualizer");
    await startLiveSearch(
      $("#visualizerStart").value,
      $("#visualizerDestination").value,
      $("#visualizerAlgorithm").value,
    ).catch(() => {});
  }

  function attachEvents() {
    $$("[data-nav]").forEach((element) => element.addEventListener("click", () => setPage(element.dataset.nav)));
    $("#menuButton").addEventListener("click", () => {
      document.body.classList.toggle("sidebar-collapsed");
      $("#menuButton").setAttribute("aria-expanded", String(!document.body.classList.contains("sidebar-collapsed")));
    });
    $("#refreshButton").addEventListener("click", async () => {
      try {
        await loadNetwork();
        if (state.result) {
          await loadRouteInstantly(state.result.start, state.result.destination, state.result.algorithm);
        }
        notify("Dashboard refreshed.");
      } catch (error) {
        notify(error.message, true);
      }
    });
    $$("[data-find-route]").forEach((button) => button.addEventListener("click", async () => {
      const planner = $("#plannerView").classList.contains("active");
      const start = planner ? $("#plannerStart").value : $("#dashboardStart").value;
      const destination = planner ? $("#plannerDestination").value : $("#dashboardDestination").value;
      const algorithm = planner ? $("#plannerAlgorithm").value : $("#dashboardAlgorithm").value;
      if (planner) {
        setValueIfDifferent($("#dashboardStart"), start);
        setValueIfDifferent($("#dashboardDestination"), destination);
        setValueIfDifferent($("#dashboardAlgorithm"), algorithm);
      }
      syncPlannerFields();
      await startLiveSearch(start, destination, algorithm).catch(() => {});
    }));
    ["dashboardStart", "dashboardDestination", "dashboardAlgorithm"].forEach((id) => {
      $(`#${id}`).addEventListener("change", () => {
        syncPlannerFields();
        invalidateRoutesForCurrentInputs(
          $("#dashboardStart").value,
          $("#dashboardDestination").value,
          $("#dashboardAlgorithm").value,
        );
        renderMaps();
      });
    });
    ["plannerStart", "plannerDestination", "plannerAlgorithm"].forEach((id) => {
      $(`#${id}`).addEventListener("change", () => {
        setValueIfDifferent($("#dashboardStart"), $("#plannerStart").value);
        setValueIfDifferent($("#dashboardDestination"), $("#plannerDestination").value);
        setValueIfDifferent($("#dashboardAlgorithm"), $("#plannerAlgorithm").value);
        syncPlannerFields();
        invalidateRoutesForCurrentInputs(
          $("#plannerStart").value,
          $("#plannerDestination").value,
          $("#plannerAlgorithm").value,
        );
        renderMaps();
      });
    });
    $("#swapLocations").addEventListener("click", () => {
      const start = $("#plannerStart").value;
      const destination = $("#plannerDestination").value;
      setValueIfDifferent($("#plannerStart"), destination);
      setValueIfDifferent($("#plannerDestination"), start);
      setValueIfDifferent($("#dashboardStart"), destination);
      setValueIfDifferent($("#dashboardDestination"), start);
      syncPlannerFields();
      renderMaps();
    });
    $$(".route-cards").forEach((container) => container.addEventListener("click", (event) => {
      const card = event.target.closest("[data-route-index]");
      if (!card) return;
      pausePlayback();
      state.selectedRoute = state.routes[Number(card.dataset.routeIndex)];
      state.showingTrace = false;
      renderRoutes();
      renderMaps();
    }));
    $$("[data-playback]").forEach((button) => button.addEventListener("click", () => {
      const action = button.dataset.playback;
      if (action === "pause") {
        pausePlayback();
      } else if (action === "resume") {
        if (!state.playback.events.length || state.playback.index >= state.playback.events.length - 1) return;
        state.playback.playing = true;
        updatePlaybackControls();
        schedulePlaybackStep();
      } else if (action === "next") {
        setPlaybackStep(state.playback.index + 1);
      } else if (action === "previous") {
        setPlaybackStep(state.playback.index - 1);
      } else if (action === "reset") {
        pausePlayback();
        state.playback.finished = false;
        setPlaybackStep(0);
      }
    }));
    $$("[data-playback-speed]").forEach((select) => select.addEventListener("change", () => {
      state.playback.speed = Number(select.value);
      $$("[data-playback-speed]").forEach((control) => {
        control.value = String(state.playback.speed);
      });
      if (state.playback.playing) schedulePlaybackStep();
    }));
    $("#timelineRows").addEventListener("click", (event) => {
      const row = event.target.closest("[data-timeline-step]");
      if (row) setPlaybackStep(Number(row.dataset.timelineStep));
    });
    $("#timelineRows").addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const row = event.target.closest("[data-timeline-step]");
      if (!row) return;
      event.preventDefault();
      setPlaybackStep(Number(row.dataset.timelineStep));
    });
    $$("[data-closure-operation]").forEach((button) => button.addEventListener("click", () => {
      const operation = button.dataset.closureOperation;
      const roadIds = [...$("#closureRoads").selectedOptions].map((option) => option.value);
      if ((operation === "close" || operation === "open") && roadIds.length === 0) {
        notify("Select at least one road first.", true);
        return;
      }
      changeClosures(operation, roadIds);
    }));
    $("#activeClosures").addEventListener("click", (event) => {
      const button = event.target.closest("[data-reopen-road]");
      if (button) changeClosures("open", [button.dataset.reopenRoad]);
    });
    $("#networkSearch").addEventListener("input", (event) => renderNetworkRows(event.target.value));
    $("#runComparison").addEventListener("click", runComparison);
    $("#runVisualizer").addEventListener("click", runVisualizer);
    $("#runVisualizerComparison").addEventListener("click", runComparison);
    $$("[data-map-control]").forEach((button) => button.addEventListener("click", () => {
      const mapElement = button.closest(".map-frame")?.querySelector("[data-map]");
      const mapEntry = mapInstances.get(mapElement);
      if (!mapEntry?.loaded) return;
      const { map } = mapEntry;
      switch (button.dataset.mapControl) {
        case "mode":
          state.mapMode = state.mapMode === "3d" ? "2d" : "3d";
          syncMapMode();
          break;
        case "zoom-in":
          if (mapEntry.fallback) {
            mapEntry.fallbackZoom = Math.min(2.5, (mapEntry.fallbackZoom || 1) * 1.25);
            renderFallbackMap(mapEntry);
          } else {
            map.zoomTo(map.getZoom() + 1, { duration: 350 });
          }
          break;
        case "zoom-out":
          if (mapEntry.fallback) {
            mapEntry.fallbackZoom = Math.max(0.7, (mapEntry.fallbackZoom || 1) / 1.25);
            renderFallbackMap(mapEntry);
          } else {
            map.zoomTo(map.getZoom() - 1, { duration: 350 });
          }
          break;
        case "reset":
          if (mapEntry.fallback) {
            mapEntry.fallbackZoom = 1;
            renderFallbackMap(mapEntry);
            break;
          }
          map.fitBounds(networkBounds(), {
            padding: 28,
            maxZoom: MAP_ZOOM,
            bearing: 0,
            pitch: state.mapMode === "3d" ? 52 : 0,
            duration: 700,
          });
          mapEntry.lastFocusedNode = null;
          break;
        case "rotate":
          map.easeTo({ bearing: map.getBearing() + 30, duration: 600 });
          break;
        case "tilt":
          map.easeTo({ pitch: map.getPitch() >= 45 ? 25 : 55, duration: 650 });
          break;
        default:
          break;
      }
    }));
  }

  async function init() {
    attachEvents();
    try {
      const [network, algorithms] = await Promise.all([
        api("/api/network"),
        api("/api/algorithms"),
      ]);
      state.network = network;
      renderAlgorithmCards(algorithms);
      populateSelects();
      updateStats();
      renderClosureLists();
      renderNetworkRows();
      renderMaps();
      renderTimeline();
      updatePlaybackControls();
      renderComparisonCharts([], $("#comparisonCharts"));
      renderComparisonCharts([], $("#visualizerCharts"));
      await loadRouteInstantly("Saddar", "Karachi Airport", "astar");
    } catch (error) {
      notify(error.message, true);
    }
  }

  init();
})();
