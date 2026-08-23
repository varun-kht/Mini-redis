"""AOF records are RESP arrays containing a timestamp followed by a write command."""

import fcntl
import io
import os
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import BinaryIO

from internal.protocol import MAX_BULK, MAX_REQUEST, read_request, write_response
from internal.store import Store


class RecoveryError(ValueError):
    pass


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_record(stream: BinaryIO, timestamp: int, request: list[bytes]) -> None:
    encoded = io.BytesIO()
    write_response(encoded, [str(timestamp).encode(), *request])
    data = encoded.getbuffer()
    if stream.write(data) != len(data):
        raise OSError("short AOF write")


def _snapshot(store: Store) -> Iterator[list[bytes]]:
    for key, value in store.values.items():
        if isinstance(value, bytes):
            if len(key) + len(value) <= MAX_REQUEST - 256:
                yield [b"SET", key, value]
            else:
                yield [b"SET", key, b""]
                chunk = MAX_BULK // 2
                for offset in range(0, len(value), chunk):
                    yield [b"APPEND", key, value[offset:offset + chunk]]
        elif isinstance(value, list):
            for item in value:
                yield [b"RPUSH", key, item]
        elif isinstance(value, dict):
            for field, item in value.items():
                yield [b"HSET", key, field, item]
        else:
            for member in value:
                yield [b"SADD", key, member]
        deadline = store.deadlines.get(key)
        if deadline is not None:
            yield [b"PEXPIREAT", key, str(deadline).encode()]


class AppendOnlyFile:
    def __init__(self, path: Path):
        self.path = path.resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # The sidecar lock stays on the same inode when compaction replaces the AOF.
        self.lock_file = self.path.with_name(self.path.name + ".lock").open("a+b")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            existed = self.path.exists()
            self.file = self.path.open("a+b", buffering=0)
            try:
                if not existed:
                    _sync_directory(self.path.parent)
            except OSError:
                self.file.close()
                raise
        except BaseException:
            self.lock_file.close()
            raise
        self.failed = False

    def recover(self, replay: Callable[[list[bytes], int], None]) -> int:
        """Replay complete records and return the number of discarded tail bytes."""
        size = self.file.seek(0, os.SEEK_END)
        with self.path.open("rb") as reader:
            while reader.tell() < size:
                offset = reader.tell()
                try:
                    metadata, *request = read_request(reader, metadata=True)
                    if not request or len(metadata) > 19 or not metadata.isdigit():
                        raise ValueError("invalid AOF timestamp or command")
                    replay(request, int(metadata))
                except EOFError:
                    self.file.truncate(offset)
                    os.fsync(self.file.fileno())
                    self.file.seek(0, os.SEEK_END)
                    return size - offset
                except ValueError as exc:
                    raise RecoveryError(f"AOF record at byte {offset}: {exc}") from exc
        return 0

    def append(self, timestamp: int, request: list[bytes]) -> None:
        if self.failed:
            raise OSError("AOF writer is unavailable")
        offset = self.file.tell()
        try:
            _write_record(self.file, timestamp, request)
            os.fsync(self.file.fileno())
        except OSError:
            self.failed = True
            try:
                self.file.truncate(offset)
                os.fsync(self.file.fileno())
            except OSError:
                pass
            raise

    def rewrite(self, store: Store, timestamp: int) -> None:
        if self.failed:
            raise OSError("AOF writer is unavailable")
        store.expire(timestamp)
        temp = tempfile.NamedTemporaryFile(
            dir=self.path.parent, prefix=f".{self.path.name}-", buffering=0, delete=False
        )
        path = Path(temp.name)
        try:
            for request in _snapshot(store):
                _write_record(temp, timestamp, request)
            os.fsync(temp.fileno())
            os.replace(path, self.path)
            old_file = self.file
            self.file = temp
            old_file.close()
            try:
                _sync_directory(self.path.parent)
            except OSError:
                self.failed = True
                raise
        finally:
            if self.file is not temp:
                temp.close()
                path.unlink(missing_ok=True)

    def close(self) -> None:
        try:
            self.file.close()
        finally:
            self.lock_file.close()
