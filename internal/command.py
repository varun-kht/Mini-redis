"""RESP command routing. Writes are logged under the same lock as their mutation."""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from internal.protocol import MAX_BULK, Error, Status
from internal.store import Store

if TYPE_CHECKING:
    from internal.persistence import AppendOnlyFile

OK = Status(b"OK")
PONG = Status(b"PONG")
MIN_INTEGER = -(2**63)
MAX_INTEGER = 2**63 - 1
INTEGER = re.compile(rb"0|-?[1-9][0-9]*")
Record = Callable[[], None]


class CommandError(ValueError):
    pass


def integer(value: bytes) -> int:
    if len(value) <= 20 and INTEGER.fullmatch(value):
        number = int(value)
        if MIN_INTEGER <= number <= MAX_INTEGER:
            return number
    raise CommandError("ERR value is not an integer or out of range")


class Router:
    def __init__(self, store: Store, aof: "AppendOnlyFile | None" = None):
        self.store = store
        self.aof = aof
        self.commands = {
            b"PING": (0, 1, self.ping),
            b"ECHO": (1, 1, self.echo),
            b"QUIT": (0, 0, self.quit),
            b"SET": (2, 4, self.set),
            b"GET": (1, 1, self.get),
            b"DEL": (1, None, self.delete),
            b"EXISTS": (1, None, self.exists),
            b"INCR": (1, 1, self.incr),
            b"DECR": (1, 1, self.decr),
            b"APPEND": (2, 2, self.append),
            b"MGET": (1, None, self.mget),
            b"MSET": (2, None, self.mset),
            b"TTL": (1, 1, self.ttl),
            b"PTTL": (1, 1, self.pttl),
            b"PEXPIREAT": (2, 2, self.pexpireat),
            b"LPUSH": (2, None, self.lpush),
            b"RPUSH": (2, None, self.rpush),
            b"LRANGE": (3, 3, self.lrange),
            b"HSET": (3, None, self.hset),
            b"HGET": (2, 2, self.hget),
            b"HGETALL": (1, 1, self.hgetall),
            b"SADD": (2, None, self.sadd),
            b"SISMEMBER": (2, 2, self.sismember),
            b"SMEMBERS": (1, 1, self.smembers),
        }

    def execute(self, request: list[bytes]) -> object:
        try:
            if request[0].upper() == b"AOFREWRITE":
                if len(request) != 1:
                    raise CommandError("ERR wrong number of arguments")
                if self.aof is None:
                    raise CommandError("ERR AOF is disabled")
                with self.store.lock:
                    self.aof.rewrite(self.store, self.store.time())
                return OK
            return self._execute(request)
        except CommandError as exc:
            return Error(str(exc).encode())
        except OSError:
            return Error(b"MISCONF append-only file write failed")

    def replay(self, request: list[bytes], timestamp: int) -> None:
        self._execute(request, timestamp)

    def _execute(self, request: list[bytes], timestamp: int | None = None) -> object:
        command = self.commands.get(request[0].upper())
        if command is None:
            raise CommandError("ERR unknown command")
        minimum, maximum, handler = command
        args = request[1:]
        if len(args) < minimum or (maximum is not None and len(args) > maximum):
            raise CommandError("ERR wrong number of arguments")

        with self.store.lock:
            now = self.store.time() if timestamp is None else timestamp
            if now < self.store.last_time:
                raise CommandError("AOF timestamp moved backwards")
            self.store.last_time = now
            recorded = False

            def record() -> None:
                nonlocal recorded
                recorded = True
                if timestamp is None and self.aof is not None:
                    self.aof.append(now, request)

            result = handler(args, now, record)
            if timestamp is not None and not recorded:
                raise CommandError("AOF contains a read command")
            return result

    def _typed(self, key: bytes, now: int, expected: type):
        value = self.store.get(key, now)
        if value is not None and not isinstance(value, expected):
            raise CommandError("WRONGTYPE Operation against a key holding the wrong kind of value")
        return value

    def ping(self, args: list[bytes], now: int, record: Record) -> object:
        return args[0] if args else PONG

    def echo(self, args: list[bytes], now: int, record: Record) -> bytes:
        return args[0]

    def quit(self, args: list[bytes], now: int, record: Record) -> Status:
        return OK

    def set(self, args: list[bytes], now: int, record: Record) -> Status:
        deadline = None
        if len(args) != 2:
            if len(args) != 4 or args[2].upper() not in (b"EX", b"PX"):
                raise CommandError("ERR syntax error")
            duration = integer(args[3]) * (1000 if args[2].upper() == b"EX" else 1)
            if not 0 < duration <= MAX_INTEGER - now:
                raise CommandError("ERR invalid expire time in SET")
            deadline = now + duration
        record()
        self.store.put(args[0], args[1], deadline)
        return OK

    def get(self, args: list[bytes], now: int, record: Record) -> bytes | None:
        return self._typed(args[0], now, bytes)

    def delete(self, args: list[bytes], now: int, record: Record) -> int:
        keys = {key for key in args if self.store.get(key, now) is not None}
        record()
        for key in keys:
            self.store.delete(key)
        return len(keys)

    def exists(self, args: list[bytes], now: int, record: Record) -> int:
        return sum(self.store.get(key, now) is not None for key in args)

    def _change_integer(self, key: bytes, now: int, record: Record, delta: int) -> int:
        current = self._typed(key, now, bytes)
        result = (integer(current) if current is not None else 0) + delta
        if not MIN_INTEGER <= result <= MAX_INTEGER:
            raise CommandError("ERR increment or decrement would overflow")
        record()
        self.store.put(key, str(result).encode(), self.store.deadlines.get(key))
        return result

    def incr(self, args: list[bytes], now: int, record: Record) -> int:
        return self._change_integer(args[0], now, record, 1)

    def decr(self, args: list[bytes], now: int, record: Record) -> int:
        return self._change_integer(args[0], now, record, -1)

    def append(self, args: list[bytes], now: int, record: Record) -> int:
        key, suffix = args
        current = self._typed(key, now, bytes) or b""
        if len(current) + len(suffix) > MAX_BULK:
            raise CommandError("ERR string exceeds size limit")
        record()
        value = current + suffix
        self.store.put(key, value, self.store.deadlines.get(key))
        return len(value)

    def mget(self, args: list[bytes], now: int, record: Record) -> list:
        values = (self.store.get(key, now) for key in args)
        return [value if isinstance(value, bytes) else None for value in values]

    def mset(self, args: list[bytes], now: int, record: Record) -> Status:
        if len(args) % 2:
            raise CommandError("ERR wrong number of arguments")
        record()
        for key, value in zip(args[::2], args[1::2]):
            self.store.put(key, value)
        return OK

    def ttl(self, args: list[bytes], now: int, record: Record) -> int:
        remaining = self.pttl(args, now, record)
        return (remaining + 500) // 1000 if remaining >= 0 else remaining

    def pttl(self, args: list[bytes], now: int, record: Record) -> int:
        key = args[0]
        if self.store.get(key, now) is None:
            return -2
        deadline = self.store.deadlines.get(key)
        return -1 if deadline is None else deadline - now

    def pexpireat(self, args: list[bytes], now: int, record: Record) -> int:
        key, raw_deadline = args
        deadline = integer(raw_deadline)
        value = self.store.get(key, now)
        if value is None:
            return 0
        record()
        if deadline <= now:
            self.store.delete(key)
        else:
            self.store.deadlines[key] = deadline
        return 1

    def _push(self, args: list[bytes], now: int, record: Record, left: bool) -> int:
        key, *items = args
        value = self._typed(key, now, list)
        record()
        if value is None:
            value = []
            self.store.put(key, value)
        if left:
            value[:0] = reversed(items)
        else:
            value.extend(items)
        return len(value)

    def lpush(self, args: list[bytes], now: int, record: Record) -> int:
        return self._push(args, now, record, left=True)

    def rpush(self, args: list[bytes], now: int, record: Record) -> int:
        return self._push(args, now, record, left=False)

    def lrange(self, args: list[bytes], now: int, record: Record) -> list[bytes]:
        key, raw_start, raw_stop = args
        start, stop = integer(raw_start), integer(raw_stop)
        value = self._typed(key, now, list) or []
        start = max(start + len(value), 0) if start < 0 else start
        stop = stop + len(value) if stop < 0 else stop
        return value[start:stop + 1] if stop >= start else []

    def hset(self, args: list[bytes], now: int, record: Record) -> int:
        key, *pairs = args
        if len(pairs) % 2:
            raise CommandError("ERR wrong number of arguments")
        value = self._typed(key, now, dict)
        record()
        if value is None:
            value = {}
            self.store.put(key, value)
        previous_size = len(value)
        value.update(zip(pairs[::2], pairs[1::2]))
        return len(value) - previous_size

    def hget(self, args: list[bytes], now: int, record: Record) -> bytes | None:
        value = self._typed(args[0], now, dict) or {}
        return value.get(args[1])

    def hgetall(self, args: list[bytes], now: int, record: Record) -> list[bytes]:
        value = self._typed(args[0], now, dict) or {}
        return [item for pair in value.items() for item in pair]

    def sadd(self, args: list[bytes], now: int, record: Record) -> int:
        key, *members = args
        value = self._typed(key, now, set)
        record()
        if value is None:
            value = set()
            self.store.put(key, value)
        previous_size = len(value)
        value.update(members)
        return len(value) - previous_size

    def sismember(self, args: list[bytes], now: int, record: Record) -> int:
        value = self._typed(args[0], now, set) or set()
        return int(args[1] in value)

    def smembers(self, args: list[bytes], now: int, record: Record) -> list[bytes]:
        return sorted(self._typed(args[0], now, set) or set())
