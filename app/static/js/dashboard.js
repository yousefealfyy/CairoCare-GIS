/* CairoCare GIS - Dashboard page (Chart.js). */
"use strict";

(() => {
  Chart.defaults.font.family = getComputedStyle(document.documentElement).fontFamily;
  Chart.defaults.color = "#475569";
  Chart.defaults.plugins.legend.display = false;
  Chart.defaults.maintainAspectRatio = false;
  Chart.defaults.animation.duration = 400;

  const BRAND = "#12606F";
  const TYPE_COLORS = ["#12606F", "#E63946", "#F4A261", "#7C3AED", "#2A9D8F", "#3B82F6", "#94A3B8"];
  const grid = { color: "#EEF2F6" };
  const charts = {};

  function upsert(id, config) {
    if (charts[id]) {
      charts[id].data = config.data;
      charts[id].update();
    } else {
      charts[id] = new Chart(document.getElementById(id), config);
    }
  }

  function kpi(label, value, alert = false) {
    return `<div class="kpi ${alert ? "alert" : ""}"><div class="v">${value}</div><div class="l">${label}</div></div>`;
  }

  async function load() {
    const days = document.getElementById("days").value;
    let s;
    try {
      s = await CC.api(`/api/stats?days=${days}&tz_offset=${-new Date().getTimezoneOffset()}`);
    } catch (e) { CC.toast(e.message, "error"); return; }
    const k = s.kpis;
    document.getElementById("kpis").innerHTML = [
      kpi(`Incidents (${s.window_days} d)`, CC.fmtInt(k.incidents)),
      kpi("Active incidents", k.active, k.active > 0),
      kpi("Critical incidents", k.critical, k.critical > 0),
      kpi("Avg. time to dispatch", k.avg_dispatch_min !== null ? `${k.avg_dispatch_min} min` : "–"),
      kpi("Avg. time to close", k.avg_resolution_min !== null ? `${CC.fmtNum(k.avg_resolution_min / 60, 1)} h` : "–"),
      kpi("Avg. responder distance", k.avg_responder_km !== null ? `${k.avg_responder_km} km` : "–"),
      kpi("Free hospital beds", `${CC.fmtInt(k.available_beds)}<small> / ${CC.fmtInt(k.total_beds)}</small>`),
      kpi("Population ≤ 5 km of hospital", `${k.population_covered_5km_pct}%`),
    ].join("");

    const tl = s.timeline;
    upsert("c-timeline", { type: "line", data: { labels: tl.labels.map((d) => d.slice(5)), datasets: [{
      data: tl.values, borderColor: BRAND, backgroundColor: "rgba(18,96,111,.12)", fill: true, cubicInterpolationMode: "monotone", pointRadius: 2 }] },
      options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid }, x: { grid: { display: false } } } } });

    const types = Object.keys(s.by_type);
    upsert("c-type", { type: "doughnut", data: { labels: types, datasets: [{ data: types.map((t) => s.by_type[t]),
      backgroundColor: TYPE_COLORS, borderWidth: 2 }] },
      options: { cutout: "58%", plugins: { legend: { display: true, position: "bottom", labels: { boxWidth: 10, font: { size: 11 } } } } } });

    const sevs = ["Low", "Moderate", "High", "Critical"];
    upsert("c-sev", { type: "bar", data: { labels: sevs, datasets: [{ data: sevs.map((x) => s.by_severity[x] || 0),
      backgroundColor: [CC.SEVERITY_COLORS[1], CC.SEVERITY_COLORS[2], CC.SEVERITY_COLORS[3], CC.SEVERITY_COLORS[4]], borderRadius: 6 }] },
      options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid }, x: { grid: { display: false } } } } });

    upsert("c-hour", { type: "bar", data: { labels: s.by_hour.map((_, h) => `${String(h).padStart(2, "0")}h`),
      datasets: [{ data: s.by_hour, backgroundColor: BRAND, borderRadius: 4 }] },
      options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 }, grid }, x: { grid: { display: false } } } } });

    const dn = Object.keys(s.by_district);
    upsert("c-district", { type: "bar", data: { labels: dn, datasets: [{ data: dn.map((d) => s.by_district[d]),
      backgroundColor: "#E63946", borderRadius: 4 }] },
      options: { indexAxis: "y", scales: { x: { beginAtZero: true, ticks: { precision: 0 }, grid }, y: { grid: { display: false } } } } });

    const occ = s.hospital_occupancy;
    upsert("c-occ", { type: "bar", data: { labels: occ.map((h) => h.name.length > 34 ? h.name.slice(0, 32) + "…" : h.name),
      datasets: [{ data: occ.map((h) => h.occupancy_pct), backgroundColor: occ.map((h) => h.occupancy_pct >= 97 ? "#C1121F" : h.occupancy_pct >= 93 ? "#F4A261" : "#2A9D8F"), borderRadius: 4 }] },
      options: { indexAxis: "y", scales: { x: { min: 80, max: 100, ticks: { callback: (v) => v + "%" }, grid }, y: { grid: { display: false } } } } });

    document.getElementById("t-coverage").innerHTML = s.least_covered_districts.map((d) => `
      <tr><td>${CC.esc(d.name)}</td><td class="num">${CC.fmtInt(d.population)}</td><td class="num">${CC.fmtInt(d.covered_population)}</td>
      <td class="num"><b class="${d.coverage_pct < 50 ? "bad" : d.coverage_pct < 90 ? "" : "good"}">${d.coverage_pct}%</b></td>
      <td class="num">${d.mean_distance_km} km</td></tr>`).join("");
  }

  document.getElementById("days").addEventListener("change", load);
  load();
  setInterval(load, 15000);
})();
