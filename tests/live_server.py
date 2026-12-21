"""Serve the add-on on a loopback socket for tests that need real HTTP."""

import socket
import threading
import time
from contextlib import contextmanager

import uvicorn


@contextmanager
def live_server(app, *, startup_timeout=10):
    config = uvicorn.Config(app, log_level="error", timeout_graceful_shutdown=3)
    server = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + startup_timeout
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError("Test server exited during startup")
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Test server did not start within {startup_timeout}s")
                thread.join(0.02)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(5)
        if thread.is_alive():
            raise TimeoutError("Test server did not stop within 5s")
