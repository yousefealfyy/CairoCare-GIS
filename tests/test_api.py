"""Integration / validation tests of the REST API and the GIS context."""
import json

import pytest

from app import services, spatial

TAHRIR = {"lat": 30.0444, "lon": 31.2357}


# ---------------- GIS context ----------------
def test_districts_are_a_partition_of_the_study_area(gis):
    # district areas are stored rounded to 0.01 km2, so allow 0.005 km2 per district
    total = sum(gis.district_area_km2.values())
    boundary = abs(spatial.polygon_area(gis.boundary_xy))
    assert total == pytest.approx(boundary, abs=0.005 * len(gis.district_area_km2))


def test_every_district_centre_falls_in_its_own_zone(gis):
    for did, d in gis.districts.items():
        assert gis.locate_district(d["lat"], d["lon"]) == did


def test_population_surface_preserves_totals(gis):
    for did, d in gis.districts.items():
        s = sum(p["weight"] for p in gis.pop_points if p["district_id"] == did)
        assert s == pytest.approx(d["population"])


def test_point_outside_study_area(gis):
    assert not gis.in_study_area(31.2001, 29.9187)      # Alexandria
    assert gis.in_study_area(TAHRIR["lat"], TAHRIR["lon"])


# ---------------- pages ----------------
@pytest.mark.parametrize("url", ["/", "/dashboard", "/facilities", "/about"])
def test_pages_render(client, url):
    r = client.get(url)
    assert r.status_code == 200
    assert b"CairoCare" in r.data


# ---------------- read endpoints ----------------
def test_health(client):
    assert client.get("/api/health").get_json()["status"] == "ok"


def test_facilities_geojson(client):
    fc = client.get("/api/facilities").get_json()
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) == 63
    f = fc["features"][0]
    assert f["geometry"]["type"] == "Point"
    lon, lat = f["geometry"]["coordinates"]
    assert 30.8 < lon < 31.7 and 29.8 < lat < 30.3            # GeoJSON order = [lon, lat]


def test_facilities_filter_by_type(client):
    fc = client.get("/api/facilities?type=hospital").get_json()
    assert len(fc["features"]) == 34
    assert {f["properties"]["type"] for f in fc["features"]} == {"hospital"}
    assert client.get("/api/facilities?type=school").status_code == 400


def test_districts_geojson(client):
    fc = client.get("/api/districts").get_json()
    assert len(fc["features"]) == 29
    ring = fc["features"][0]["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1]                                 # closed ring (RFC 7946)


def test_nearest_hospital_from_tahrir(client):
    r = client.get(f"/api/nearest?lat={TAHRIR['lat']}&lon={TAHRIR['lon']}&k=3").get_json()
    d = [x["distance_km"] for x in r["results"]]
    assert len(d) == 3 and d == sorted(d)
    assert d[0] < 2.0


def test_nearest_with_specialty_filter(client):
    r = client.get("/api/nearest?lat=30.05&lon=31.25&k=5&specialty=Burns").get_json()
    assert all("Burns" in x["specialties"] for x in r["results"])


@pytest.mark.parametrize("qs", ["lat=abc&lon=31.2", "lat=30&lon=500", "lon=31.2", "lat=30&lon=31&k=0"])
def test_nearest_rejects_bad_input(client, qs):
    assert client.get(f"/api/nearest?{qs}").status_code == 400


# ---------------- incident life-cycle ----------------
def _new_incident(client, **kw):
    body = {"type": "Road accident", "severity": 3, "description": "Test", **TAHRIR}
    body.update(kw)
    return client.post("/api/incidents", data=json.dumps(body), content_type="application/json")


def test_create_incident_returns_recommendation(client):
    r = _new_incident(client)
    assert r.status_code == 201
    p = r.get_json()["properties"]
    assert p["status"] == "reported"
    assert p["district"] == "Downtown & Qasr El Nil"
    rec = p["recommendation"]
    assert rec["responder_type"] == "ambulance"
    assert rec["required_specialty"] == "Trauma"
    assert "Trauma" in rec["hospital"]["specialties"]


def test_fire_incident_goes_to_civil_defense(client):
    p = _new_incident(client, type="Fire", severity=3).get_json()["properties"]
    assert p["recommendation"]["responder_type"] == "fire"
    assert p["responder"].startswith("Civil Defense")


@pytest.mark.parametrize("override,msg", [
    ({"type": "Alien invasion"}, "type"),
    ({"severity": 7}, "severity"),
    ({"lat": 31.2001, "lon": 29.9187}, "outside"),
    ({"lat": None}, "lat"),
])
def test_create_incident_validation(client, override, msg):
    r = _new_incident(client, **override)
    assert r.status_code == 400
    assert msg in r.get_json()["error"]


def test_incident_status_workflow_and_bed_reservation(client):
    p = _new_incident(client, severity=4).get_json()["properties"]
    hid = p["hospital_id"]
    beds_before = client.get(f"/api/facilities/{hid}").get_json()["properties"]["available_beds"]

    r = client.patch(f"/api/incidents/{p['id']}", json={"status": "dispatched"})
    assert r.status_code == 200 and r.get_json()["properties"]["status"] == "dispatched"
    beds_after = client.get(f"/api/facilities/{hid}").get_json()["properties"]["available_beds"]
    assert beds_after == beds_before - 1

    r = client.patch(f"/api/incidents/{p['id']}", json={"status": "resolved"})
    props = r.get_json()["properties"]
    assert props["status"] == "resolved" and props["resolved_at"]
    assert [e["status"] for e in props["log"]] == ["reported", "dispatched", "resolved"]

    # cannot go backwards
    assert client.patch(f"/api/incidents/{p['id']}", json={"status": "reported"}).status_code == 409


def test_new_incident_appears_in_feed(client):
    before = client.get("/api/incidents").get_json()["max_id"]
    _new_incident(client)
    fc = client.get(f"/api/incidents?since_id={before}").get_json()
    assert len(fc["features"]) == 1


def test_unknown_incident_404(client):
    assert client.get("/api/incidents/99999").status_code == 404


# ---------------- facility CRUD ----------------
def test_update_facility_capacity(client):
    r = client.patch("/api/facilities/1", json={"available_beds": 5, "status": "limited"})
    assert r.status_code == 200
    p = r.get_json()["properties"]
    assert p["available_beds"] == 5 and p["status"] == "limited"


def test_update_facility_rejects_more_free_than_total(client):
    assert client.patch("/api/facilities/1", json={"available_beds": 999999}).status_code == 400
    assert client.patch("/api/facilities/1", json={"total_beds": 10, "available_beds": 20}).status_code == 400


def test_create_facility(client):
    r = client.post("/api/facilities", json={"name": "Test Field Hospital", "type": "hospital",
                                              "lat": 30.17, "lon": 31.41, "total_beds": 100, "available_beds": 40})
    assert r.status_code == 201
    assert r.get_json()["properties"]["district"] == "El Salam City"


def test_closed_hospital_is_excluded_from_nearest(client):
    first = client.get("/api/nearest?lat=30.0313&lon=31.2287&k=1").get_json()["results"][0]
    client.patch(f"/api/facilities/{first['id']}", json={"status": "closed"})
    again = client.get("/api/nearest?lat=30.0313&lon=31.2287&k=1").get_json()["results"][0]
    assert again["id"] != first["id"]


# ---------------- analysis ----------------
def test_coverage_increases_with_radius(client):
    c3 = client.get("/api/analysis/coverage?radius=3").get_json()["coverage_pct"]
    c5 = client.get("/api/analysis/coverage?radius=5").get_json()["coverage_pct"]
    c10 = client.get("/api/analysis/coverage?radius=10").get_json()["coverage_pct"]
    assert c3 <= c5 <= c10 <= 100


def test_site_suggestions_improve_coverage(client):
    r = client.get("/api/analysis/site-suggestions?radius=5&n=3").get_json()
    assert len(r["features"]) == 3
    assert r["coverage_after_pct"] > r["coverage_before_pct"]
    gains = [f["properties"]["new_population_covered"] for f in r["features"]]
    assert gains == sorted(gains, reverse=True)           # greedy => non-increasing gains


def test_new_hospital_raises_coverage(client):
    before = client.get("/api/analysis/coverage?radius=5").get_json()["coverage_pct"]
    client.post("/api/facilities", json={"name": "El Salam New Hospital", "type": "hospital",
                                          "lat": 30.17, "lon": 31.41, "total_beds": 200, "available_beds": 200})
    after = client.get("/api/analysis/coverage?radius=5").get_json()["coverage_pct"]
    assert after > before


def test_service_zones_one_per_hospital(client):
    fc = client.get("/api/analysis/service-zones?type=hospital").get_json()
    assert len(fc["features"]) == 34
    served = sum(f["properties"]["population_served"] for f in fc["features"])
    assert served == pytest.approx(14_680_000, rel=1e-3)


def test_hotspots_and_stats(client):
    hs = client.get("/api/analysis/hotspots").get_json()
    assert hs["features"] and all("z" in f["properties"] for f in hs["features"])
    s = client.get("/api/stats?days=30").get_json()
    assert s["kpis"]["hospitals"] == 34
    assert len(s["timeline"]["values"]) == 30
    assert sum(s["by_hour"]) == s["kpis"]["incidents"]


def test_exports(client):
    r = client.get("/api/export/hospitals.geojson")
    assert r.status_code == 200 and r.mimetype == "application/geo+json"
    assert len(json.loads(r.data)["features"]) == 34
    csv = client.get("/api/export/incidents.csv").data.decode()
    assert csv.splitlines()[0].startswith("id,type,severity")
    assert client.get("/api/export/nothing.geojson").status_code == 404


# ---------------- business rules ----------------
@pytest.mark.parametrize("itype,sev,expected", [
    ("Medical emergency", 4, "ICU"),
    ("Fire", 3, "Burns"),
    ("Road accident", 3, "Trauma"),
    ("Medical emergency", 2, None),
])
def test_required_specialty_rules(itype, sev, expected):
    assert services.required_specialty(itype, sev) == expected
