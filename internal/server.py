"""One worker per TCP client, with independent RESP streams per connection."""

import socket
import socketserver
import threading
import time
from typing import BinaryIO

from internal.command import Router
from internal.metrics import Metrics
from internal.protocol import Error, ProtocolError, read_request, write_response


def serve_client(reader: BinaryIO, writer: BinaryIO, router: Router, metrics: Metrics) -> None:
    while True:
        try:
            request = read_request(reader)
        except EOFError:
            return
        except ProtocolError as exc:
            write_response(writer, Error(f"ERR Protocol error: {exc}".encode()))
            writer.flush()
            return

        command = request[0].upper()
        start = time.perf_counter()
        response = router.execute(request)
        elapsed = time.perf_counter() - start
        known = command in router.commands or command == b"AOFREWRITE"
        metrics.record(command.decode("ascii") if known else "UNKNOWN", elapsed, isinstance(response, Error))
        write_response(writer, response)
        writer.flush()
        if command == b"QUIT" and not isinstance(response, Error):
            return


class TCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    timeout = 0.2

    def __init__(self, address: tuple[str, int], router: Router, metrics: Metrics, max_clients: int):
        self.router = router
        self.metrics = metrics
        self.max_clients = max_clients
        self.clients: set[socket.socket] = set()
        self.clients_lock = threading.Lock()
        super().__init__(address, ClientHandler)

    def process_request(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        with self.clients_lock:
            full = len(self.clients) >= self.max_clients
            if not full:
                self.clients.add(request)
                self.metrics.connect(1)
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._forget(request)
            raise

    def process_request_thread(self, request: socket.socket, client_address: tuple[str, int]) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._forget(request)

    def _forget(self, request: socket.socket) -> None:
        with self.clients_lock:
            self.clients.remove(request)
            self.metrics.connect(-1)

    def server_close(self) -> None:
        with self.clients_lock:
            clients = tuple(self.clients)
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        super().server_close()


class ClientHandler(socketserver.StreamRequestHandler):
    wbufsize = 8192
    disable_nagle_algorithm = True

    def handle(self) -> None:
        try:
            serve_client(self.rfile, self.wfile, self.server.router, self.server.metrics)
        except ConnectionError:
            pass

    def finish(self) -> None:
        try:
            self.wfile.close()
        except ConnectionError:
            pass
        finally:
            self.rfile.close()
