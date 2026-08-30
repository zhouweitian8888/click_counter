from __future__ import annotations

import logging
import signal
import threading
import time

from .config import ConfigManager
from .library import LibraryScanner
from .monitor import PotPlayerMonitor
from .server import ApplicationService, ServerThread
from .store import LibraryStoreCollection
from .utils import app_root, ensure_dir


def configure_logging() -> None:
    log_dir = ensure_dir(app_root() / "data" / "logs")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_dir / "app.log", encoding="utf-8"),
        ],
    )


def main() -> int:
    configure_logging()

    config_manager = ConfigManager()
    config = config_manager.load()
    store = LibraryStoreCollection(config)
    monitor = PotPlayerMonitor(store, config)
    scanner = LibraryScanner(store, config)
    service = ApplicationService(config_manager, store, monitor, scanner)
    try:
        server = ServerThread(service, "127.0.0.1", config.server_port)
    except Exception:  # noqa: BLE001
        logging.exception("Failed to create HTTP server")
        raise

    stop_event = threading.Event()

    def request_stop(*_: object) -> None:
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            signal.signal(sig, request_stop)

    monitor.start()
    scanner.start()
    server.start()
    logging.info("PotPlayer counter started on http://127.0.0.1:%s", config.server_port)
    logging.info(
        "Thread states after startup: monitor=%s scanner=%s server=%s",
        monitor.is_alive(),
        scanner.is_alive(),
        server.is_alive(),
    )

    try:
        while not stop_event.is_set():
            time.sleep(0.5)
    finally:
        logging.info("PotPlayer counter is shutting down")
        monitor.stop()
        scanner.stop()
        server.stop()
        monitor.join(timeout=5)
        scanner.join(timeout=5)
        server.join(timeout=5)
        store.flush_all()
        store.lock()
    return 0
