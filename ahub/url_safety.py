"""Outbound HTTP URL safety helpers.

User-controlled URLs are fetched by a couple of background features.  Syntax
checks alone are not enough because a public hostname can resolve to a private
address (and can change between validation and connection).  The resolver
below validates every address at the point aiohttp is about to connect.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import aiohttp


MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class UnsafeURL(ValueError):
    """Raised when an outbound URL targets a non-public destination."""


@dataclass(frozen=True)
class PublicHTTPResponse:
    """Buffered response returned by :func:`request_public_http`.

    The underlying aiohttp response is closed before this object is returned,
    which keeps the resolver/session lifecycle inside the safety boundary.
    """

    status: int
    headers: dict[str, str]
    body: bytes
    url: str

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self):
        import json

        return json.loads(self.text)


_BENCHMARK_TESTING_NET = ipaddress.ip_network("198.18.0.0/15")


def _is_public_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    # 198.18.0.0/15 is reserved for benchmark testing (RFC 2544) and is standardly
    # used by local transparent proxies (Clash, Surge, Mihomo, etc.) in fake-ip/TUN
    # mode to route outbound internet domain requests.
    if address in _BENCHMARK_TESTING_NET:
        return True
    # is_global is deliberately stricter than just !private: it also excludes
    # loopback, link-local, multicast, reserved and unspecified ranges.
    return bool(address.is_global)


def validate_http_url(raw_url: str) -> str:
    """Validate URL syntax and reject literal private/loopback destinations.

    Hostnames are checked again by :class:`PublicResolver` when the socket is
    opened. Keeping hostname validation at connection time avoids DNS rebinding
    between a preliminary check and aiohttp's actual resolver call.
    """
    value = str(raw_url or "").strip()
    if not value:
        raise UnsafeURL("URL is required")
    try:
        parsed = urlsplit(value)
    except ValueError as exc:
        raise UnsafeURL("URL host or port is invalid") from exc
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise UnsafeURL("Only http(s) URLs are supported")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeURL("URLs with embedded credentials are not supported")
    try:
        hostname = parsed.hostname
        parsed.port  # Force malformed-port validation.
    except ValueError as exc:
        raise UnsafeURL("URL host or port is invalid") from exc
    if not hostname:
        raise UnsafeURL("URL host is required")
    normalized_host = hostname.rstrip(".").lower()
    if normalized_host == "localhost" or normalized_host.endswith(".localhost"):
        raise UnsafeURL("Localhost URLs are not allowed")
    if normalized_host.endswith((".local", ".internal")):
        raise UnsafeURL("Local network hostnames are not allowed")
    # Only reject literal IPs here. A DNS name is checked by the resolver
    # below, where the address is freshest. Keep the parse exception separate
    # from UnsafeURL because UnsafeURL is itself a ValueError subclass.
    try:
        ipaddress.ip_address(normalized_host)
    except ValueError:
        pass
    else:
        if not _is_public_ip(normalized_host):
            raise UnsafeURL("Private or non-global IP addresses are not allowed")
    return value


class PublicResolver(aiohttp.resolver.ThreadedResolver):
    """aiohttp resolver that fails closed for every non-global DNS answer."""

    async def resolve(self, host: str, port: int = 0, family=socket.AF_INET):
        results = await super().resolve(host, port, family)
        if not results or any(not _is_public_ip(result["host"]) for result in results):
            raise UnsafeURL(f"URL host resolves to a private or non-global address: {host}")
        return results


def public_connector() -> aiohttp.TCPConnector:
    """Build an aiohttp connector with connection-time public-IP checks."""
    return aiohttp.TCPConnector(resolver=PublicResolver())


def redirect_url(current_url: str, location: str) -> str:
    """Resolve and validate one redirect target without following it blindly."""
    if not str(location or "").strip():
        raise UnsafeURL("Redirect response did not include a Location")
    return validate_http_url(urljoin(current_url, location))


async def request_public_http(
    method: str,
    raw_url: str,
    *,
    params: dict | None = None,
    json_body: object = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> PublicHTTPResponse:
    """Perform one bounded public HTTP request with checked redirects.

    This is intentionally the only client used for user-controlled remote
    mini-program URLs. ``PublicResolver`` validates every DNS answer at socket
    connection time; redirects are validated before the next request and
    sensitive headers are removed when a redirect changes origin.
    """

    current_url = validate_http_url(raw_url)
    request_method = str(method or "GET").upper()
    request_headers = dict(headers or {})
    request_params = params
    request_json = json_body
    request_count = 0

    client_timeout = aiohttp.ClientTimeout(total=float(timeout))
    connector = public_connector()
    try:
        async with aiohttp.ClientSession(
            connector=connector,
            timeout=client_timeout,
            trust_env=False,
        ) as client:
            while True:
                previous_url = current_url
                async with client.request(
                    request_method,
                    current_url,
                    params=request_params,
                    json=request_json,
                    headers=request_headers,
                    allow_redirects=False,
                ) as response:
                    body = await response.content.read(MAX_RESPONSE_BYTES + 1)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise UnsafeURL("Remote response is too large")
                    response_headers = {
                        str(key).lower(): str(value)
                        for key, value in response.headers.items()
                    }
                    status = int(response.status)

                if status not in (301, 302, 303, 307, 308):
                    return PublicHTTPResponse(
                        status=status,
                        headers=response_headers,
                        body=body,
                        url=current_url,
                    )

                request_count += 1
                if request_count > MAX_REDIRECTS:
                    raise UnsafeURL("Too many redirects")
                current_url = redirect_url(previous_url, response_headers.get("location", ""))

                old_parts = urlsplit(previous_url)
                new_parts = urlsplit(current_url)
                # Treat a scheme change as an origin change too. Sending an
                # Authorization/Cookie header from HTTPS to HTTP on the same
                # host would otherwise expose credentials in cleartext.
                old_origin = (old_parts.scheme.lower(), old_parts.netloc.lower())
                new_origin = (new_parts.scheme.lower(), new_parts.netloc.lower())
                if old_origin != new_origin:
                    request_headers = {
                        key: value
                        for key, value in request_headers.items()
                        if key.lower()
                        not in {"authorization", "cookie", "proxy-authorization", "x-api-key"}
                    }
                preserve_body = status in (307, 308)
                if not preserve_body:
                    request_params = None
                    request_json = None
                if status == 303 or (status in (301, 302) and request_method not in {"GET", "HEAD"}):
                    request_method = "GET"
    finally:
        # ClientSession owns the connector, but explicitly closing it also
        # covers exceptions raised before the session context is entered.
        if not connector.closed:
            await connector.close()
