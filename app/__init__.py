"""
CairoCare GIS - Smart Emergency Response & Healthcare Accessibility
Geographic Information System for Greater Cairo.

IS 467 Geographical Information Systems - Course Project (Fall 2026).
"""
import os

from flask import Flask

__version__ = "1.0.0"


def create_app(test_config: dict | None = None) -> Flask:
    """Application factory."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("CAIROCARE_SECRET", "change-me-in-production"),
        DATABASE=os.path.join(app.instance_path, "cairocare.db"),
        RESET_DB=os.environ.get("CAIROCARE_RESET_DB") == "1",
        SEED_INCIDENTS=True,
        SEED_INCIDENT_COUNT=90,
        JSON_SORT_KEYS=False,
    )
    if test_config:
        app.config.update(test_config)
    app.json.sort_keys = False
    os.makedirs(app.instance_path, exist_ok=True)

    from . import api, db, pages
    db.init_app(app)
    app.register_blueprint(api.bp)
    app.register_blueprint(pages.bp)

    @app.context_processor
    def inject_version():
        return {"app_version": __version__}

    return app
