"""Mini Redis server entry point."""

import argparse
import logging
import os
import signal
import threading
from contextlib import ExitStack
from pathlib import Path

from internal.command import Router
from internal.expiry import ExpiryWorker
from internal.metrics import Metrics, MetricsServer
from internal.persistence import AppendOnlyFile, RecoveryError
from internal.server import TCPServer
from internal.store import Store


def port(value: str) -> int:
    number = int(value)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return number


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A small RESP2 key-value server")
    parser.add_argument("--host", default=os.getenv("MINI_REDIS_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=port, default=os.getenv("MINI_REDIS_PORT", "6380"))
    parser.add_argument("--aof", type=Path, default=os.getenv("MINI_REDIS_AOF") or None)
    parser.add_argument("--metrics-host", default=os.getenv("MINI_REDIS_METRICS_HOST", "127.0.0.1"))
    parser.add_argument("--metrics-port", type=port, default=os.getenv("MINI_REDIS_METRICS_PORT"))
    parser.add_argument("--max-clients", type=positive, default=os.getenv("MINI_REDIS_MAX_CLIENTS", "128"))
    return parser.parse_args()


def run(args: argparse.Namespace) -> None:
    store = Store()
    metrics = Metrics(store)
    stopping = False

    def stop(signum: int, frame: object) -> None:
        nonlocal stopping
        stopping = True

    with ExitStack() as cleanup:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous = signal.signal(signum, stop)
            cleanup.callback(signal.signal, signum, previous)

        aof = None
        if args.aof is not None:
            aof = AppendOnlyFile(args.aof)
            cleanup.callback(aof.close)
        router = Router(store, aof)
        if aof is not None:
            discarded = aof.recover(router.replay)
            if discarded:
                logging.warning("Discarded %d bytes from incomplete AOF tail", discarded)
        with store.lock:
            store.expire(store.time())

        expiry = ExpiryWorker(store)
        expiry.start()
        cleanup.callback(expiry.close)
        if args.metrics_port is not None:
            metrics_server = cleanup.enter_context(
                MetricsServer((args.metrics_host, args.metrics_port), metrics)
            )
            exporter = threading.Thread(target=metrics_server.serve_forever, name="metrics")
            exporter.start()
            cleanup.callback(exporter.join)
            cleanup.callback(metrics_server.shutdown)
            logging.info("Metrics listening on %s:%s", *metrics_server.server_address)

        server = cleanup.enter_context(TCPServer((args.host, args.port), router, metrics, args.max_clients))
        logging.info("Mini Redis listening on %s:%s", *server.server_address)
        while not stopping:
            server.handle_request()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        run(parse_args())
    except (OSError, RecoveryError) as exc:
        logging.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
