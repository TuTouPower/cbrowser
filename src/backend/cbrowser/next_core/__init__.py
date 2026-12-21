"""cbrowser next_core: complete single-core clean-slate backend runtime.

Uses PEP 562 lazy attribute loading so importing lightweight sandbox modules
(such as ``cbrowser.next_core.guest_daemon`` or ``cbrowser.next_core.cdp_rpc``)
inside the container image never eagerly imports host control-plane or state
storage modules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

_EXPORTS: dict[str, tuple[str, str]] = {
    # artifacts_and_extensions
    "ArtifactMetadata": ("artifacts_and_extensions", "ArtifactMetadata"),
    "ManagedExtensionAsset": ("artifacts_and_extensions", "ManagedExtensionAsset"),
    "ManagedExtensionCatalog": ("artifacts_and_extensions", "ManagedExtensionCatalog"),
    "ProfileArtifactCatalog": ("artifacts_and_extensions", "ProfileArtifactCatalog"),
    "derive_chromium_extension_id": ("artifacts_and_extensions", "derive_chromium_extension_id"),
    "extract_zip_bytes_from_package": ("artifacts_and_extensions", "extract_zip_bytes_from_package"),
    "sanitize_filename": ("artifacts_and_extensions", "sanitize_filename"),
    # asgi_app
    "create_asgi_app": ("asgi_app", "create_asgi_app"),
    # pending_downloads
    "PendingDownloadError": ("pending_downloads", "PendingDownloadError"),
    "PendingDownloadManager": ("pending_downloads", "PendingDownloadManager"),
    "PendingDownloadRecord": ("pending_downloads", "PendingDownloadRecord"),
    # cdp_automation
    "AutomationController": ("cdp_automation", "AutomationController"),
    "AutomationCredentialRecord": ("cdp_automation", "AutomationCredentialRecord"),
    "is_loopback_address": ("cdp_automation", "is_loopback_address"),
    "is_loopback_host_header": ("cdp_automation", "is_loopback_host_header"),
    # chrome_import
    "ChromeImportEngine": ("chrome_import", "ChromeImportEngine"),
    "ImportJob": ("chrome_import", "ImportJob"),
    "ImportJobRequest": ("chrome_import", "ImportJobRequest"),
    "ImportReport": ("chrome_import", "ImportReport"),
    "encode_bundle": ("chrome_import", "encode_bundle"),
    "read_bundle_header": ("chrome_import", "read_bundle_header"),
    # control_server & serializers
    "SingleCoreControlHub": ("control_server", "SingleCoreControlHub"),
    "format_error_response": ("serializers", "format_error_response"),
    "format_sse_frame": ("serializers", "format_sse_frame"),
    # docker_backend
    "DockerSandboxBackend": ("docker_backend", "DockerSandboxBackend"),
    "DockerSandboxHandle": ("docker_backend", "DockerSandboxHandle"),
    # guest_daemon
    "GuestSandboxDaemon": ("guest_daemon", "GuestSandboxDaemon"),
    "TileDiffTracker": ("guest_daemon", "TileDiffTracker"),
    "encode_rgba_to_png": ("guest_daemon", "encode_rgba_to_png"),
    "read_proc_write_bytes": ("guest_daemon", "read_proc_write_bytes"),
    "write_gtk3_upload_bookmark": ("guest_daemon", "write_gtk3_upload_bookmark"),
    # identity_guard
    "CloneMode": ("identity_guard", "CloneMode"),
    "HardwareProfile": ("identity_guard", "HardwareProfile"),
    "ProxyDiagnostic": ("identity_guard", "ProxyDiagnostic"),
    "ProxyFailureKind": ("identity_guard", "ProxyFailureKind"),
    "classify_proxy_failure": ("identity_guard", "classify_proxy_failure"),
    "derive_hardware_profile": ("identity_guard", "derive_hardware_profile"),
    "detect_host_timezone": ("identity_guard", "detect_host_timezone"),
    "infer_proxy_timezone": ("identity_guard", "infer_proxy_timezone"),
    "resolve_effective_timezone": ("identity_guard", "resolve_effective_timezone"),
    # intent_engine
    "IntentAction": ("intent_engine", "IntentAction"),
    "IntentEngine": ("intent_engine", "IntentEngine"),
    "IntentJob": ("intent_engine", "IntentJob"),
    "IntentMember": ("intent_engine", "IntentMember"),
    "IntentState": ("intent_engine", "IntentState"),
    "MemberState": ("intent_engine", "MemberState"),
    # linux_sandbox_driver
    "CdpInputCommand": ("linux_sandbox_driver", "CdpInputCommand"),
    "XShmDamageRegion": ("linux_sandbox_driver", "XShmDamageRegion"),
    "build_cloakbrowser_launch_argv": ("linux_sandbox_driver", "build_cloakbrowser_launch_argv"),
    "coalesce_damage_regions": ("linux_sandbox_driver", "coalesce_damage_regions"),
    "render_nftables_atomic_ruleset": ("linux_sandbox_driver", "render_nftables_atomic_ruleset"),
    "render_profile_fontconfig_xml": ("linux_sandbox_driver", "render_profile_fontconfig_xml"),
    "sync_chromium_theme_preferences": ("linux_sandbox_driver", "sync_chromium_theme_preferences"),
    "translate_structured_input_to_cdp": ("linux_sandbox_driver", "translate_structured_input_to_cdp"),
    # proxy_url_parser
    "HOST_GATEWAY_HOSTNAME": ("proxy_url_parser", "HOST_GATEWAY_HOSTNAME"),
    "ParsedProxyEndpoint": ("proxy_url_parser", "ParsedProxyEndpoint"),
    "ProbeOutcome": ("proxy_url_parser", "ProbeOutcome"),
    "execute_proxy_probe": ("proxy_url_parser", "execute_proxy_probe"),
    "httpx_proxy_transport_fetch": ("proxy_url_parser", "httpx_proxy_transport_fetch"),
    "is_loopback_proxy_host": ("proxy_url_parser", "is_loopback_proxy_host"),
    "make_geoip2_resolver": ("proxy_url_parser", "make_geoip2_resolver"),
    "parse_proxy_url": ("proxy_url_parser", "parse_proxy_url"),
    "resolve_proxy_target_host": ("proxy_url_parser", "resolve_proxy_target_host"),
    "validate_public_egress_ip": ("proxy_url_parser", "validate_public_egress_ip"),
    # sandbox_zygote & sandbox_types
    "ActiveActivitySignals": ("sandbox_zygote", "ActiveActivitySignals"),
    "EgressRuleSet": ("sandbox_types", "EgressRuleSet"),
    "SandboxBackend": ("sandbox_zygote", "SandboxBackend"),
    "SandboxRuntimeSpec": ("sandbox_zygote", "SandboxRuntimeSpec"),
    "ZygoteSandboxCoordinator": ("sandbox_zygote", "ZygoteSandboxCoordinator"),
    # session_store
    "DEFAULT_SESSION_TTL_SECONDS": ("session_store", "DEFAULT_SESSION_TTL_SECONDS"),
    "SESSION_TTL_ENV_VAR": ("session_store", "SESSION_TTL_ENV_VAR"),
    "AdminSessionRecord": ("session_store", "AdminSessionRecord"),
    "AdminSessionStore": ("session_store", "AdminSessionStore"),
    "resolve_session_ttl_seconds": ("session_store", "resolve_session_ttl_seconds"),
    # state_store
    "DEFAULT_HTTPS_PORT": ("state_store", "DEFAULT_HTTPS_PORT"),
    "AuthoritativeStateStore": ("state_store", "AuthoritativeStateStore"),
    "GroupRecord": ("state_store", "GroupRecord"),
    "ImportSourceBinding": ("state_store", "ImportSourceBinding"),
    "ProfileRecord": ("state_store", "ProfileRecord"),
    "ProxyObservation": ("state_store", "ProxyObservation"),
    "ProxyRecord": ("state_store", "ProxyRecord"),
    "RuntimeProjection": ("state_store", "RuntimeProjection"),
    "StoredAutomationToken": ("state_store", "StoredAutomationToken"),
    "UserSettingsRecord": ("state_store", "UserSettingsRecord"),
    "ViewDeltaEvent": ("state_store", "ViewDeltaEvent"),
    # storage_cow
    "CowSnapshotStore": ("storage_cow", "CowSnapshotStore"),
    "InsufficientDiskHeadroomError": ("storage_cow", "InsufficientDiskHeadroomError"),
    "RestorePointManifest": ("storage_cow", "RestorePointManifest"),
    "SealedAssetRecord": ("storage_cow", "SealedAssetRecord"),
    "SealedAssetVault": ("storage_cow", "SealedAssetVault"),
    "atomic_write_bytes": ("storage_cow", "atomic_write_bytes"),
    "import_legacy_sqlite_db": ("storage_cow", "import_legacy_sqlite_db"),
    # surface_stream
    "AUDIO_MAGIC": ("surface_stream", "AUDIO_MAGIC"),
    "SURFACE_MAGIC": ("surface_stream", "SURFACE_MAGIC"),
    "AudioFramePacket": ("surface_stream", "AudioFramePacket"),
    "ClipboardMode": ("surface_stream", "ClipboardMode"),
    "DirtyRect": ("surface_stream", "DirtyRect"),
    "InputEventFrame": ("surface_stream", "InputEventFrame"),
    "InputKind": ("surface_stream", "InputKind"),
    "PaneViewportTransform": ("surface_stream", "PaneViewportTransform"),
    "StreamMode": ("surface_stream", "StreamMode"),
    "SurfaceFramePacket": ("surface_stream", "SurfaceFramePacket"),
    "SurfaceSessionController": ("surface_stream", "SurfaceSessionController"),
    "compute_pane_transform": ("surface_stream", "compute_pane_transform"),
    "decode_audio_packet": ("surface_stream", "decode_audio_packet"),
    "decode_surface_packet": ("surface_stream", "decode_surface_packet"),
    "encode_audio_packet": ("surface_stream", "encode_audio_packet"),
    "encode_surface_packet": ("surface_stream", "encode_surface_packet"),
}

if TYPE_CHECKING:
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
    from .pending_downloads import (
        PendingDownloadError,
        PendingDownloadManager,
        PendingDownloadRecord,
    )
    from .cdp_automation import (
        AutomationController,
        AutomationCredentialRecord,
        is_loopback_address,
        is_loopback_host_header,
    )
    from .chrome_import import (
        ChromeImportEngine,
        ImportJob,
        ImportJobRequest,
        ImportReport,
        encode_bundle,
        read_bundle_header,
    )
    from .control_server import SingleCoreControlHub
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
        ProxyDiagnostic,
        ProxyFailureKind,
        classify_proxy_failure,
        derive_hardware_profile,
        detect_host_timezone,
        infer_proxy_timezone,
        resolve_effective_timezone,
    )
    from .intent_engine import IntentAction, IntentEngine, IntentJob, IntentMember, IntentState, MemberState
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
    from .proxy_url_parser import (
        HOST_GATEWAY_HOSTNAME,
        ParsedProxyEndpoint,
        ProbeOutcome,
        execute_proxy_probe,
        httpx_proxy_transport_fetch,
        is_loopback_proxy_host,
        make_geoip2_resolver,
        parse_proxy_url,
        resolve_proxy_target_host,
        validate_public_egress_ip,
    )
    from .sandbox_types import EgressRuleSet
    from .sandbox_zygote import ActiveActivitySignals, SandboxBackend, SandboxRuntimeSpec, ZygoteSandboxCoordinator
    from .serializers import format_error_response, format_sse_frame
    from .session_store import (
        DEFAULT_SESSION_TTL_SECONDS,
        SESSION_TTL_ENV_VAR,
        AdminSessionRecord,
        AdminSessionStore,
        resolve_session_ttl_seconds,
    )
    from .state_store import (
        DEFAULT_HTTPS_PORT,
        AuthoritativeStateStore,
        GroupRecord,
        ImportSourceBinding,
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
        AUDIO_MAGIC,
        SURFACE_MAGIC,
        AudioFramePacket,
        ClipboardMode,
        DirtyRect,
        InputEventFrame,
        InputKind,
        PaneViewportTransform,
        StreamMode,
        SurfaceFramePacket,
        SurfaceSessionController,
        compute_pane_transform,
        decode_audio_packet,
        decode_surface_packet,
        encode_audio_packet,
        encode_surface_packet,
    )


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    mod = importlib.import_module(f".{mod_name}", __name__)
    val = getattr(mod, attr_name)
    globals()[name] = val
    return val


def __dir__() -> list[str]:
    return sorted(set(__all__))


__all__ = sorted(_EXPORTS)
