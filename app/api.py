"""
api.py - RESTful JSON / GeoJSON API (Flask blueprint mounted at /api).
"""
from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, jsonify, request

from . import services, spatial
from .db import get_db, get_gis, rows

bp = Blueprint("api", __name__, url_prefix="/api")


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


@bp.errorhandler(ApiError)
def _handle_api_error(err: ApiError):
    return jsonify({"error": err.message}), err.status


def _num(source: dict, name: str, lo: float, hi: float, default=None, cast=float):
    raw = source.get(name, default)
    if raw is None or raw == "":
        raise ApiError(f"'{name}' is required")
    try:
        val = cast(raw)
    except (TypeError, ValueError):
        raise ApiError(f"'{name}' must be a number")
    if val != val or not (lo <= val <= hi):          # NaN or out of range
        raise ApiError(f"'{name}' must be between {lo} and {hi}")
    return val


def feature(geometry: dict, props: dict) -> dict:
    return {"type": "Feature", "geometry": geometry, "properties": props}


def point(lon: float, lat: float) -> dict:
    return {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]}


def polygon(ring: list) -> dict:
    return {"type": "Polygon", "coordinates": [ring]}


def fc(features: list, **meta) -> dict:
    out = {"type": "FeatureCollection", "features": features}
    out.update(meta)
    return out


def parse_iso(ts: str | None):
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def minutes_between(a: str | None, b: str | None):
    da, db_ = parse_iso(a), parse_iso(b)
    if not da or not db_:
        return None
    return round((db_ - da).total_seconds() / 60.0, 1)


def load_facilities(ftype: str | None = None) -> list[dict]:
    sql = "SELECT * FROM facilities"
    args: tuple = ()
    if ftype:
        sql += " WHERE type = ?"
        args = (ftype,)
    return rows(get_db().execute(sql + " ORDER BY id", args))


def facility_props(f: dict) -> dict:
    gis = get_gis()
    occ = None
    if f["type"] == "hospital" and f["total_beds"]:
        occ = round(100.0 * (f["total_beds"] - f["available_beds"]) / f["total_beds"], 1)
    return {
        "id": f["id"], "name": f["name"], "type": f["type"], "ownership": f["ownership"],
        "district_id": f["district_id"], "district": gis.district_name(f["district_id"]),
        "total_beds": f["total_beds"], "available_beds": f["available_beds"], "icu_beds": f["icu_beds"],
        "occupancy_pct": occ,
        "specialties": [s for s in (f["specialties"] or "").split(",") if s],
        "status": f["status"], "updated_at": f["updated_at"],
    }


def incident_props(i: dict, names: dict) -> dict:
    gis = get_gis()
    return {
        "id": i["id"], "type": i["type"], "severity": i["severity"],
        "severity_label": services.SEVERITY_LABELS.get(i["severity"], "?"),
        "description": i["description"], "status": i["status"], "reporter": i["reporter"],
        "district_id": i["district_id"], "district": gis.district_name(i["district_id"]),
        "responder_id": i["responder_id"], "responder": names.get(i["responder_id"]),
        "hospital_id": i["hospital_id"], "hospital": names.get(i["hospital_id"]),
        "responder_distance_km": i["responder_distance_km"],
        "hospital_distance_km": i["hospital_distance_km"],
        "reported_at": i["reported_at"], "dispatched_at": i["dispatched_at"], "resolved_at": i["resolved_at"],
        "dispatch_min": minutes_between(i["reported_at"], i["dispatched_at"]),
    }


def facility_names() -> dict:
    return {r["id"]: r["name"] for r in get_db().execute("SELECT id, name FROM facilities")}


# ----------------------------------------------------------------------
# meta
# ----------------------------------------------------------------------
@bp.get("/health")
def health():
    return jsonify({"status": "ok", "time": services.utc_now_iso()})


@bp.get("/meta")
def meta():
    return jsonify({
        "incident_types": services.INCIDENT_TYPES,
        "severity_labels": services.SEVERITY_LABELS,
        "statuses": services.STATUSES,
        "facility_types": services.FACILITY_TYPES,
        "facility_statuses": services.FACILITY_STATUSES,
    })


@bp.get("/boundary")
def boundary():
    gis = get_gis()
    area = abs(spatial.polygon_area(gis.boundary_xy))
    return jsonify(fc([feature(polygon(gis.boundary_lonlat), {"name": "Greater Cairo study area",
                                                               "area_km2": round(area, 1)})]))


# ----------------------------------------------------------------------
# districts
# ----------------------------------------------------------------------
@bp.get("/districts")
def districts():
    gis = get_gis()
    db = get_db()
    hosp = defaultdict(lambda: {"n": 0, "beds": 0})
    for f in db.execute("SELECT district_id, total_beds FROM facilities WHERE type='hospital'"):
        hosp[f["district_id"]]["n"] += 1
        hosp[f["district_id"]]["beds"] += f["total_beds"]
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    inc = Counter(r["district_id"] for r in db.execute(
        "SELECT district_id FROM incidents WHERE reported_at >= ?", (since[:19] + "Z",)))
    feats = []
    for d in rows(db.execute("SELECT * FROM districts ORDER BY id")):
        area = gis.district_area_km2[d["id"]]
        beds = hosp[d["id"]]["beds"]
        feats.append(feature(polygon(gis.district_lonlat[d["id"]]), {
            "id": d["id"], "code": d["code"], "name": d["name"], "governorate": d["governorate"],
            "population": d["population"], "area_km2": area,
            "density_per_km2": round(d["population"] / area) if area else None,
            "hospitals": hosp[d["id"]]["n"], "hospital_beds": beds,
            "beds_per_10k": round(beds / d["population"] * 10000, 1) if d["population"] else None,
            "incidents_30d": inc.get(d["id"], 0),
            "centre": [d["lon"], d["lat"]],
        }))
    return jsonify(fc(feats))


# ----------------------------------------------------------------------
# facilities (CRUD)
# ----------------------------------------------------------------------
@bp.get("/facilities")
def list_facilities():
    ftype = request.args.get("type")
    if ftype and ftype not in services.FACILITY_TYPES:
        raise ApiError(f"type must be one of {services.FACILITY_TYPES}")
    feats = [feature(point(f["lon"], f["lat"]), facility_props(f)) for f in load_facilities(ftype)]
    return jsonify(fc(feats))


@bp.get("/facilities/<int:fid>")
def get_facility(fid: int):
    f = get_db().execute("SELECT * FROM facilities WHERE id = ?", (fid,)).fetchone()
    if not f:
        raise ApiError("facility not found", 404)
    f = dict(f)
    return jsonify(feature(point(f["lon"], f["lat"]), facility_props(f)))


@bp.post("/facilities")
def create_facility():
    body = request.get_json(silent=True) or {}
    gis = get_gis()
    name = str(body.get("name", "")).strip()
    if not (3 <= len(name) <= 120):
        raise ApiError("'name' must be 3-120 characters")
    ftype = body.get("type")
    if ftype not in services.FACILITY_TYPES:
        raise ApiError(f"'type' must be one of {services.FACILITY_TYPES}")
    lat = _num(body, "lat", -90, 90)
    lon = _num(body, "lon", -180, 180)
    if not gis.in_study_area(lat, lon):
        raise ApiError("location is outside the Greater Cairo study area")
    total = _num(body, "total_beds", 0, 10000, default=0, cast=int)
    avail = _num(body, "available_beds", 0, 10000, default=0, cast=int)
    icu = _num(body, "icu_beds", 0, 10000, default=0, cast=int)
    if avail > total:
        raise ApiError("'available_beds' cannot exceed 'total_beds'")
    specialties = ",".join(s.strip() for s in str(body.get("specialties", "")).split(",") if s.strip())
    db = get_db()
    cur = db.execute(
        "INSERT INTO facilities (name, type, lat, lon, district_id, ownership, total_beds, available_beds,"
        " icu_beds, specialties, status, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'operational', ?)",
        (name, ftype, lat, lon, gis.locate_district(lat, lon), str(body.get("ownership", ""))[:40],
         total, avail, icu, specialties, services.utc_now_iso()))
    db.commit()
    return get_facility(cur.lastrowid), 201


@bp.patch("/facilities/<int:fid>")
def update_facility(fid: int):
    db = get_db()
    f = db.execute("SELECT * FROM facilities WHERE id = ?", (fid,)).fetchone()
    if not f:
        raise ApiError("facility not found", 404)
    f = dict(f)
    body = request.get_json(silent=True) or {}
    updates = {}
    for key in ("total_beds", "available_beds", "icu_beds"):
        if key in body:
            updates[key] = _num(body, key, 0, 10000, cast=int)
    if "status" in body:
        if body["status"] not in services.FACILITY_STATUSES:
            raise ApiError(f"'status' must be one of {services.FACILITY_STATUSES}")
        updates["status"] = body["status"]
    if not updates:
        raise ApiError("nothing to update")
    total = updates.get("total_beds", f["total_beds"])
    avail = updates.get("available_beds", f["available_beds"])
    if avail > total:
        raise ApiError("'available_beds' cannot exceed 'total_beds'")
    updates["updated_at"] = services.utc_now_iso()
    sets = ", ".join(f"{k} = ?" for k in updates)
    db.execute(f"UPDATE facilities SET {sets} WHERE id = ?", (*updates.values(), fid))
    db.commit()
    return get_facility(fid)


# ----------------------------------------------------------------------
# incidents
# ----------------------------------------------------------------------
@bp.get("/incidents")
def list_incidents():
    sql = "SELECT * FROM incidents WHERE 1=1"
    args: list = []
    status = request.args.get("status")
    if status:
        wanted = [s for s in status.split(",") if s]
        bad = [s for s in wanted if s not in services.STATUSES]
        if bad:
            raise ApiError(f"unknown status {bad}")
        sql += f" AND status IN ({','.join('?' * len(wanted))})"
        args += wanted
    itype = request.args.get("type")
    if itype:
        sql += " AND type = ?"
        args.append(itype)
    if request.args.get("min_severity"):
        sql += " AND severity >= ?"
        args.append(_num(request.args, "min_severity", 1, 4, cast=int))
    days = _num(request.args, "days", 1, 3650, default=30, cast=int)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0)
    sql += " AND reported_at >= ?"
    args.append(since.isoformat().replace("+00:00", "Z"))
    if request.args.get("since_id"):
        sql += " AND id > ?"
        args.append(_num(request.args, "since_id", 0, 10**9, cast=int))
    sql += " ORDER BY reported_at DESC"
    names = facility_names()
    feats = [feature(point(i["lon"], i["lat"]), incident_props(i, names))
             for i in rows(get_db().execute(sql, args))]
    max_id = get_db().execute("SELECT COALESCE(MAX(id), 0) FROM incidents").fetchone()[0]
    return jsonify(fc(feats, max_id=max_id))


@bp.get("/incidents/<int:iid>")
def get_incident(iid: int):
    db = get_db()
    i = db.execute("SELECT * FROM incidents WHERE id = ?", (iid,)).fetchone()
    if not i:
        raise ApiError("incident not found", 404)
    i = dict(i)
    f = feature(point(i["lon"], i["lat"]), incident_props(i, facility_names()))
    f["properties"]["log"] = rows(db.execute(
        "SELECT status, note, created_at FROM incident_log WHERE incident_id = ? ORDER BY id", (iid,)))
    return jsonify(f)


@bp.post("/incidents")
def create_incident():
    body = request.get_json(silent=True) or {}
    gis = get_gis()
    itype = body.get("type")
    if itype not in services.INCIDENT_TYPES:
        raise ApiError(f"'type' must be one of {services.INCIDENT_TYPES}")
    severity = _num(body, "severity", 1, 4, cast=int)
    lat = _num(body, "lat", -90, 90)
    lon = _num(body, "lon", -180, 180)
    if not gis.in_study_area(lat, lon):
        raise ApiError("location is outside the Greater Cairo study area")
    description = str(body.get("description", "")).strip()[:500]
    reporter = str(body.get("reporter", "")).strip()[:80]

    rec = services.recommend_dispatch(load_facilities(), lat, lon, itype, severity)
    responder, hospital = rec["responder"], rec["hospital"]
    now = services.utc_now_iso()
    db = get_db()
    cur = db.execute(
        "INSERT INTO incidents (type, severity, description, lat, lon, district_id, status, reporter,"
        " responder_id, hospital_id, responder_distance_km, hospital_distance_km, reported_at)"
        " VALUES (?, ?, ?, ?, ?, ?, 'reported', ?, ?, ?, ?, ?, ?)",
        (itype, severity, description, round(lat, 6), round(lon, 6), gis.locate_district(lat, lon), reporter,
         responder["id"] if responder else None, hospital["id"] if hospital else None,
         responder["distance_km"] if responder else None, hospital["distance_km"] if hospital else None, now))
    iid = cur.lastrowid
    db.execute("INSERT INTO incident_log (incident_id, status, note, created_at) VALUES (?, 'reported', ?, ?)",
               (iid, "Incident reported via web map", now))
    db.commit()
    resp = get_incident(iid).get_json()
    resp["properties"]["recommendation"] = rec
    return jsonify(resp), 201


@bp.patch("/incidents/<int:iid>")
def update_incident(iid: int):
    db = get_db()
    i = db.execute("SELECT * FROM incidents WHERE id = ?", (iid,)).fetchone()
    if not i:
        raise ApiError("incident not found", 404)
    i = dict(i)
    body = request.get_json(silent=True) or {}
    new_status = body.get("status")
    if new_status not in services.STATUSES:
        raise ApiError(f"'status' must be one of {services.STATUSES}")
    order = {s: n for n, s in enumerate(services.STATUSES)}
    if order[new_status] <= order[i["status"]]:
        raise ApiError(f"cannot move incident from '{i['status']}' to '{new_status}'", 409)
    now = services.utc_now_iso()
    note = str(body.get("note", "")).strip()[:200]
    if new_status == "dispatched":
        db.execute("UPDATE incidents SET status='dispatched', dispatched_at=? WHERE id=?", (now, iid))
        if i["hospital_id"]:
            # reserve one bed at the receiving hospital
            db.execute("UPDATE facilities SET available_beds = MAX(available_beds - 1, 0), updated_at=?"
                       " WHERE id = ?", (now, i["hospital_id"]))
        note = note or "Responder dispatched"
    else:
        if not i["dispatched_at"]:
            db.execute("UPDATE incidents SET dispatched_at=? WHERE id=?", (now, iid))
        db.execute("UPDATE incidents SET status='resolved', resolved_at=? WHERE id=?", (now, iid))
        note = note or "Incident closed"
    db.execute("INSERT INTO incident_log (incident_id, status, note, created_at) VALUES (?, ?, ?, ?)",
               (iid, new_status, note, now))
    db.commit()
    return get_incident(iid)


# ----------------------------------------------------------------------
# proximity
# ----------------------------------------------------------------------
@bp.get("/nearest")
def nearest():
    lat = _num(request.args, "lat", -90, 90)
    lon = _num(request.args, "lon", -180, 180)
    ftype = request.args.get("type", "hospital")
    if ftype not in services.FACILITY_TYPES:
        raise ApiError(f"type must be one of {services.FACILITY_TYPES}")
    k = _num(request.args, "k", 1, 20, default=3, cast=int)
    specialty = request.args.get("specialty", "").strip()
    min_beds = _num(request.args, "min_beds", 0, 10000, default=0, cast=int)
    cands = [f for f in load_facilities(ftype) if f["status"] != "closed"]
    if specialty:
        cands = [f for f in cands if specialty in (f["specialties"] or "").split(",")]
    if min_beds:
        cands = [f for f in cands if f["available_beds"] >= min_beds]
    results = []
    for f in spatial.nearest_features(lat, lon, cands, k=k):
        props = facility_props(f)
        props.update({"distance_km": f["distance_km"], "eta_min": f["eta_min"],
                      "lat": f["lat"], "lon": f["lon"]})
        results.append(props)
    gis = get_gis()
    return jsonify({"origin": {"lat": lat, "lon": lon,
                               "district": gis.district_name(gis.locate_district(lat, lon))},
                    "results": results})


# ----------------------------------------------------------------------
# spatial analysis
# ----------------------------------------------------------------------
def _facility_xy(ftype: str) -> list:
    gis = get_gis()
    return [gis.to_xy(f["lat"], f["lon"]) for f in load_facilities(ftype) if f["status"] != "closed"]


@bp.get("/analysis/coverage")
def analysis_coverage():
    gis = get_gis()
    radius = _num(request.args, "radius", 0.5, 30, default=5)
    ftype = request.args.get("type", "hospital")
    if ftype not in services.FACILITY_TYPES:
        raise ApiError(f"type must be one of {services.FACILITY_TYPES}")
    res = spatial.coverage_analysis(gis.pop_points, _facility_xy(ftype), radius)
    res["type"] = ftype
    res["districts"] = [dict(v, id=k, name=gis.district_name(k)) for k, v in res["districts"].items()]
    res["districts"].sort(key=lambda d: d["coverage_pct"])
    return jsonify(res)


@bp.get("/analysis/site-suggestions")
def analysis_sites():
    gis = get_gis()
    radius = _num(request.args, "radius", 0.5, 30, default=5)
    n = _num(request.args, "n", 1, 10, default=3, cast=int)
    xy = _facility_xy("hospital")
    before = spatial.coverage_analysis(gis.pop_points, xy, radius)
    sites = spatial.greedy_mclp(gis.pop_points, xy, radius, n_sites=n)
    after = spatial.coverage_analysis(gis.pop_points, xy + [gis.to_xy(s["lat"], s["lon"]) for s in sites], radius)
    feats = []
    for rank, s in enumerate(sites, 1):
        feats.append(feature(point(s["lon"], s["lat"]), {
            "rank": rank, "district": gis.district_name(s["district_id"]),
            "new_population_covered": s["new_population_covered"], "radius_km": radius}))
    return jsonify(fc(feats, coverage_before_pct=before["coverage_pct"],
                      coverage_after_pct=after["coverage_pct"], radius_km=radius))


@bp.get("/analysis/service-zones")
def analysis_service_zones():
    """Thiessen polygons: the area for which each facility is the closest one."""
    gis = get_gis()
    ftype = request.args.get("type", "hospital")
    if ftype not in services.FACILITY_TYPES:
        raise ApiError(f"type must be one of {services.FACILITY_TYPES}")
    facs = [f for f in load_facilities(ftype) if f["status"] != "closed"]
    sites = [gis.to_xy(f["lat"], f["lon"]) for f in facs]
    cells = spatial.voronoi_cells(sites, gis.boundary_xy)
    served = [0.0] * len(facs)
    for p in gis.pop_points:
        best = min(range(len(sites)), key=lambda j: (p["x"] - sites[j][0]) ** 2 + (p["y"] - sites[j][1]) ** 2)
        served[best] += p["weight"]
    feats = []
    for f, cell, pop in zip(facs, cells, served):
        if len(cell) < 3:
            continue
        props = {"facility_id": f["id"], "name": f["name"], "area_km2": round(abs(spatial.polygon_area(cell)), 1),
                 "population_served": round(pop)}
        if ftype == "hospital":
            props["beds_per_10k"] = round(f["total_beds"] / pop * 10000, 1) if pop else None
        feats.append(feature(polygon(spatial.close_ring(gis.proj.ring_inverse(cell))), props))
    return jsonify(fc(feats))


@bp.get("/analysis/hotspots")
def analysis_hotspots():
    gis = get_gis()
    cell = _num(request.args, "cell_km", 0.5, 10, default=1.5)
    days = _num(request.args, "days", 1, 3650, default=30, cast=int)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0)
    pts = rows(get_db().execute("SELECT lat, lon, severity FROM incidents WHERE reported_at >= ?",
                                (since.isoformat().replace("+00:00", "Z"),)))
    feats = [feature(polygon(c["ring"]), {k: c[k] for k in ("count", "score", "z", "hot")})
             for c in spatial.hotspot_grid(pts, gis.proj, cell_km=cell,
                                           reference_xy=[(p["x"], p["y"]) for p in gis.pop_points])]
    return jsonify(fc(feats, cell_km=cell))


@bp.get("/analysis/buffers")
def analysis_buffers():
    radius = _num(request.args, "radius", 0.1, 30, default=5)
    ftype = request.args.get("type", "hospital")
    if ftype not in services.FACILITY_TYPES:
        raise ApiError(f"type must be one of {services.FACILITY_TYPES}")
    feats = [feature(polygon(spatial.circle_ring(f["lat"], f["lon"], radius)),
                     {"facility_id": f["id"], "name": f["name"], "radius_km": radius})
             for f in load_facilities(ftype)]
    return jsonify(fc(feats))


# ----------------------------------------------------------------------
# dashboard statistics
# ----------------------------------------------------------------------
@bp.get("/stats")
def stats():
    db = get_db()
    gis = get_gis()
    days = _num(request.args, "days", 1, 3650, default=30, cast=int)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0)
    incs = rows(db.execute("SELECT * FROM incidents WHERE reported_at >= ? ORDER BY reported_at",
                           (since.isoformat().replace("+00:00", "Z"),)))
    hospitals = load_facilities("hospital")
    dispatch = [m for m in (minutes_between(i["reported_at"], i["dispatched_at"]) for i in incs) if m is not None]
    resolve = [m for m in (minutes_between(i["reported_at"], i["resolved_at"]) for i in incs) if m is not None]
    resp_dist = [i["responder_distance_km"] for i in incs if i["responder_distance_km"] is not None]
    # convert timestamps to the viewer's local time (offset in minutes, e.g. +120 for Cairo)
    offset = timedelta(minutes=_num(request.args, "tz_offset", -840, 840, default=120, cast=int))
    local_times = [parse_iso(i["reported_at"]) + offset for i in incs]
    by_day = Counter(t.strftime("%Y-%m-%d") for t in local_times)
    local_now = datetime.now(timezone.utc) + offset
    day_labels = [(local_now - timedelta(days=days - 1 - n)).strftime("%Y-%m-%d") for n in range(days)]
    cov = spatial.coverage_analysis(gis.pop_points, _facility_xy("hospital"), 5.0)
    total_beds = sum(h["total_beds"] for h in hospitals)
    avail_beds = sum(h["available_beds"] for h in hospitals)
    by_district = Counter(gis.district_name(i["district_id"]) for i in incs)
    return jsonify({
        "window_days": days,
        "kpis": {
            "incidents": len(incs),
            "active": sum(1 for i in incs if i["status"] != "resolved"),
            "critical": sum(1 for i in incs if i["severity"] == 4),
            "avg_dispatch_min": round(sum(dispatch) / len(dispatch), 1) if dispatch else None,
            "avg_resolution_min": round(sum(resolve) / len(resolve), 1) if resolve else None,
            "avg_responder_km": round(sum(resp_dist) / len(resp_dist), 2) if resp_dist else None,
            "hospitals": len(hospitals),
            "total_beds": total_beds,
            "available_beds": avail_beds,
            "occupancy_pct": round(100 * (total_beds - avail_beds) / total_beds, 1) if total_beds else None,
            "population_covered_5km_pct": cov["coverage_pct"],
        },
        "by_type": Counter(i["type"] for i in incs),
        "by_severity": {services.SEVERITY_LABELS[k]: v for k, v in sorted(Counter(i["severity"] for i in incs).items())},
        "by_status": Counter(i["status"] for i in incs),
        "by_district": dict(by_district.most_common(10)),
        "by_hour": [sum(1 for t in local_times if t.hour == h) for h in range(24)],
        "timeline": {"labels": day_labels, "values": [by_day.get(d, 0) for d in day_labels]},
        "hospital_occupancy": sorted(
            [{"name": h["name"], "occupancy_pct": round(100 * (h["total_beds"] - h["available_beds"]) / h["total_beds"], 1)
              if h["total_beds"] else 0, "available_beds": h["available_beds"]} for h in hospitals],
            key=lambda r: -r["occupancy_pct"])[:10],
        "least_covered_districts": sorted(
            [dict(v, name=gis.district_name(k)) for k, v in cov["districts"].items()],
            key=lambda d: d["coverage_pct"])[:8],
    })


# ----------------------------------------------------------------------
# export
# ----------------------------------------------------------------------
EXPORTABLE = {
    "hospitals": lambda: list_facilities_of("hospital"),
    "ambulance": lambda: list_facilities_of("ambulance"),
    "fire": lambda: list_facilities_of("fire"),
    "districts": lambda: districts().get_json(),
    "boundary": lambda: boundary().get_json(),
    "service-zones": lambda: analysis_service_zones().get_json(),
}


def list_facilities_of(ftype: str) -> dict:
    return fc([feature(point(f["lon"], f["lat"]), facility_props(f)) for f in load_facilities(ftype)])


@bp.get("/export/<layer>.geojson")
def export_geojson(layer: str):
    if layer == "incidents":
        names = facility_names()
        data = fc([feature(point(i["lon"], i["lat"]), incident_props(i, names))
                   for i in rows(get_db().execute("SELECT * FROM incidents ORDER BY id"))])
    elif layer in EXPORTABLE:
        data = EXPORTABLE[layer]()
    else:
        raise ApiError(f"unknown layer '{layer}'", 404)
    return Response(json.dumps(data, ensure_ascii=False, indent=1), mimetype="application/geo+json",
                    headers={"Content-Disposition": f"attachment; filename=cairocare_{layer}.geojson"})


@bp.get("/export/incidents.csv")
def export_csv():
    names = facility_names()
    buf = io.StringIO()
    cols = ["id", "type", "severity", "severity_label", "status", "district", "lat", "lon", "description",
            "responder", "responder_distance_km", "hospital", "hospital_distance_km",
            "reported_at", "dispatched_at", "resolved_at", "dispatch_min"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for i in rows(get_db().execute("SELECT * FROM incidents ORDER BY id")):
        props = incident_props(i, names)
        props.update({"lat": i["lat"], "lon": i["lon"]})
        w.writerow(props)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=cairocare_incidents.csv"})
