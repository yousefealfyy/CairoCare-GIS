"""
pages.py - server-rendered HTML pages (Jinja2 templates).
"""
from flask import Blueprint, render_template

from . import services

bp = Blueprint("pages", __name__)


@bp.get("/")
def live_map():
    return render_template("map.html", active="map",
                           incident_types=services.INCIDENT_TYPES,
                           severity_labels=services.SEVERITY_LABELS)


@bp.get("/dashboard")
def dashboard():
    return render_template("dashboard.html", active="dashboard")


@bp.get("/facilities")
def facilities():
    return render_template("facilities.html", active="facilities",
                           facility_statuses=services.FACILITY_STATUSES)


@bp.get("/about")
def about():
    return render_template("about.html", active="about")
