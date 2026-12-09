/* CairoCare GIS - Facility manager page (CRUD over /api/facilities). */
"use strict";

(() => {
  const $ = (s) => document.querySelector(s);
  let all = [];

  async function load() {
    const fc = await CC.api("/api/facilities");
    all = fc.features.map((f) => Object.assign(f.properties, { lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] }));
    render();
  }

  function render() {
    const q = $("#q").value.trim().toLowerCase();
    const type = $("#type").value;
    const list = all.filter((f) => (!type || f.type === type) &&
      (!q || f.name.toLowerCase().includes(q) || (f.district || "").toLowerCase().includes(q)));
    $("#count").textContent = `${list.length} facilities`;
    $("#rows").innerHTML = list.map((f) => {
      const isH = f.type === "hospital";
      const occ = f.occupancy_pct;
      return `<tr data-id="${f.id}">
        <td><b>${CC.esc(f.name)}</b><br><small>${CC.FACILITY_STYLE[f.type].label}${f.ownership ? " · " + CC.esc(f.ownership) : ""}</small></td>
        <td>${CC.esc(f.district)}</td>
        <td class="num">${isH ? `<input type="number" min="0" name="total_beds" value="${f.total_beds}">` : "–"}</td>
        <td class="num">${isH ? `<input type="number" min="0" name="available_beds" value="${f.available_beds}">` : "–"}</td>
        <td class="num">${isH && occ !== null ? `<b class="${occ >= 97 ? "bad" : ""}">${CC.fmtNum(occ, 1)}%</b>` : "–"}</td>
        <td><select name="status">${window.FACILITY_STATUSES.map((s) => `<option ${s === f.status ? "selected" : ""}>${s}</option>`).join("")}</select></td>
        <td><button class="btn btn-sm btn-primary" data-save="${f.id}">Save</button></td>
      </tr>`;
    }).join("");
  }

  $("#rows").addEventListener("click", async (e) => {
    const id = e.target.dataset.save;
    if (!id) return;
    const tr = e.target.closest("tr");
    const body = { status: tr.querySelector("[name=status]").value };
    const tb = tr.querySelector("[name=total_beds]");
    const ab = tr.querySelector("[name=available_beds]");
    if (tb) body.total_beds = Number(tb.value);
    if (ab) body.available_beds = Number(ab.value);
    e.target.disabled = true;
    try {
      await CC.api(`/api/facilities/${id}`, { method: "PATCH", body });
      CC.toast("Facility updated", "success");
      await load();
    } catch (err) { CC.toast(err.message, "error"); e.target.disabled = false; }
  });
  $("#q").addEventListener("input", render);
  $("#type").addEventListener("change", render);

  /* ---- add form with mini-map picker ---- */
  const mini = L.map("mini-map", { zoomControl: true, attributionControl: false }).setView([30.05, 31.25], 10);
  CC.basemaps()["Streets (OpenStreetMap)"].addTo(mini);
  CC.api("/api/boundary").then((b) => L.geoJSON(b, { style: { color: "#0B3C49", weight: 2, dashArray: "5 4", fill: false } }).addTo(mini));
  let pin = null;
  const form = $("#add-form");
  function setPin(ll) {
    form.elements.lat.value = ll.lat.toFixed(6);
    form.elements.lon.value = ll.lng.toFixed(6);
    if (pin) pin.setLatLng(ll); else pin = L.marker(ll, { icon: CC.facilityIcon(form.elements.type.value) }).addTo(mini);
  }
  mini.on("click", (e) => setPin(e.latlng));
  form.elements.type.addEventListener("change", () => pin && pin.setIcon(CC.facilityIcon(form.elements.type.value)));
  ["lat", "lon"].forEach((n) => form.elements[n].addEventListener("change", () => {
    if (form.elements.lat.value && form.elements.lon.value) setPin(L.latLng(+form.elements.lat.value, +form.elements.lon.value));
  }));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    const body = Object.fromEntries(fd.entries());
    ["lat", "lon", "total_beds", "available_beds"].forEach((k) => { body[k] = body[k] === "" ? null : Number(body[k]); });
    try {
      const f = await CC.api("/api/facilities", { method: "POST", body });
      CC.toast(`Added "${f.properties.name}" in ${f.properties.district}`, "success");
      form.reset();
      if (pin) { mini.removeLayer(pin); pin = null; }
      $("#type").value = f.properties.type;
      await load();
    } catch (err) { CC.toast(err.message, "error"); }
  });

  load().catch((e) => CC.toast(e.message, "error"));
})();
