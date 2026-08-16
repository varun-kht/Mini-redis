"""Route commands under the store lock."""

import re
from collections.abc import Callable

from internal.protocol import MAX_BULK, Error, Status
from internal.store import Store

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
    def __init__(self, store: Store):
        self.store = store
        self.commands = {
            b"PING": (0, 1, self.ping),
            b"ECHO": (1, 1, self.echo),
            b"QUIT": (0, 0, self.quit),
            b"SET": (2, 2, self.set),
            b"GET": (1, 1, self.get),
            b"DEL": (1, None, self.delete),
            b"EXISTS": (1, None, self.exists),
            b"INCR": (1, 1, self.incr),
            b"DECR": (1, 1, self.decr),
            b"APPEND": (2, 2, self.append),
            b"MGET": (1, None, self.mget),
            b"MSET": (2, None, self.mset),
        }

    def execute(self, request: list[bytes]) -> object:
        try:
            return self._execute(request)
        except CommandError as exc:
            return Error(str(exc).encode())

    def _execute(self, request: list[bytes]) -> object:
        command = self.commands.get(request[0].upper())
        if command is None:
            raise CommandError("ERR unknown command")
        minimum, maximum, handler = command
        args = request[1:]
        if len(args) < minimum or (maximum is not None and len(args) > maximum):
            raise CommandError("ERR wrong number of arguments")

        with self.store.lock:
            return handler(args, self.store.time(), lambda: None)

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
        record()
        self.store.put(args[0], args[1])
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
