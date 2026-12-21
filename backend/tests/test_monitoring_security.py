"""Focused DNS validation and connection-pinning tests for monitoring checks."""

# Import the monitoring service while the test database settings are active.
# pylint: disable=duplicate-code,missing-class-docstring,missing-function-docstring

import ipaddress
import os
import socket
from typing import Any
from unittest.mock import patch

import httpx2
import pytest

with patch.dict(
    os.environ,
    {
        "POSTGRES_DB": "service_monitor_test",
        "POSTGRES_USER": "service_monitor_test",
        "POSTGRES_PASSWORD": "test-only-placeholder",
    },
):
    from app.services import monitoring_service


def _dns_record(
    address: str,
    port: int,
    record_type: int,
) -> tuple[int, int, int, str, tuple[object, ...]]:
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sockaddr: tuple[object, ...] = (
        (address, port, 0, 0) if family == socket.AF_INET6 else (address, port)
    )
    return family, record_type, socket.IPPROTO_TCP, "", sockaddr


def _check(
    url: str,
    transport: httpx2.BaseTransport,
) -> Any:
    return monitoring_service._check_url(  # pylint: disable=protected-access
        42,
        url,
        1.0,
        transport,
    )


@pytest.mark.parametrize(
    ("address", "accepted"),
    [
        ("8.8.8.8", True),
        ("2606:4700:4700::1111", True),
        ("10.0.0.8", False),
        ("fd00::8", False),
    ],
    ids=["public-ipv4", "public-ipv6", "private-ipv4", "private-ipv6"],
)
def test_hostname_dns_validation_returns_only_permitted_addresses(
    monkeypatch: pytest.MonkeyPatch,
    address: str,
    accepted: bool,
) -> None:
    def resolve(
        _hostname: str,
        port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
        return [_dns_record(address, int(port or 443), type)]

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve)
    addresses = monitoring_service._validated_destination_addresses(  # pylint: disable=protected-access
        "https://api.example.test/"
    )

    if accepted:
        assert addresses == (ipaddress.ip_address(address),)
    else:
        assert addresses is None


@pytest.mark.parametrize(
    ("address", "expected_url"),
    [
        ("8.8.8.8", "https://8.8.8.8:8443/health?detail=full"),
        (
            "2606:4700:4700::1111",
            "https://[2606:4700:4700::1111]:8443/health?detail=full",
        ),
    ],
    ids=["ipv4", "ipv6"],
)
def test_hostname_request_uses_validated_ip_and_preserves_host_and_sni(
    monkeypatch: pytest.MonkeyPatch,
    address: str,
    expected_url: str,
) -> None:
    dns_calls: list[tuple[str, int | str | None]] = []

    def resolve(
        hostname: str,
        port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
        dns_calls.append((hostname, port))
        return [_dns_record(address, int(port or 443), type)]

    monkeypatch.setattr(monitoring_service.socket, "getaddrinfo", resolve)
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, request=request)

    outcome = _check(
        "https://api.example.test:8443/health?detail=full",
        httpx2.MockTransport(handler),
    )

    assert outcome.is_available is True
    assert len(requests) == 1
    request = requests[0]
    assert dns_calls == [("api.example.test", 8443)]
    assert str(request.url) == expected_url
    assert request.url.host == address
    assert request.url.port == 8443
    assert request.url.path == "/health"
    assert request.url.query == b"detail=full"
    assert request.headers["host"] == "api.example.test:8443"
    assert request.extensions["sni_hostname"] == "api.example.test"
    assert request.url.host != "api.example.test"


@pytest.mark.parametrize(
    ("address", "expected_url", "expected_host"),
    [
        ("8.8.8.8", "https://8.8.8.8:8443/health", "8.8.8.8:8443"),
        (
            "2606:4700:4700::1111",
            "https://[2606:4700:4700::1111]:8443/health",
            "[2606:4700:4700::1111]:8443",
        ),
    ],
    ids=["ipv4", "ipv6"],
)
def test_ip_literal_request_keeps_same_address_without_dns_hostname_sni(
    monkeypatch: pytest.MonkeyPatch,
    address: str,
    expected_url: str,
    expected_host: str,
) -> None:
    host = f"[{address}]" if ":" in address else address
    dns_calls: list[str] = []
    monkeypatch.setattr(
        monitoring_service.socket,
        "getaddrinfo",
        lambda hostname, *_args, **_kwargs: dns_calls.append(hostname) or [],
    )
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return httpx2.Response(200, request=request)

    outcome = _check(
        f"https://{host}:8443/health",
        httpx2.MockTransport(handler),
    )

    assert outcome.is_available is True
    assert not dns_calls
    assert len(requests) == 1
    assert str(requests[0].url) == expected_url
    assert requests[0].headers["host"] == expected_host
    assert "sni_hostname" not in requests[0].extensions


def test_each_check_closes_its_client_without_cookie_reuse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_client = monitoring_service.Client
    clients: list[httpx2.Client] = []
    client_options: list[dict[str, Any]] = []

    class TrackingClient(real_client):
        """Track client options and closure for the isolation check."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            client_options.append(dict(kwargs))
            super().__init__(*args, **kwargs)
            clients.append(self)

    monkeypatch.setattr(monitoring_service, "Client", TrackingClient)

    def resolve_public_address(
        _hostname: str,
        port: int | str | None,
        *,
        type: int,  # pylint: disable=redefined-builtin
    ) -> list[tuple[int, int, int, str, tuple[object, ...]]]:
        return [_dns_record("8.8.8.8", int(port or 443), type)]

    monkeypatch.setattr(
        monitoring_service.socket,
        "getaddrinfo",
        resolve_public_address,
    )
    received_cookies: list[str | None] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        received_cookies.append(request.headers.get("cookie"))
        return httpx2.Response(
            200,
            headers={"Set-Cookie": "check_token=isolated; Path=/"},
            request=request,
        )

    transport = httpx2.MockTransport(handler)
    first = _check("https://example.test/one", transport)
    second = _check("https://example.test/two", transport)

    assert first.is_available is True
    assert second.is_available is True
    assert len(clients) == 2
    assert len({id(client) for client in clients}) == 2
    assert all(client.is_closed for client in clients)
    assert received_cookies == [None, None]
    assert all(options["verify"] is True for options in client_options)
    assert all(options["follow_redirects"] is False for options in client_options)
