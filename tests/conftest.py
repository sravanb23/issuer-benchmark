"""Test-wide network ban.

No test may touch the network. This guard makes any attempt fail loudly in every test,
locally and in CI, instead of relying on the absence of a connection. CI additionally
runs the suite with outbound networking disabled at the firewall (see the workflow).
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest


class NetworkAccessInTestError(RuntimeError):
    pass


def _refuse(*args: object, **kwargs: object) -> None:
    raise NetworkAccessInTestError(f"a test tried to use the network: {args[:2]!r}")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(socket.socket, "connect", _refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", _refuse)
    monkeypatch.setattr(socket, "create_connection", _refuse)
    monkeypatch.setattr(socket, "getaddrinfo", _refuse)
    yield
