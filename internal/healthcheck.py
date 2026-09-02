"""Check the configured TCP listener using a RESP PING."""

import os
import socket


def main() -> int:
    host = os.getenv("MINI_REDIS_HOST", "127.0.0.1")
    if host == "0.0.0.0":
        host = "127.0.0.1"
    port = int(os.getenv("MINI_REDIS_PORT", "6380"))
    try:
        with socket.create_connection((host, port), timeout=2) as client, client.makefile("rb") as reader:
            client.sendall(b"*1\r\n$4\r\nPING\r\n")
            return int(reader.readline(64) != b"+PONG\r\n")
    except OSError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
