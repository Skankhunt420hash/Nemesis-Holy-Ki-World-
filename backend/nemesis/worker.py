"""Scheduler worker entry point.

    python -m nemesis.worker            # run until interrupted
    python -m nemesis.worker --once     # one tick, wait for started cycles
"""

from __future__ import annotations

import argparse
import signal
import threading

from nemesis.core.config import get_settings
from nemesis.core.logging import configure_logging
from nemesis.scheduler.worker import Worker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nemesis.worker")
    parser.add_argument("--once", action="store_true", help="run one scheduling tick and wait for it")
    args = parser.parse_args(argv)
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    worker = Worker()
    if args.once:
        print(worker.tick(wait=True))
        return 0
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    worker.run_forever(stop)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
