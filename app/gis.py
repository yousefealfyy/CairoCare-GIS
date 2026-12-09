"""
gis.py - the in-memory spatial context of the application.

Built once at start-up from the `districts` table:
  * a local km projection centred on Cairo,
  * the study-area boundary (convex hull of district centres buffered 4 km),
  * district zones = Thiessen (Voronoi) polygons of district centres,
  * a dasymetric population surface (grid points carrying population weights).
"""
from __future__ import annotations

from . import spatial

CAIRO_REF_LAT = 30.05
CAIRO_REF_LON = 31.25
BOUNDARY_BUFFER_KM = 4.0
POP_GRID_SPACING_KM = 1.0


class GisContext:
    def __init__(self, districts: list[dict]):
        self.proj = spatial.LocalProjection(CAIRO_REF_LAT, CAIRO_REF_LON)
        self.districts = {d["id"]: d for d in districts}

        sites_xy = [self.proj.forward(d["lon"], d["lat"]) for d in districts]
        hull = spatial.convex_hull(sites_xy)
        self.boundary_xy = spatial.buffer_convex(hull, BOUNDARY_BUFFER_KM, segments=16)
        self.boundary_lonlat = spatial.close_ring(self.proj.ring_inverse(self.boundary_xy))

        cells = spatial.voronoi_cells(sites_xy, self.boundary_xy)
        self.district_xy: dict[int, list] = {}
        self.district_lonlat: dict[int, list] = {}
        self.district_area_km2: dict[int, float] = {}
        for d, cell in zip(districts, cells):
            self.district_xy[d["id"]] = cell
            self.district_lonlat[d["id"]] = spatial.close_ring(self.proj.ring_inverse(cell))
            self.district_area_km2[d["id"]] = round(abs(spatial.polygon_area(cell)), 2)

        self.pop_points = spatial.build_population_points(
            districts, self.district_xy, self.proj, spacing_km=POP_GRID_SPACING_KM)

    # ------------------------------------------------------------------
    def to_xy(self, lat: float, lon: float):
        return self.proj.forward(lon, lat)

    def in_study_area(self, lat: float, lon: float) -> bool:
        x, y = self.to_xy(lat, lon)
        return spatial.point_in_polygon(x, y, self.boundary_xy)

    def locate_district(self, lat: float, lon: float):
        """Point-in-polygon lookup of the district zone containing a point."""
        x, y = self.to_xy(lat, lon)
        for did, ring in self.district_xy.items():
            if spatial.point_in_polygon(x, y, ring):
                return did
        return None

    def district_name(self, did) -> str:
        d = self.districts.get(did)
        return d["name"] if d else "Outside study area"
