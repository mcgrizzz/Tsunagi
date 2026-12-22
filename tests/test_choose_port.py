import errno
import socket

import pytest

from tsunagi.adapters.config import CannotStart, choose_port


def _listener():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    return srv


def test_a_port_with_closed_connections_is_free():
    # A stopped server leaves the connections it closed in TIME_WAIT for about a minute. On
    # Linux and macOS a plain test bind refuses the port then; uvicorn (SO_REUSEADDR) binds
    # it fine.
    srv = _listener()
    port = srv.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port))
    conn, _ = srv.accept()
    conn.close()
    client.close()
    srv.close()
    assert choose_port({"host": "127.0.0.1", "port": port}) == port


@pytest.mark.parametrize("host", ["192.0.2.1", "not-this-computer.invalid"])
def test_a_wrong_host_is_not_called_a_busy_port(host):
    with pytest.raises(CannotStart, match="isn't an address of this computer") as caught:
        choose_port({"host": host, "port": 0, "prefer_port": 7777})
    assert "Set Host to 127.0.0.1" in caught.value.advice


@pytest.mark.parametrize(
    "code, reason", [(errno.EACCES, "isn't available"), (errno.EIO, "can't be opened")]
)
def test_other_bind_errors_say_what_failed(monkeypatch, code, reason):
    class Refusing(socket.socket):
        def bind(self, address):
            raise OSError(code, "refused by the test")

    monkeypatch.setattr(socket, "socket", Refusing)
    with pytest.raises(CannotStart, match=reason):
        choose_port({"host": "127.0.0.1", "port": 80})


def test_a_port_in_use_is_still_busy():
    srv = _listener()
    try:
        port = srv.getsockname()[1]
        with pytest.raises(RuntimeError, match="already in use"):
            choose_port({"host": "127.0.0.1", "port": port})
    finally:
        srv.close()
