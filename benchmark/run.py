"""Measure sequential PING round trips against the TCP server."""

import argparse
import io
import socket
import statistics
import time
from contextlib import ExitStack

from internal.protocol import write_response

class Client:
    def __init__(self, connection: socket.socket, reader: io.BufferedReader):
        self.connection = connection
        self.reader = reader

    def call(self, *request: bytes) -> None:
        buffer = io.BytesIO()
        write_response(buffer, request)
        self.connection.sendall(buffer.getbuffer())
        header = self.reader.readline(128)
        if not header.endswith(b"\r\n") or header[:1] not in (b"+", b":", b"$"):
            raise RuntimeError(f"unexpected server response {header!r}")
        if header.startswith(b"$"):
            size = int(header[1:-2])
            if size >= 0 and len(self.reader.read(size + 2)) != size + 2:
                raise RuntimeError("incomplete server response")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=6380)
    parser.add_argument("--requests", type=int, default=1000)
    args = parser.parse_args()
    if args.requests < 1:
        parser.error("expected at least one request")
    samples = []
    with ExitStack() as cleanup:
        connection = cleanup.enter_context(socket.create_connection(("127.0.0.1", args.port), timeout=10))
        reader = cleanup.enter_context(connection.makefile("rb"))
        client = Client(connection, reader)
        for _ in range(args.requests):
            began = time.perf_counter()
            client.call(b"PING")
            samples.append(time.perf_counter() - began)
    print(f"PING mean latency {statistics.mean(samples) * 1000:.3f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
