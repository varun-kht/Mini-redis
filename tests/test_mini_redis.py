import io
import os
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from internal.command import OK, PONG, Router
from internal.expiry import ExpiryWorker
from internal.metrics import Metrics
from internal.persistence import AppendOnlyFile, RecoveryError
from internal.protocol import MAX_BULK, Error, ProtocolError, read_request, write_response
from internal.server import TCPServer, serve_client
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


class PersistenceTests(unittest.TestCase):
    def test_recovery_across_expiry_and_partial_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "test.aof")
            now = 1000
            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                router = Router(Store(lambda: now), aof)
                router.execute([b"SET", b"expired", b"text", b"PX", b"5"])
                router.execute([b"SET", b"session", b"x", b"PX", b"50"])
                now = 1006
                self.assertEqual(router.execute([b"INCR", b"expired"]), 1)
            complete_size = path.stat().st_size
            with path.open("ab") as stream:
                stream.write(b"*2\r\n$4\r\n")

            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                router = Router(Store(lambda: 1010), aof)
                self.assertEqual(aof.recover(router.replay), 8)
                self.assertEqual(path.stat().st_size, complete_size)
                self.assertEqual(router.execute([b"GET", b"expired"]), b"1")
                self.assertEqual(router.execute([b"PTTL", b"session"]), 40)
                self.assertEqual(router.execute([b"INCR", b"expired"]), 2)

    def test_compaction_preserves_types_expiration_and_later_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "test.aof")
            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                router = Router(Store(lambda: 1000), aof)
                for index in range(20):
                    router.execute([b"SET", b"k", str(index).encode()])
                router.execute([b"LPUSH", b"list", b"a", b"b"])
                router.execute([b"PEXPIREAT", b"list", b"1500"])
                router.execute([b"HSET", b"hash", b"f", b"v"])
                router.execute([b"SADD", b"set", b"member"])
                before = path.stat().st_size
                self.assertEqual(router.execute([b"AOFREWRITE"]), OK)
                self.assertLess(path.stat().st_size, before)
                self.assertEqual(router.execute([b"INCR", b"k"]), 20)
            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                router = Router(Store(lambda: 1100), aof)
                self.assertEqual(aof.recover(router.replay), 0)
                self.assertEqual(router.execute([b"GET", b"k"]), b"20")
                self.assertEqual(router.execute([b"LRANGE", b"list", b"0", b"-1"]), [b"b", b"a"])
                self.assertEqual(router.execute([b"PTTL", b"list"]), 400)
                self.assertEqual(router.execute([b"HGET", b"hash", b"f"]), b"v")
                self.assertEqual(router.execute([b"SMEMBERS", b"set"]), [b"member"])

    def test_write_failure_preserves_state_and_corruption_fails_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "test.aof")
            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                router = Router(Store(), aof)
                with self.assertRaises(BlockingIOError):
                    AppendOnlyFile(path)
                with patch("internal.persistence.os.fsync", side_effect=OSError("failed")):
                    self.assertIsInstance(router.execute([b"SET", b"k", b"value"]), Error)
                self.assertIsNone(router.execute([b"GET", b"k"]))
                self.assertEqual(path.stat().st_size, 0)
            path.write_bytes(b"non-RESP\r\n")
            with ExitStack() as cleanup:
                aof = AppendOnlyFile(path)
                cleanup.callback(aof.close)
                with self.assertRaises(RecoveryError):
                    aof.recover(Router(Store()).replay)
            self.assertEqual(path.read_bytes(), b"non-RESP\r\n")


class ServerTests(unittest.TestCase):
    def test_live_stream_pipeline_and_metrics(self):
        store = Store()
        router = Router(store)
        metrics = Metrics(store)
        with ExitStack() as cleanup:
            server, client = socket.socketpair()
            cleanup.enter_context(server)
            cleanup.enter_context(client)
            reader = cleanup.enter_context(os.fdopen(os.dup(server.fileno()), "rb"))
            writer = cleanup.enter_context(os.fdopen(os.dup(server.fileno()), "wb"))
            replies = cleanup.enter_context(os.fdopen(os.dup(client.fileno()), "rb"))
            with ThreadPoolExecutor(max_workers=1) as pool:
                task = pool.submit(serve_client, reader, writer, router, metrics)
                os.write(client.fileno(), frame(b"SET", b"a", b"x") + frame(b"GET", b"a")
                         + frame(b"BAD") + frame(b"QUIT") + frame(b"PING"))
                task.result(timeout=3)
                expected = b"+OK\r\n$1\r\nx\r\n-ERR unknown command\r\n+OK\r\n"
                self.assertEqual(replies.read(len(expected)), expected)
        body = metrics.render()
        self.assertIn(b'mini_redis_keys 1', body)
        self.assertIn(b'mini_redis_command_errors_total{command="UNKNOWN"} 1', body)
        self.assertIn(b'mini_redis_command_duration_seconds_count{command="SET"} 1', body)
        self.assertNotIn(b'command="PING"', body)

    def test_tcp_listener_and_shutdown(self):
        store = Store()
        metrics = Metrics(store)
        try:
            server = TCPServer(("127.0.0.1", 0), Router(store), metrics, 2)
        except PermissionError as exc:
            self.skipTest(f"sandbox disallows TCP sockets ({exc})")
        with server:
            listener = threading.Thread(target=server.serve_forever)
            listener.start()
            try:
                with socket.create_connection(server.server_address, timeout=2) as client:
                    with client.makefile("rb") as replies:
                        client.sendall(frame(b"PING"))
                        self.assertEqual(replies.readline(), b"+PONG\r\n")
                        self.assertIn(b"mini_redis_connected_clients 1", metrics.render())
                        server.shutdown()
                        server.server_close()
                        self.assertEqual(replies.read(1), b"")
            finally:
                server.shutdown()
                listener.join()
        self.assertIn(b"mini_redis_connected_clients 0", metrics.render())
