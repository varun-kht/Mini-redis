"""In-memory values and deadlines, protected by a single store lock."""

import sys
import threading
import time
from collections.abc import Callable

Value = bytes | list[bytes] | dict[bytes, bytes] | set[bytes]


def wall_time_ms() -> int:
    return time.time_ns() // 1_000_000


class Store:
    def __init__(self, clock: Callable[[], int] = wall_time_ms):
        self.lock = threading.Lock()
        self.values: dict[bytes, Value] = {}
        self.deadlines: dict[bytes, int] = {}
        self.clock = clock
        self.last_time = 0

    def time(self) -> int:
        self.last_time = max(self.last_time, self.clock())
        return self.last_time

    def get(self, key: bytes, now: int) -> Value | None:
        deadline = self.deadlines.get(key)
        if deadline is not None and deadline <= now:
            self.delete(key)
        return self.values.get(key)

    def put(self, key: bytes, value: Value, deadline: int | None = None) -> None:
        self.values[key] = value
        if deadline is None:
            self.deadlines.pop(key, None)
        else:
            self.deadlines[key] = deadline

    def delete(self, key: bytes) -> None:
        self.values.pop(key, None)
        self.deadlines.pop(key, None)

    def expire(self, now: int) -> None:
        for key in [key for key, deadline in self.deadlines.items() if deadline <= now]:
            self.delete(key)

    def stats(self) -> tuple[int, int, int]:
        with self.lock:
            self.expire(self.time())
            size = sys.getsizeof(self.values) + sys.getsizeof(self.deadlines)
            size += sum(sys.getsizeof(deadline) for deadline in self.deadlines.values())
            for key, value in self.values.items():
                size += sys.getsizeof(key) + sys.getsizeof(value)
                if isinstance(value, dict):
                    size += sum(sys.getsizeof(field) + sys.getsizeof(item)
                                for field, item in value.items())
                elif isinstance(value, (set, list)):
                    size += sum(sys.getsizeof(item) for item in value)
            return len(self.values), len(self.deadlines), size
