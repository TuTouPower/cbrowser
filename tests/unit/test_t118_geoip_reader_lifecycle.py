"""t118 AC-001: GeoIP Reader identity, in-flight retirement and cache bounds."""

from __future__ import annotations

import os
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import cbrowser.shared.egress as egress
from cbrowser.shared.egress import GeoIpLookup, GeoIpUnavailableError


class _Country:
    def __init__(self, iso_code: str) -> None:
        self.iso_code = iso_code
        self.name = "Japan" if iso_code == "JP" else "United States"


class _City:
    def __init__(self, name: str) -> None:
        self.name = name


class _Response:
    def __init__(self, iso_code: str, city: str) -> None:
        self.country = _Country(iso_code)
        self.city = _City(city)


def _install_fake_geoip(monkeypatch, reader_cls) -> None:
    database_mod = types.ModuleType("geoip2.database")
    database_mod.Reader = reader_cls
    database_mod.MODE_MMAP_EXT = 2
    geoip2_mod = types.ModuleType("geoip2")
    geoip2_mod.database = database_mod
    monkeypatch.setitem(sys.modules, "geoip2", geoip2_mod)
    monkeypatch.setitem(sys.modules, "geoip2.database", database_mod)


def _replace_db(path: Path, contents: bytes) -> None:
    staged = path.with_name(f"{path.name}.new-{time.monotonic_ns()}")
    staged.write_bytes(contents)
    os.replace(staged, path)


def _wait_until(predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("condition was not reached before timeout")
        time.sleep(0.005)


@pytest.fixture
def geoip_cache():
    egress._reset_geoip_reader_cache()
    try:
        yield egress
    finally:
        egress._reset_geoip_reader_cache()


def test_t118_same_file_identity_reuses_one_reader(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    created: list[object] = []

    class FakeReader:
        def __init__(self, path):
            assert Path(path).is_file()
            self.closed = 0
            created.append(self)

        def city(self, ip):
            return _Response("JP", "Tokyo")

        def close(self):
            self.closed += 1

    _install_fake_geoip(monkeypatch, FakeReader)
    path = tmp_path / "GeoLite2-City.mmdb"
    path.write_bytes(b"v1")
    lookup = GeoIpLookup(path)

    assert lookup.country_code("203.0.113.7") == "JP"
    assert lookup.location("203.0.113.7").city == "Tokyo"

    assert len(created) == 1
    assert created[0].closed == 0
    assert len(geoip_cache._GEOIP_READERS) == 1


def test_t118_replaced_db_keeps_old_reader_until_inflight_query_finishes(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    created: list["BlockingReader"] = []

    class BlockingReader:
        def __init__(self, path):
            self.version = Path(path).read_text()
            self.closed = 0
            self.started = threading.Event()
            self.release_query = threading.Event()
            created.append(self)

        def city(self, ip):
            if self.version == "v1":
                self.started.set()
                assert self.release_query.wait(5)
                return _Response("JP", "Tokyo")
            return _Response("US", "New York")

        def close(self):
            self.closed += 1

    _install_fake_geoip(monkeypatch, BlockingReader)
    path = tmp_path / "GeoLite2-City.mmdb"
    path.write_bytes(b"v1")
    lookup = GeoIpLookup(path)

    results: list[object] = []
    errors: list[BaseException] = []

    def run_old_query() -> None:
        try:
            results.append(lookup.location("203.0.113.7"))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion
            errors.append(exc)

    thread = threading.Thread(target=run_old_query)
    thread.start()
    _wait_until(lambda: bool(created))
    assert created[0].started.wait(2)
    old_reader = created[0]

    _replace_db(path, b"v2")
    new_location = lookup.location("203.0.113.7")

    assert new_location.country_code == "US"
    assert len(created) == 2
    assert old_reader.closed == 0
    assert len(geoip_cache._GEOIP_READERS) == 1
    assert list(geoip_cache._GEOIP_READERS.values())[0].reader is created[1]

    old_reader.release_query.set()
    thread.join(5)
    assert not thread.is_alive()
    assert errors == []
    assert results[0].country_code == "JP"
    assert old_reader.closed == 1

    assert lookup.country_code("203.0.113.7") == "US"
    assert len(created) == 2


def test_t118_failed_open_retires_stale_reader_without_breaking_inflight_query(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    created: list["BlockingReader"] = []
    attempts: list[str] = []

    class BlockingReader:
        def __init__(self, path):
            version = Path(path).read_text()
            attempts.append(version)
            if version == "v2-bad":
                raise RuntimeError("corrupt mmdb")
            self.version = version
            self.closed = 0
            self.started = threading.Event()
            self.release_query = threading.Event()
            created.append(self)

        def city(self, ip):
            self.started.set()
            assert self.release_query.wait(5)
            return _Response("JP", "Tokyo")

        def close(self):
            self.closed += 1

    _install_fake_geoip(monkeypatch, BlockingReader)
    path = tmp_path / "GeoLite2-City.mmdb"
    path.write_bytes(b"v1")
    lookup = GeoIpLookup(path)

    results: list[object] = []
    errors: list[BaseException] = []

    def run_old_query() -> None:
        try:
            results.append(lookup.location("203.0.113.7"))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion
            errors.append(exc)

    thread = threading.Thread(target=run_old_query)
    thread.start()
    _wait_until(lambda: bool(created))
    assert created[0].started.wait(2)
    old_reader = created[0]

    _replace_db(path, b"v2-bad")
    with pytest.raises(GeoIpUnavailableError) as exc_info:
        lookup.country_code("203.0.113.7")
    assert exc_info.value.code == "geoip_lookup_failed"
    assert old_reader.closed == 0
    assert geoip_cache._GEOIP_READERS == {}

    old_reader.release_query.set()
    thread.join(5)
    assert not thread.is_alive()
    assert errors == []
    assert results[0].country_code == "JP"
    assert old_reader.closed == 1

    with pytest.raises(GeoIpUnavailableError):
        lookup.country_code("203.0.113.7")
    assert attempts == ["v1", "v2-bad", "v2-bad"]


def test_t118_concurrent_first_lookup_constructs_exactly_one_reader(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    constructions = 0
    construction_lock = threading.Lock()

    class SlowReader:
        def __init__(self, path):
            nonlocal constructions
            with construction_lock:
                constructions += 1
            time.sleep(0.05)

        def city(self, ip):
            return _Response("JP", "Tokyo")

        def close(self):
            pass

    _install_fake_geoip(monkeypatch, SlowReader)
    path = tmp_path / "GeoLite2-City.mmdb"
    path.write_bytes(b"v1")
    lookup = GeoIpLookup(path)

    workers = 8
    barrier = threading.Barrier(workers)
    results: list[str | None] = []
    errors: list[BaseException] = []

    def lookup_country() -> None:
        try:
            barrier.wait(5)
            results.append(lookup.country_code("203.0.113.7"))
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertion
            errors.append(exc)

    threads = [threading.Thread(target=lookup_country) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)

    assert errors == []
    assert results == ["JP"] * workers
    assert constructions == 1
    assert len(geoip_cache._GEOIP_READERS) == 1


def test_t118_repeated_db_replacement_closes_every_superseded_reader(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    created: list["VersionedReader"] = []

    class VersionedReader:
        def __init__(self, path):
            self.version = Path(path).read_text()
            self.closed = 0
            created.append(self)

        def city(self, ip):
            return _Response("US" if self.version != "v0" else "JP", "City")

        def close(self):
            self.closed += 1

    _install_fake_geoip(monkeypatch, VersionedReader)
    path = tmp_path / "GeoLite2-City.mmdb"
    path.write_bytes(b"v0")
    lookup = GeoIpLookup(path)

    for version in range(12):
        _replace_db(path, f"v{version}".encode())
        lookup.country_code("203.0.113.7")
        assert len(geoip_cache._GEOIP_READERS) == 1
        assert len(geoip_cache._GEOIP_READERS) <= geoip_cache._GEOIP_READER_CACHE_MAX
        assert sum(1 for reader in created if reader.closed == 0) == 1

    assert len(created) == 12
    assert sum(1 for reader in created if reader.closed == 1) == 11


def test_t118_cache_bounds_distinct_database_paths(
    monkeypatch, tmp_path, geoip_cache
) -> None:
    created: list["PathReader"] = []

    class PathReader:
        def __init__(self, path):
            self.closed = 0
            created.append(self)

        def city(self, ip):
            return _Response("JP", "Tokyo")

        def close(self):
            self.closed += 1

    _install_fake_geoip(monkeypatch, PathReader)
    for index in range(6):
        path = tmp_path / f"GeoLite2-City-{index}.mmdb"
        path.write_bytes(b"v1")
        assert GeoIpLookup(path).country_code("203.0.113.7") == "JP"

    assert len(geoip_cache._GEOIP_READERS) == geoip_cache._GEOIP_READER_CACHE_MAX
    assert len(created) == 6
    assert sum(1 for reader in created if reader.closed == 0) == (
        geoip_cache._GEOIP_READER_CACHE_MAX
    )
    assert sum(1 for reader in created if reader.closed == 1) == 2
