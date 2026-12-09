"""Unit tests (verification) of the spatial engine - app/spatial.py."""
import math

import pytest

from app import spatial


# ---------------- distances ----------------
def test_haversine_zero_distance():
    assert spatial.haversine_km(30.0444, 31.2357, 30.0444, 31.2357) == pytest.approx(0.0, abs=1e-9)


def test_haversine_one_degree_latitude():
    # one degree of latitude on the mean-radius sphere = 111.195 km
    assert spatial.haversine_km(30.0, 31.0, 31.0, 31.0) == pytest.approx(111.195, rel=1e-4)


def test_haversine_cairo_to_alexandria():
    # Tahrir Square -> Alexandria (Raml station): about 180 km great-circle
    d = spatial.haversine_km(30.0444, 31.2357, 31.2001, 29.9187)
    assert 175 < d < 185


def test_haversine_symmetry():
    a = spatial.haversine_km(29.96, 31.25, 30.13, 31.33)
    b = spatial.haversine_km(30.13, 31.33, 29.96, 31.25)
    assert a == pytest.approx(b)


def test_destination_point_round_trip():
    lon, lat = spatial.destination_point(30.05, 31.25, 90.0, 5.0)
    assert spatial.haversine_km(30.05, 31.25, lat, lon) == pytest.approx(5.0, rel=1e-6)


def test_eta_increases_with_distance():
    assert spatial.estimate_eta_minutes(1) < spatial.estimate_eta_minutes(5) < spatial.estimate_eta_minutes(10)
    assert spatial.estimate_eta_minutes(0) == pytest.approx(2.0)   # dispatch delay only


# ---------------- projection ----------------
def test_projection_round_trip():
    proj = spatial.LocalProjection(30.05, 31.25)
    x, y = proj.forward(31.40, 29.90)
    lon, lat = proj.inverse(x, y)
    assert lon == pytest.approx(31.40) and lat == pytest.approx(29.90)


def test_projection_matches_haversine_within_half_percent():
    proj = spatial.LocalProjection(30.05, 31.25)
    a, b = (31.20, 30.00), (31.45, 30.15)
    xa, ya = proj.forward(*a)
    xb, yb = proj.forward(*b)
    planar = math.hypot(xb - xa, yb - ya)
    sphere = spatial.haversine_km(a[1], a[0], b[1], b[0])
    assert abs(planar - sphere) / sphere < 0.005


# ---------------- polygons ----------------
SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]


@pytest.mark.parametrize("pt,expected", [((5, 5), True), ((15, 5), False), ((-1, -1), False), ((9.99, 0.01), True)])
def test_point_in_polygon_square(pt, expected):
    assert spatial.point_in_polygon(pt[0], pt[1], SQUARE) is expected


def test_point_in_concave_polygon():
    # "U" shape: the notch (5, 8) is outside, the arms are inside
    u = [(0, 0), (10, 0), (10, 10), (7, 10), (7, 4), (3, 4), (3, 10), (0, 10)]
    assert spatial.point_in_polygon(1, 8, u)
    assert not spatial.point_in_polygon(5, 8, u)


def test_polygon_area_and_orientation():
    assert spatial.polygon_area(SQUARE) == pytest.approx(100.0)
    assert spatial.polygon_area(list(reversed(SQUARE))) == pytest.approx(-100.0)


def test_polygon_centroid():
    assert spatial.polygon_centroid(SQUARE) == pytest.approx((5.0, 5.0))


def test_convex_hull_drops_interior_points():
    pts = SQUARE + [(5, 5), (2, 3), (8, 1)]
    hull = spatial.convex_hull(pts)
    assert sorted(hull) == sorted(SQUARE)
    assert spatial.polygon_area(hull) > 0          # counter-clockwise


def test_buffer_convex_grows_area():
    buf = spatial.buffer_convex(SQUARE, 1.0, segments=64)
    # Minkowski sum area = A + P*r + pi*r^2 = 100 + 40 + pi
    assert spatial.polygon_area(buf) == pytest.approx(100 + 40 + math.pi, rel=0.01)


def test_clip_halfplane():
    clipped = spatial.clip_halfplane(SQUARE, 1, 0, 4)   # keep x <= 4
    assert spatial.polygon_area(clipped) == pytest.approx(40.0)


def test_voronoi_cells_partition_the_boundary():
    sites = [(2, 2), (8, 2), (5, 8), (2, 8)]
    cells = spatial.voronoi_cells(sites, SQUARE)
    total = sum(abs(spatial.polygon_area(c)) for c in cells)
    assert total == pytest.approx(100.0)                      # no gaps, no overlaps
    for s, cell in zip(sites, cells):
        assert spatial.point_in_polygon(s[0], s[1], cell)       # each site lies in its own cell


def test_voronoi_cell_points_are_closest_to_their_site():
    sites = [(1, 1), (9, 3), (4, 9)]
    cells = spatial.voronoi_cells(sites, SQUARE)
    for i, cell in enumerate(cells):
        cx, cy = spatial.polygon_centroid(cell)
        dists = [math.hypot(cx - x, cy - y) for x, y in sites]
        assert dists.index(min(dists)) == i


def test_circle_ring_radius():
    ring = spatial.circle_ring(30.05, 31.25, 3.0, segments=32)
    assert ring[0] == ring[-1]
    for lon, lat in ring[:-1]:
        assert spatial.haversine_km(30.05, 31.25, lat, lon) == pytest.approx(3.0, rel=1e-3)


# ---------------- spatial index & analyses ----------------
def test_grid_index_matches_brute_force():
    import random
    rng = random.Random(1)
    pts = [(rng.uniform(0, 50), rng.uniform(0, 50)) for _ in range(500)]
    idx = spatial.GridIndex(cell_km=2.5)
    for i, (x, y) in enumerate(pts):
        idx.insert(x, y, i)
    for qx, qy, r in [(25, 25, 5), (0, 0, 7.5), (49, 10, 3)]:
        brute = {i for i, (x, y) in enumerate(pts) if math.hypot(x - qx, y - qy) <= r}
        assert set(idx.query_radius(qx, qy, r)) == brute


def test_nearest_features_sorted():
    feats = [{"id": 1, "lat": 30.10, "lon": 31.30}, {"id": 2, "lat": 30.05, "lon": 31.25},
             {"id": 3, "lat": 29.90, "lon": 31.20}]
    res = spatial.nearest_features(30.051, 31.251, feats, k=2)
    assert [r["id"] for r in res] == [2, 1]
    assert res[0]["distance_km"] < res[1]["distance_km"]
    assert "eta_min" in res[0]


def _pop(x, y, w, d=1):
    return {"x": x, "y": y, "lat": 0, "lon": 0, "weight": w, "district_id": d}


def test_coverage_analysis():
    pop = [_pop(0, 0, 100), _pop(3, 0, 100), _pop(10, 0, 200, d=2)]
    res = spatial.coverage_analysis(pop, [(0, 0)], radius_km=5)
    assert res["coverage_pct"] == pytest.approx(50.0)
    assert res["districts"][1]["coverage_pct"] == 100.0
    assert res["districts"][2]["coverage_pct"] == 0.0


def test_greedy_mclp_picks_largest_uncovered_cluster():
    pop = [_pop(0, 0, 10)] + [_pop(50 + i * 0.5, 0, 100) for i in range(5)] + [_pop(100, 0, 20)]
    sites = spatial.greedy_mclp(pop, facilities_xy=[(0, 0)], radius_km=3, n_sites=2)
    assert sites[0]["new_population_covered"] == 500
    assert sites[1]["new_population_covered"] == 20


def test_hotspot_grid_flags_cluster():
    proj = spatial.LocalProjection(30.05, 31.25)
    cluster = [{"lat": 30.05 + i * 0.001, "lon": 31.25, "severity": 4} for i in range(12)]
    scattered = [{"lat": 29.90 + i * 0.03, "lon": 31.10 + i * 0.03, "severity": 1} for i in range(10)]
    ref = [(x, y) for x in range(-30, 30, 2) for y in range(-30, 30, 2)]
    cells = spatial.hotspot_grid(cluster + scattered, proj, cell_km=1.5, reference_xy=ref)
    top = cells[0]
    assert top["hot"] and top["count"] >= 10
