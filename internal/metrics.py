"""Bounded command metrics and a Prometheus text endpoint."""

import threading
from collections import Counter
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer

from internal.store import Store

BUCKETS = (0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0)


@dataclass(slots=True)
class CommandMetrics:
    count: int = 0
    errors: int = 0
    seconds: float = 0.0
    buckets: Counter = field(default_factory=Counter)


class Metrics:
    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.Lock()
        self.connected = 0
        self.commands: dict[str, CommandMetrics] = {}

    def connect(self, change: int) -> None:
        with self.lock:
            self.connected += change

    def record(self, command: str, seconds: float, failed: bool) -> None:
        with self.lock:
            sample = self.commands.get(command)
            if sample is None:
                sample = self.commands[command] = CommandMetrics()
            sample.count += 1
            sample.errors += failed
            sample.seconds += seconds
            for boundary in BUCKETS:
                if seconds <= boundary:
                    sample.buckets[boundary] += 1
                    break

    def render(self) -> bytes:
        keys, expiring, size = self.store.stats()
        with self.lock:
            lines = [
                "# TYPE mini_redis_connected_clients gauge",
                f"mini_redis_connected_clients {self.connected}",
                "# TYPE mini_redis_keys gauge",
                f"mini_redis_keys {keys}",
                "# TYPE mini_redis_expiring_keys gauge",
                f"mini_redis_expiring_keys {expiring}",
                "# TYPE mini_redis_store_memory_bytes gauge",
                f"mini_redis_store_memory_bytes {size}",
                "# TYPE mini_redis_command_errors_total counter",
            ]
            for command, sample in sorted(self.commands.items()):
                lines.append(f'mini_redis_command_errors_total{{command="{command}"}} {sample.errors}')
            lines.append("# TYPE mini_redis_command_duration_seconds histogram")
            for command, sample in sorted(self.commands.items()):
                label = f'command="{command}"'
                cumulative = 0
                for boundary in BUCKETS:
                    cumulative += sample.buckets[boundary]
                    lines.append(
                        f'mini_redis_command_duration_seconds_bucket{{{label},le="{boundary}"}} '
                        f"{cumulative}"
                    )
                lines.extend([
                    f'mini_redis_command_duration_seconds_bucket{{{label},le="+Inf"}} {sample.count}',
                    f"mini_redis_command_duration_seconds_count{{{label}}} {sample.count}",
                    f"mini_redis_command_duration_seconds_sum{{{label}}} {sample.seconds:.9f}",
                ])
        return ("\n".join(lines) + "\n").encode()


class MetricsServer(HTTPServer):
    def __init__(self, address: tuple[str, int], metrics: Metrics):
        self.metrics = metrics
        super().__init__(address, MetricsHandler)


class MetricsHandler(BaseHTTPRequestHandler):
    timeout = 2

    def do_GET(self) -> None:
        if self.path != "/metrics":
            self.send_error(404)
            return
        body = self.server.metrics.render()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass
