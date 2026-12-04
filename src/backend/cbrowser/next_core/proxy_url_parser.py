"""Four-format proxy URL parser, redaction, and safe outbound egress prober.

Supports:
1. Standard URL: ``scheme://user:pass@host:port`` or ``scheme://host:port``
2. Bare host:port: ``host:port`` (defaults to ``http``)
3. Four-colon shorthand: ``host:port:user:pass`` (defaults to ``http``)
4. Userinfo without scheme: ``user:pass@host:port`` (defaults to ``http``)

Enforces bracketed IPv6, percent-decoding, private/loopback echo target rejection,
and single-RTT monotonic latency measurement.
"""

from __future__ import annotations

import ipaddress
import time
import urllib.parse
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from .identity_guard import ProxyDiagnostic, classify_proxy_failure

ALLOWED_SCHEMES = frozenset({"http", "https", "socks5"})
HOST_GATEWAY_HOSTNAME = "host.docker.internal"
ECHO_ENDPOINTS: tuple[str, ...] = (
    "https://api.ipify.org",
    "https://checkip.amazonaws.com",
    "https://ifconfig.me/ip",
)


def is_loopback_proxy_host(host: str) -> bool:
    """Return True for localhost (case-insensitive) and standard IPv4/IPv6 loopback addresses."""
    cleaned = host.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    lowered = cleaned.lower()
    if lowered in {"localhost", "localhost."}:
        return True
    try:
        addr = ipaddress.ip_address(lowered)
    except ValueError:
        return False
    if addr.is_loopback:
        return True
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped.is_loopback
    return False


def resolve_proxy_target_host(host: str, *, container_mode: bool) -> str:
    """Rewrite loopback proxy hosts to the Docker host gateway when running in container mode."""
    if container_mode and is_loopback_proxy_host(host):
        return HOST_GATEWAY_HOSTNAME
    return host


@dataclass(frozen=True)
class ParsedProxyEndpoint:
    scheme: str
    host: str
    port: int
    username: str | None
    password: str | None

    @property
    def host_bracketed(self) -> str:
        return f"[{self.host}]" if ":" in self.host else self.host

    def for_runtime(self, *, container_mode: bool) -> ParsedProxyEndpoint:
        target_host = resolve_proxy_target_host(self.host, container_mode=container_mode)
        if target_host == self.host:
            return self
        return ParsedProxyEndpoint(
            scheme=self.scheme,
            host=target_host,
            port=self.port,
            username=self.username,
            password=self.password,
        )

    def redacted_url(self) -> str:
        if self.username:
            user_enc = urllib.parse.quote(self.username, safe="")
            return f"{self.scheme}://{user_enc}@{self.host_bracketed}:{self.port}"
        return f"{self.scheme}://{self.host_bracketed}:{self.port}"

    def full_proxy_url(self) -> str:
        if self.username is not None and self.password is not None:
            u = urllib.parse.quote(self.username, safe="")
            p = urllib.parse.quote(self.password, safe="")
            return f"{self.scheme}://{u}:{p}@{self.host_bracketed}:{self.port}"
        if self.username is not None:
            u = urllib.parse.quote(self.username, safe="")
            return f"{self.scheme}://{u}@{self.host_bracketed}:{self.port}"
        return f"{self.scheme}://{self.host_bracketed}:{self.port}"


def _strict_unquote(raw: str, field_name: str) -> str:
    i = 0
    while i < len(raw):
        if raw[i] == "%":
            if i + 2 >= len(raw) or not all(c in "0123456789abcdefABCDEF" for c in raw[i + 1 : i + 3]):
                raise ValueError(f"malformed percent-encoding in {field_name}")
            i += 3
        else:
            i += 1
    return urllib.parse.unquote(raw)


def _parse_host_port(raw_host_port: str) -> tuple[str, int]:
    if raw_host_port.startswith("["):
        end_bracket = raw_host_port.find("]")
        if end_bracket == -1 or end_bracket + 1 >= len(raw_host_port) or raw_host_port[end_bracket + 1] != ":":
            raise ValueError("IPv6 host must use [addr]:port format")
        host_inner = raw_host_port[1:end_bracket]
        try:
            ip_obj = ipaddress.IPv6Address(host_inner)
        except ipaddress.AddressValueError as exc:
            raise ValueError("invalid IPv6 address literal") from exc
        port_str = raw_host_port[end_bracket + 2 :]
        host = str(ip_obj)
    else:
        if raw_host_port.count(":") != 1:
            raise ValueError("ambiguous host:port (IPv6 literals require brackets)")
        host, port_str = raw_host_port.rsplit(":", 1)
        if not host or any(ch.isspace() for ch in host):
            raise ValueError("empty or invalid proxy host")

    try:
        port = int(port_str)
    except ValueError as exc:
        raise ValueError("proxy port must be an integer") from exc
    if not (1 <= port <= 65535):
        raise ValueError("proxy port must be in 1..65535")
    return host, port


def parse_proxy_url(raw_input: str) -> ParsedProxyEndpoint:
    """Parse any of the 4 documented proxy link formats into a normalized value object."""
    text = raw_input.strip()
    if not text:
        raise ValueError("proxy_url cannot be empty")

    if "://" in text:
        scheme_part, rest = text.split("://", 1)
        scheme = scheme_part.lower()
        if scheme not in ALLOWED_SCHEMES:
            raise ValueError(f"unsupported proxy scheme: {scheme!r}")
        if "/" in rest or "?" in rest or "#" in rest:
            raise ValueError("proxy_url must not contain path, query, or fragment")
        if "@" in rest:
            userinfo, host_port = rest.rsplit("@", 1)
            host, port = _parse_host_port(host_port)
            if ":" in userinfo:
                u_raw, p_raw = userinfo.split(":", 1)
                username = _strict_unquote(u_raw, "username")
                password = _strict_unquote(p_raw, "password")
            else:
                username = _strict_unquote(userinfo, "username")
                password = None
            return ParsedProxyEndpoint(scheme, host, port, username, password)
        host, port = _parse_host_port(rest)
        return ParsedProxyEndpoint(scheme, host, port, None, None)

    if "@" in text:
        userinfo, host_port = text.rsplit("@", 1)
        host, port = _parse_host_port(host_port)
        if ":" not in userinfo:
            raise ValueError("userinfo without scheme requires user:pass@host:port")
        u_raw, p_raw = userinfo.split(":", 1)
        return ParsedProxyEndpoint(
            "http",
            host,
            port,
            _strict_unquote(u_raw, "username"),
            _strict_unquote(p_raw, "password"),
        )

    if text.startswith("["):
        end_b = text.find("]")
        if end_b == -1:
            raise ValueError("unclosed IPv6 bracket")
        tail = text[end_b + 1 :]
        parts = tail.lstrip(":").split(":") if tail.startswith(":") else []
        if len(parts) == 1:
            host, port = _parse_host_port(text)
            return ParsedProxyEndpoint("http", host, port, None, None)
        if len(parts) == 3:
            host, port = _parse_host_port(f"{text[: end_b + 1]}:{parts[0]}")
            return ParsedProxyEndpoint(
                "http",
                host,
                port,
                _strict_unquote(parts[1], "username"),
                _strict_unquote(parts[2], "password"),
            )
        raise ValueError("ambiguous bracketed proxy shorthand")

    segments = text.split(":")
    if len(segments) == 2:
        host, port = _parse_host_port(text)
        return ParsedProxyEndpoint("http", host, port, None, None)
    if len(segments) == 4:
        host, port = _parse_host_port(f"{segments[0]}:{segments[1]}")
        return ParsedProxyEndpoint(
            "http",
            host,
            port,
            _strict_unquote(segments[2], "username"),
            _strict_unquote(segments[3], "password"),
        )
    raise ValueError("ambiguous or unsupported proxy format")


def validate_public_egress_ip(ip_text: str) -> str:
    """Reject private, loopback, link-local, multicast, non-global, or reserved echo results."""
    cleaned = ip_text.strip()
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise ValueError("echo response is not a valid IP literal") from exc
    if (
        not addr.is_global
        or addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    ):
        raise ValueError("non_public_egress_ip_rejected")
    return str(addr)


@dataclass(frozen=True)
class ProbeOutcome:
    ok: bool
    egress_ip: str | None
    country_code: str | None
    country_name: str | None
    city: str | None
    latency_ms: int | None
    diagnostic: ProxyDiagnostic


TransportFetcher = Callable[[str, str], Awaitable[tuple[int, str]]]
GeoResolver = Callable[[str], tuple[str, str, str | None]]


async def execute_proxy_probe(
    endpoint: ParsedProxyEndpoint,
    *,
    transport_fetch: TransportFetcher,
    geo_resolve: GeoResolver,
    echo_url: str = ECHO_ENDPOINTS[0],
) -> ProbeOutcome:
    """Execute one explicit-proxy probe with monotonic single-RTT timing and zero direct fallback."""
    if echo_url not in ECHO_ENDPOINTS:
        raise ValueError(f"echo_url not in whitelist: {echo_url!r}")

    proxy_url = endpoint.full_proxy_url()
    t0 = time.monotonic()
    try:
        status, body = await transport_fetch(proxy_url, echo_url)
    except TimeoutError:
        diag = classify_proxy_failure("proxy_connect_timeout")
        return ProbeOutcome(False, None, None, None, None, None, diag)
    except ConnectionError:
        diag = classify_proxy_failure("proxy_unreachable")
        return ProbeOutcome(False, None, None, None, None, None, diag)
    except Exception as exc:  # noqa: BLE001
        diag = classify_proxy_failure(str(exc) or "echo_unreachable")
        return ProbeOutcome(False, None, None, None, None, None, diag)

    latency_ms = max(1, round((time.monotonic() - t0) * 1000.0))
    if status == 407:
        diag = classify_proxy_failure("proxy_auth_failed", http_status=407)
        return ProbeOutcome(False, None, None, None, None, None, diag)
    if not (200 <= status < 300):
        diag = classify_proxy_failure("echo_http_error", http_status=status)
        return ProbeOutcome(False, None, None, None, None, None, diag)

    try:
        public_ip = validate_public_egress_ip(body)
    except ValueError:
        diag = classify_proxy_failure("invalid_echo_ip")
        return ProbeOutcome(False, None, None, None, None, None, diag)

    try:
        cc, country_name, city = geo_resolve(public_ip)
    except FileNotFoundError:
        diag = classify_proxy_failure("geoip_db_missing")
        return ProbeOutcome(False, public_ip, None, None, None, latency_ms, diag)
    except Exception:  # noqa: BLE001
        diag = classify_proxy_failure("geoip_lookup_failed")
        return ProbeOutcome(False, public_ip, None, None, None, latency_ms, diag)

    return ProbeOutcome(
        ok=True,
        egress_ip=public_ip,
        country_code=cc,
        country_name=country_name,
        city=city,
        latency_ms=latency_ms,
        diagnostic=classify_proxy_failure(None, http_status=200),
    )


async def httpx_proxy_transport_fetch(
    proxy_url: str,
    echo_url: str,
    *,
    timeout_sec: float = 10.0,
) -> tuple[int, str]:
    """Real explicit-proxy HTTP echo fetcher using httpx with zero direct fallback."""
    import httpx

    try:
        async with httpx.AsyncClient(
            proxy=proxy_url,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_sec),
        ) as client:
            resp = await client.get(echo_url)
            return resp.status_code, resp.text
    except httpx.TimeoutException as exc:
        raise TimeoutError("proxy_connect_timeout") from exc
    except httpx.ProxyError as exc:
        msg = str(exc).lower()
        if "407" in msg or "authentication" in msg or "auth" in msg:
            return 407, "proxy_auth_failed"
        raise ConnectionError("proxy_unreachable") from exc
    except httpx.ConnectError as exc:
        raise ConnectionError("proxy_unreachable") from exc


def make_geoip2_resolver(db_path: Path | None) -> GeoResolver:
    """Create a local GeoLite2-City lookup function backed by geoip2."""

    def _resolve(ip_str: str) -> tuple[str, str, str | None]:
        if db_path is None or not db_path.is_file():
            raise FileNotFoundError("GeoLite2-City.mmdb")
        try:
            import geoip2.database
        except ImportError as exc:
            raise FileNotFoundError("geoip2_missing") from exc
        with geoip2.database.Reader(str(db_path)) as reader:
            resp = reader.city(ip_str)
            cc = resp.country.iso_code or ""
            cname = resp.country.name or cc
            city = resp.city.name
            if not cc:
                raise RuntimeError("geoip_lookup_failed")
            return cc, cname, city

    return _resolve
