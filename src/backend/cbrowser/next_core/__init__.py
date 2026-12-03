"""cbrowser next_core: complete single-core clean-slate backend runtime.

Unites all backend domains into a single zero-RPC, zero-ORM-lock-upgrade core:
1. Authoritative in-memory state graph + CRC32 append-only WAL & atomic checkpoints
2. Copy-on-write snapshot storage, seal-once asset vault & lossless legacy migration
3. Unified persistent intent & batch engine with per-profile single-flight coalescing
4. Pre-warmed sandbox zygote coordinator, creation-time nftables seal & lifecycle guards
5. Shared-memory CBSF dirty-rect 3-state surface stream, structured Unicode input,
   exclusive focus token with auto key-release, and 3-tier clipboard gate
6. Four-format proxy URL parser, CRX2/CRX3/ZIP extension catalog, artifact store,
   CDP DNS-rebinding/Origin guard, and single-process ASGI 3.0 HTTP/SSE/WS server
"""

from __future__ import annotations

from .artifacts_and_extensions import (
    ArtifactMetadata,
    ManagedExtensionAsset,
    ManagedExtensionCatalog,
    ProfileArtifactCatalog,
    derive_chromium_extension_id,
    extract_zip_bytes_from_package,
    sanitize_filename,
)
from .asgi_app import create_asgi_app
from .cdp_automation import (
    AutomationController,
    AutomationCredentialRecord,
    is_loopback_host_header,
)
from .control_server import (
    SURFACE_MAGIC,
    SingleCoreControlHub,
    decode_surface_packet,
    encode_surface_packet,
    format_error_response,
    format_sse_frame,
)
from .docker_backend import DockerSandboxBackend, DockerSandboxHandle
from .guest_daemon import (
    GuestSandboxDaemon,
    TileDiffTracker,
    encode_rgba_to_png,
    read_proc_write_bytes,
    write_gtk3_upload_bookmark,
)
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
from .linux_sandbox_driver import (
    CdpInputCommand,
    XShmDamageRegion,
    build_cloakbrowser_launch_argv,
    coalesce_damage_regions,
    render_nftables_atomic_ruleset,
    render_profile_fontconfig_xml,
    sync_chromium_theme_preferences,
    translate_structured_input_to_cdp,
)
from .migration_pipeline import (
    LegacySealManifest,
    create_offline_legacy_seal,
    migrate_sealed_legacy_to_next_core,
    verify_offline_legacy_seal,
)
from .proxy_url_parser import (
    ParsedProxyEndpoint,
    ProbeOutcome,
    execute_proxy_probe,
    httpx_proxy_transport_fetch,
    make_geoip2_resolver,
    parse_proxy_url,
    validate_public_egress_ip,
)
from .sandbox_zygote import (
    ActiveActivitySignals,
    EgressRuleSet,
    SandboxBackend,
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
    StoredAutomationToken,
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
    "SURFACE_MAGIC",
    "ActiveActivitySignals",
    "ArtifactMetadata",
    "AuthoritativeStateStore",
    "AutomationController",
    "AutomationCredentialRecord",
    "CdpInputCommand",
    "ClipboardMode",
    "CloneMode",
    "CowSnapshotStore",
    "DirtyRect",
    "DockerSandboxBackend",
    "DockerSandboxHandle",
    "EgressRuleSet",
    "GroupRecord",
    "GuestSandboxDaemon",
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
    "LegacySealManifest",
    "ManagedExtensionAsset",
    "ManagedExtensionCatalog",
    "MemberState",
    "PaneViewportTransform",
    "ParsedProxyEndpoint",
    "ProbeOutcome",
    "ProfileArtifactCatalog",
    "ProfileRecord",
    "ProxyDiagnostic",
    "ProxyFailureKind",
    "ProxyObservation",
    "ProxyRecord",
    "RestorePointManifest",
    "RuntimeProjection",
    "SandboxBackend",
    "SandboxRuntimeSpec",
    "SealedAssetRecord",
    "SealedAssetVault",
    "SingleCoreControlHub",
    "StoredAutomationToken",
    "StreamMode",
    "SurfaceFramePacket",
    "SurfaceSessionController",
    "TileDiffTracker",
    "UserSettingsRecord",
    "ViewDeltaEvent",
    "XShmDamageRegion",
    "ZygoteSandboxCoordinator",
    "align_identity_to_egress",
    "atomic_write_bytes",
    "build_cloakbrowser_launch_argv",
    "check_identity_consistency",
    "classify_proxy_failure",
    "coalesce_damage_regions",
    "compute_pane_transform",
    "create_asgi_app",
    "create_offline_legacy_seal",
    "decode_surface_packet",
    "derive_chromium_extension_id",
    "derive_hardware_profile",
    "encode_rgba_to_png",
    "encode_surface_packet",
    "execute_proxy_probe",
    "extract_zip_bytes_from_package",
    "format_error_response",
    "format_sse_frame",
    "httpx_proxy_transport_fetch",
    "import_legacy_sqlite_db",
    "is_loopback_host_header",
    "make_geoip2_resolver",
    "migrate_sealed_legacy_to_next_core",
    "parse_proxy_url",
    "read_proc_write_bytes",
    "render_nftables_atomic_ruleset",
    "render_profile_fontconfig_xml",
    "sanitize_filename",
    "sync_chromium_theme_preferences",
    "translate_structured_input_to_cdp",
    "validate_public_egress_ip",
    "verify_offline_legacy_seal",
    "write_gtk3_upload_bookmark",
]
