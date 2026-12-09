"""
db.py - SQLite persistence layer: schema, connection handling and seed data.
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import current_app, g

from . import services
from .gis import GisContext

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS districts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    code            TEXT    NOT NULL UNIQUE,
    name            TEXT    NOT NULL,
    governorate     TEXT    NOT NULL,
    lat             REAL    NOT NULL,
    lon             REAL    NOT NULL,
    population      INTEGER NOT NULL CHECK (population >= 0),
    urban_radius_km REAL    NOT NULL CHECK (urban_radius_km > 0)
);

CREATE TABLE IF NOT EXISTS facilities (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT    NOT NULL,
    type           TEXT    NOT NULL CHECK (type IN ('hospital', 'ambulance', 'fire')),
    lat            REAL    NOT NULL,
    lon            REAL    NOT NULL,
    district_id    INTEGER REFERENCES districts(id),
    ownership      TEXT    DEFAULT '',
    total_beds     INTEGER NOT NULL DEFAULT 0 CHECK (total_beds >= 0),
    available_beds INTEGER NOT NULL DEFAULT 0 CHECK (available_beds >= 0),
    icu_beds       INTEGER NOT NULL DEFAULT 0 CHECK (icu_beds >= 0),
    specialties    TEXT    NOT NULL DEFAULT '',
    status         TEXT    NOT NULL DEFAULT 'operational'
                   CHECK (status IN ('operational', 'limited', 'closed')),
    updated_at     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    type                  TEXT    NOT NULL,
    severity              INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 4),
    description           TEXT    NOT NULL DEFAULT '',
    lat                   REAL    NOT NULL,
    lon                   REAL    NOT NULL,
    district_id           INTEGER REFERENCES districts(id),
    status                TEXT    NOT NULL DEFAULT 'reported'
                          CHECK (status IN ('reported', 'dispatched', 'resolved')),
    reporter              TEXT    NOT NULL DEFAULT '',
    responder_id          INTEGER REFERENCES facilities(id),
    hospital_id           INTEGER REFERENCES facilities(id),
    responder_distance_km REAL,
    hospital_distance_km  REAL,
    reported_at           TEXT    NOT NULL,
    dispatched_at         TEXT,
    resolved_at           TEXT
);

CREATE TABLE IF NOT EXISTS incident_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    status      TEXT    NOT NULL,
    note        TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_facilities_type ON facilities(type);
CREATE INDEX IF NOT EXISTS idx_incidents_status ON incidents(status);
CREATE INDEX IF NOT EXISTS idx_incidents_reported ON incidents(reported_at);
"""


# ----------------------------------------------------------------------
# Connection handling (one connection per request, stored on flask.g)
# ----------------------------------------------------------------------
def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def get_gis() -> GisContext:
    return current_app.extensions["gis"]


# ----------------------------------------------------------------------
# Initialisation & seeding
# ----------------------------------------------------------------------
def init_app(app) -> None:
    app.teardown_appcontext(close_db)
    db_path = app.config["DATABASE"]
    reset = app.config.get("RESET_DB", False)
    if reset and os.path.exists(db_path):
        os.remove(db_path)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM districts").fetchone()[0] == 0:
            seed_districts(conn)
        districts = rows(conn.execute("SELECT * FROM districts ORDER BY id"))
        gis = GisContext(districts)
        app.extensions["gis"] = gis
        if conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0] == 0:
            seed_facilities(conn, gis)
        if conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] == 0 and app.config.get("SEED_INCIDENTS", True):
            seed_incidents(conn, gis, n=app.config.get("SEED_INCIDENT_COUNT", 90))
        conn.commit()
    finally:
        conn.close()


def _load_json(name: str) -> dict:
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as fh:
        return json.load(fh)


def seed_districts(conn: sqlite3.Connection) -> None:
    for d in _load_json("districts.json")["districts"]:
        conn.execute(
            "INSERT INTO districts (code, name, governorate, lat, lon, population, urban_radius_km)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (d["code"], d["name"], d["governorate"], d["lat"], d["lon"], d["population"], d["urban_radius_km"]),
        )


def seed_facilities(conn: sqlite3.Connection, gis: GisContext) -> None:
    data = _load_json("facilities.json")
    now = services.utc_now_iso()
    for ftype, key in (("hospital", "hospitals"), ("ambulance", "ambulance"), ("fire", "fire")):
        for f in data[key]:
            conn.execute(
                "INSERT INTO facilities (name, type, lat, lon, district_id, ownership, total_beds,"
                " available_beds, icu_beds, specialties, status, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f["name"], ftype, f["lat"], f["lon"], gis.locate_district(f["lat"], f["lon"]),
                 f.get("ownership", "Public" if ftype == "hospital" else "Government"),
                 f.get("total_beds", 0), f.get("available_beds", 0), f.get("icu_beds", 0),
                 f.get("specialties", ""), "operational", now),
            )


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def seed_incidents(conn: sqlite3.Connection, gis: GisContext, n: int = 90, seed: int = 467) -> None:
    """Generate a reproducible, realistic incident history for the last 28 days."""
    rng = random.Random(seed)
    facilities = rows(conn.execute("SELECT * FROM facilities"))
    weights = [p["weight"] for p in gis.pop_points]
    type_weights = [0.34, 0.30, 0.12, 0.05, 0.07, 0.04, 0.08]
    sev_weights = [0.25, 0.38, 0.25, 0.12]
    now = datetime.now(timezone.utc)
    descriptions = {
        "Road accident": ["Collision between two cars", "Microbus overturned", "Motorcycle hit by car", "Pedestrian struck at crossing"],
        "Medical emergency": ["Elderly patient with chest pain", "Child with breathing difficulty", "Diabetic emergency", "Person collapsed in the street"],
        "Fire": ["Apartment kitchen fire", "Shop fire on ground floor", "Rubbish fire spreading to cars", "Electrical fire in building"],
        "Building collapse": ["Partial collapse of old building", "Balcony collapse", "Wall collapse at construction site"],
        "Gas leak": ["Gas cylinder leak in apartment", "Smell of gas in residential block"],
        "Flooding": ["Street flooding after heavy rain", "Water main burst flooding road"],
        "Other": ["Person trapped in elevator", "Fallen tree blocking road", "Electric cable down"],
    }

    created = 0
    attempts = 0
    while created < n and attempts < n * 5:
        attempts += 1
        p = rng.choices(gis.pop_points, weights=weights, k=1)[0]
        lat = p["lat"] + rng.uniform(-0.004, 0.004)
        lon = p["lon"] + rng.uniform(-0.004, 0.004)
        did = gis.locate_district(lat, lon)
        if did is None:
            continue
        itype = rng.choices(services.INCIDENT_TYPES, weights=type_weights, k=1)[0]
        sev = rng.choices([1, 2, 3, 4], weights=sev_weights, k=1)[0]
        # the most recent incidents are kept "live" so the demo has active work
        if created < 7:
            reported = now - timedelta(minutes=rng.randint(5, 240))
        else:
            hour = rng.choices(range(24), weights=[1, 1, 1, 1, 1, 2, 3, 5, 7, 7, 6, 6, 6, 6, 7, 8, 8, 8, 7, 6, 5, 4, 3, 2])[0]
            day = rng.randint(1, 28)
            reported = (now - timedelta(days=day)).replace(hour=hour, minute=rng.randint(0, 59), second=0)
        rec = services.recommend_dispatch(facilities, lat, lon, itype, sev)
        responder, hospital = rec["responder"], rec["hospital"]

        if created < 7:
            status = "reported" if created % 2 == 0 else "dispatched"
        else:
            status = "resolved"
        dispatched = reported + timedelta(minutes=rng.randint(2, 11)) if status != "reported" else None
        resolved = dispatched + timedelta(minutes=rng.randint(25, 160)) if status == "resolved" else None

        cur = conn.execute(
            "INSERT INTO incidents (type, severity, description, lat, lon, district_id, status, reporter,"
            " responder_id, hospital_id, responder_distance_km, hospital_distance_km, reported_at, dispatched_at, resolved_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (itype, sev, rng.choice(descriptions[itype]), round(lat, 6), round(lon, 6), did, status, "Seed data",
             responder["id"] if responder else None,
             hospital["id"] if hospital else None,
             responder["distance_km"] if responder else None,
             hospital["distance_km"] if hospital else None,
             _iso(reported), _iso(dispatched) if dispatched else None, _iso(resolved) if resolved else None),
        )
        iid = cur.lastrowid
        conn.execute("INSERT INTO incident_log (incident_id, status, note, created_at) VALUES (?, 'reported', 'Incident reported', ?)",
                     (iid, _iso(reported)))
        if dispatched:
            conn.execute("INSERT INTO incident_log (incident_id, status, note, created_at) VALUES (?, 'dispatched', ?, ?)",
                         (iid, f"Dispatched {responder['name'] if responder else ''}", _iso(dispatched)))
        if resolved:
            conn.execute("INSERT INTO incident_log (incident_id, status, note, created_at) VALUES (?, 'resolved', 'Incident closed', ?)",
                         (iid, _iso(resolved)))
        created += 1
