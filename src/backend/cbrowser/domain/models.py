"""Domain models and DTOs for cbrowser."""

from __future__ import annotations

import datetime
from enum import Enum
import hashlib
import random
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationInfo,
    computed_field,
    field_validator,
    model_validator,
)

from cbrowser.domain.profile_locale import validate_locale, validate_timezone


def utc_now_iso() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat()


# The one declared fingerprint-seed space (t066 AC-008).  Profile creation,
# plain reset and idempotent reset all draw from this range; no second
# five-/six-digit generation path exists.
FINGERPRINT_SEED_MIN = 100000
FINGERPRINT_SEED_MAX = 999999


def generate_fingerprint_seed() -> int:
    return random.randint(FINGERPRINT_SEED_MIN, FINGERPRINT_SEED_MAX)


def derive_fingerprint_seed(operation_id: str) -> int:
    """Deterministically map an idempotency operation id to a seed in the
    declared space, so retrying one operation replays the same seed."""
    digest = hashlib.sha256(operation_id.encode("utf-8")).hexdigest()
    span = FINGERPRINT_SEED_MAX - FINGERPRINT_SEED_MIN + 1
    return FINGERPRINT_SEED_MIN + int(digest, 16) % span


DesiredState = Literal["stopped", "running"]
ObservedState = Literal["stopped", "starting", "running", "stopping", "error"]
RuntimeEventType = Literal["exit", "heartbeat", "lifecycle"]
FingerprintPlatform = Literal["windows", "macos"]
ProfileLocale = Literal["zh-CN", "en-US"]


class ErrorResponse(BaseModel):
    """Unified error contract (t056 A15): every API error response carries
    ``error`` / ``message`` / ``retryable``.  ``details`` holds optional
    structured extras (field errors, counts, ...).  It never nests the
    whole error package again: ``details`` must not repeat the top-level
    ``error`` / ``message`` / ``retryable`` values."""

    model_config = ConfigDict(extra="forbid")
    error: str
    message: str
    retryable: bool = False
    details: Any | None = None


class ValidationErrorDetail(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    error: str = "validation_error"
    message: str | None = None
    details: list[ValidationErrorDetail] = Field(default_factory=list)
    retryable: bool = False


class AuthenticatedSession(BaseModel):
    """Domain view of an authenticated user session (t062).

    This is what auth dependencies hand to routes. It deliberately
    excludes storage details (the session token hash): the ORM
    ``SessionModel`` stays inside the auth service layer.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    csrf_token: str
    expires_at: str
    created_at: str


GROUP_COLORS = Literal[
    "slate", "blue", "teal", "green", "amber", "orange", "red", "violet"
]
PROXY_SCHEMES = Literal["http", "https", "socks5"]


class GroupResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    color: GROUP_COLORS
    sort_order: int = 0
    created_at: str
    updated_at: str


class GroupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=64)
    color: GROUP_COLORS = "slate"
    sort_order: int = 0


class GroupUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=64)
    color: GROUP_COLORS | None = None
    sort_order: int | None = None


class GroupReorderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ordered_ids: list[str]


class ProxyResponse(BaseModel):
    """Public proxy view (t052).

    ``country_code`` / ``egress_ip`` / ``observation_status`` are read-only
    observations: they come from the current valid egress observation for
    the proxy's present endpoint fingerprint and credential revision, never
    from a stored writable field.  ``proxy_url`` is the redacted link (no
    password, ever); the password is never present in any response.
    """

    model_config = ConfigDict(extra="forbid")
    id: str
    name: str
    scheme: PROXY_SCHEMES
    host: str
    port: int
    username: str | None = None
    has_password: bool = False
    credential_revision: int = 1
    proxy_url: str
    country_code: str | None = None
    country_name: str | None = None
    city: str | None = None
    egress_ip: str | None = None
    observation_status: Literal["unknown", "pending", "ok", "failed"] = "unknown"
    latency_ms: int | None = None
    observation_error_code: str | None = None
    observed_at: str | None = None
    region_label: str | None = None
    notes: str | None = None
    used_by_count: int = 0
    created_at: str
    updated_at: str


class UserSettingsResponse(BaseModel):
    """Server-persisted UI and runtime lifecycle preferences (t074, t119)."""

    model_config = ConfigDict(extra="forbid")
    theme: Literal["system", "light", "dark"] = "dark"
    locale: Literal["en", "zh"] = "zh"
    idle_sleep_enabled: bool = True
    idle_sleep_minutes: int = Field(default=15, ge=1, le=1440)


class UserSettingsUpdateRequest(BaseModel):
    """Partial update; unknown keys or invalid values are rejected with 422 (t074, t119)."""

    model_config = ConfigDict(extra="forbid")
    theme: Literal["system", "light", "dark"] | None = None
    locale: Literal["en", "zh"] | None = None
    idle_sleep_enabled: StrictBool | None = None
    idle_sleep_minutes: Annotated[int, Field(strict=True, ge=1, le=1440)] | None = None


class ExtensionIntegrity(BaseModel):
    ok: bool
    problems: list[str] = Field(default_factory=list)


class ExtensionAssetResponse(BaseModel):
    id: str
    chromium_id: str
    name: str
    version: str
    manifest_version: int
    description: str | None = None
    package_format: str
    identity_source: str
    manifest_key_sha256: str
    archive_sha256: str
    has_icon: bool
    icon_url: str | None = None
    file_count: int
    total_bytes: int
    integrity: ExtensionIntegrity
    state: str
    used_by_count: int = 0
    created_at: str
    updated_at: str


class ExtensionAssetListResponse(BaseModel):
    items: list[ExtensionAssetResponse] = Field(default_factory=list)


class ExtensionUsedByEntry(BaseModel):
    profile_id: str
    profile_name: str
    display_number: int
    kind: Literal["current", "bound", "both"]
    observed_state: str | None = None


class ExtensionUsedByResponse(BaseModel):
    asset_id: str
    entries: list[ExtensionUsedByEntry] = Field(default_factory=list)


class ProxyCreateRequest(BaseModel):
    """Link-only entry (t052): the proxy link is the single source of
    truth for the endpoint; ``name`` defaults to ``host:port``."""

    model_config = ConfigDict(extra="forbid")
    proxy_url: str = Field(min_length=1, max_length=2048)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    region_label: str | None = Field(default=None, max_length=255)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_proxy_link(self) -> ProxyCreateRequest:
        from cbrowser.domain.proxy_endpoint import ProxyLinkError, parse_proxy_link

        try:
            parse_proxy_link(self.proxy_url)
        except ProxyLinkError as exc:
            raise ValueError(f"invalid proxy link: {exc.code}") from None
        return self

    def parsed_endpoint(self) -> ProxyEndpoint:
        from cbrowser.domain.proxy_endpoint import parse_proxy_link

        return parse_proxy_link(self.proxy_url)

    def resolved_name(self) -> str:
        if self.name is not None and self.name.strip():
            return self.name.strip()
        return self.parsed_endpoint().display_name()


class ProxyUpdateRequest(BaseModel):
    """PATCH semantics (t052): ``proxy_url`` omitted = endpoint unchanged;
    supplied = endpoint (including password) replaced wholesale.  All
    other fields are optional; ``name``/``region_label``/``notes`` may be
    set to null to clear."""

    model_config = ConfigDict(extra="forbid")
    proxy_url: str | None = Field(default=None, min_length=1, max_length=2048)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    region_label: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def validate_proxy_link(self) -> ProxyUpdateRequest:
        if self.proxy_url is None:
            return self
        from cbrowser.domain.proxy_endpoint import ProxyLinkError, parse_proxy_link

        try:
            parse_proxy_link(self.proxy_url)
        except ProxyLinkError as exc:
            raise ValueError(f"invalid proxy link: {exc.code}") from None
        return self

    def endpoint_was_supplied(self) -> bool:
        return "proxy_url" in self.model_fields_set

    def parsed_endpoint(self) -> ProxyEndpoint:
        from cbrowser.domain.proxy_endpoint import parse_proxy_link

        if self.proxy_url is None:
            raise ValueError("proxy_url was not supplied")
        return parse_proxy_link(self.proxy_url)


def _validate_extension_id_list(v: Any) -> list[str]:
    from cbrowser.extensions.manifest import EXTENSION_ASSET_ID_RE

    if not isinstance(v, list):
        raise ValueError("extension_ids must be a list of extension asset ids")
    if len(v) > 50:
        raise ValueError("At most 50 managed extensions can be attached per Profile")
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in v:
        if not isinstance(item, str) or not EXTENSION_ASSET_ID_RE.fullmatch(item):
            raise ValueError(f"Invalid managed extension id: {item!r}")
        if item in seen:
            raise ValueError(f"Duplicate extension_ids entry: {item}")
        seen.add(item)
        cleaned.append(item)
    return cleaned


class ProfileConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="Default Profile", min_length=1, max_length=255)
    fingerprint_seed: int = Field(default_factory=generate_fingerprint_seed)
    group_id: str | None = None
    proxy_id: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    locale: ProfileLocale | None = Field(default=None, max_length=64)
    screen_width: int = Field(default=1920, ge=100, le=10000)
    screen_height: int = Field(default=1080, ge=100, le=10000)
    geoip: bool = True
    clipboard_sync: bool = True
    # t075: the web color preference is exactly light or dark.  The old
    # null / "no-preference" states both rendered light on the fixed
    # engine (p124 measurement) and are abolished, not carried over.
    color_scheme: Literal["light", "dark"] = "light"
    fingerprint_platform: FingerprintPlatform = "windows"
    # Backend-managed binding (t075): resolved from the font catalog by
    # platform at create / platform-switch time; never user-selected.
    font_set_id: str | None = None
    # Independent of locale (t075): whether the platform font set's
    # Chinese fonts are exposed to this Profile.
    include_cjk_fonts: bool = True
    allow_extensions: bool = False
    extension_ids: list[str] = Field(default_factory=list)
    set_google_default: bool = True
    capture_preview: bool = True
    disable_idle_sleep: bool = False
    restore_session: bool = True
    mute_audio: bool = False
    notes: str | None = None
    sort_order: int = 0

    @field_validator("timezone")
    @classmethod
    def validate_timezone_value(cls, v: str | None) -> str | None:
        return validate_timezone(v)

    @field_validator("locale")
    @classmethod
    def validate_locale_value(cls, v: str | None) -> str | None:
        return validate_locale(v)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Profile name cannot be blank")
        return v.strip()

    @field_validator("extension_ids", mode="before")
    @classmethod
    def coerce_null_lists(cls, v: Any) -> Any:
        # PATCH tri-state: an explicit null list clears the stored value.
        return [] if v is None else v

    @field_validator("extension_ids")
    @classmethod
    def validate_extension_ids(cls, v: Any) -> list[str]:
        return _validate_extension_id_list(v)


class Profile(BaseModel):
    id: str
    display_number: int
    config: ProfileConfig
    user_data_dir: str
    sort_order: int = 0
    current_config_version: int = 1
    created_at: str
    updated_at: str
    # t076 review f006: the collection page carries the row's group /
    # proxy display names (plus the group colour the chip renders), so
    # list pages never fetch the whole group/proxy tables just to name
    # a row. Only the collection path fills these; other readers leave
    # them None.
    group_name: str | None = None
    group_color: GROUP_COLORS | None = None
    proxy_name: str | None = None


class ConfigVersionSnapshot(BaseModel):
    id: str
    profile_id: str
    version: int
    config: dict[str, Any]
    proxy_credential_revision: int | None = None
    created_at: str


class ProfileRuntime(BaseModel):
    profile_id: str
    display_number: int
    desired_state: DesiredState = "stopped"
    observed_state: ObservedState = "stopped"
    runtime_instance_id: str | None = None
    config_version: int = 1
    failure_count: int = 0
    restart_blocked: bool = False
    last_exit_event_id: str | None = None
    last_started_at: str | None = None
    last_stopped_at: str | None = None
    browser_product: str | None = None
    browser_user_agent: str | None = None
    backoff_started_at: str | None = None
    next_retry_at: str | None = None
    preview_captured_at: str | None = None
    # t083: monotonic per-Profile revision fencing state sync.
    state_revision: int = 0
    intent_generation: int = 0
    # t115: an error belongs to the intent that produced it. A new intent
    # generation makes it invisible without any explicit clear path.
    last_error: str | None = None
    last_error_intent_generation: int | None = None
    last_error_config_version: int | None = None
    desired_state_source: str = "manual"
    disable_idle_sleep: bool = False
    updated_at: str


def config_pending(
    current_config_version: int, runtime: ProfileRuntime | None
) -> bool:
    return (
        runtime is not None
        and runtime.observed_state != "stopped"
        and current_config_version > runtime.config_version
    )


class RuntimeEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$")
    profile_id: str = Field(pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$")
    runtime_instance_id: str = Field(pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$")
    event_type: RuntimeEventType = "exit"
    exit_code: int | None = None
    exit_reason: str | None = None
    config_version: int = Field(default=1, ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class Artifact(BaseModel):
    id: str
    profile_id: str
    name: str
    size: int = 0
    kind: str = "upload"
    state: str = "ready"
    content_type: str | None = None
    picker_name: str | None = None
    sha256: str | None = None
    storage_path: str | None = None
    delete_requested_at: str | None = None
    created_at: str


class ArtifactResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    profile_id: str
    name: str
    size: int
    kind: Literal["upload", "download"]
    state: Literal["pending", "ready", "failed"]
    content_type: str | None = None
    sha256: str | None = None
    container_path: str | None = None
    created_at: str

    @classmethod
    def from_domain(
        cls, artifact: "Artifact", container_path: str | None
    ) -> "ArtifactResponse":
        return cls(
            id=artifact.id,
            profile_id=artifact.profile_id,
            name=artifact.name,
            size=artifact.size,
            kind=artifact.kind,  # type: ignore[arg-type]
            state=artifact.state,  # type: ignore[arg-type]
            content_type=artifact.content_type,
            sha256=artifact.sha256,
            container_path=container_path,
            created_at=artifact.created_at,
        )


class ArtifactDownloadReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    profile_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    runtime_instance_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    path: str = Field(min_length=1, max_length=4096)
    name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=0)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    content_type: str | None = Field(default=None, max_length=128)


class ArtifactDownloadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    outcome: Literal["created", "duplicate", "ignored", "rejected"]
    artifact_id: str | None = None
    event_id: str


class AutomationEndpointResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    profile_id: str
    cdp_ws_path: str
    supervisor_configured: bool
    runtime_observed_state: str
    runtime_instance_id: str | None = None
    token_header: str = "Authorization: Bearer <cbat_...>"


class Setting(BaseModel):
    key: str
    value: dict[str, Any]
    updated_at: str


class AuditEvent(BaseModel):
    id: str
    entity_type: str
    entity_id: str
    action: str
    actor: str = "system"
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


# API DTOs
class ProfileCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    fingerprint_seed: int | None = None
    group_id: str | None = None
    proxy_id: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    locale: ProfileLocale | None = Field(default="en-US", max_length=64)
    screen_width: int = Field(default=1920, ge=100, le=10000)
    screen_height: int = Field(default=1080, ge=100, le=10000)
    geoip: bool = True
    clipboard_sync: bool = True
    color_scheme: Literal["light", "dark"] = "light"
    fingerprint_platform: FingerprintPlatform = "windows"
    # None = derive from locale at creation (zh-CN on, otherwise off).
    include_cjk_fonts: bool | None = None
    allow_extensions: bool = False
    extension_ids: list[str] = Field(default_factory=list)
    set_google_default: bool = True
    capture_preview: bool = True
    disable_idle_sleep: bool = False
    restore_session: bool = True
    mute_audio: bool = False
    notes: str | None = None
    sort_order: int = 0

    @field_validator("timezone")
    @classmethod
    def validate_timezone_value(cls, v: str | None) -> str | None:
        return validate_timezone(v)

    @field_validator("locale")
    @classmethod
    def validate_locale_value(cls, v: str | None) -> str | None:
        return validate_locale(v)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("name cannot be blank")
        return v.strip()

    @field_validator("extension_ids")
    @classmethod
    def validate_extension_ids(cls, v: Any) -> list[str]:
        return _validate_extension_id_list(v)


class ProfileDuplicateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_browser_state: bool = False
    name: str | None = Field(default=None, min_length=1, max_length=255)


class ProfileResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool = False


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    fingerprint_seed: int | None = None
    group_id: str | None = None
    proxy_id: str | None = None
    timezone: str | None = Field(default=None, max_length=64)
    locale: ProfileLocale | None = Field(default=None, max_length=64)
    screen_width: int | None = Field(default=None, ge=100, le=10000)
    screen_height: int | None = Field(default=None, ge=100, le=10000)
    geoip: bool | None = None
    clipboard_sync: bool | None = None
    color_scheme: Literal["light", "dark"] | None = None
    fingerprint_platform: FingerprintPlatform | None = None
    include_cjk_fonts: bool | None = None
    allow_extensions: bool | None = None
    extension_ids: list[str] | None = None
    set_google_default: bool | None = None
    capture_preview: bool | None = None
    disable_idle_sleep: bool | None = None
    restore_session: bool | None = None
    mute_audio: bool | None = None
    notes: str | None = None
    sort_order: int | None = None

    @field_validator("name", mode="before")
    @classmethod
    def reject_null_name(cls, value: object) -> object:
        if value is None:
            raise ValueError("name cannot be null")
        return value

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str | None) -> str | None:
        if v is not None and (not v or not v.strip()):
            raise ValueError("name cannot be blank")
        return v.strip() if v is not None else None

    @field_validator("screen_width", "screen_height", mode="before")
    @classmethod
    def reject_null_dimensions(cls, value: object) -> object:
        if value is None:
            raise ValueError("dimensions cannot be null")
        return value

    @field_validator("allow_extensions", "disable_idle_sleep", mode="before")
    @classmethod
    def reject_null_non_nullable_booleans(
        cls, value: object, info: ValidationInfo
    ) -> object:
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null")
        return value

    @field_validator("extension_ids")
    @classmethod
    def validate_extension_ids(cls, v: Any) -> list[str] | None:
        if v is None:
            return None
        return _validate_extension_id_list(v)

    @field_validator("timezone")
    @classmethod
    def validate_timezone_value(cls, v: str | None) -> str | None:
        return validate_timezone(v)

    @field_validator("locale")
    @classmethod
    def validate_locale_value(cls, v: str | None) -> str | None:
        return validate_locale(v)


class ProfileResponse(BaseModel):
    id: str
    display_number: int
    name: str
    fingerprint_seed: int
    group_id: str | None = None
    proxy_id: str | None = None
    group_name: str | None = None
    group_color: GROUP_COLORS | None = None
    proxy_name: str | None = None
    timezone: str | None = None
    locale: ProfileLocale | None = None
    screen_width: int = 1920
    screen_height: int = 1080
    geoip: bool = True
    clipboard_sync: bool = True
    color_scheme: str = "light"
    fingerprint_platform: str = "windows"
    font_set_id: str | None = None
    include_cjk_fonts: bool = True
    allow_extensions: bool = False
    extension_ids: list[str] = Field(default_factory=list)
    set_google_default: bool = True
    capture_preview: bool = True
    disable_idle_sleep: bool = False
    restore_session: bool = True
    mute_audio: bool = False
    notes: str | None = None
    user_data_dir: str
    sort_order: int = 0
    current_config_version: int = 1
    created_at: str
    updated_at: str

    @classmethod
    def from_domain(cls, p: Profile) -> ProfileResponse:
        cfg = p.config
        return cls(
            id=p.id,
            display_number=p.display_number,
            name=cfg.name,
            fingerprint_seed=cfg.fingerprint_seed,
            group_id=cfg.group_id,
            proxy_id=cfg.proxy_id,
            group_name=p.group_name,
            group_color=p.group_color,
            proxy_name=p.proxy_name,
            timezone=cfg.timezone,
            locale=cfg.locale,
            screen_width=cfg.screen_width,
            screen_height=cfg.screen_height,
            geoip=cfg.geoip,
            clipboard_sync=cfg.clipboard_sync,
            color_scheme=cfg.color_scheme,
            fingerprint_platform=cfg.fingerprint_platform,
            font_set_id=cfg.font_set_id,
            include_cjk_fonts=cfg.include_cjk_fonts,
            allow_extensions=cfg.allow_extensions,
            extension_ids=cfg.extension_ids,
            set_google_default=cfg.set_google_default,
            capture_preview=cfg.capture_preview,
            disable_idle_sleep=cfg.disable_idle_sleep,
            restore_session=cfg.restore_session,
            mute_audio=cfg.mute_audio,
            notes=cfg.notes,
            user_data_dir=p.user_data_dir,
            sort_order=p.sort_order,
            current_config_version=p.current_config_version,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )


class ConfigVersionResponse(BaseModel):
    id: str
    profile_id: str
    version: int
    config: dict[str, Any]
    created_at: str


class SearchDefaultsStatusData(BaseModel):
    """API view of the runtime agent's search-defaults outcome (t022 A55).

    Mirrors the runtime agent protocol model; kept independent of browser
    readiness: a failed initialization is reported here, never as a
    runtime failure.
    """

    model_config = ConfigDict(extra="forbid")

    state: Literal["applied", "failed", "disabled", "pending"]
    error_kind: str | None = Field(default=None, max_length=64)
    runtime_instance_id: str
    request_id: str | None = Field(default=None, max_length=128)
    updated_at: str


class TransportObservationData(BaseModel):
    """API view of the Supervisor's layered transport observation (t026).

    Mirrors the Supervisor control protocol model. Held in memory only:
    after an API restart the value is ``unknown`` until the Supervisor
    reports again, never a stale persisted copy.
    """

    model_config = ConfigDict(extra="forbid")

    profile_id: str
    runtime_instance_id: str | None = None
    browser_state: Literal["running", "stopped", "missing", "error", "unknown"] = (
        "unknown"
    )
    stream_state: Literal["running", "stopped", "missing", "error", "unknown"] = (
        "unknown"
    )
    transport_state: Literal["ready", "recovering", "failed", "unknown"] = "unknown"
    protocol_version: str | None = Field(default=None, max_length=16)
    selkies_version: str | None = Field(default=None, max_length=64)
    agent_build_id: str | None = Field(default=None, max_length=64)
    gateway_build_id: str | None = Field(default=None, max_length=64)
    config_version: int | None = None
    gateway_endpoint: str | None = Field(default=None, max_length=64)
    last_attached_at: str | None = None
    last_registered_at: str | None = None
    last_error: str | None = Field(default=None, max_length=256)
    last_error_at: str | None = None
    rejection_code: str | None = Field(default=None, max_length=64)


class ProfileControlStateData(BaseModel):
    """Human-priority control state for one profile (t031, ADR 019).

    ``owner`` is ``user`` by default and after every restart, crash,
    identity failure, or takeover; ``agent`` only while an explicitly
    claimed agent session holds control. ``generation`` increases on
    every ownership change and fences stale tunnel messages, control
    responses, and SSE snapshots. ``agent_reclaim_allowed`` is cleared
    by a takeover and only restored by an explicit human restore or a
    clean agent finish, so a taken-over agent cannot silently re-claim
    control through a fresh tunnel handshake.
    """

    profile_id: str
    owner: Literal["user", "agent"] = "user"
    generation: int = 0
    agent_instance_id: str | None = None
    agent_session_id: str | None = None
    handoff_reason: str | None = None
    handoff_detail: str | None = Field(default=None, max_length=256)
    agent_reclaim_allowed: bool = True
    pending_supervisor_close: bool = False
    updated_at: str


ControlHandoffReason = Literal[
    "human_input",
    "cli_handoff",
    "permission",
    "captcha",
    "two_fa",
    "agent_finish",
    "supervisor_restart",
    "profile_restart",
    "crash",
    "identity_invalid",
]


class ControlClaimRequest(BaseModel):
    """Claim request (t031_code_f005: read the field notes).

    ``agent_instance_id`` is accepted but IGNORED: the recorded
    instance identity always comes from the automation token id, so a
    caller-supplied instance never renames the claim. Only
    ``agent_session_id`` is honored (it scopes the claim to a session).
    """

    agent_instance_id: str | None = Field(default=None, max_length=128)
    agent_session_id: str | None = Field(default=None, max_length=128)


class ControlHandoffRequest(BaseModel):
    """Handoff request (t031_code_f005: read the field notes).

    Handoff is fail-open toward the user: the identity fields are
    accepted but IGNORED (any automation-token holder may move a
    profile back to the safe state; the server does not check that the
    caller is the controlling agent). Only ``reason``/``detail`` act.
    """

    reason: ControlHandoffReason
    detail: str | None = Field(default=None, max_length=256)
    agent_instance_id: str | None = Field(default=None, max_length=128)
    agent_session_id: str | None = Field(default=None, max_length=128)


class ControlTakeoverReport(BaseModel):
    """Gateway-reported human-input takeover (internal endpoint)."""

    source: str = Field(default="gateway", max_length=64)
    conn_id: str | None = Field(default=None, max_length=128)
    input_kind: str | None = Field(default=None, max_length=64)


class AutomationTunnelData(BaseModel):
    tunnel_id: str
    layer: Literal["api", "supervisor"]
    agent_instance_id: str | None = None
    agent_session_id: str | None = None
    generation: int
    opened_at: str


class ProfileRuntimeResponse(BaseModel):
    profile_id: str
    display_number: int
    desired_state: DesiredState
    observed_state: ObservedState
    runtime_instance_id: str | None
    config_version: int
    config_pending: bool
    # t098: per-profile monotonic revision (DB column, bumped on every
    # runtime write). Collection reads, operation results and SSE events
    # all fence on this one counter, so their arrival order cannot roll
    # a consumer back to older state.
    state_revision: int = 0
    failure_count: int
    restart_blocked: bool
    last_exit_event_id: str | None
    last_started_at: str | None = None
    last_stopped_at: str | None = None
    browser_product: str | None = None
    browser_user_agent: str | None = None
    font_set_id: str | None = None
    missing_fonts: list[str] = Field(default_factory=list)
    last_coordinator_error: str | None = None
    search_defaults: SearchDefaultsStatusData | None = None
    transport: TransportObservationData | None = None
    control: ProfileControlStateData | None = None
    backoff_started_at: str | None = None
    next_retry_at: str | None = None
    preview_captured_at: str | None = None
    updated_at: str


class ProfileRuntimeStatusEvent(BaseModel):
    profile_id: str
    desired_state: DesiredState
    observed_state: ObservedState
    runtime_instance_id: str | None = None
    # t076 AC-003: the bound config version travels with every event so
    # consumers can fence stale events from an old instance/config.
    config_version: int = 1
    config_pending: bool
    # t098: the monotonic state revision travels too; it is the single
    # fence shared with collection reads and operation results.
    state_revision: int = 0
    failure_count: int = 0
    restart_blocked: bool = False
    last_started_at: str | None = None
    last_stopped_at: str | None = None
    browser_product: str | None = None
    browser_user_agent: str | None = None
    font_set_id: str | None = None
    missing_fonts: list[str] = Field(default_factory=list)
    last_coordinator_error: str | None = None
    search_defaults: SearchDefaultsStatusData | None = None
    transport: TransportObservationData | None = None
    control: ProfileControlStateData | None = None
    updated_at: str


ProfileRuntimeEventData = ProfileRuntimeStatusEvent


T = TypeVar("T")


class CollectionPage(BaseModel, Generic[T]):
    """One bounded page of a collection query (t076 AC-001).

    ``page_size`` is clamped server-side to 1..100; ``total`` counts the
    whole filtered set, never just the returned page, so clients can
    page without re-reading the full collection.
    """

    model_config = ConfigDict(extra="forbid")
    items: list[T] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 50


class CandidateEntry(BaseModel):
    """One bounded name-search candidate (t076 AC-006)."""

    model_config = ConfigDict(extra="forbid")
    id: str
    name: str


class ProxyCandidateEntry(CandidateEntry):
    country_code: str | None = None
    country_name: str | None = None
    city: str | None = None


ProxyReferenceKind = Literal["current", "bound", "both"]


class ProxyUsedByEntry(BaseModel):
    """One profile referencing a proxy, with the reference kind (t076
    AC-004): ``current`` (live config), ``bound`` (running bound
    version only), ``both`` (same profile references it both ways)."""

    model_config = ConfigDict(extra="forbid")
    profile_id: str
    name: str
    kind: ProxyReferenceKind
    # t098: the referenced profile's runtime state travels with the
    # reference data itself; ``None`` means no runtime fact is held.
    observed_state: ObservedState | None


class ProxyUsedByResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proxy_id: str
    # Required, not defaulted: a default would drop the field from the
    # schema's `required` list and the generated client would type it
    # optional, forcing every caller to re-check for undefined.
    entries: list[ProxyUsedByEntry]


class ProfileRuntimeProjection(BaseModel):
    """One collection row's runtime state (t098): the bounded page
    delivers the runtime projection alongside the config row, so list,
    card, session-entry and switcher consumers read state from the
    collection itself instead of a separate all-profiles summary.
    ``state_revision`` is the monotonic fence shared with operation
    results and SSE events."""

    model_config = ConfigDict(extra="forbid")
    desired_state: DesiredState
    observed_state: ObservedState
    config_version: int = 1
    config_pending: bool
    state_revision: int = 0
    runtime_instance_id: str | None = None
    failure_count: int = 0
    restart_blocked: bool = False
    last_started_at: str | None = None
    last_stopped_at: str | None = None
    preview_captured_at: str | None = None
    last_coordinator_error: str | None = None
    updated_at: str = ""

    @classmethod
    def from_runtime(
        cls, rt: "ProfileRuntime", current_config_version: int
    ) -> "ProfileRuntimeProjection":
        return cls(
            desired_state=rt.desired_state,
            observed_state=rt.observed_state,
            config_version=rt.config_version,
            config_pending=config_pending(current_config_version, rt),
            state_revision=rt.state_revision,
            runtime_instance_id=rt.runtime_instance_id,
            failure_count=rt.failure_count,
            restart_blocked=rt.restart_blocked,
            last_started_at=rt.last_started_at,
            last_stopped_at=rt.last_stopped_at,
            preview_captured_at=rt.preview_captured_at,
            updated_at=rt.updated_at,
        )


class ProfileCollectionItem(ProfileResponse):
    """One row of the bounded profile collection (t098): the config
    row plus its runtime projection. ``runtime`` is required but
    nullable — ``None`` means the server holds no runtime fact for the
    row, and consumers must present an explicit unknown instead of
    filling in a guessed state."""

    runtime: ProfileRuntimeProjection | None


class CoordinatorErrorEntry(BaseModel):
    """One profile with a live coordinator error (t098 compact read
    model for the global banner: only errored profiles are listed)."""

    model_config = ConfigDict(extra="forbid")
    profile_id: str
    # Required, not defaulted: see ProxyUsedByResponse above.
    last_coordinator_error: str


class RuntimeAlertsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # Required, not defaulted: see ProxyUsedByResponse above.
    entries: list[CoordinatorErrorEntry]


class ProxyCountryRange(BaseModel):
    """Stable country -> city range from egress observations (t076
    AC-006): the country key is the stable country code, never a
    display name."""

    model_config = ConfigDict(extra="forbid")
    country_code: str
    country_name: str | None = None
    # Required, not defaulted: see ProxyUsedByResponse above.
    cities: list[str]


class ProfileRuntimeEvent(BaseModel):
    id: str
    event: str = "runtime_state"
    data: ProfileRuntimeStatusEvent


class RuntimeInstanceBindRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runtime_instance_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    config_version: int = Field(default=1, ge=1)
    expected_current_instance: str | None = Field(default=None, max_length=128)


class RuntimeObservedReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runtime_instance_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    observed_state: ObservedState
    config_version: int | None = None
    reason: str | None = Field(default=None, max_length=64)
    browser_product: str | None = Field(default=None, max_length=255)
    browser_user_agent: str | None = None


class RuntimeDesiredStateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    desired_state: DesiredState


class RuntimeEventReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    profile_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    runtime_instance_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_\-\.:]{1,128}$"
    )
    event_type: RuntimeEventType = "exit"
    exit_code: int | None = None
    exit_reason: str | None = Field(default=None, max_length=128)
    config_version: int = Field(default=1, ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)


class RuntimeEventResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = "ok"
    outcome: str
    event_id: str
    profile_id: str


class PreviewPolicySyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    epoch: int = Field(ge=0)
    runtime_instance_id: str | None = Field(default=None, max_length=128)
    request_id: str = Field(min_length=1, max_length=128)


class PreviewObservedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    captured_at: str = Field(min_length=1, max_length=64)
    runtime_instance_id: str = Field(min_length=1, max_length=128)
    policy_epoch: int = Field(ge=0)


class ProfilePreviewEvent(BaseModel):
    event: str = "profile_preview"
    profile_id: str
    captured_at: str




# --- Profile deletion lifecycle (t078) ---

DeletionStage = Literal[
    "accepted", "stopping", "cleaning", "done", "failed"
]


class ProfileDeletionRequest(BaseModel):
    """Explicit target set for one deletion batch (t078 AC-005).

    The IDs are the whole contract: execution acts on exactly these
    profiles, never on a page position or a later filter result.
    """

    profile_ids: list[str] = Field(min_length=1)


class ProfileDeletionOperation(BaseModel):
    """One durable deletion intent and its observable stage."""

    id: str
    batch_id: str
    profile_id: str
    profile_name: str
    stage: DeletionStage
    failed_stage: str | None = None
    error: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class ProfileDeletionBatchResponse(BaseModel):
    batch_id: str
    operations: list[ProfileDeletionOperation]


# --- Proxy egress probe jobs (t094) ----------------------------------------
# A batch probe is a durable server-side job: the client submits a frozen
# target set and gets an immediate receipt; progress is read from this job
# (and pushed over SSE), not from a client-side loop.  The observation table
# stays the per-item result store; the job owns total/completed/failed.

ProxyProbeJobState = Literal["running", "done"]
ProxyProbeMemberState = Literal["pending", "ok", "failed"]


class ProxyProbeJobFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    search: str | None = Field(default=None, max_length=255)
    country_code: str | None = Field(default=None, max_length=8)
    city: str | None = Field(default=None, max_length=255)
    scheme: PROXY_SCHEMES | None = None


class ProxyProbeJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proxy_ids: list[str] | None = None
    filters: ProxyProbeJobFilters | None = None

    @model_validator(mode="after")
    def _exactly_one_scope(self):
        if (self.proxy_ids is None) == (self.filters is None):
            raise ValueError("provide exactly one of proxy_ids or filters")
        if self.proxy_ids is not None and not self.proxy_ids:
            raise ValueError("proxy_ids must not be empty when provided")
        return self


class ProxyProbeJobMember(BaseModel):
    proxy_id: str
    state: ProxyProbeMemberState
    error_code: str | None = None
    observed_at: str | None = None


class ProxyProbeJob(BaseModel):
    """Authoritative read model for one probe job (t094 AC-004).

    ``completed``/``failed`` are the terminal result split; ``processed``
    is the progress magnitude (成功+失败). Progress is never inferred from
    the observation table — this read model is the sole authority (t095).
    """

    job_id: str
    state: ProxyProbeJobState
    total: int
    completed: int
    failed: int
    created_at: str
    updated_at: str
    members: list[ProxyProbeJobMember]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def processed(self) -> int:
        """已处理数 = 成功 + 失败；运行中进度与终态汇总共用同一语义。"""
        return self.completed + self.failed


class ProxyProbeJobAccepted(BaseModel):
    """Immediate `202` receipt: submission is a short request (t094 AC-003)."""

    job_id: str
    state: ProxyProbeJobState
    total: int
    completed: int = 0
    failed: int = 0


ProfileBatchAction = Literal["start", "stop", "moveToGroup"]


class ProfileBatchJobRequest(BaseModel):
    """Frozen target set + action for a server-driven environment batch (t094 AC-007)."""

    model_config = ConfigDict(extra="forbid")
    action: ProfileBatchAction
    profile_ids: list[str] = Field(min_length=1)
    group_id: str | None = None
