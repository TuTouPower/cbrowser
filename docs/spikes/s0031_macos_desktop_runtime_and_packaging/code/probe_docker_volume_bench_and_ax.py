#!/usr/bin/env python3
"""Spike s0031 probe 3: Docker named volume export benchmark + AX tree check + bundle sizing."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any


def _bench_docker_volumes(bench_dir: Path) -> dict[str, Any]:
    volumes = [
        ("state", "cbrowser-core-state"),
        ("auth", "cbrowser-core-auth"),
        ("storage", "cbrowser-core-storage"),
        ("vault", "cbrowser-core-vault"),
        ("artifacts", "cbrowser-core-artifacts"),
    ]
    inspect_script = r'''
import json, os, pathlib, stat
roots = ["state", "auth", "storage", "vault", "artifacts"]
out = {}
for r in roots:
    base = pathlib.Path("/mnt") / r
    files = 0
    dirs = 0
    symlinks = []
    hardlinked = []
    total_bytes = 0
    seen_inodes = {}
    for root, dnames, fnames in os.walk(base, followlinks=False):
        dirs += len(dnames) + 1
        for name in dnames + fnames:
            p = os.path.join(root, name)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                symlinks.append({"path": os.path.relpath(p, base), "target": os.readlink(p)})
            elif stat.S_ISREG(st.st_mode):
                files += 1
                total_bytes += st.st_size
                if st.st_nlink > 1:
                    hardlinked.append((st.st_ino, st.st_nlink, os.path.relpath(p, base)))
    out[r] = {
        "files": files,
        "dirs": dirs,
        "bytes": total_bytes,
        "symlinks": symlinks[:10],
        "symlink_count": len(symlinks),
        "hardlinked_count": len(hardlinked),
    }
print(json.dumps(out))
'''
    mounts = []
    for sub, vol in volumes:
        mounts.extend(["-v", f"{vol}:/mnt/{sub}:ro"])
    res = subprocess.run(
        ["docker", "run", "--rm", "--entrypoint", "python3", *mounts, "cbrowser-core:2.0.0", "-c", inspect_script],
        check=True,
        capture_output=True,
        text=True,
    )
    stats = json.loads(res.stdout)

    # Benchmark streaming tar export from Docker volumes -> APFS staging directory
    if bench_dir.exists():
        shutil.rmtree(bench_dir)
    bench_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    tar_proc = subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "tar",
            *mounts,
            "cbrowser-core:2.0.0",
            "-cf",
            "-",
            "-C",
            "/mnt",
            "state",
            "auth",
            "storage",
            "vault",
            "artifacts",
        ],
        stdout=subprocess.PIPE,
    )
    assert tar_proc.stdout is not None
    extract_proc = subprocess.run(
        ["tar", "-xf", "-", "-C", str(bench_dir)],
        stdin=tar_proc.stdout,
        check=True,
        capture_output=True,
    )
    tar_proc.stdout.close()
    rc = tar_proc.wait()
    if rc != 0:
        raise RuntimeError(f"docker tar failed rc={rc}")
    export_ms = round((time.monotonic() - t0) * 1000, 1)

    # Verify APFS hardlink vs clonefile behavior
    probe_src = bench_dir / "_apfs_src.bin"
    probe_src.write_bytes(b"abc" * 1024)
    probe_hl = bench_dir / "_apfs_hl.bin"
    os.link(probe_src, probe_hl)
    hl_same_inode = probe_src.stat().st_ino == probe_hl.stat().st_ino
    probe_cp = bench_dir / "_apfs_clone.bin"
    cp_clone_rc = subprocess.run(["/bin/cp", "-c", str(probe_src), str(probe_cp)], capture_output=True).returncode

    shutil.rmtree(bench_dir)
    return {
        "volume_stats": stats,
        "streaming_tar_export_ms": export_ms,
        "apfs_hardlink_same_inode": hl_same_inode,
        "apfs_cp_clone_rc": cp_clone_rc,
    }


def _check_ax_tree_and_toolchain(cache_dir: Path, work: Path) -> dict[str, Any]:
    work.mkdir(parents=True, exist_ok=True)
    swift_ax = work / "ax_probe.swift"
    swift_ax.write_text(
        r'''
import ApplicationServices
import Foundation

let pid = Int32(CommandLine.arguments[1])!
let appEl = AXUIElementCreateApplication(pid)

func roleOf(_ el: AXUIElement) -> String {
    var v: CFTypeRef?
    if AXUIElementCopyAttributeValue(el, kAXRoleAttribute as CFString, &v) == .success, let s = v as? String {
        return s
    }
    return ""
}

func titleOf(_ el: AXUIElement) -> String {
    var v: CFTypeRef?
    if AXUIElementCopyAttributeValue(el, kAXTitleAttribute as CFString, &v) == .success, let s = v as? String {
        return s
    }
    if AXUIElementCopyAttributeValue(el, kAXValueAttribute as CFString, &v) == .success, let s = v as? String {
        return s
    }
    return ""
}

var nodeCount = 0
var webAreas = 0
var sampleTexts: [String] = []

func walk(_ el: AXUIElement, depth: Int) {
    if depth > 12 || nodeCount > 300 { return }
    nodeCount += 1
    let r = roleOf(el)
    if r == "AXWebArea" { webAreas += 1 }
    let t = titleOf(el)
    if !t.isEmpty && sampleTexts.count < 8 {
        sampleTexts.append("\(r):\(t.prefix(60))")
    }
    var ch: CFTypeRef?
    if AXUIElementCopyAttributeValue(el, kAXChildrenAttribute as CFString, &ch) == .success,
       let arr = ch as? [AXUIElement] {
        for c in arr.prefix(20) {
            walk(c, depth: depth + 1)
        }
    }
}

walk(appEl, depth: 0)
let out: [String: Any] = ["trusted": AXIsProcessTrusted(), "nodes": nodeCount, "web_areas": webAreas, "samples": sampleTexts]
let data = try! JSONSerialization.data(withJSONObject: out)
print(String(data: data, encoding: .utf8)!)
''',
        encoding="utf-8",
    )
    ax_bin = work / "ax_probe"
    subprocess.run(["/usr/bin/swiftc", str(swift_ax), "-o", str(ax_bin)], check=True)

    chromium_bin = cache_dir / "chromium-145.0.7632.109.2" / "Chromium.app" / "Contents" / "MacOS" / "Chromium"

    def run_ax_on_browser(extra: list[str], tag: str) -> dict[str, Any]:
        udd = work / f"udd_ax_{tag}"
        if udd.exists():
            shutil.rmtree(udd)
        proc = subprocess.Popen(
            [
                str(chromium_bin),
                f"--user-data-dir={udd}",
                "--no-first-run",
                "--no-default-browser-check",
                *extra,
                "data:text/html,<title>AXProbe</title><button>ClickMeAX</button>",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            time.sleep(2.5)
            res = subprocess.run([str(ax_bin), str(proc.pid)], capture_output=True, text=True, check=True)
            return json.loads(res.stdout.strip())
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)

    ax_default = run_ax_on_browser([], "default")
    ax_forced = run_ax_on_browser(["--force-renderer-accessibility"], "forced")

    # Size inventory for desktop packaging
    fe_dist = Path("src/frontend/dist")
    fe_dist_bytes = sum(p.stat().st_size for p in fe_dist.rglob("*") if p.is_file()) if fe_dist.exists() else 0
    chromium_app_dir = cache_dir / "chromium-145.0.7632.109.2" / "Chromium.app"
    chromium_bytes = sum(p.stat().st_size for p in chromium_app_dir.rglob("*") if p.is_file() and not p.is_symlink())
    gate_venv = Path(".scratch/gate_venv")
    venv_bytes = sum(p.stat().st_size for p in gate_venv.rglob("*") if p.is_file() and not p.is_symlink()) if gate_venv.exists() else 0

    return {
        "ax_chromium_default": ax_default,
        "ax_chromium_force_renderer_accessibility": ax_forced,
        "sizes_mib": {
            "frontend_dist": round(fe_dist_bytes / (1024 * 1024), 2),
            "chromium_145_app": round(chromium_bytes / (1024 * 1024), 2),
            "python_venv": round(venv_bytes / (1024 * 1024), 2),
        },
        "uv_path": shutil.which("uv"),
    }


def main() -> int:
    bench_dir = Path(".scratch/s0031/docker_export_bench")
    cache_dir = Path(".scratch/s0031/engine-cache").resolve()
    work = Path(".scratch/s0031/probe_ax").resolve()
    out = {
        "docker_bench": _bench_docker_volumes(bench_dir),
        "ax_and_packaging": _check_ax_tree_and_toolchain(cache_dir, work),
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
