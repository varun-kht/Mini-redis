"""Mini Redis server entry point."""

import argparse
import logging
import os
import signal
from contextlib import ExitStack

from internal.command import Router
from internal.expiry import ExpiryWorker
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
    return parser.parse_args()


def run(args: argparse.Namespace) -> None:
    store = Store()
    stopping = False

    def stop(signum: int, frame: object) -> None:
        nonlocal stopping
        stopping = True

    with ExitStack() as cleanup:
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous = signal.signal(signum, stop)
            cleanup.callback(signal.signal, signum, previous)

        router = Router(store)
        expiry = ExpiryWorker(store)
        expiry.start()
        cleanup.callback(expiry.close)
        server = cleanup.enter_context(TCPServer((args.host, args.port), router))
        logging.info("Mini Redis listening on %s:%s", *server.server_address)
        while not stopping:
            server.handle_request()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        run(parse_args())
    except OSError as exc:
        logging.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
