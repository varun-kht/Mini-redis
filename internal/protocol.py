"""RESP2 response encoding."""

from dataclasses import dataclass
from typing import BinaryIO


@dataclass(frozen=True, slots=True)
class Status:
    message: bytes


@dataclass(frozen=True, slots=True)
class Error:
    message: bytes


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
