"""Separate worker processes keep research CPU work away from API and monitoring."""

import argparse
import logging
import signal
import threading
import time

from tradebot.config import Settings
from tradebot.services import build_services


def main() -> None:
    """Run one explicitly selected worker role; no live-order worker exists."""
    parser = argparse.ArgumentParser(description="Private Tradebot background worker")
    parser.add_argument("role", choices=("research", "monitor", "alerts", "execution"))
    parser.add_argument("--once", action="store_true")
    arguments = parser.parse_args()
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda signum, frame: stop.set())
    services = build_services(Settings.from_env())
    last_cleanup = 0.0
    try:
        while not stop.is_set():
            try:
                if arguments.role == "research":
                    busy = services.research.run_once(stop.is_set)
                elif arguments.role == "monitor":
                    services.portfolio.poll()
                    busy = False
                elif arguments.role == "execution":
                    busy = services.execution.run_once()
                    services.execution.reconcile_due_accounts()
                else:
                    busy = services.alerts.run_once()
                if time.monotonic() > last_cleanup + 60:
                    services.sessions.cleanup()
                    last_cleanup = time.monotonic()
            except Exception as error:
                logging.getLogger(__name__).error("Worker cycle failed (%s)", type(error).__name__)
                if arguments.once:
                    raise SystemExit(1) from None
                busy = False
            if arguments.once:
                break
            stop.wait(0.1 if busy else 5 if arguments.role == "monitor" else 1)
    finally:
        services.close()


if __name__ == "__main__":
    main()
