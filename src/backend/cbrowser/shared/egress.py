"""Egress probe I/O: echo fetch + local GeoIP lookup (t052, t062, t074).

Neutral home: the probe runs in the API process (t094 in-process runner)
and inside the Browser image, so it cannot live in any one service package
(t062). The former Supervisor helper flow was removed in t094.

The egress IP is discovered by asking an IP-echo endpoint *through the
proxy* (never directly from the API process, whose egress may differ
from the Browser's). Country and city are resolved from the egress IP
against the local GeoLite2 database; an allowlisted read-only HTTPS GeoIP
service may supply a missing city, but the local database is the primary
source (t074 / d048: online services are unreliable and rate-limited).

It is I/O, not domain logic: it performs HTTP through ``httpx``,
reads the GeoIP database file at an injected path. The pure observation
value object and validity rules live in
``cbrowser.domain.egress_observation``. This module imports no other
cbrowser module at all, so every image that ships the shared package
can import it.

The database path is a construction-time dependency of ``GeoIpLookup``;
``resolve_geoip_db_path`` is the single deployment-config resolver called
at the API composition root — probe I/O never reads the environment.

``geoip2`` is imported lazily: the API/Supervisor images do not ship
it, only the Browser image does (``cloakbrowser[geoip]``).
"""

from __future__ import annotations

import ipaddress
import os
import threading
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

GEOIP_DB_FILENAME = "GeoLite2-City.mmdb"

# t113 AC-010 / t118 AC-001: one mmap Reader per mmdb file identity,
# process-wide. A replaced database retires the old Reader, which is closed
# only after every in-flight lease finishes. The cache itself keeps at most
# one current identity per path; retired Readers are owned by their leases.
_GEOIP_READER_CACHE_MAX = 4
_GEOIP_READERS: OrderedDict[tuple[str, int, int, int], "_GeoIpReaderEntry"] = (
    OrderedDict()
)
_GEOIP_LOCK = threading.Lock()


@dataclass
class _GeoIpReaderEntry:
    reader: Any
    path: str
    inflight: int = 0
    retired: bool = False
    closed: bool = False


class _GeoIpReaderLease:
    """Borrowed Reader; the cache closes retired Readers after release."""

    def __init__(self, entry: _GeoIpReaderEntry) -> None:
        self._entry = entry
        self._released = False

    def __enter__(self) -> Any:
        return self._entry.reader

    def __exit__(self, *_exc: object) -> bool:
        self.release()
        return False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        _release_geoip_entry(self._entry)


def _close_geoip_reader(reader: Any) -> None:
    close = getattr(reader, "close", None)
    if callable(close):
        with suppress(Exception):
            close()


def _retire_geoip_entries_locked(
    path: str, keep_key: tuple[str, int, int, int] | None = None
) -> list[Any]:
    """Remove stale entries for one path; return Readers safe to close now."""
    close_now: list[Any] = []
    for old_key in [
        key
        for key, entry in _GEOIP_READERS.items()
        if entry.path == path and key != keep_key
    ]:
        old = _GEOIP_READERS.pop(old_key)
        old.retired = True
        if old.inflight == 0 and not old.closed:
            old.closed = True
            close_now.append(old.reader)
    return close_now


def _enforce_geoip_cache_bound_locked() -> list[Any]:
    close_now: list[Any] = []
    while len(_GEOIP_READERS) > _GEOIP_READER_CACHE_MAX:
        _, old = _GEOIP_READERS.popitem(last=False)
        old.retired = True
        if old.inflight == 0 and not old.closed:
            old.closed = True
            close_now.append(old.reader)
    return close_now


def _release_geoip_entry(entry: _GeoIpReaderEntry) -> None:
    reader = None
    with _GEOIP_LOCK:
        entry.inflight = max(0, entry.inflight - 1)
        if entry.inflight == 0 and entry.retired and not entry.closed:
            entry.closed = True
            reader = entry.reader
    if reader is not None:
        _close_geoip_reader(reader)


def _reset_geoip_reader_cache() -> None:
    """Drop the process-wide cache (test isolation / diagnostics)."""
    close_now: list[Any] = []
    with _GEOIP_LOCK:
        entries = list(_GEOIP_READERS.values())
        _GEOIP_READERS.clear()
        for entry in entries:
            entry.retired = True
            if entry.inflight == 0 and not entry.closed:
                entry.closed = True
                close_now.append(entry.reader)
    for reader in close_now:
        _close_geoip_reader(reader)

#: Plain-text IP echo services (same set as the CloakBrowser SDK).
ECHO_URLS: tuple[str, ...] = (
    "https://api.ipify.org",
    "https://checkip.amazonaws.com",
    "https://ifconfig.me/ip",
)

#: Allowlisted read-only HTTPS GeoIP services, in fallback order (t074).
#: Only queried when the local database cannot supply a city; every failure
#: (TLS, 429, redirect, missing field) falls back to the local database.
GEO_SERVICE_URLS: tuple[str, ...] = (
    "https://freeipapi.com/api/json",
    "https://ipwho.is/",
    "https://api.ip.sb/geoip",
)


class EgressProbeError(RuntimeError):
    """Probe failure with a machine-readable ``code`` (no secrets)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class GeoIpUnavailableError(RuntimeError):
    """Local GeoIP database / reader unavailable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def resolve_geoip_db_path(explicit: str | Path | None = None) -> Path | None:
    """Resolve the GeoIP mmdb path from deployment configuration.

    Called once at the API composition root (``api/app.py``) and the result
    is injected into the probe runner. ``probe_egress_detail`` and
    ``GeoIpLookup`` never call this: no hidden environment read decides
    the path during a probe (t096 AC-002).

    Precedence: explicit path, ``CBROWSER_GEOIP_DB`` (file),
    ``CBROWSER_GEOIP_CACHE`` (directory, set by compose) /
    ``GeoLite2-City.mmdb``. Returns ``None`` when nothing is configured —
    a resource-class probe failure, not a crash.
    """
    if explicit is not None:
        return Path(explicit)
    env_file = os.environ.get("CBROWSER_GEOIP_DB")
    if env_file:
        return Path(env_file)
    cache_dir = os.environ.get("CBROWSER_GEOIP_CACHE")
    if cache_dir:
        return Path(cache_dir) / GEOIP_DB_FILENAME
    return None


class GeoIpLookup:
    """Country lookup against the local GeoLite2 database.

    A missing database or reader is a hard failure
    (``GeoIpUnavailableError``) — the observation is recorded as failed,
    never guessed. ``db_path`` is injected by the caller; this class never
    reads the environment (t096 AC-002).
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path: Path | None = Path(db_path) if db_path is not None else None

    def _acquire_reader(self) -> _GeoIpReaderLease:
        """Borrow the process-level mmap Reader for the current file identity.

        Construction happens under the cache lock, so concurrent first
        lookups build exactly one Reader. A replaced/rebuilt database is a
        new identity: the old entry leaves the cache immediately but stays
        open until every query holding a lease has finished. A failed open
        of the new database retires stale entries the same way and surfaces
        ``geoip_lookup_failed``; it never closes a Reader underneath an
        in-flight query.
        """
        spec = self.db_path
        if spec is None or not spec.is_file():
            raise GeoIpUnavailableError(
                "geoip_db_missing",
                "GeoLite2 database is unavailable",
            )
        try:
            import geoip2.database as database
        except ImportError:
            raise GeoIpUnavailableError(
                "geoip2_missing",
                "geoip2 package is not installed in this image",
            ) from None
        try:
            stat = spec.stat()
        except OSError:
            raise GeoIpUnavailableError(
                "geoip_db_missing",
                "GeoLite2 database is unavailable",
            ) from None
        path = str(spec)
        key = (path, stat.st_dev, stat.st_ino, stat.st_mtime_ns)
        close_now: list[Any] = []
        error: Exception | None = None
        entry: _GeoIpReaderEntry | None = None
        with _GEOIP_LOCK:
            entry = _GEOIP_READERS.get(key)
            if entry is not None:
                entry.inflight += 1
                return _GeoIpReaderLease(entry)
            try:
                try:
                    reader = database.Reader(
                        path, mode=database.MODE_MMAP_EXT
                    )
                except (TypeError, AttributeError):
                    # Older/test readers accept only the path.
                    reader = database.Reader(path)
            except Exception as exc:
                error = exc
            if error is None:
                entry = _GeoIpReaderEntry(reader=reader, path=path, inflight=1)
                _GEOIP_READERS[key] = entry
                close_now.extend(
                    _retire_geoip_entries_locked(path, keep_key=key)
                )
                close_now.extend(_enforce_geoip_cache_bound_locked())
            else:
                # The configured path now resolves to an unreadable database.
                # Retire the old identity; active leases keep it alive until
                # their queries finish, but no new query may reuse stale data.
                close_now.extend(_retire_geoip_entries_locked(path))
        for stale_reader in close_now:
            _close_geoip_reader(stale_reader)
        if error is not None:
            raise GeoIpUnavailableError(
                "geoip_lookup_failed",
                f"GeoIP lookup failed: {type(error).__name__}",
            ) from None
        assert entry is not None
        return _GeoIpReaderLease(entry)

    def country_code(self, ip: str) -> str | None:
        with self._acquire_reader() as reader:
            try:
                response = reader.city(ip)
                code = response.country.iso_code
            except Exception as exc:
                raise GeoIpUnavailableError(
                    "geoip_lookup_failed",
                    f"GeoIP lookup failed: {type(exc).__name__}",
                ) from None
        return code.upper() if code else None

    def location(self, ip: str) -> GeoLocation:
        """Full country/city lookup reading ``country.names`` and
        ``city.names`` (t074 / p106): the old lookup discarded both."""
        with self._acquire_reader() as reader:
            try:
                response = reader.city(ip)
                code = response.country.iso_code
                name = response.country.name
                city = response.city.name
            except Exception as exc:
                raise GeoIpUnavailableError(
                    "geoip_lookup_failed",
                    f"GeoIP lookup failed: {type(exc).__name__}",
                ) from None
        return GeoLocation(
            country_code=code.upper() if code else None,
            country_name=name if name else None,
            city=city if city else None,
        )


def fetch_egress_ip(
    proxy_url: str | None,
    echo_urls: tuple[str, ...] | list[str] = ECHO_URLS,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Discover the egress IP by asking echo services through ``proxy_url``.

    ``proxy_url`` is the full endpoint URL (with credentials); ``None``
    fetches directly (only used by tests / the API-egress control).  The
    first echo service returning a parseable IP wins.
    """
    last_error: EgressProbeError | None = None
    try:
        # trust_env=False: only the explicitly passed proxy may be used.
        # An ambient HTTP(S)_PROXY would silently change the egress path
        # (and leak the probe through an unrelated proxy).
        with httpx.Client(
            proxy=proxy_url or None,
            timeout=timeout,
            transport=transport,
            trust_env=False,
        ) as client:
            for url in echo_urls:
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                    candidate = resp.text.strip()
                    ipaddress.ip_address(candidate)
                    return candidate
                except httpx.UnsupportedProtocol:
                    raise EgressProbeError(
                        "echo_proxy_unsupported",
                        "proxy scheme is not supported by the echo client",
                    ) from None
                except (ValueError, httpx.HTTPError) as exc:
                    if isinstance(exc, ValueError):
                        last_error = EgressProbeError(
                            "invalid_echo_response",
                            "echo service did not return an IP address",
                        )
                    else:
                        last_error = EgressProbeError(
                            "echo_unreachable",
                            f"echo service unreachable: {type(exc).__name__}",
                        )
                    continue
    except EgressProbeError:
        raise
    if last_error is not None:
        raise last_error
    raise EgressProbeError("echo_unreachable", "no echo service responded")


def probe_egress(
    proxy_url: str | None,
    echo_urls: tuple[str, ...] | list[str] = ECHO_URLS,
    geoip: GeoIpLookup | None = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, str | None]:
    """Probe one proxy: egress IP through it, then local country.

    ``proxy_url`` is the endpoint's full URL (with credentials), as
    produced by ``ProxyEndpoint.proxy_url()``; ``None`` probes the
    caller's own egress (tests / API-egress control only). Returns
    ``(egress_ip, country_code)``. Raises :class:`EgressProbeError`
    (``geoip_db_missing`` etc.) when the country cannot be determined —
    callers record a failed observation, never a guessed country.
    """
    egress_ip = fetch_egress_ip(
        proxy_url, echo_urls, timeout=timeout, transport=transport
    )
    lookup = geoip if geoip is not None else GeoIpLookup()
    try:
        country = lookup.country_code(egress_ip)
    except GeoIpUnavailableError as exc:
        raise EgressProbeError(exc.code, str(exc)) from None
    if not country:
        raise EgressProbeError(
            "geoip_lookup_failed", "GeoIP database has no country for the egress IP"
        )
    return egress_ip, country


@dataclass(frozen=True)
class GeoLocation:
    """Country/city resolved from the local GeoLite2 database."""

    country_code: str | None
    country_name: str | None
    city: str | None


@dataclass(frozen=True)
class EgressProbeDetail:
    """Full observation from one probe (t074).

    ``latency_ms`` is only the real network round-trip of the probe HTTP
    request through the proxy — never container/network/policy setup or
    teardown. ``source`` records whether the city came from the local
    database or an allowlisted online service.
    """

    egress_ip: str
    country_code: str | None
    country_name: str | None
    city: str | None
    latency_ms: int
    source: str


def _geo_service_location(
    client: httpx.Client, url: str
) -> tuple[str | None, str | None] | None:
    """Optional online city/name supplement; never a hard dependency."""
    try:
        resp = client.get(url, follow_redirects=True)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("ip"), str) and not isinstance(
        data.get("ipAddress"), str
    ):
        return None
    city = data.get("cityName") or data.get("city")
    name = data.get("countryName") or data.get("country")
    if not isinstance(city, str) or not city:
        return None
    return (
        name if isinstance(name, str) else None,
        city,
    )


def fetch_egress_ip_timed(
    proxy_url: str | None,
    echo_urls: tuple[str, ...] | list[str] = ECHO_URLS,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, int]:
    """IP echo plus the real network RTT in milliseconds (t074).

    ``time.monotonic()`` wraps only the probe HTTP exchange through the
    proxy; container/network/policy lifecycle is never included.
    """
    started = time.monotonic()
    egress_ip = fetch_egress_ip(
        proxy_url, echo_urls, timeout=timeout, transport=transport
    )
    latency_ms = max(1, round((time.monotonic() - started) * 1000))
    return egress_ip, latency_ms


def probe_egress_detail(
    proxy_url: str | None,
    echo_urls: tuple[str, ...] | list[str] = ECHO_URLS,
    geoip: GeoIpLookup | None = None,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
    geo_service_urls: tuple[str, ...] | list[str] = GEO_SERVICE_URLS,
) -> EgressProbeDetail:
    """Full probe: timed IP echo + local mmdb country/city, with an
    optional online city supplement (d048: online services are unreliable
    and rate-limited, so the local database is always the primary source).
    """
    egress_ip, latency_ms = fetch_egress_ip_timed(
        proxy_url, echo_urls, timeout=timeout, transport=transport
    )
    lookup = geoip if geoip is not None else GeoIpLookup()
    try:
        location = lookup.location(egress_ip)
    except GeoIpUnavailableError as exc:
        raise EgressProbeError(exc.code, str(exc)) from None
    if not location.country_code:
        raise EgressProbeError(
            "geoip_lookup_failed", "GeoIP database has no country for the egress IP"
        )
    country_name = location.country_name
    city = location.city
    source = "local_geoip"
    if not city and geo_service_urls and transport is None:
        # A separate short-lived client: never reuse the echo connection
        # pool across a different service (d049). Online services are
        # best-effort; any failure falls back to the local result.
        try:
            with httpx.Client(
                proxy=proxy_url or None,
                timeout=timeout,
                trust_env=False,
            ) as client:
                for url in geo_service_urls:
                    online = _geo_service_location(client, url)
                    if online is not None:
                        country_name = online[0] or country_name
                        city = online[1]
                        source = "geo_service"
                        break
        except httpx.HTTPError:
            pass
    return EgressProbeDetail(
        egress_ip=egress_ip,
        country_code=location.country_code,
        country_name=country_name,
        city=city,
        latency_ms=latency_ms,
        source=source,
    )
