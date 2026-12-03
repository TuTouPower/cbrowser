"""cbrowser next_core: single-core clean-slate architecture foundation.

Implements the five first-principles subsystems defined in
``docs/guides/architecture_optimization_proposal.md``:
1. Authoritative in-memory state graph with append-only WAL & atomic checkpoints
2. Copy-on-write snapshot storage, seal-once asset vault & legacy SQLite importer
3. Unified persistent intent & batch engine with single-flight coalescing
4. Pre-warmed sandbox zygote coordinator, netns seal & active-load lifecycle guards
5. Shared-memory dirty-rect 3-state surface stream, structured Unicode input,
   exclusive focus token with auto key-release, and 3-tier clipboard gate
"""

from __future__ import annotations

from .identity_guard import (
    CloneMode,
    HardwareProfile,
    IdentityConsistencyReport,
    ProxyDiagnostic,
    ProxyFailureKind,
    align_identity_to_egress,
    check_identity_consistency,
    classify_proxy_failure,
    derive_hardware_profile,
)
from .intent_engine import (
    IntentAction,
    IntentEngine,
    IntentJob,
    IntentMember,
    IntentState,
    MemberState,
)
from .sandbox_zygote import (
    ActiveActivitySignals,
    EgressRuleSet,
    SandboxRuntimeSpec,
    ZygoteSandboxCoordinator,
)
from .state_store import (
    AuthoritativeStateStore,
    GroupRecord,
    ProfileRecord,
    ProxyObservation,
    ProxyRecord,
    RuntimeProjection,
    UserSettingsRecord,
    ViewDeltaEvent,
)
from .storage_cow import (
    CowSnapshotStore,
    InsufficientDiskHeadroomError,
    RestorePointManifest,
    SealedAssetRecord,
    SealedAssetVault,
    atomic_write_bytes,
    import_legacy_sqlite_db,
)
from .surface_stream import (
    ClipboardMode,
    DirtyRect,
    InputEventFrame,
    InputKind,
    PaneViewportTransform,
    StreamMode,
    SurfaceFramePacket,
    SurfaceSessionController,
    compute_pane_transform,
)

__all__ = [
    "ActiveActivitySignals",
    "AuthoritativeStateStore",
    "ClipboardMode",
    "CloneMode",
    "CowSnapshotStore",
    "DirtyRect",
    "EgressRuleSet",
    "GroupRecord",
    "HardwareProfile",
    "IdentityConsistencyReport",
    "InputEventFrame",
    "InputKind",
    "InsufficientDiskHeadroomError",
    "IntentAction",
    "IntentEngine",
    "IntentJob",
    "IntentMember",
    "IntentState",
    "MemberState",
    "PaneViewportTransform",
    "ProfileRecord",
    "ProxyDiagnostic",
    "ProxyFailureKind",
    "ProxyObservation",
    "ProxyRecord",
    "RestorePointManifest",
    "RuntimeProjection",
    "SandboxRuntimeSpec",
    "SealedAssetRecord",
    "SealedAssetVault",
    "StreamMode",
    "SurfaceFramePacket",
    "SurfaceSessionController",
    "UserSettingsRecord",
    "ViewDeltaEvent",
    "ZygoteSandboxCoordinator",
    "align_identity_to_egress",
    "atomic_write_bytes",
    "check_identity_consistency",
    "classify_proxy_failure",
    "compute_pane_transform",
    "derive_hardware_profile",
    "import_legacy_sqlite_db",
]
