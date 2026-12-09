/* CairoCare GIS - Live Map page (Leaflet). */
"use strict";

(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
    mode: null,                 // 'report' | 'nearest' | null  (map-click picking mode)
    reportPoint: null,
    nearestPoint: null,
    facilities: [],
    districts: [],
    boundary: null,
    incidents: [],
    maxIncidentId: 0,
    coverage: null,             // {district_id: coverage record}
    choropleth: "density_per_km2",
    radius: 5,
  };

  /* ------------------------------------------------------------------
   * Map, panes and layers
   * ------------------------------------------------------------------ */
  const map = L.map("map", { zoomControl: true }).setView([30.06, 31.27], 11);
  window.ccMap = map;           // handy for debugging from the browser console
  const bases = CC.basemaps();
  bases["Light grey (Esri)"].addTo(map);
  L.control.scale({ metric: true, imperial: false }).addTo(map);
  map.attributionControl.addAttribution("CairoCare GIS demo data (simulated capacities)");

  map.createPane("zones");     map.getPane("zones").style.zIndex = 340;
  map.createPane("districts"); map.getPane("districts").style.zIndex = 350;
  map.createPane("analysis");  map.getPane("analysis").style.zIndex = 380;
  map.createPane("incidents"); map.getPane("incidents").style.zIndex = 640;

  const lyr = {
    boundary: L.geoJSON(null, { pane: "districts", interactive: false,
      style: { color: "#0B3C49", weight: 2, dashArray: "6 5", fill: false } }),
    districts: L.geoJSON(null, { pane: "districts", style: districtStyle, onEachFeature: bindDistrict }),
    hospitals: L.markerClusterGroup({ maxClusterRadius: 38, disableClusteringAtZoom: 13, showCoverageOnHover: false,
      iconCreateFunction: (c) => L.divIcon({ html: `<span>${c.getChildCount()}</span>`, className: "hosp-cluster", iconSize: [34, 34] }) }),
    ambulance: L.layerGroup(),
    fire: L.layerGroup(),
    incidents: L.layerGroup(),
    heat: L.heatLayer([], { radius: 28, blur: 20, maxZoom: 14, minOpacity: 0.35,
      gradient: { 0.2: "#2A9D8F", 0.45: "#E9C46A", 0.7: "#F4A261", 1.0: "#E63946" } }),
    buffers: L.layerGroup(),
    zones: L.geoJSON(null, { pane: "zones" }),
    hotspots: L.geoJSON(null, { pane: "analysis" }),
    sites: L.layerGroup(),
    route: L.layerGroup(),
    pick: L.layerGroup(),
  };
  ["boundary", "districts", "hospitals", "ambulance", "incidents", "buffers", "sites", "route", "pick"]
    .forEach((k) => lyr[k].addTo(map));

  L.control.layers(bases, {
    "Study area boundary": lyr.boundary,
    "Districts (thematic)": lyr.districts,
    "Hospitals": lyr.hospitals,
    "Ambulance points": lyr.ambulance,
    "Civil-defense stations": lyr.fire,
    "Incidents": lyr.incidents,
    "Incident heat map": lyr.heat,
    "Service-area buffers": lyr.buffers,
    "Thiessen service zones": lyr.zones,
    "Hot spots (Gi*)": lyr.hotspots,
    "Suggested sites": lyr.sites,
  }, { collapsed: true, position: "topright" }).addTo(map);

  /* mouse-position read-out */
  const MousePos = L.Control.extend({
    options: { position: "bottomleft" },
    onAdd() { this._div = L.DomUtil.create("div", "mousepos"); this._div.textContent = "Lat –, Lon –"; return this._div; },
    update(ll) { this._div.textContent = `Lat ${ll.lat.toFixed(5)}°, Lon ${ll.lng.toFixed(5)}°`; },
  });
  const mousePos = new MousePos().addTo(map);
  map.on("mousemove", (e) => mousePos.update(e.latlng));

  /* legend */
  const Legend = L.Control.extend({
    options: { position: "bottomright" },
    onAdd() {
      this._div = L.DomUtil.create("div", "legend");
      if (window.innerWidth < 760) this._div.classList.add("collapsed");
      this._div.title = "Click to show / hide the legend";
      L.DomEvent.disableClickPropagation(this._div);
      this._div.addEventListener("click", () => this._div.classList.toggle("collapsed"));
      return this._div;
    },
  });
  const legend = new Legend().addTo(map);

  /* ------------------------------------------------------------------
   * Choropleth
   * ------------------------------------------------------------------ */
  const CHORO = {
    density_per_km2: { title: "Population density (per km²)", colors: ["#FFF5EB", "#FDD0A2", "#FD8D3C", "#D94801", "#7F2704"], fmt: (v) => CC.fmtInt(v) },
    beds_per_10k: { title: "Hospital beds per 10,000", colors: ["#F7FCF5", "#C7E9C0", "#74C476", "#238B45", "#00441B"], fmt: (v) => CC.fmtNum(v, 1) },
    incidents_30d: { title: "Incidents (last 30 days)", colors: ["#FEF0D9", "#FDCC8A", "#FC8D59", "#E34A33", "#B30000"], fmt: (v) => CC.fmtInt(v) },
    coverage_pct: { title: "Population within service radius", colors: ["#B2182B", "#EF8A62", "#FDDBC7", "#A6DBA0", "#1B7837"], breaks: [0, 50, 75, 90, 99.95],
                    labels: ["below 50%", "50% – 75%", "75% – 90%", "90% – 99.9%", "100% (fully served)"], fmt: (v) => `${CC.fmtNum(v, 0)}%` },
  };
  let choroBreaks = [0];

  function districtValue(p) {
    if (state.choropleth === "coverage_pct") return state.coverage && state.coverage[p.id] ? state.coverage[p.id].coverage_pct : null;
    return p[state.choropleth];
  }

  function computeBreaks() {
    const spec = CHORO[state.choropleth];
    choroBreaks = spec.breaks || CC.quantiles(state.districts.map((f) => districtValue(f.properties)), 5);
  }

  function districtStyle(f) {
    const spec = CHORO[state.choropleth];
    return { color: "#ffffff", weight: 1.2, fillOpacity: 0.5,
             fillColor: CC.ramp(spec.colors, choroBreaks, districtValue(f.properties)) };
  }

  function restyleDistricts() {
    computeBreaks();
    lyr.districts.setStyle(districtStyle);
    renderLegend();
  }

  function renderLegend() {
    const spec = CHORO[state.choropleth];
    let html = `<h4>${spec.title}</h4>`;
    choroBreaks.forEach((b, i) => {
      const next = choroBreaks[i + 1];
      const text = spec.labels ? spec.labels[i] : `${spec.fmt(b)}${next !== undefined ? " – " + spec.fmt(next) : "+"}`;
      html += `<div><i style="background:${spec.colors[i]}"></i>${text}</div>`;
    });
    html += "<h4>Facilities</h4>";
    for (const [t, st] of Object.entries(CC.FACILITY_STYLE)) {
      html += `<div><i class="sq" style="background:${st.color}"></i>${st.label}</div>`;
    }
    html += "<h4>Incident severity</h4>";
    for (const [k, c] of Object.entries(CC.SEVERITY_COLORS)) {
      html += `<div><i class="dot" style="background:${c}"></i>${CC.SEVERITY_LABELS[k]}</div>`;
    }
    legend._div.innerHTML = html;
  }

  /* ------------------------------------------------------------------
   * Popups
   * ------------------------------------------------------------------ */
  function districtPopup(p) {
    const cov = state.coverage && state.coverage[p.id];
    return `<div class="pop">
      <div class="pop-title">${CC.esc(p.name)}</div>
      <div class="pop-sub">${CC.esc(p.governorate)} Governorate · ${CC.esc(p.code)}</div>
      <table class="kv">
        <tr><td>Population (est.)</td><td>${CC.fmtInt(p.population)}</td></tr>
        <tr><td>Zone area</td><td>${CC.fmtNum(p.area_km2, 1)} km²</td></tr>
        <tr><td>Density</td><td>${CC.fmtInt(p.density_per_km2)} / km²</td></tr>
        <tr><td>Hospitals</td><td>${p.hospitals} (${CC.fmtInt(p.hospital_beds)} beds)</td></tr>
        <tr><td>Beds per 10k</td><td>${CC.fmtNum(p.beds_per_10k, 1)}</td></tr>
        <tr><td>Incidents (30 d)</td><td>${p.incidents_30d}</td></tr>
        ${cov ? `<tr><td>Within ${state.radius} km</td><td><b>${cov.coverage_pct}%</b></td></tr>
                 <tr><td>Mean distance</td><td>${cov.mean_distance_km} km</td></tr>` : ""}
      </table></div>`;
  }

  function facilityPopup(p) {
    const st = CC.FACILITY_STYLE[p.type];
    let body = "";
    if (p.type === "hospital") {
      const occ = p.occupancy_pct ?? 0;
      const tone = occ >= 95 ? "bad" : occ >= 85 ? "warn" : "ok";
      body = `<div class="beds"><b>${p.available_beds}</b> free of ${CC.fmtInt(p.total_beds)} beds · ICU ${p.icu_beds}</div>
        <div class="bar"><span class="${tone}" style="width:${Math.min(occ, 100)}%"></span></div>
        <div class="pop-sub">Occupancy ${CC.fmtNum(occ, 1)}%</div>
        <div class="chips">${p.specialties.map((s) => `<span class="chip">${CC.esc(s)}</span>`).join("")}</div>`;
    }
    return `<div class="pop">
      <div class="pop-title">${CC.esc(p.name)}</div>
      <div class="pop-sub">${st.label}${p.ownership ? " · " + CC.esc(p.ownership) : ""} · ${CC.esc(p.district)}</div>
      <span class="badge st-${p.status}">${p.status}</span>
      ${body}
      <div class="pop-actions"><button class="btn btn-sm btn-outline" data-action="nearest-from" data-lat="${p.lat}" data-lon="${p.lon}">Nearest from here</button></div>
    </div>`;
  }

  function incidentPopup(p) {
    const actions = [];
    if (p.status === "reported") actions.push(`<button class="btn btn-sm btn-primary" data-action="dispatch" data-id="${p.id}">Dispatch</button>`);
    if (p.status !== "resolved") actions.push(`<button class="btn btn-sm btn-outline" data-action="resolve" data-id="${p.id}">Resolve</button>`);
    if (p.hospital_id) actions.push(`<button class="btn btn-sm btn-ghost" data-action="route-hospital" data-id="${p.id}">Route to hospital</button>`);
    return `<div class="pop">
      <div class="pop-title"><span class="sev-pill" style="background:${CC.SEVERITY_COLORS[p.severity]}">${p.severity_label}</span> ${CC.esc(p.type)} <small>#${p.id}</small></div>
      <div class="pop-sub">${CC.esc(p.district)} · ${CC.fmtTime(p.reported_at)} (${CC.timeAgo(p.reported_at)})</div>
      <span class="badge st-${p.status}">${CC.STATUS_LABELS[p.status]}</span>
      ${p.description ? `<p>${CC.esc(p.description)}</p>` : ""}
      <table class="kv">
        <tr><td>Responder</td><td>${CC.esc(p.responder || "–")} ${p.responder_distance_km ? `(${CC.fmtNum(p.responder_distance_km, 1)} km)` : ""}</td></tr>
        <tr><td>Hospital</td><td>${CC.esc(p.hospital || "–")} ${p.hospital_distance_km ? `(${CC.fmtNum(p.hospital_distance_km, 1)} km)` : ""}</td></tr>
        ${p.dispatch_min !== null ? `<tr><td>Dispatch time</td><td>${p.dispatch_min} min</td></tr>` : ""}
      </table>
      <div class="pop-actions">${actions.join(" ")}</div>
    </div>`;
  }

  function bindDistrict(f, layer) {
    layer.on("click", (e) => {
      if (state.mode) return;            // picking a location - let the map handle it
      L.popup({ maxWidth: 280 }).setLatLng(e.latlng).setContent(districtPopup(f.properties)).openOn(map);
    });
    layer.on("mouseover", () => { if (!state.mode) layer.setStyle({ weight: 3, color: "#0B3C49" }); });
    layer.on("mouseout", () => lyr.districts.resetStyle(layer));
  }

  /* ------------------------------------------------------------------
   * Data loading
   * ------------------------------------------------------------------ */
  async function loadBase() {
    const [boundary, districts, facilities] = await Promise.all([
      CC.api("/api/boundary"), CC.api("/api/districts"), CC.api("/api/facilities")]);
    state.boundary = boundary.features[0];
    lyr.boundary.addData(boundary);
    state.districts = districts.features;
    computeBreaks();
    lyr.districts.addData(districts);
    renderLegend();
    renderFacilities(facilities.features);
    map.invalidateSize();
    fitStudyArea();
  }

  /* Fit the map to the study area - deferred until the container has a real
     size (e.g. when the page is opened in a hidden tab or a collapsed pane). */
  let initialFitDone = false;
  function fitStudyArea() {
    const s = map.getSize();
    if (s.x < 80 || s.y < 80 || !lyr.boundary.getLayers().length) return;
    map.fitBounds(lyr.boundary.getBounds(), { padding: [10, 10] });
    initialFitDone = true;
  }
  const onResize = () => { map.invalidateSize(); if (!initialFitDone) fitStudyArea(); };
  if (window.ResizeObserver) new ResizeObserver(onResize).observe(document.getElementById("map"));
  window.addEventListener("resize", onResize);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) onResize(); });

  const facilityMarkers = {};
  function renderFacilities(features) {
    state.facilities = features;
    lyr.hospitals.clearLayers(); lyr.ambulance.clearLayers(); lyr.fire.clearLayers();
    for (const f of features) {
      const p = f.properties;
      const [lon, lat] = f.geometry.coordinates;
      p.lat = lat; p.lon = lon;
      const m = L.marker([lat, lon], { icon: CC.facilityIcon(p.type, p), title: p.name, riseOnHover: true })
        .bindPopup(() => facilityPopup(p), { maxWidth: 300 });
      m.on("click", passClickWhenPicking);
      facilityMarkers[p.id] = m;
      (p.type === "hospital" ? lyr.hospitals : p.type === "ambulance" ? lyr.ambulance : lyr.fire).addLayer(m);
    }
  }

  async function refreshFacilities() {
    const fc = await CC.api("/api/facilities");
    renderFacilities(fc.features);
  }

  async function loadIncidents(first = false) {
    const fc = await CC.api("/api/incidents?days=30");
    const prevMax = state.maxIncidentId;
    state.incidents = fc.features;
    state.maxIncidentId = fc.max_id;
    if (!first && fc.max_id > prevMax) {
      fc.features.filter((f) => f.properties.id > prevMax).forEach((f) => {
        CC.toast(`New incident #${f.properties.id}: ${f.properties.type} in ${f.properties.district}`, "warn");
      });
    }
    renderIncidents();
  }

  const incidentMarkers = {};
  function renderIncidents() {
    lyr.incidents.clearLayers();
    const heat = [];
    for (const f of state.incidents) {
      const p = f.properties;
      const [lon, lat] = f.geometry.coordinates;
      p.lat = lat; p.lon = lon;
      heat.push([lat, lon, p.severity / 4]);
      // resolved incidents are still drawn, but faded (CSS .done) - active ones pulse
      const m = L.marker([lat, lon], { icon: CC.incidentIcon(p), pane: "incidents", title: `${p.type} #${p.id}` })
        .bindPopup(() => incidentPopup(p), { maxWidth: 320 });
      m.on("click", passClickWhenPicking);
      incidentMarkers[p.id] = m;
      lyr.incidents.addLayer(m);
    }
    lyr.heat.setLatLngs(heat);
    renderIncidentList();
  }

  function renderIncidentList() {
    const st = $("#f-status").value;
    const ty = $("#f-type").value;
    const wanted = st ? st.split(",") : null;
    const list = state.incidents.filter((f) => (!wanted || wanted.includes(f.properties.status)) && (!ty || f.properties.type === ty));
    const box = $("#incident-list");
    if (!list.length) { box.innerHTML = `<p class="empty">No incidents match the filter.</p>`; return; }
    box.innerHTML = list.slice(0, 80).map((f) => {
      const p = f.properties;
      return `<article class="inc-card" data-id="${p.id}">
        <span class="sev-bar" style="background:${CC.SEVERITY_COLORS[p.severity]}"></span>
        <div class="inc-main">
          <div class="inc-title">${CC.esc(p.type)} <small>#${p.id}</small></div>
          <div class="inc-sub">${CC.esc(p.district)} · ${CC.timeAgo(p.reported_at)}</div>
        </div>
        <span class="badge st-${p.status}">${CC.STATUS_LABELS[p.status]}</span>
      </article>`;
    }).join("");
  }

  async function refreshKpis() {
    try {
      const s = await CC.api(`/api/stats?days=30&tz_offset=${-new Date().getTimezoneOffset()}`);
      $("#k-active").textContent = s.kpis.active;
      $("#k-beds").textContent = CC.fmtInt(s.kpis.available_beds);
      $("#k-cov").textContent = `${s.kpis.population_covered_5km_pct}%`;
    } catch (e) { /* ignore - non critical */ }
  }

  /* ------------------------------------------------------------------
   * Picking locations on the map
   * ------------------------------------------------------------------ */
  function pointInRing(lng, lat, ring) {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i]; const [xj, yj] = ring[j];
      if ((yi > lat) !== (yj > lat) && lng < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }
  function districtAt(latlng) {
    const f = state.districts.find((d) => pointInRing(latlng.lng, latlng.lat, d.geometry.coordinates[0]));
    return f ? f.properties.name : null;
  }
  function insideStudyArea(latlng) {
    return state.boundary && pointInRing(latlng.lng, latlng.lat, state.boundary.geometry.coordinates[0]);
  }

  function setMode(mode) {
    state.mode = mode;
    $("#pick-banner").hidden = !mode;
    map.getContainer().classList.toggle("picking", !!mode);
  }

  const pickIcon = (cls) => L.divIcon({ className: "pick-icon " + cls, html: "<span></span>", iconSize: [26, 26], iconAnchor: [13, 26] });
  let reportMarker = null;
  let nearestMarker = null;

  function setReportPoint(latlng) {
    state.reportPoint = latlng;
    if (!reportMarker) {
      reportMarker = L.marker(latlng, { icon: pickIcon("report"), draggable: true, zIndexOffset: 1000 }).addTo(lyr.pick);
      reportMarker.on("dragend", () => setReportPoint(reportMarker.getLatLng()));
    } else reportMarker.setLatLng(latlng);
    const inside = insideStudyArea(latlng);
    $("#report-coords").innerHTML = `${latlng.lat.toFixed(5)}°, ${latlng.lng.toFixed(5)}° · ` +
      (inside ? `<b>${CC.esc(districtAt(latlng) || "")}</b>` : `<span class="bad">outside study area</span>`);
    setMode(null);
  }

  function setNearestPoint(latlng) {
    state.nearestPoint = latlng;
    if (!nearestMarker) {
      nearestMarker = L.marker(latlng, { icon: pickIcon("nearest"), draggable: true, zIndexOffset: 1000 }).addTo(lyr.pick);
      nearestMarker.on("dragend", () => setNearestPoint(nearestMarker.getLatLng()));
    } else nearestMarker.setLatLng(latlng);
    $("#nearest-coords").textContent = `${latlng.lat.toFixed(5)}°, ${latlng.lng.toFixed(5)}°` +
      (districtAt(latlng) ? ` · ${districtAt(latlng)}` : "");
    setMode(null);
    runNearest();
  }

  function handlePick(latlng) {
    if (state.mode === "report") setReportPoint(latlng);
    else if (state.mode === "nearest") setNearestPoint(latlng);
  }
  map.on("click", (e) => handlePick(e.latlng));

  /* While picking, a click on a marker selects that spot instead of opening its popup. */
  function passClickWhenPicking(e) {
    if (!state.mode) return;
    e.target.closePopup();
    handlePick(e.latlng);
  }

  function geolocate(cb) {
    if (!navigator.geolocation) { CC.toast("Geolocation is not supported by this browser", "error"); return; }
    navigator.geolocation.getCurrentPosition(
      (pos) => cb(L.latLng(pos.coords.latitude, pos.coords.longitude)),
      (err) => CC.toast(`Could not get your location: ${err.message}`, "error"),
      { enableHighAccuracy: true, timeout: 8000 });
  }

  /* ------------------------------------------------------------------
   * Routing (OSRM with straight-line fallback)
   * ------------------------------------------------------------------ */
  async function drawRoute(from, to, color = "#1D4ED8") {
    lyr.route.clearLayers();
    const url = `https://router.project-osrm.org/route/v1/driving/${from.lng},${from.lat};${to.lng},${to.lat}?overview=full&geometries=geojson`;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 7000);
    let info;
    try {
      const r = await fetch(url, { signal: ctrl.signal });
      const j = await r.json();
      if (j.code !== "Ok" || !j.routes.length) throw new Error(j.code);
      const rt = j.routes[0];
      L.geoJSON(rt.geometry, { style: { color: "#fff", weight: 9, opacity: 0.9 } }).addTo(lyr.route);
      L.geoJSON(rt.geometry, { style: { color, weight: 5, opacity: 0.95 } }).addTo(lyr.route);
      info = { km: rt.distance / 1000, min: rt.duration / 60, source: "OSRM road network (free-flow)" };
    } catch (e) {
      const km = map.distance(from, to) / 1000;
      L.polyline([from, to], { color, weight: 4, dashArray: "8 8" }).addTo(lyr.route);
      info = { km, min: 2 + (km * 1.35) / 25 * 60, source: "straight-line estimate (routing service unreachable)" };
    } finally { clearTimeout(timer); }
    map.fitBounds(L.latLngBounds([from, to]), { padding: [60, 60], maxZoom: 15 });
    return info;
  }

  /* ------------------------------------------------------------------
   * Report incident
   * ------------------------------------------------------------------ */
  $("#pick-report").addEventListener("click", () => setMode("report"));
  $("#locate-report").addEventListener("click", () => geolocate((ll) => { setReportPoint(ll); map.setView(ll, 15); }));
  $("#cancel-pick").addEventListener("click", () => setMode(null));

  $("#report-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.reportPoint) { CC.toast("Pick the incident location on the map first", "error"); setMode("report"); return; }
    const fd = new FormData(e.target);
    const body = { type: fd.get("type"), severity: Number(fd.get("severity")), description: fd.get("description"),
                   reporter: fd.get("reporter"), lat: state.reportPoint.lat, lon: state.reportPoint.lng };
    const btn = e.target.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const f = await CC.api("/api/incidents", { method: "POST", body });
      const p = f.properties;
      const rec = p.recommendation;
      CC.toast(`Incident #${p.id} recorded in ${p.district}`, "success");
      $("#report-result").innerHTML = `<div class="card success">
        <h3>Incident #${p.id} recorded</h3>
        <p>${CC.esc(p.type)} · <b>${p.severity_label}</b> · ${CC.esc(p.district)}</p>
        <table class="kv">
          <tr><td>Nearest ${rec.responder_type === "fire" ? "civil-defense station" : "ambulance"}</td>
              <td>${CC.esc(rec.responder ? rec.responder.name : "–")}<br><small>${rec.responder ? `${rec.responder.distance_km} km · ETA ≈ ${rec.responder.eta_min} min` : ""}</small></td></tr>
          <tr><td>Receiving hospital${rec.required_specialty ? ` (${rec.required_specialty})` : ""}</td>
              <td>${CC.esc(rec.hospital ? rec.hospital.name : "–")}<br><small>${rec.hospital ? `${rec.hospital.distance_km} km · ${rec.hospital.available_beds} free beds` : ""}</small></td></tr>
        </table>
        <div class="row"><button class="btn btn-primary btn-sm" data-action="dispatch" data-id="${p.id}">Dispatch now</button>
        <button class="btn btn-outline btn-sm" data-action="route-hospital" data-id="${p.id}">Show route to hospital</button></div>
      </div>`;
      e.target.reset();
      await loadIncidents(true);
      refreshKpis();
      if (incidentMarkers[p.id]) incidentMarkers[p.id].openPopup();
    } catch (err) {
      CC.toast(err.message, "error");
    } finally { btn.disabled = false; }
  });

  /* ------------------------------------------------------------------
   * Nearest facility
   * ------------------------------------------------------------------ */
  $("#pick-nearest").addEventListener("click", () => setMode("nearest"));
  $("#locate-nearest").addEventListener("click", () => geolocate((ll) => { setNearestPoint(ll); }));
  ["#near-type", "#near-spec", "#near-beds"].forEach((s) => $(s).addEventListener("change", () => state.nearestPoint && runNearest()));

  async function runNearest() {
    const o = state.nearestPoint;
    if (!o) return;
    const type = $("#near-type").value;
    const params = new URLSearchParams({ lat: o.lat, lon: o.lng, type, k: 5 });
    if (type === "hospital") {
      if ($("#near-spec").value) params.set("specialty", $("#near-spec").value);
      if ($("#near-beds").checked) params.set("min_beds", 1);
    }
    const box = $("#nearest-results");
    box.innerHTML = `<p class="hint">Searching…</p>`;
    try {
      const res = await CC.api(`/api/nearest?${params}`);
      lyr.route.clearLayers();
      if (!res.results.length) { box.innerHTML = `<p class="empty">No facility matches these filters.</p>`; return; }
      res.results.forEach((r, i) => {
        L.polyline([o, [r.lat, r.lon]], { color: i === 0 ? "#1D4ED8" : "#94A3B8", weight: i === 0 ? 3 : 1.5, dashArray: "4 6" }).addTo(lyr.route);
      });
      box.innerHTML = `<ol class="near-list">${res.results.map((r, i) => `
        <li data-lat="${r.lat}" data-lon="${r.lon}" data-id="${r.id}" class="${i === 0 ? "best" : ""}">
          <div><b>${CC.esc(r.name)}</b><br><small>${CC.esc(r.district)}${r.type === "hospital" ? ` · ${r.available_beds} free beds` : ""}</small></div>
          <div class="near-metrics"><b>${CC.fmtNum(r.distance_km, 1)} km</b><small>≈ ${r.eta_min} min</small></div>
        </li>`).join("")}</ol>
        <p class="hint">Click a result to draw the driving route.</p><div id="route-info"></div>`;
    } catch (err) { box.innerHTML = `<p class="bad">${CC.esc(err.message)}</p>`; }
  }

  $("#nearest-results").addEventListener("click", async (e) => {
    const li = e.target.closest("li[data-lat]");
    if (!li || !state.nearestPoint) return;
    $$("#nearest-results li").forEach((x) => x.classList.toggle("best", x === li));
    const info = await drawRoute(state.nearestPoint, L.latLng(+li.dataset.lat, +li.dataset.lon));
    $("#route-info").innerHTML = `<div class="card"><b>${CC.fmtNum(info.km, 1)} km</b> by road · <b>${CC.fmtNum(info.min, 0)} min</b><br><small>${info.source}</small></div>`;
  });

  /* ------------------------------------------------------------------
   * Popup / card actions (event delegation)
   * ------------------------------------------------------------------ */
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-action]");
    if (!b) return;
    const id = Number(b.dataset.id);
    const action = b.dataset.action;
    try {
      if (action === "dispatch" || action === "resolve") {
        const status = action === "dispatch" ? "dispatched" : "resolved";
        await CC.api(`/api/incidents/${id}`, { method: "PATCH", body: { status } });
        CC.toast(`Incident #${id} ${status}`, "success");
        map.closePopup();
        await Promise.all([loadIncidents(true), refreshFacilities(), refreshKpis()]);
      } else if (action === "route-hospital") {
        const inc = state.incidents.find((f) => f.properties.id === id);
        const hosp = inc && state.facilities.find((f) => f.properties.id === inc.properties.hospital_id);
        if (!inc || !hosp) return;
        const info = await drawRoute(L.latLng(inc.properties.lat, inc.properties.lon), L.latLng(hosp.properties.lat, hosp.properties.lon), "#C1121F");
        CC.toast(`Route to ${hosp.properties.name}: ${CC.fmtNum(info.km, 1)} km, ~${CC.fmtNum(info.min, 0)} min`, "info", 6000);
      } else if (action === "nearest-from") {
        activateTab("nearest");
        setNearestPoint(L.latLng(+b.dataset.lat, +b.dataset.lon));
      }
    } catch (err) { CC.toast(err.message, "error"); }
  });

  $("#incident-list").addEventListener("click", (e) => {
    const card = e.target.closest(".inc-card");
    if (!card) return;
    const m = incidentMarkers[card.dataset.id];
    if (m) { map.setView(m.getLatLng(), Math.max(map.getZoom(), 14)); m.openPopup(); }
  });
  $("#f-status").addEventListener("change", renderIncidentList);
  $("#f-type").addEventListener("change", renderIncidentList);

  /* ------------------------------------------------------------------
   * Analysis
   * ------------------------------------------------------------------ */
  $("#radius").addEventListener("input", (e) => { $("#radius-val").textContent = e.target.value; });

  $("#choropleth-var").addEventListener("change", async (e) => {
    state.choropleth = e.target.value;
    if (state.choropleth === "coverage_pct" && !state.coverage) await runCoverage();
    restyleDistricts();
  });

  async function runCoverage() {
    state.radius = Number($("#radius").value);
    const res = await CC.api(`/api/analysis/coverage?radius=${state.radius}`);
    state.coverage = {};
    res.districts.forEach((d) => { state.coverage[d.id] = d; });
    lyr.buffers.clearLayers();
    state.facilities.filter((f) => f.properties.type === "hospital" && f.properties.status !== "closed").forEach((f) => {
      L.circle([f.properties.lat, f.properties.lon], { radius: state.radius * 1000, pane: "analysis", interactive: false,
        color: "#C1121F", weight: 1, opacity: 0.5, fillColor: "#E63946", fillOpacity: 0.07 }).addTo(lyr.buffers);
    });
    const worst = res.districts.filter((d) => d.coverage_pct < 100).slice(0, 4);
    $("#coverage-result").innerHTML = `
      <div class="big-stat">${res.coverage_pct}%</div>
      <p>of the estimated population (${CC.fmtInt(res.covered_population)} of ${CC.fmtInt(res.total_population)}) lives within <b>${res.radius_km} km</b> of a hospital.</p>
      ${worst.length ? `<p><b>Least served:</b></p><ul class="worst">${worst.map((d) => `<li>${CC.esc(d.name)} <b>${d.coverage_pct}%</b> <small>(avg ${d.mean_distance_km} km)</small></li>`).join("")}</ul>` : ""}`;
    state.choropleth = "coverage_pct";
    $("#choropleth-var").value = "coverage_pct";
    restyleDistricts();
  }

  $("#run-coverage").addEventListener("click", () => runCoverage().catch((e) => CC.toast(e.message, "error")));
  $("#clear-coverage").addEventListener("click", () => {
    lyr.buffers.clearLayers(); state.coverage = null; $("#coverage-result").innerHTML = "";
    state.choropleth = "density_per_km2"; $("#choropleth-var").value = "density_per_km2"; restyleDistricts();
  });

  $("#run-sites").addEventListener("click", async () => {
    try {
      const r = Number($("#radius").value);
      const n = Number($("#n-sites").value) || 3;
      const res = await CC.api(`/api/analysis/site-suggestions?radius=${r}&n=${n}`);
      lyr.sites.clearLayers();
      res.features.forEach((f) => {
        const [lon, lat] = f.geometry.coordinates;
        const p = f.properties;
        L.circle([lat, lon], { radius: r * 1000, color: "#7C3AED", weight: 2, dashArray: "6 4", fillOpacity: 0.06, pane: "analysis", interactive: false }).addTo(lyr.sites);
        L.marker([lat, lon], { icon: L.divIcon({ className: "site-icon", html: `<span>★${p.rank}</span>`, iconSize: [34, 34], iconAnchor: [17, 17] }), zIndexOffset: 900 })
          .bindPopup(`<div class="pop"><div class="pop-title">Suggested site #${p.rank}</div><div class="pop-sub">${CC.esc(p.district)}</div>
            <p>A new hospital here would bring <b>${CC.fmtInt(p.new_population_covered)}</b> additional people within ${r} km.</p></div>`)
          .addTo(lyr.sites);
      });
      $("#sites-result").innerHTML = res.features.length
        ? `<p>Coverage within ${r} km: <b>${res.coverage_before_pct}%</b> → <b class="good">${res.coverage_after_pct}%</b></p>
           <ol>${res.features.map((f) => `<li>${CC.esc(f.properties.district)} <small>+${CC.fmtInt(f.properties.new_population_covered)} people</small></li>`).join("")}</ol>`
        : `<p>Everyone is already within ${r} km of a hospital.</p>`;
      if (res.features.length) map.fitBounds(L.featureGroup(lyr.sites.getLayers()).getBounds(), { padding: [40, 40] });
    } catch (e) { CC.toast(e.message, "error"); }
  });

  const PALETTE = ["#8DD3C7", "#FFFFB3", "#BEBADA", "#FB8072", "#80B1D3", "#FDB462", "#B3DE69", "#FCCDE5", "#BC80BD", "#CCEBC5", "#FFED6F"];
  $("#toggle-zones").addEventListener("click", async (e) => {
    if (map.hasLayer(lyr.zones)) { map.removeLayer(lyr.zones); e.target.classList.remove("on"); return; }
    const fc = await CC.api("/api/analysis/service-zones?type=hospital");
    lyr.zones.clearLayers();
    lyr.zones.options.style = (f) => ({ color: "#334155", weight: 1, fillOpacity: 0.35, fillColor: PALETTE[f.properties.facility_id % PALETTE.length] });
    lyr.zones.options.onEachFeature = (f, l) => l.bindPopup(`<div class="pop"><div class="pop-title">${CC.esc(f.properties.name)}</div>
      <div class="pop-sub">Thiessen service zone</div><table class="kv">
      <tr><td>Zone area</td><td>${CC.fmtNum(f.properties.area_km2, 1)} km²</td></tr>
      <tr><td>Population served</td><td>${CC.fmtInt(f.properties.population_served)}</td></tr>
      <tr><td>Beds per 10k served</td><td>${CC.fmtNum(f.properties.beds_per_10k, 1)}</td></tr></table></div>`);
    lyr.zones.addData(fc);
    lyr.zones.addTo(map);
    e.target.classList.add("on");
    $("#analysis-note").innerHTML = `<p>Each coloured zone is the area for which that hospital is the closest (Voronoi / Thiessen polygons, ${fc.features.length} zones).</p>`;
  });

  $("#toggle-hotspots").addEventListener("click", async (e) => {
    if (map.hasLayer(lyr.hotspots)) { map.removeLayer(lyr.hotspots); e.target.classList.remove("on"); return; }
    const fc = await CC.api("/api/analysis/hotspots?cell_km=1.5&days=30");
    lyr.hotspots.clearLayers();
    const col = (z) => z >= 2.58 ? "#7F0000" : z >= 1.96 ? "#D7301F" : z >= 1.65 ? "#FC8D59" : "#FDD49E";
    lyr.hotspots.options.style = (f) => ({ color: col(f.properties.z), weight: 1, fillColor: col(f.properties.z), fillOpacity: 0.55 });
    lyr.hotspots.options.onEachFeature = (f, l) => l.bindPopup(`<div class="pop"><div class="pop-title">${f.properties.hot ? "Hot spot" : "Grid cell"}</div>
      <table class="kv"><tr><td>Incidents</td><td>${f.properties.count}</td></tr><tr><td>Severity score</td><td>${f.properties.score}</td></tr>
      <tr><td>Gi* z-score</td><td>${f.properties.z}</td></tr></table></div>`);
    lyr.hotspots.addData(fc);
    lyr.hotspots.addTo(map);
    e.target.classList.add("on");
    const hot = fc.features.filter((f) => f.properties.hot).length;
    $("#analysis-note").innerHTML = `<p><b>${hot}</b> of ${fc.features.length} occupied 1.5 km cells are statistically significant hot spots (Getis-Ord Gi*, z ≥ 1.96, 95% confidence).</p>`;
  });

  $("#toggle-heat").addEventListener("click", (e) => {
    if (map.hasLayer(lyr.heat)) { map.removeLayer(lyr.heat); e.target.classList.remove("on"); }
    else { lyr.heat.addTo(map); e.target.classList.add("on"); }
  });

  /* ------------------------------------------------------------------
   * Tabs, search, sidebar
   * ------------------------------------------------------------------ */
  function activateTab(name) {
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    $$(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${name}`));
  }
  $$(".tab").forEach((t) => t.addEventListener("click", () => activateTab(t.dataset.tab)));

  $("#sidebar-toggle").addEventListener("click", () => {
    document.body.classList.toggle("sidebar-hidden");
    setTimeout(() => map.invalidateSize(), 260);
  });

  const searchInput = $("#search");
  const searchBox = $("#search-results");
  searchInput.addEventListener("input", () => {
    const q = searchInput.value.trim().toLowerCase();
    if (q.length < 2) { searchBox.hidden = true; return; }
    const hits = [
      ...state.districts.filter((d) => d.properties.name.toLowerCase().includes(q)).map((d) => ({ kind: "district", f: d })),
      ...state.facilities.filter((f) => f.properties.name.toLowerCase().includes(q)).map((f) => ({ kind: f.properties.type, f })),
    ].slice(0, 8);
    searchBox.innerHTML = hits.length ? hits.map((h, i) => `<li data-i="${i}"><b>${CC.esc(h.f.properties.name)}</b><small>${h.kind === "district" ? "District" : CC.FACILITY_STYLE[h.kind].label}</small></li>`).join("")
      : `<li class="none">No match</li>`;
    searchBox.hidden = false;
    searchBox.onclick = (e) => {
      const li = e.target.closest("li[data-i]");
      if (!li) return;
      const h = hits[Number(li.dataset.i)];
      searchBox.hidden = true;
      searchInput.value = h.f.properties.name;
      if (h.kind === "district") {
        const layer = lyr.districts.getLayers().find((l) => l.feature.properties.id === h.f.properties.id);
        map.fitBounds(layer.getBounds(), { maxZoom: 14 });
        L.popup().setLatLng(L.latLng(h.f.properties.centre[1], h.f.properties.centre[0])).setContent(districtPopup(h.f.properties)).openOn(map);
      } else {
        const m = facilityMarkers[h.f.properties.id];
        if (h.kind === "hospital") lyr.hospitals.zoomToShowLayer(m, () => m.openPopup());
        else { if (!map.hasLayer(lyr[h.kind])) lyr[h.kind].addTo(map); map.setView(m.getLatLng(), 15); m.openPopup(); }
      }
    };
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search-box")) searchBox.hidden = true; });

  /* ------------------------------------------------------------------
   * Boot
   * ------------------------------------------------------------------ */
  (async () => {
    try {
      await loadBase();
      await loadIncidents(true);
      refreshKpis();
    } catch (e) {
      CC.toast(`Failed to load map data: ${e.message}`, "error", 8000);
    }
    setInterval(() => loadIncidents().catch(() => {}), 10000);   // near-real-time incident feed
    setInterval(refreshKpis, 20000);
  })();
})();
