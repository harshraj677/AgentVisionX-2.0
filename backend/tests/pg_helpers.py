"""Helpers shared by the real-PostgreSQL test suites (imported only by them)."""


class Forwarder:
    """A TCP forwarder to the test database that can start late, to simulate 'database down, then back up'."""

    def __init__(self, dsn: str):
        import socket

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self._listener = None
        self._open = []
        from urllib.parse import urlsplit

        parts = urlsplit(dsn)
        self._target = (parts.hostname, parts.port)
        self.dsn = dsn.replace(f":{parts.port}/", f":{self.port}/")

    def start(self):
        import socket
        import threading

        self._listener = socket.socket()
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", self.port))
        self._listener.listen(8)

        def pump(a, b):
            try:
                while data := a.recv(65536):
                    b.sendall(data)
            except OSError:
                pass
            finally:
                for s in (a, b):
                    try:
                        s.close()
                    except OSError:
                        pass

        def accept():
            while True:
                try:
                    client, _ = self._listener.accept()
                except OSError:
                    return
                upstream = socket.create_connection(self._target)
                self._open += [client, upstream]
                threading.Thread(target=pump, args=(client, upstream), daemon=True).start()
                threading.Thread(target=pump, args=(upstream, client), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()

    def stop(self):
        if self._listener:
            self._listener.close()
        for s in self._open:
            try:
                s.close()
            except OSError:
                pass
