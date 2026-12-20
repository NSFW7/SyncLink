"""SyncLink desktop entry point.

Run with ``python desktop/main.py`` for the GUI, or
``python desktop/main.py --sync`` for a headless manual sync (useful on a server
or as a smoke test).  The optional second path is simulated locally; no network
layer or Android client exists in this milestone.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shared.constants import APP_NAME, DEFAULT_DB_NAME, TAGLINE, VERSION  # noqa: E402
from desktop.logging_setup import configure_logging  # noqa: E402
from desktop.sync_engine import SyncEngine  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} — {TAGLINE}")
    parser.add_argument("--db", help="path to the SQLite metadata database")
    parser.add_argument("--data-dir", default="data", help="directory for database and logs")
    parser.add_argument("--sync", action="store_true", help="run one sync without opening the UI")
    parser.add_argument("--no-ui", action="store_true", help="alias for --sync")
    parser.add_argument("--serve", action="store_true", help="run a headless network service")
    parser.add_argument("--host", default="0.0.0.0", help="address to bind the TCP service")
    parser.add_argument("--port", type=int, help="TCP service port")
    parser.add_argument("--pair-code", help="one-time pairing code for headless pairing")
    parser.add_argument("--discovery-off", action="store_true", help="disable UDP discovery")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_dir = Path(args.data_dir).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(args.db).expanduser().resolve() if args.db else data_dir / DEFAULT_DB_NAME
    settings = engine_settings(db_path)
    engine = SyncEngine(db_path, logger=configure_logging(data_dir, settings.log_level))
    if args.serve:
        from desktop.network.manager import NetworkManager

        manager = NetworkManager(engine, data_dir, logger=engine.logger)
        stop = {"called": False}

        def shutdown(signum, frame):
            if not stop["called"]:
                stop["called"] = True
                manager.stop_service()

        signal.signal(signal.SIGTERM, shutdown)
        signal.signal(signal.SIGINT, shutdown)
        manager.start_service(
            host=args.host,
            port=args.port or manager.port,
            discovery=not args.discovery_off,
        )
        if args.pair_code:
            manager.set_pairing_code(args.pair_code)
        print(
            json.dumps(
                {
                    "device_id": manager.device_id,
                    "device_name": manager.device_name,
                    "port": manager.port,
                }
            ),
            flush=True,
        )
        try:
            while not stop["called"]:
                time.sleep(0.25)
        except KeyboardInterrupt:
            shutdown(signal.SIGINT, None)
        return 0
    if args.sync or args.no_ui:
        reports = engine.sync_now()
        for report in reports:
            print(
                f"{report.pair_name}: {report.status} | created={report.created} "
                f"modified={report.modified} transferred={report.transferred} "
                f"deleted={report.deleted} conflicts={report.conflicts} errors={report.errors}"
            )
        return 0
    try:
        from PySide6.QtWidgets import QApplication

        from desktop.ui.main_window import MainWindow
    except ImportError as exc:
        print(f"PySide6 is required for the desktop UI: {exc}", file=sys.stderr)
        return 2
    app = QApplication(sys.argv)
    window = MainWindow(engine)
    if engine.get_settings().startup_minimized:
        window.showMinimized()
    else:
        window.show()
    return app.exec()


def engine_settings(db_path: Path):
    """Read the log level before the engine logger is configured."""
    from desktop.database import Database

    database = Database(db_path)
    try:
        return database.get_settings()
    finally:
        database.close()


if __name__ == "__main__":
    raise SystemExit(main())
