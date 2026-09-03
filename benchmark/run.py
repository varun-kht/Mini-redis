"""Measure the TCP server using independent, non-pipelined clients."""

import argparse
import io
import math
import socket
import statistics
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

from internal.protocol import write_response

COMMANDS = (b"SET", b"GET", b"INCR", b"DEL")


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


def worker(client: Client, operation: bytes, prefix: bytes, count: int,
           start: threading.Barrier) -> tuple[float, list[float]]:
    start.wait()
    samples = []
    for index in range(count):
        key = prefix + str(index).encode() if operation == b"DEL" else prefix
        request = (operation, key, b"value") if operation == b"SET" else (operation, key)
        began = time.perf_counter()
        client.call(*request)
        samples.append(time.perf_counter() - began)
    return time.perf_counter(), samples


def measure(operation: bytes, host: str, port: int, count: int, concurrency: int) -> tuple[float, list[float]]:
    token = f"mini-redis-benchmark:{uuid.uuid4().hex}:".encode()
    began = 0.0

    def mark_start() -> None:
        nonlocal began
        began = time.perf_counter()

    with ExitStack() as cleanup:
        jobs = []
        temporary_keys = []
        per_client, extra = divmod(count, concurrency)
        for index in range(concurrency):
            connection = cleanup.enter_context(socket.create_connection((host, port), timeout=10))
            reader = cleanup.enter_context(connection.makefile("rb"))
            client = Client(connection, reader)
            requests = per_client + (index < extra)
            prefix = token + f"{index}:".encode()
            if operation == b"GET":
                client.call(b"SET", prefix, b"value")
            if operation == b"DEL":
                for number in range(requests):
                    client.call(b"SET", prefix + str(number).encode(), b"value")
            else:
                temporary_keys.append(prefix)
            jobs.append((client, operation, prefix, requests))

        barrier = threading.Barrier(concurrency + 1, action=mark_start)
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            try:
                futures = [pool.submit(worker, *job, barrier) for job in jobs]
                barrier.wait(timeout=10)
            except BaseException:
                barrier.abort()
                raise
            results = [future.result() for future in futures]
        elapsed = max(finished for finished, _ in results) - began
        samples = [sample for _, batch in results for sample in batch]
        for key in temporary_keys:
            jobs[0][0].call(b"DEL", key)
        return count / elapsed, samples


def percentile(samples: list[float], fraction: float) -> float:
    return samples[math.ceil(fraction * len(samples)) - 1] * 1_000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=6380)
    parser.add_argument("--requests", type=int, default=1000, help="total requests per command")
    parser.add_argument("--clients", type=int, default=8)
    args = parser.parse_args()
    if not 1 <= args.clients <= args.requests:
        parser.error("expected 1 <= clients <= requests")

    print(f"{'Command':<10} {'Ops/sec':>12} {'Mean ms':>10} {'P95 ms':>10} {'P99 ms':>10}")
    try:
        for command in COMMANDS:
            throughput, samples = measure(command, args.host, args.port, args.requests, args.clients)
            samples.sort()
            print(
                f"{command.decode():<10} {throughput:>12,.0f} {statistics.mean(samples) * 1_000:>10.3f} "
                f"{percentile(samples, .95):>10.3f} {percentile(samples, .99):>10.3f}"
            )
    except (OSError, RuntimeError) as exc:
        parser.exit(1, f"Benchmark failed: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
