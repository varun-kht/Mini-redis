"""AOF records are RESP arrays containing a timestamp followed by a write command."""

import fcntl
import io
import os
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from internal.protocol import read_request, write_response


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

    def close(self) -> None:
        try:
            self.file.close()
        finally:
            self.lock_file.close()
