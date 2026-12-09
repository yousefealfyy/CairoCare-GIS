"""
spatial.py - the GIS / computational-geometry engine of CairoCare GIS.

Everything here is written in pure Python (no GDAL / Shapely) so the project
runs on any machine with only Flask installed.

Conventions
-----------
* Geographic coordinates are WGS-84 (EPSG:4326) degrees.
* GeoJSON order is always [longitude, latitude].
* Planar work (areas, Voronoi, buffers, spatial index) is done in a local
  equirectangular projection measured in kilometres (see LocalProjection);
  over a ~70 km wide metropolitan area the distortion is well below 1 %.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Iterable, Sequence

EARTH_RADIUS_KM = 6371.0088          # IUGG mean Earth radius
KM_PER_DEG_LAT = EARTH_RADIUS_KM * math.pi / 180.0   # ~111.2 km

Point = tuple[float, float]           # (x, y) or (lon, lat)
Ring = list[Point]


# --------------------------------------------------------------------------
# 1. Distances
# --------------------------------------------------------------------------
def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two WGS-84 points (Sinnott, 1984)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def destination_point(lat: float, lon: float, bearing_deg: float, dist_km: float) -> Point:
    """Point reached travelling dist_km from (lat, lon) on an initial bearing.
    Returns (lon, lat) in GeoJSON order."""
    d = dist_km / EARTH_RADIUS_KM
    b = math.radians(bearing_deg)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(math.sin(b) * math.sin(d) * math.cos(p1),
                         math.cos(d) - math.sin(p1) * math.sin(p2))
    return (math.degrees(l2), math.degrees(p2))


def estimate_eta_minutes(distance_km: float, speed_kmh: float = 25.0,
                         detour_factor: float = 1.35, dispatch_min: float = 2.0) -> float:
    """Rough emergency travel-time estimate for Cairo traffic.

    Straight-line distance is inflated by a network detour factor and divided
    by an average urban emergency speed; a fixed dispatch delay is added.
    Used when the online routing service (OSRM) is unavailable."""
    return round(dispatch_min + (distance_km * detour_factor) / speed_kmh * 60.0, 1)


# --------------------------------------------------------------------------
# 2. Local planar projection (km)
# --------------------------------------------------------------------------
class LocalProjection:
    """Equirectangular projection centred on (ref_lat, ref_lon), units = km."""

    def __init__(self, ref_lat: float, ref_lon: float):
        self.ref_lat = ref_lat
        self.ref_lon = ref_lon
        self.ky = KM_PER_DEG_LAT
        self.kx = KM_PER_DEG_LAT * math.cos(math.radians(ref_lat))

    def forward(self, lon: float, lat: float) -> Point:
        return ((lon - self.ref_lon) * self.kx, (lat - self.ref_lat) * self.ky)

    def inverse(self, x: float, y: float) -> Point:
        return (self.ref_lon + x / self.kx, self.ref_lat + y / self.ky)

    def ring_forward(self, ring_lonlat: Sequence[Sequence[float]]) -> Ring:
        return [self.forward(p[0], p[1]) for p in ring_lonlat]

    def ring_inverse(self, ring_xy: Sequence[Point], ndigits: int = 6) -> list[list[float]]:
        out = []
        for x, y in ring_xy:
            lon, lat = self.inverse(x, y)
            out.append([round(lon, ndigits), round(lat, ndigits)])
        return out


# --------------------------------------------------------------------------
# 3. Polygon primitives
# --------------------------------------------------------------------------
def point_in_polygon(x: float, y: float, ring: Sequence[Sequence[float]]) -> bool:
    """Ray-casting (even-odd) test. Works for any simple polygon, closed or not."""
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y):
            x_cross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_cross:
                inside = not inside
        j = i
    return inside


def polygon_area(ring: Sequence[Point]) -> float:
    """Signed planar area by the shoelace formula (positive = counter-clockwise)."""
    s = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def polygon_centroid(ring: Sequence[Point]) -> Point:
    a = polygon_area(ring)
    if abs(a) < 1e-12:
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        return (sum(xs) / len(xs), sum(ys) / len(ys))
    cx = cy = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return (cx / (6 * a), cy / (6 * a))


def convex_hull(points: Iterable[Point]) -> Ring:
    """Andrew's monotone-chain convex hull, returned counter-clockwise."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return list(pts)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: Ring = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: Ring = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def buffer_convex(ring: Sequence[Point], dist: float, segments: int = 24) -> Ring:
    """Buffer of a convex polygon (Minkowski sum with a disk) - planar units."""
    pts = []
    for x, y in ring:
        for k in range(segments):
            t = 2 * math.pi * k / segments
            pts.append((x + dist * math.cos(t), y + dist * math.sin(t)))
    return convex_hull(pts)


def clip_halfplane(poly: Sequence[Point], a: float, b: float, c: float) -> Ring:
    """Sutherland-Hodgman clip of a polygon against the half-plane a*x + b*y <= c."""
    out: Ring = []
    n = len(poly)
    if n == 0:
        return out
    for i in range(n):
        cur = poly[i]
        prv = poly[i - 1]
        cur_in = a * cur[0] + b * cur[1] <= c + 1e-12
        prv_in = a * prv[0] + b * prv[1] <= c + 1e-12
        if cur_in != prv_in:
            # intersection of segment prv->cur with the line a*x + b*y = c
            dx, dy = cur[0] - prv[0], cur[1] - prv[1]
            denom = a * dx + b * dy
            t = (c - a * prv[0] - b * prv[1]) / denom if denom else 0.0
            out.append((prv[0] + t * dx, prv[1] + t * dy))
        if cur_in:
            out.append(cur)
    return out


def voronoi_cells(sites: Sequence[Point], boundary: Sequence[Point]) -> list[Ring]:
    """Thiessen (Voronoi) polygons of `sites`, clipped to a convex `boundary`.

    Each cell starts as the boundary and is clipped by the perpendicular-bisector
    half-plane against every other site:  (pj - pi) . p <= (|pj|^2 - |pi|^2) / 2.
    O(n^2) - perfectly adequate for the tens of features used here."""
    cells: list[Ring] = []
    for i, (xi, yi) in enumerate(sites):
        cell: Ring = list(boundary)
        for j, (xj, yj) in enumerate(sites):
            if i == j or (xi == xj and yi == yj):
                continue
            a, b = xj - xi, yj - yi
            c = (xj * xj + yj * yj - xi * xi - yi * yi) / 2.0
            cell = clip_halfplane(cell, a, b, c)
            if not cell:
                break
        cells.append(cell)
    return cells


def circle_ring(lat: float, lon: float, radius_km: float, segments: int = 64) -> list[list[float]]:
    """Geodesic circle (buffer of a point) as a closed GeoJSON ring."""
    ring = [list(destination_point(lat, lon, 360.0 * k / segments, radius_km))
            for k in range(segments)]
    ring.append(ring[0])
    return [[round(x, 6), round(y, 6)] for x, y in ring]


def close_ring(ring: list[list[float]]) -> list[list[float]]:
    if ring and ring[0] != ring[-1]:
        ring = ring + [ring[0]]
    return ring


# --------------------------------------------------------------------------
# 4. Spatial index
# --------------------------------------------------------------------------
class GridIndex:
    """Uniform-grid spatial index for fast radius queries in planar km space."""

    def __init__(self, cell_km: float = 1.0):
        self.cell = cell_km
        self.buckets: dict[tuple[int, int], list[tuple[float, float, object]]] = defaultdict(list)

    def _key(self, x: float, y: float) -> tuple[int, int]:
        return (math.floor(x / self.cell), math.floor(y / self.cell))

    def insert(self, x: float, y: float, item: object) -> None:
        self.buckets[self._key(x, y)].append((x, y, item))

    def query_radius(self, x: float, y: float, r: float) -> list[object]:
        kx, ky = self._key(x, y)
        span = int(math.ceil(r / self.cell))
        r2 = r * r
        found = []
        for gx in range(kx - span, kx + span + 1):
            for gy in range(ky - span, ky + span + 1):
                for px, py, item in self.buckets.get((gx, gy), ()):
                    if (px - x) ** 2 + (py - y) ** 2 <= r2:
                        found.append(item)
        return found


# --------------------------------------------------------------------------
# 5. GIS analyses
# --------------------------------------------------------------------------
def nearest_features(lat: float, lon: float, features: Sequence[dict], k: int = 3) -> list[dict]:
    """k nearest features (dicts with 'lat'/'lon') by great-circle distance."""
    scored = []
    for f in features:
        d = haversine_km(lat, lon, f["lat"], f["lon"])
        scored.append((d, f))
    scored.sort(key=lambda t: t[0])
    out = []
    for d, f in scored[:k]:
        item = dict(f)
        item["distance_km"] = round(d, 3)
        item["eta_min"] = estimate_eta_minutes(d)
        out.append(item)
    return out


def build_population_points(districts: Sequence[dict], polygons: dict, proj: LocalProjection,
                            spacing_km: float = 1.0) -> list[dict]:
    """Dasymetric population surface.

    Each district's population is spread evenly over grid points (spacing_km)
    that lie both inside the district polygon and inside its built-up radius
    ('urban_radius_km') around the district centre. Returns a list of
    {x, y, lat, lon, weight, district_id}."""
    pts: list[dict] = []
    for d in districts:
        cx, cy = proj.forward(d["lon"], d["lat"])
        r = d["urban_radius_km"]
        ring_xy = polygons.get(d["id"])
        cand = []
        gx0 = math.floor((cx - r) / spacing_km)
        gx1 = math.ceil((cx + r) / spacing_km)
        gy0 = math.floor((cy - r) / spacing_km)
        gy1 = math.ceil((cy + r) / spacing_km)
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                x, y = gx * spacing_km, gy * spacing_km
                if (x - cx) ** 2 + (y - cy) ** 2 > r * r:
                    continue
                if ring_xy and not point_in_polygon(x, y, ring_xy):
                    continue
                cand.append((x, y))
        if not cand:
            cand = [(cx, cy)]
        w = d["population"] / len(cand)
        for x, y in cand:
            lon, lat = proj.inverse(x, y)
            pts.append({"x": x, "y": y, "lat": lat, "lon": lon, "weight": w,
                        "district_id": d["id"]})
    return pts


def coverage_analysis(pop_points: Sequence[dict], facilities_xy: Sequence[Point],
                      radius_km: float) -> dict:
    """Share of population within radius_km of the nearest facility
    (location-set-covering style service-area analysis)."""
    per_district: dict = defaultdict(lambda: {"population": 0.0, "covered": 0.0, "dist_sum": 0.0})
    total = covered = 0.0
    for p in pop_points:
        best = min((math.hypot(p["x"] - fx, p["y"] - fy) for fx, fy in facilities_xy),
                   default=float("inf"))
        rec = per_district[p["district_id"]]
        rec["population"] += p["weight"]
        rec["dist_sum"] += best * p["weight"]
        total += p["weight"]
        if best <= radius_km:
            rec["covered"] += p["weight"]
            covered += p["weight"]
    districts = {}
    for did, rec in per_district.items():
        pop = rec["population"] or 1.0
        districts[did] = {
            "population": round(rec["population"]),
            "covered_population": round(rec["covered"]),
            "coverage_pct": round(100.0 * rec["covered"] / pop, 1),
            "mean_distance_km": round(rec["dist_sum"] / pop, 2),
        }
    return {
        "radius_km": radius_km,
        "total_population": round(total),
        "covered_population": round(covered),
        "coverage_pct": round(100.0 * covered / total, 1) if total else 0.0,
        "districts": districts,
    }


def greedy_mclp(pop_points: Sequence[dict], facilities_xy: Sequence[Point], radius_km: float,
                n_sites: int = 3) -> list[dict]:
    """Greedy heuristic for the Maximal Covering Location Problem (Church & ReVelle, 1974).

    Candidate sites are the population grid points. At each step the candidate
    that covers the largest *currently uncovered* population is chosen."""
    index = GridIndex(cell_km=max(radius_km / 2.0, 0.5))
    for i, p in enumerate(pop_points):
        index.insert(p["x"], p["y"], i)

    uncovered = [True] * len(pop_points)
    for i, p in enumerate(pop_points):
        for fx, fy in facilities_xy:
            if math.hypot(p["x"] - fx, p["y"] - fy) <= radius_km:
                uncovered[i] = False
                break

    neighbours = [index.query_radius(p["x"], p["y"], radius_km) for p in pop_points]
    chosen: list[dict] = []
    for _ in range(n_sites):
        best_i, best_gain = -1, 0.0
        for i, nb in enumerate(neighbours):
            gain = sum(pop_points[j]["weight"] for j in nb if uncovered[j])
            if gain > best_gain:
                best_i, best_gain = i, gain
        if best_i < 0 or best_gain <= 0:
            break
        for j in neighbours[best_i]:
            uncovered[j] = False
        c = pop_points[best_i]
        chosen.append({"lat": round(c["lat"], 6), "lon": round(c["lon"], 6),
                       "district_id": c["district_id"],
                       "new_population_covered": round(best_gain)})
    return chosen


def hotspot_grid(points: Sequence[dict], proj: LocalProjection, cell_km: float = 1.5,
                 reference_xy: Sequence[Point] | None = None) -> list[dict]:
    """Getis-Ord Gi* hot-spot analysis of incidents on a regular grid.

    * Each incident adds its severity (1-4) to the grid cell containing it.
    * The study set is every cell of the built-up area (cells containing a
      `reference_xy` point, e.g. the population surface) plus occupied cells,
      so empty desert does not dilute the statistic.
    * Spatial weights: binary queen contiguity (the cell + its 8 neighbours).
    * Gi* = (sum_j w_ij x_j - X_bar * W_i) / (S * sqrt((n * W_i - W_i^2) / (n - 1)))
      A z-score >= 1.96 marks a statistically significant hot spot (95 %)."""
    if not points:
        return []

    def key_of(x, y):
        return (math.floor(x / cell_km), math.floor(y / cell_km))

    cells: dict = defaultdict(lambda: {"count": 0, "score": 0.0})
    for p in points:
        x, y = proj.forward(p["lon"], p["lat"])
        k = key_of(x, y)
        cells[k]["count"] += 1
        cells[k]["score"] += p.get("severity", 1)

    study = set(cells)
    for x, y in reference_xy or ():
        study.add(key_of(x, y))
    n = len(study)
    values = {k: (cells[k]["score"] if k in cells else 0.0) for k in study}
    mean = sum(values.values()) / n
    s = math.sqrt(max(sum(v * v for v in values.values()) / n - mean ** 2, 1e-12))

    out = []
    for (gx, gy), c in cells.items():
        neigh = [(gx + dx, gy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (gx + dx, gy + dy) in study]
        w = len(neigh)
        local = sum(values[k] for k in neigh)
        denom = s * math.sqrt(max((n * w - w * w) / (n - 1), 1e-12)) if n > 1 else 1.0
        z = (local - mean * w) / denom
        x0, y0 = gx * cell_km, gy * cell_km
        ring_xy = [(x0, y0), (x0 + cell_km, y0), (x0 + cell_km, y0 + cell_km), (x0, y0 + cell_km)]
        out.append({"ring": close_ring(proj.ring_inverse(ring_xy)), "count": c["count"],
                    "score": round(c["score"], 1), "z": round(z, 2), "hot": z >= 1.96})
    out.sort(key=lambda r: -r["z"])
    return out
