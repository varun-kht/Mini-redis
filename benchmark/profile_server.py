"""Exercise the server command path in one thread for cProfile."""

import io

from internal.command import Router
from internal.metrics import Metrics
from internal.protocol import write_response
from internal.server import serve_client
from internal.store import Store


def main() -> None:
    input_stream = io.BytesIO()
    for index in range(10_000):
        key = f"key:{index}".encode()
        write_response(input_stream, (b"SET", key, b"0"))
        write_response(input_stream, (b"INCR", key))
        write_response(input_stream, (b"GET", key))
        write_response(input_stream, (b"DEL", key))
    input_stream.seek(0)
    store = Store()
    serve_client(input_stream, io.BytesIO(), Router(store), Metrics(store))


if __name__ == "__main__":
    main()
