"""RESP2 request parsing and response encoding."""

import re
from dataclasses import dataclass
from typing import BinaryIO

MAX_ARGUMENTS = 1024
MAX_BULK = 8 * 1024 * 1024
MAX_REQUEST = 16 * 1024 * 1024
MAX_HEADER = 64
LENGTH = re.compile(rb"[0-9]+")


class ProtocolError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Status:
    message: bytes


@dataclass(frozen=True, slots=True)
class Error:
    message: bytes


def _length(stream: BinaryIO, prefix: bytes, limit: int) -> tuple[int, int]:
    line = stream.readline(MAX_HEADER + 1)
    if not line or (len(line) <= MAX_HEADER and not line.endswith(b"\n")):
        raise EOFError("incomplete RESP header")
    if (len(line) > MAX_HEADER or not line.startswith(prefix)
            or not line.endswith(b"\r\n") or LENGTH.fullmatch(line[1:-2]) is None):
        raise ProtocolError("invalid RESP header")
    size = int(line[1:-2])
    if size > limit:
        raise ProtocolError("RESP length exceeds limit")
    return size, len(line)


def read_request(stream: BinaryIO, *, metadata: bool = False) -> list[bytes]:
    """Read one nonempty array of bulk strings, leaving pipeline data buffered."""
    count, total = _length(stream, b"*", MAX_ARGUMENTS + int(metadata))
    if count == 0:
        raise ProtocolError("empty command")
    args = []
    for _ in range(count):
        size, header_size = _length(stream, b"$", MAX_BULK)
        total += header_size + size + 2
        if total > MAX_REQUEST + (MAX_HEADER if metadata else 0):
            raise ProtocolError("request exceeds size limit")
        payload = stream.read(size)
        ending = stream.read(2)
        if len(payload) != size or len(ending) != 2:
            raise EOFError("incomplete RESP bulk string")
        if ending != b"\r\n":
            raise ProtocolError("invalid RESP bulk string ending")
        args.append(payload)
    return args


def write_response(stream: BinaryIO, value: object) -> None:
    if isinstance(value, Status):
        stream.write(b"+" + value.message + b"\r\n")
    elif isinstance(value, Error):
        stream.write(b"-" + value.message + b"\r\n")
    elif isinstance(value, int):
        stream.write(f":{value}\r\n".encode())
    elif isinstance(value, bytes):
        stream.write(f"${len(value)}\r\n".encode())
        stream.write(value)
        stream.write(b"\r\n")
    elif value is None:
        stream.write(b"$-1\r\n")
    elif isinstance(value, (list, tuple)):
        stream.write(f"*{len(value)}\r\n".encode())
        for item in value:
            write_response(stream, item)
    else:
        raise TypeError(f"unsupported RESP value {type(value).__name__}")
