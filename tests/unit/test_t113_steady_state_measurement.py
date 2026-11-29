"""t113 AC-010/011: fixed-window, three-sample median measurement tool."""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

import pytest

from scripts import measure_steady_state as mss


def test_t113_measure_computes_three_sample_median_across_window(monkeypatch):
    sleeps: list[int | float] = []
    tick = [0.0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        tick[0] += float(seconds)

    # Pairs of before/after readings across 3 windows of 30s.
    readings = iter(
        [
            {"memory_bytes": 100 * 1024 * 1024, "peak_bytes": 120 * 1024 * 1024, "tree_rss_kib": 90 * 1024, "cpu_usec": 1_000_000},
            {"memory_bytes": 300 * 1024 * 1024, "peak_bytes": 320 * 1024 * 1024, "tree_rss_kib": 280 * 1024, "cpu_usec": 4_000_000},
            {"memory_bytes": 120 * 1024 * 1024, "peak_bytes": 150 * 1024 * 1024, "tree_rss_kib": 100 * 1024, "cpu_usec": 4_000_000},
            {"memory_bytes": 150 * 1024 * 1024, "peak_bytes": 160 * 1024 * 1024, "tree_rss_kib": 140 * 1024, "cpu_usec": 7_000_000},
            {"memory_bytes": 200 * 1024 * 1024, "peak_bytes": 210 * 1024 * 1024, "tree_rss_kib": 190 * 1024, "cpu_usec": 7_000_000},
            {"memory_bytes": 200 * 1024 * 1024, "peak_bytes": 240 * 1024 * 1024, "tree_rss_kib": 210 * 1024, "cpu_usec": 13_000_000},
        ]
    )

    monkeypatch.setattr(mss, "read_container_metrics", lambda _name: next(readings))
    monkeypatch.setattr(mss.time, "sleep", fake_sleep)
    monkeypatch.setattr(mss.time, "monotonic", lambda: tick[0])

    report = mss.measure(
        ["cbrowser-api"],
        window=30,
        samples=3,
        label="idle_test",
        max_rss_mib=250.0,
        max_cpu_pct=15.0,
    )
    assert sleeps == [30, 30, 30]
    assert report["sample_count"] == 3
    assert report["window_seconds"] == 30
    assert report["observed_scope"] == "docker_cgroup_and_process_tree"
    assert report["threshold_passed"] is True
    assert report["violations"] == []

    stats = report["per_container"]["cbrowser-api"]
    # Sample 1: 300 MiB, Sample 2: 150 MiB, Sample 3: max(200, 210) = 210 MiB -> median 210 MiB
    expected_kib = [300 * 1024, 150 * 1024, 210 * 1024]
    assert stats["memory_kib_samples"] == expected_kib
    assert stats["median_kib"] == int(statistics.median(expected_kib))
    assert stats["median_mib"] == 210.0
    # Sample 1: 3s/30s = 10%, Sample 2: 3s/30s = 10%, Sample 3: 6s/30s = 20% -> median 10.0%
    assert stats["cpu_pct_samples"] == [10.0, 10.0, 20.0]
    assert stats["median_cpu_pct"] == 10.0


def test_t113_measure_main_fails_closed_when_threshold_exceeded(monkeypatch, capsys):
    tick = [0.0]

    def fake_sleep(seconds: float) -> None:
        tick[0] += float(seconds)

    readings = iter(
        [
            {"memory_bytes": 600 * 1024 * 1024, "peak_bytes": 620 * 1024 * 1024, "tree_rss_kib": 600 * 1024, "cpu_usec": 0},
            {"memory_bytes": 600 * 1024 * 1024, "peak_bytes": 620 * 1024 * 1024, "tree_rss_kib": 600 * 1024, "cpu_usec": 2_000_000},
            {"memory_bytes": 700 * 1024 * 1024, "peak_bytes": 710 * 1024 * 1024, "tree_rss_kib": 700 * 1024, "cpu_usec": 2_000_000},
            {"memory_bytes": 700 * 1024 * 1024, "peak_bytes": 710 * 1024 * 1024, "tree_rss_kib": 700 * 1024, "cpu_usec": 4_000_000},
            {"memory_bytes": 650 * 1024 * 1024, "peak_bytes": 660 * 1024 * 1024, "tree_rss_kib": 650 * 1024, "cpu_usec": 4_000_000},
            {"memory_bytes": 650 * 1024 * 1024, "peak_bytes": 660 * 1024 * 1024, "tree_rss_kib": 650 * 1024, "cpu_usec": 6_000_000},
        ]
    )
    monkeypatch.setattr(mss, "read_container_metrics", lambda _name: next(readings))
    monkeypatch.setattr(mss.time, "sleep", fake_sleep)
    monkeypatch.setattr(mss.time, "monotonic", lambda: tick[0])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "measure_steady_state.py",
            "--window",
            "10",
            "--samples",
            "3",
            "--container",
            "cbrowser-browser-1",
            "--max-rss-mib",
            "512",
        ],
    )
    rc = mss.main()
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["threshold_passed"] is False
    assert any("exceeds 512.0 MiB" in v for v in out["violations"])


def test_t113_f018_measure_steady_state_max_peak_mib_fails_closed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """t113 AC-010/011 f018: --max-peak-mib gates median_peak_kib (memory.peak) fail-closed."""
    import scripts.measure_steady_state as mss

    tick = [0.0]

    def fake_sleep(dt: float) -> None:
        tick[0] += dt

    readings = iter(
        [
            {"memory_bytes": 400 * 1024 * 1024, "peak_bytes": 620 * 1024 * 1024, "tree_rss_kib": 400 * 1024, "cpu_usec": 0},
            {"memory_bytes": 400 * 1024 * 1024, "peak_bytes": 620 * 1024 * 1024, "tree_rss_kib": 400 * 1024, "cpu_usec": 1_000_000},
            {"memory_bytes": 410 * 1024 * 1024, "peak_bytes": 710 * 1024 * 1024, "tree_rss_kib": 410 * 1024, "cpu_usec": 1_000_000},
            {"memory_bytes": 410 * 1024 * 1024, "peak_bytes": 710 * 1024 * 1024, "tree_rss_kib": 410 * 1024, "cpu_usec": 2_000_000},
            {"memory_bytes": 405 * 1024 * 1024, "peak_bytes": 660 * 1024 * 1024, "tree_rss_kib": 405 * 1024, "cpu_usec": 2_000_000},
            {"memory_bytes": 405 * 1024 * 1024, "peak_bytes": 660 * 1024 * 1024, "tree_rss_kib": 405 * 1024, "cpu_usec": 3_000_000},
        ]
    )
    monkeypatch.setattr(mss, "read_container_metrics", lambda _name: next(readings))
    monkeypatch.setattr(mss.time, "sleep", fake_sleep)
    monkeypatch.setattr(mss.time, "monotonic", lambda: tick[0])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "measure_steady_state.py",
            "--window",
            "10",
            "--samples",
            "3",
            "--container",
            "cbrowser-api-1",
            "--max-rss-mib",
            "512",
            "--max-peak-mib",
            "600",
        ],
    )
    rc = mss.main()
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["threshold_passed"] is False
    assert out["per_container"]["cbrowser-api-1"]["median_peak_kib"] == 660 * 1024
    assert any("peak" in v and "600.0 MiB" in v for v in out["violations"])
