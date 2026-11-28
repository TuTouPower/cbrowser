#!/usr/bin/env python3
"""t113 AC-010/011: fixed-window CPU/memory sampling with 3-sample median.

Usage:
    python scripts/measure_steady_state.py --window 30 --samples 3 --label idle \
        --container cbrowser-api --max-rss-mib 1024 --max-cpu-pct 50

Reads container-level memory (cgroup v2/v1 with process-tree RSS sum fallback)
and container CPU utilization over each sample window, computes medians across at
least ``samples`` runs, evaluates configured thresholds, and fails closed if any
threshold is exceeded.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from typing import Any

_CONTAINER_METRIC_PROBE = """
import os, pathlib

mem_bytes = None
for p in ("/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
    path = pathlib.Path(p)
    if path.is_file():
        raw = path.read_text().strip()
        if raw.isdigit():
            mem_bytes = int(raw)
            break

peak_bytes = None
for p in ("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"):
    path = pathlib.Path(p)
    if path.is_file():
        raw = path.read_text().strip()
        if raw.isdigit():
            peak_bytes = int(raw)
            break

rss_kib = 0
for entry in pathlib.Path("/proc").iterdir():
    if not entry.name.isdigit():
        continue
    status = entry / "status"
    try:
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    rss_kib += int(parts[1])
                break
    except OSError:
        continue

cpu_us = None
cpu_stat = pathlib.Path("/sys/fs/cgroup/cpu.stat")
if cpu_stat.is_file():
    for line in cpu_stat.read_text().splitlines():
        if line.startswith("usage_usec "):
            cpu_us = int(line.split()[1])
            break
if cpu_us is None:
    cpuacct = pathlib.Path("/sys/fs/cgroup/cpuacct/cpuacct.usage")
    if cpuacct.is_file():
        raw = cpuacct.read_text().strip()
        if raw.isdigit():
            cpu_us = int(raw) // 1000

print(f"{mem_bytes if mem_bytes is not None else -1} {peak_bytes if peak_bytes is not None else -1} {rss_kib} {cpu_us if cpu_us is not None else -1}")
""".strip()


def read_container_metrics(container: str) -> dict[str, int | None] | None:
    """Read container-level cgroup memory, peak memory, total process-tree RSS, and CPU usage."""
    try:
        out = subprocess.run(
            ["docker", "exec", container, "python3", "-c", _CONTAINER_METRIC_PROBE],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if out.returncode != 0:
            return None
        parts = out.stdout.strip().split()
        if len(parts) != 4:
            return None
        mem_b, peak_b, rss_kib, cpu_us = (int(p) for p in parts)
        return {
            "memory_bytes": mem_b if mem_b >= 0 else None,
            "peak_bytes": peak_b if peak_b >= 0 else None,
            "tree_rss_kib": rss_kib,
            "cpu_usec": cpu_us if cpu_us >= 0 else None,
        }
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _effective_kib(metric: dict[str, int | None]) -> int:
    mem_bytes = metric.get("memory_bytes")
    tree_kib = int(metric.get("tree_rss_kib") or 0)
    if isinstance(mem_bytes, int) and mem_bytes > 0:
        return max(mem_bytes // 1024, tree_kib)
    return tree_kib


def measure(
    containers: list[str],
    window: int,
    samples: int,
    label: str,
    *,
    max_rss_mib: float | None = None,
    max_peak_mib: float | None = None,
    max_cpu_pct: float | None = None,
) -> dict[str, Any]:
    """Measure container memory & CPU across ``samples`` fixed windows and check medians."""
    mem_samples: dict[str, list[int]] = {c: [] for c in containers}
    peak_samples: dict[str, list[int]] = {c: [] for c in containers}
    cpu_pct_samples: dict[str, list[float]] = {c: [] for c in containers}
    started = datetime.now(timezone.utc).isoformat()
    for _ in range(samples):
        before: dict[str, tuple[dict[str, int | None] | None, float]] = {}
        for c in containers:
            before[c] = (read_container_metrics(c), time.monotonic())
        if window > 0:
            time.sleep(window)
        for c in containers:
            prev, t0 = before[c]
            curr = read_container_metrics(c) if window > 0 else prev
            t1 = time.monotonic()
            if curr is not None:
                mem_samples[c].append(_effective_kib(curr))
                if curr.get("peak_bytes") is not None:
                    peak_samples[c].append(int(curr["peak_bytes"]) // 1024)
            if (
                prev is not None
                and curr is not None
                and prev.get("cpu_usec") is not None
                and curr.get("cpu_usec") is not None
                and t1 > t0
            ):
                delta_us = max(0, int(curr["cpu_usec"]) - int(prev["cpu_usec"]))
                elapsed_us = (t1 - t0) * 1_000_000.0
                cpu_pct_samples[c].append(round(100.0 * delta_us / elapsed_us, 2))

    per_container: dict[str, dict[str, Any]] = {}
    violations: list[str] = []
    for c in containers:
        kib_vals = mem_samples[c]
        peak_vals = peak_samples[c]
        cpu_vals = cpu_pct_samples[c]
        median_kib = int(statistics.median(kib_vals)) if kib_vals else None
        median_peak_kib = int(statistics.median(peak_vals)) if peak_vals else None
        median_cpu = float(statistics.median(cpu_vals)) if cpu_vals else None
        if max_rss_mib is not None and (median_kib is None or median_kib / 1024.0 > max_rss_mib):
            violations.append(
                f"{c}: median memory {None if median_kib is None else round(median_kib / 1024.0, 2)} MiB exceeds {max_rss_mib} MiB"
            )
        if max_peak_mib is not None and (
            median_peak_kib is None or median_peak_kib / 1024.0 > max_peak_mib
        ):
            violations.append(
                f"{c}: median peak memory {None if median_peak_kib is None else round(median_peak_kib / 1024.0, 2)} MiB exceeds {max_peak_mib} MiB"
            )
        if max_cpu_pct is not None and (median_cpu is None or median_cpu > max_cpu_pct):
            violations.append(
                f"{c}: median CPU {median_cpu}% exceeds {max_cpu_pct}%"
            )
        per_container[c] = {
            "memory_kib_samples": kib_vals,
            "median_kib": median_kib,
            "median_mib": round(median_kib / 1024.0, 2) if median_kib is not None else None,
            "peak_kib_samples": peak_vals,
            "median_peak_kib": median_peak_kib,
            "cpu_pct_samples": cpu_vals,
            "median_cpu_pct": median_cpu,
        }

    return {
        "label": label,
        "started_at": started,
        "window_seconds": window,
        "sample_count": samples,
        "observed_scope": "docker_cgroup_and_process_tree",
        "thresholds": {
            "max_rss_mib": max_rss_mib,
            "max_peak_mib": max_peak_mib,
            "max_cpu_pct": max_cpu_pct,
        },
        "threshold_passed": len(violations) == 0,
        "violations": violations,
        "per_container": per_container,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--window", type=int, default=30)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--label", default="idle")
    parser.add_argument("--max-rss-mib", type=float, default=None)
    parser.add_argument("--max-peak-mib", type=float, default=None)
    parser.add_argument("--max-cpu-pct", type=float, default=None)
    parser.add_argument(
        "--container",
        action="append",
        default=[],
        help="container name (repeatable); default: cbrowser-api",
    )
    args = parser.parse_args()
    containers = args.container or ["cbrowser-api"]
    result = measure(
        containers,
        args.window,
        args.samples,
        args.label,
        max_rss_mib=args.max_rss_mib,
        max_peak_mib=args.max_peak_mib,
        max_cpu_pct=args.max_cpu_pct,
    )
    print(json.dumps(result, indent=2))
    return 0 if result["threshold_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
