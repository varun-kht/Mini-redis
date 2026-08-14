import io
import unittest

from internal.protocol import MAX_BULK, ProtocolError, read_request, write_response


def frame(*args: bytes) -> bytes:
    encoded = io.BytesIO()
    write_response(encoded, args)
    return encoded.getvalue()


class RequestTests(unittest.TestCase):
    def test_binary_pipeline(self):
        stream = io.BytesIO(frame(b"SET", b"", b"a\r\n\x00\xff") + frame(b"GET", b""))
        self.assertEqual(read_request(stream), [b"SET", b"", b"a\r\n\x00\xff"])
        self.assertEqual(read_request(stream), [b"GET", b""])
        with self.assertRaises(EOFError):
            read_request(stream)

    def test_malformed_requests_and_size_limit(self):
        for request in (b"*0\r\n", b"*1\n", b"*1\r\n+PING\r\n", b"*1\r\n$1\r\nxZZ",
                        f"*1\r\n${MAX_BULK + 1}\r\n".encode()):
            with self.subTest(request=request), self.assertRaises(ProtocolError):
                read_request(io.BytesIO(request))
        with self.assertRaises(EOFError):
            read_request(io.BytesIO(b"*1\r\n$4\r\nPIN"))
