"""One worker per TCP client, with independent RESP streams per connection."""

import socketserver
from typing import BinaryIO

from internal.command import Router
from internal.protocol import Error, ProtocolError, read_request, write_response


def serve_client(reader: BinaryIO, writer: BinaryIO, router: Router) -> None:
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
        response = router.execute(request)
        write_response(writer, response)
        writer.flush()
        if command == b"QUIT" and not isinstance(response, Error):
            return


class TCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    timeout = 0.2

    def __init__(self, address: tuple[str, int], router: Router):
        self.router = router
        super().__init__(address, ClientHandler)


class ClientHandler(socketserver.StreamRequestHandler):
    wbufsize = 8192
    disable_nagle_algorithm = True

    def handle(self) -> None:
        try:
            serve_client(self.rfile, self.wfile, self.server.router)
        except ConnectionError:
            pass
