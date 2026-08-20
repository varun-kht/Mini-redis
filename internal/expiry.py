import threading

from internal.store import Store


class ExpiryWorker(threading.Thread):
    def __init__(self, store: Store, interval: float = 0.1):
        super().__init__(name="expiry")
        self.store = store
        self.interval = interval
        self.stopping = threading.Event()

    def run(self) -> None:
        while not self.stopping.is_set():
            with self.store.lock:
                self.store.expire(self.store.time())
            self.stopping.wait(self.interval)

    def close(self) -> None:
        self.stopping.set()
        self.join()
