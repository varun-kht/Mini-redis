"""Check the configured TCP listener using a RESP PING."""

import socket


def main() -> int:
    try:
        with socket.create_connection(("127.0.0.1", 6380), timeout=2) as client, client.makefile("rb") as reader:
            client.sendall(b"*1\r\n$4\r\nPING\r\n")
            return int(reader.readline(64) != b"+PONG\r\n")
    except OSError:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
