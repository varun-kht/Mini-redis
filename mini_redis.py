"""Mini Redis server entry point."""

import argparse
import logging
import os

from internal.command import Router
from internal.server import TCPServer
from internal.store import Store


def port(value: str) -> int:
    number = int(value)
    if not 0 <= number <= 65535:
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return number


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A small RESP2 key-value server")
    parser.add_argument("--host", default=os.getenv("MINI_REDIS_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=port, default=os.getenv("MINI_REDIS_PORT", "6380"))
    return parser.parse_args()


def run(args: argparse.Namespace) -> None:
    with TCPServer((args.host, args.port), Router(Store())) as server:
        logging.info("Mini Redis listening on %s:%s", *server.server_address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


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
