"""Test-wide network ban.

No test may touch the network. This guard makes any attempt fail loudly in every test,
locally and in CI, instead of relying on the absence of a connection. CI additionally
runs the suite with outbound networking disabled at the firewall (see the workflow).

One exception, opt-in per test: ``@pytest.mark.loopback_only`` lets a test connect to
127.0.0.1 (the dashboard it started itself) and still refuses every other address.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest


class NetworkAccessInTestError(RuntimeError):
    pass


def _refuse(*args: object, **kwargs: object) -> None:
    raise NetworkAccessInTestError(f"a test tried to use the network: {args[:2]!r}")


LOOPBACK = frozenset({"127.0.0.1", "localhost"})


def _host(address: object) -> str:
    return str(address[0]) if isinstance(address, tuple) and address else str(address)


def _loopback_only(original):  # noqa: ANN001, ANN202
    def guarded(*args: object, **kwargs: object):  # noqa: ANN202
        # socket.connect(self, address) / create_connection(address) / getaddrinfo(host, ...)
        target = args[1] if args and isinstance(args[0], socket.socket) else args[0]
        if _host(target) not in LOOPBACK:
            _refuse(*args)
        return original(*args, **kwargs)

    return guarded


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    if request.node.get_closest_marker("loopback_only"):
        for owner, name in ((socket.socket, "connect"), (socket.socket, "connect_ex"),
                            (socket, "create_connection"), (socket, "getaddrinfo")):  # fmt: skip
            monkeypatch.setattr(owner, name, _loopback_only(getattr(owner, name)))
        yield
        return
    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    yield
