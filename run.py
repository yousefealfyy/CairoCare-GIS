"""
Entry point for CairoCare GIS.

    python run.py            # start the web server on http://127.0.0.1:5000
    python run.py --reset    # delete the database and re-seed it first
    python run.py --port 8080
"""
import argparse
import os

from app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="CairoCare GIS web server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--reset", action="store_true", help="recreate and re-seed the database")
    parser.add_argument("--no-debug", action="store_true")
    args = parser.parse_args()

    # Only reset in the main process (the debug reloader starts a second one).
    if args.reset and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        os.environ["CAIROCARE_RESET_DB"] = "1"
    app = create_app()
    os.environ.pop("CAIROCARE_RESET_DB", None)
    print(f"\n  CairoCare GIS running on  http://{args.host}:{args.port}\n")
    app.run(host=args.host, port=args.port, debug=not args.no_debug)


if __name__ == "__main__":
    main()
