/* CairoCare GIS - shared front-end helpers (API client, toasts, formatting, map symbols). */
"use strict";

const CC = (() => {
  /* ---------- REST client ---------- */
  async function api(path, options = {}) {
    const opts = Object.assign({ headers: {} }, options);
    if (opts.body && typeof opts.body !== "string") {
      opts.body = JSON.stringify(opts.body);
      opts.headers["Content-Type"] = "application/json";
    }
    const res = await fetch(path, opts);
    let data = null;
    try { data = await res.json(); } catch (_) { /* non-JSON */ }
    if (!res.ok) {
      const msg = (data && data.error) || `${res.status} ${res.statusText}`;
      throw new Error(msg);
    }
    return data;
  }

  /* ---------- toasts ---------- */
  function toast(message, kind = "info", ms = 4200) {
    const box = document.getElementById("toasts");
    if (!box) return;
    const el = document.createElement("div");
    el.className = `toast toast-${kind}`;
    el.textContent = message;
    box.appendChild(el);
    requestAnimationFrame(() => el.classList.add("show"));
    setTimeout(() => { el.classList.remove("show"); setTimeout(() => el.remove(), 300); }, ms);
  }

  /* ---------- formatting ---------- */
  const nf = new Intl.NumberFormat("en-US");
  const fmtNum = (n, d = 0) => (n === null || n === undefined || Number.isNaN(n)) ? "–"
    : Number(n).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d });
  const fmtInt = (n) => (n === null || n === undefined) ? "–" : nf.format(Math.round(n));

  function fmtTime(iso) {
    if (!iso) return "–";
    const d = new Date(iso);
    return d.toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  }
  function timeAgo(iso) {
    if (!iso) return "";
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return `${Math.floor(s / 86400)} d ago`;
  }
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /* ---------- symbology ---------- */
  const SEVERITY_COLORS = { 1: "#2A9D8F", 2: "#E9C46A", 3: "#F4A261", 4: "#E63946" };
  const SEVERITY_LABELS = { 1: "Low", 2: "Moderate", 3: "High", 4: "Critical" };
  const STATUS_LABELS = { reported: "Reported", dispatched: "Dispatched", resolved: "Resolved" };
  const FACILITY_STYLE = {
    hospital: { color: "#C1121F", glyph: "H", label: "Hospital" },
    ambulance: { color: "#1D4ED8", glyph: "A", label: "Ambulance point" },
    fire: { color: "#EA580C", glyph: "F", label: "Civil-defense station" },
  };

  function facilityIcon(type, opts = {}) {
    const st = FACILITY_STYLE[type] || FACILITY_STYLE.hospital;
    const ring = opts.status === "closed" ? "#6B7280" : opts.status === "limited" ? "#F59E0B" : "#fff";
    const size = type === "hospital" ? 28 : 24;
    const html = `<svg width="${size}" height="${size}" viewBox="0 0 28 28" aria-hidden="true">
        <rect x="2" y="2" width="24" height="24" rx="${type === "hospital" ? 6 : 12}" fill="${st.color}" stroke="${ring}" stroke-width="2.5"/>
        ${type === "hospital"
          ? '<path d="M11.5 7h5v4.5H21v5h-4.5V21h-5v-4.5H7v-5h4.5z" fill="#fff"/>'
          : `<text x="14" y="18.5" text-anchor="middle" font-family="Arial" font-weight="700" font-size="12" fill="#fff">${st.glyph}</text>`}
      </svg>`;
    return L.divIcon({ html, className: "fac-icon", iconSize: [size, size], iconAnchor: [size / 2, size / 2], popupAnchor: [0, -size / 2] });
  }

  function incidentIcon(p) {
    const c = SEVERITY_COLORS[p.severity] || "#666";
    const active = p.status !== "resolved";
    const size = 14 + p.severity * 3;
    const html = `<span class="inc-dot ${active ? "pulse" : "done"}" style="--c:${c};width:${size}px;height:${size}px"></span>`;
    return L.divIcon({ html, className: "inc-icon", iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
  }

  /* sequential colour ramp (light -> dark) */
  function ramp(colors, breaks, v) {
    if (v === null || v === undefined) return "#ccc";
    for (let i = breaks.length - 1; i >= 0; i--) if (v >= breaks[i]) return colors[i];
    return colors[0];
  }

  /* quantile breaks for a choropleth */
  function quantiles(values, k) {
    const v = values.filter((x) => x !== null && x !== undefined).sort((a, b) => a - b);
    if (!v.length) return [0];
    const out = [];
    for (let i = 0; i < k; i++) out.push(v[Math.floor((i / k) * (v.length - 1))]);
    return out;
  }

  /* ---------- clock ---------- */
  function startClock() {
    const el = document.getElementById("clock");
    if (!el) return;
    const tick = () => { el.textContent = new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" }); };
    tick();
    setInterval(tick, 1000);
  }
  document.addEventListener("DOMContentLoaded", startClock);

  function basemaps() {
    return {
      "Light grey (Esri)": L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
        maxNativeZoom: 16, maxZoom: 19, attribution: "Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors" }),
      "Streets (OpenStreetMap)": L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" }),
      "Satellite (Esri)": L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19, attribution: "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics" }),
    };
  }

  return { api, toast, fmtNum, fmtInt, fmtTime, timeAgo, esc, SEVERITY_COLORS, SEVERITY_LABELS,
           STATUS_LABELS, FACILITY_STYLE, facilityIcon, incidentIcon, ramp, quantiles, basemaps };
})();
