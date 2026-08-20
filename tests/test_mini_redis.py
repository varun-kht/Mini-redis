import io
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from internal.command import OK, PONG, Router
from internal.expiry import ExpiryWorker
from internal.protocol import MAX_BULK, Error, ProtocolError, read_request, write_response
from internal.store import Store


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


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.now = 10_000
        self.store = Store(lambda: self.now)
        self.router = Router(self.store)

    def call(self, *args):
        return self.router.execute(list(args))

    def test_string_commands_and_integer_errors(self):
        self.assertEqual(self.call(b"PiNg"), PONG)
        self.assertEqual(self.call(b"MSET", b"a", b"10", b"b", b""), OK)
        self.assertEqual(self.call(b"MGET", b"a", b"missing", b"b"), [b"10", None, b""])
        self.assertEqual(self.call(b"INCR", b"a"), 11)
        self.assertEqual(self.call(b"DECR", b"a"), 10)
        self.assertEqual(self.call(b"APPEND", b"a", b"!"), 3)
        self.assertIsInstance(self.call(b"INCR", b"a"), Error)
        self.assertEqual(self.call(b"GET", b"a"), b"10!")
        self.assertEqual(self.call(b"EXISTS", b"a", b"a", b"missing"), 2)
        self.assertEqual(self.call(b"DEL", b"a", b"a", b"missing"), 1)
        self.call(b"SET", b"a", b"9223372036854775807")
        self.assertIsInstance(self.call(b"INCR", b"a"), Error)
        self.assertIsInstance(self.call(b"MSET", b"a", b"changed", b"orphan"), Error)
        self.assertEqual(self.call(b"GET", b"a"), b"9223372036854775807")

    def test_lazy_expiration_and_ttl_on_mutation(self):
        self.assertEqual(self.call(b"SET", b"key", b"1", b"EX", b"2"), OK)
        self.assertEqual(self.call(b"INCR", b"key"), 2)
        self.now += 1500
        self.assertEqual(self.call(b"TTL", b"key"), 1)
        self.assertEqual(self.call(b"PTTL", b"key"), 500)
        self.assertEqual(self.call(b"APPEND", b"key", b"a"), 2)
        self.now += 500
        self.assertIsNone(self.call(b"GET", b"key"))
        self.assertEqual(self.call(b"TTL", b"key"), -2)
        self.call(b"SET", b"key", b"old", b"PX", b"10")
        self.call(b"SET", b"key", b"new")
        self.assertEqual(self.call(b"TTL", b"key"), -1)
        self.now += 20
        self.assertEqual(self.call(b"GET", b"key"), b"new")

    def test_active_expiration(self):
        self.call(b"SET", b"key", b"x", b"PX", b"1")
        self.now += 1
        worker = ExpiryWorker(self.store, interval=0.001)
        worker.start()
        self.addCleanup(worker.close)
        limit = time.monotonic() + 2
        while time.monotonic() < limit:
            with self.store.lock:
                if b"key" not in self.store.values:
                    break
            time.sleep(0.001)
        else:
            self.fail("worker did not remove the expired key")

    def test_collections_wrong_types_and_missing_keys(self):
        self.assertEqual(self.call(b"LPUSH", b"list", b"a", b"b"), 2)
        self.assertEqual(self.call(b"RPUSH", b"list", b"c"), 3)
        self.assertEqual(self.call(b"LRANGE", b"list", b"-2", b"-1"), [b"a", b"c"])
        self.assertEqual(self.call(b"LRANGE", b"list", b"0", b"-4"), [])
        self.assertEqual(self.call(b"HSET", b"hash", b"f", b"first", b"f", b"last"), 1)
        self.assertEqual(self.call(b"HGET", b"hash", b"f"), b"last")
        self.assertEqual(self.call(b"HGETALL", b"hash"), [b"f", b"last"])
        self.assertEqual(self.call(b"SADD", b"set", b"b", b"a", b"b"), 2)
        self.assertEqual(self.call(b"SISMEMBER", b"set", b"b"), 1)
        self.assertEqual(self.call(b"SMEMBERS", b"set"), [b"a", b"b"])
        self.assertEqual(self.call(b"MGET", b"list", b"set", b"hash"), [None, None, None])
        self.assertTrue(self.call(b"GET", b"list").message.startswith(b"WRONGTYPE"))
        self.assertEqual(self.call(b"SMEMBERS", b"missing"), [])

    def test_concurrent_increment_is_atomic(self):
        def increment():
            for _ in range(250):
                self.call(b"INCR", b"counter")

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: increment(), range(8)))
        self.assertEqual(self.call(b"GET", b"counter"), b"2000")
