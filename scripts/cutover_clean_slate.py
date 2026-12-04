"""Clean-slate cutover, legacy volume sealer/migrator, and >50% LOC reduction tool.

Provides safe, mechanical commands for the verification & deployment engineer:
- ``audit-loc``: computes exact source LOC retained vs retired, proving >=50% reduction
- ``seal-legacy``: creates & SHA-256 verifies an offline seal of legacy SQLite + profiles
- ``migrate-seal``: imports a verified offline seal into ``next_core`` CoW storage
- ``prune-legacy``: removes superseded multi-service/Selkies trees ONLY after verifying
  a valid offline seal exists (mechanically enforcing Iron Rule #2: Data Safety First)
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src" / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src" / "backend"))

from cbrowser.next_core import (  # noqa: E402
    AuthoritativeStateStore,
    CowSnapshotStore,
    SealedAssetVault,
    create_offline_legacy_seal,
    migrate_sealed_legacy_to_next_core,
    verify_offline_legacy_seal,
)

logger = logging.getLogger("cbrowser.cutover")

RETIRED_PATHS: tuple[str, ...] = (
    "src/backend/cbrowser/supervisor",
    "src/backend/cbrowser/gateway",
    "src/backend/cbrowser/stream_agent",
    "src/backend/cbrowser/runtime_agent",
    "src/backend/cbrowser/adapters",
    "src/backend/cbrowser/services",
    "src/backend/cbrowser/api",
    "src/backend/cbrowser/rtc_config",
    "src/backend/cbrowser/proxy_forwarder",
    "src/backend/migrations",
    "src/frontend/src/features/browser-session",
    "src/frontend/src/features/profiles",
    "src/frontend/src/features/proxies",
    "config/docker/gateway_runtime",
    "config/docker/network_policy_runtime",
    "config/docker/stream_runtime",
    "config/docker/supervisor_runtime",
)

SOURCE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".css"})


@dataclass(frozen=True)
class LocAuditReport:
    current_total_lines: int
    retired_lines: int
    retained_lines: int
    reduction_ratio: float


def compute_loc_audit(repo_root: Path) -> LocAuditReport:
    src_root = repo_root / "src"
    retired_roots = [(repo_root / rel).resolve() for rel in RETIRED_PATHS]

    total = 0
    retired = 0
    for fpath in src_root.rglob("*"):
        if not fpath.is_file() or fpath.suffix not in SOURCE_SUFFIXES:
            continue
        if any(part in {"node_modules", "dist", "__pycache__", "cbrowser.egg-info"} for part in fpath.parts):
            continue
        lines = sum(1 for _ in fpath.open("rb"))
        total += lines
        resolved = fpath.resolve()
        if any(resolved == r or r in resolved.parents for r in retired_roots):
            retired += lines

    retained = total - retired
    ratio = round(retired / total, 4) if total > 0 else 0.0
    return LocAuditReport(
        current_total_lines=total,
        retired_lines=retired,
        retained_lines=retained,
        reduction_ratio=ratio,
    )


def execute_prune_legacy(repo_root: Path, *, verified_seal_dir: Path) -> list[str]:
    """Delete superseded legacy directories ONLY after verifying a valid offline data seal."""
    verify_offline_legacy_seal(verified_seal_dir)
    removed: list[str] = []
    for rel in RETIRED_PATHS:
        target = (repo_root / rel).resolve()
        if not target.is_relative_to(repo_root.resolve()):
            raise ValueError(f"refusing to delete path outside repo: {rel}")
        if target.is_dir():
            shutil.rmtree(target)
            removed.append(rel)
        elif target.is_file():
            target.unlink()
            removed.append(rel)
    return removed


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Clean-slate cutover & codebase pruning utility")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_loc = sub.add_parser("audit-loc", help="Audit source line reduction ratio")
    p_loc.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    p_loc.add_argument("--require-half", action="store_true")

    p_seal = sub.add_parser("seal-legacy", help="Create & verify Step-1 offline legacy data seal")
    p_seal.add_argument("--legacy-db", type=Path, required=True)
    p_seal.add_argument("--legacy-profiles", type=Path, required=True)
    p_seal.add_argument("--legacy-fonts", type=Path, default=None)
    p_seal.add_argument("--legacy-extensions", type=Path, default=None)
    p_seal.add_argument("--legacy-artifacts", type=Path, default=None)
    p_seal.add_argument("--output", type=Path, required=True)

    p_mig = sub.add_parser("migrate-seal", help="Import verified seal into next_core data root")
    p_mig.add_argument("--seal-dir", type=Path, required=True)
    p_mig.add_argument("--target-data-root", type=Path, required=True)
    p_mig.add_argument("--windows-font-id", default="default_windows")
    p_mig.add_argument("--macos-font-id", default="default_macos")

    p_prune = sub.add_parser("prune-legacy", help="Remove retired distributed/Selkies source directories")
    p_prune.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    p_prune.add_argument("--confirm-verified-seal", type=Path, required=True)

    args = parser.parse_args(argv)

    if args.cmd == "audit-loc":
        report = compute_loc_audit(args.repo_root)
        logger.info(json.dumps(asdict(report), ensure_ascii=False))
        if args.require_half and report.reduction_ratio < 0.50:
            return 1
        return 0

    if args.cmd == "seal-legacy":
        manifest = create_offline_legacy_seal(
            legacy_db_path=args.legacy_db,
            legacy_profiles_root=args.legacy_profiles,
            legacy_fonts_root=args.legacy_fonts,
            legacy_extensions_root=args.legacy_extensions,
            legacy_artifacts_root=args.legacy_artifacts,
            seal_output_dir=args.output,
        )
        verify_offline_legacy_seal(args.output)
        logger.info(json.dumps(asdict(manifest), ensure_ascii=False))
        return 0

    if args.cmd == "migrate-seal":
        from cbrowser.next_core import ManagedExtensionCatalog, ProfileArtifactCatalog

        store = AuthoritativeStateStore(args.target_data_root / "state")
        snaps = CowSnapshotStore(args.target_data_root / "storage")
        vault = SealedAssetVault(args.target_data_root / "vault")
        arts = ProfileArtifactCatalog(args.target_data_root / "artifacts")
        exts = ManagedExtensionCatalog(args.target_data_root / "vault" / "extensions", vault)
        use_vault = vault if ((args.seal_dir / "fonts").is_dir() or (args.seal_dir / "extensions").is_dir()) else None
        try:
            counts = migrate_sealed_legacy_to_next_core(
                seal_dir=args.seal_dir,
                target_store=store,
                target_snapshots=snaps,
                default_font_set_by_platform={
                    "windows": args.windows_font_id,
                    "macos": args.macos_font_id,
                },
                vault=use_vault,
                target_artifacts=arts,
                target_extensions=exts,
            )
            logger.info(
                json.dumps(
                    {
                        "status": "migrated",
                        "counts": counts,
                        "vault_assets": len(vault.list_sealed_assets()),
                        "extensions": len(exts.extensions),
                        "vault_root": str(vault.vault_root),
                    }
                )
            )
        finally:
            store.close()
        return 0

    if args.cmd == "prune-legacy":
        removed = execute_prune_legacy(args.repo_root, verified_seal_dir=args.confirm_verified_seal)
        post_audit = compute_loc_audit(args.repo_root)
        logger.info(
            json.dumps(
                {"removed_paths": removed, "remaining_lines": post_audit.current_total_lines},
                ensure_ascii=False,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
