"""
services.py - business rules (dispatch decision support) shared by the API
and the database seeder.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import spatial

INCIDENT_TYPES = [
    "Road accident",
    "Medical emergency",
    "Fire",
    "Building collapse",
    "Gas leak",
    "Flooding",
    "Other",
]
SEVERITY_LABELS = {1: "Low", 2: "Moderate", 3: "High", 4: "Critical"}
STATUSES = ["reported", "dispatched", "resolved"]
FACILITY_TYPES = ["hospital", "ambulance", "fire"]
FACILITY_STATUSES = ["operational", "limited", "closed"]

FIRE_LED_TYPES = {"Fire", "Building collapse", "Gas leak"}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def required_specialty(incident_type: str, severity: int):
    """Clinical routing rule: which specialty the receiving hospital should offer."""
    if severity >= 4:
        return "ICU"
    if incident_type == "Fire" and severity >= 3:
        return "Burns"
    if incident_type in ("Road accident", "Building collapse") and severity >= 3:
        return "Trauma"
    return None


def responder_type(incident_type: str) -> str:
    return "fire" if incident_type in FIRE_LED_TYPES else "ambulance"


def recommend_dispatch(facilities: list[dict], lat: float, lon: float,
                       incident_type: str, severity: int) -> dict:
    """Pick the nearest suitable first responder and receiving hospital.

    * responder: nearest ambulance point (or civil-defense station for
      fire-led incidents);
    * hospital: nearest operational hospital with free beds offering the
      required specialty; falls back to the nearest hospital with free beds."""
    rtype = responder_type(incident_type)
    responders = [f for f in facilities if f["type"] == rtype and f["status"] != "closed"]
    hospitals = [f for f in facilities if f["type"] == "hospital"
                 and f["status"] != "closed" and (f["available_beds"] or 0) > 0]

    spec = required_specialty(incident_type, severity)
    preferred = [h for h in hospitals if spec and spec in (h["specialties"] or "").split(",")]

    responder = spatial.nearest_features(lat, lon, responders, k=1)
    hospital = spatial.nearest_features(lat, lon, preferred or hospitals, k=1)
    return {
        "responder_type": rtype,
        "required_specialty": spec,
        "responder": responder[0] if responder else None,
        "hospital": hospital[0] if hospital else None,
    }
