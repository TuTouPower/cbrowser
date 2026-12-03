"""SQLAlchemy 2.0 ORM models for cbrowser."""

from __future__ import annotations

from typing import Any

from cbrowser.domain.models import utc_now_iso
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy import event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ProfileGroupModel(Base):
    __tablename__ = "profile_groups"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    color: Mapped[str] = mapped_column(
        String(32), default="slate", nullable=False
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )


class ProxyModel(Base):
    __tablename__ = "proxies"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    scheme: Mapped[str] = mapped_column(String(16), nullable=False)
    host: Mapped[str] = mapped_column(String(512), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    username: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password: Mapped[str | None] = mapped_column(Text, nullable=True)
    credential_revision: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    # t118: endpoint identity for observation currency; scheme/host/port/
    # username change it, a password rotation only advances the credential
    # revision.
    endpoint_fingerprint: Mapped[str] = mapped_column(
        String(64), default="", nullable=False
    )
    region_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )


class ProxyEgressObservationModel(Base):
    """One egress observation (t052).

    ``country_code`` is an observation, not a configuration: a row is only
    current while its endpoint fingerprint and credential revision still
    match the proxy (see
    ``cbrowser.domain.egress_observation.observation_is_current``).  Old
    rows are kept as history; validity is computed, never mutated in place
    except by inserting a newer row.
    """

    __tablename__ = "proxy_egress_observations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proxy_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("proxies.id", ondelete="CASCADE"), nullable=False
    )
    endpoint_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    credential_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    perspective: Mapped[str] = mapped_column(String(32), default="browser", nullable=False)
    egress_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    country_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(
        String(64), default="supervisor_probe", nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_at: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    __table_args__ = (
        Index("idx_proxy_egress_observations_proxy_id", "proxy_id"),
    )


class ProxyProbeJobModel(Base):
    """Durable server-side egress probe job (t094).

    Submitted with a frozen target set, driven in the background and read
    back by id.  ``state`` is running until every member reaches a terminal
    state.  Counts are derived from member rows and persisted for a stable
    authoritative read model across refreshes and restarts.
    """

    __tablename__ = "proxy_probe_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[str] = mapped_column(
        String(16), default="running", nullable=False
    )
    total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    kind: Mapped[str] = mapped_column(
        String(32), default="probe", nullable=False
    )
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )

    __table_args__ = (Index("idx_proxy_probe_jobs_state", "state"),)


class ProxyProbeJobMemberModel(Base):
    """One frozen target of a probe job (t094).

    ``state`` walks pending -> ok/failed. ``observation_at`` is the ISO time
    of the member's terminal observation, used to fence late/overlapping
    attempts: a stale attempt may not overwrite a newer terminal result.
    """

    __tablename__ = "proxy_probe_job_members"

    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("proxy_probe_jobs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    proxy_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    state: Mapped[str] = mapped_column(
        String(16), default="pending", nullable=False
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observation_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    __table_args__ = (Index("idx_proxy_probe_job_members_job", "job_id"),)


class ProfileDisplaySequenceModel(Base):
    """Monotonic allocator for Profile display numbers (t050).

    Kept separate from ``profiles`` so deleting the highest-numbered
    Profile never frees its number for reuse.
    """

    __tablename__ = "profile_display_sequence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=True, default=1)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProfileModel(Base):
    __tablename__ = "profiles"

    __table_args__ = (
        CheckConstraint(
            "locale IS NULL OR locale IN ('zh-CN', 'en-US')",
            name="ck_profiles_locale_enum",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    display_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    fingerprint_seed: Mapped[int] = mapped_column(Integer, nullable=False)
    group_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("profile_groups.id", ondelete="SET NULL"),
        nullable=True,
    )
    proxy_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("proxies.id", ondelete="RESTRICT"),
        nullable=True,
    )
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locale: Mapped[str | None] = mapped_column(String(64), nullable=True)
    screen_width: Mapped[int] = mapped_column(Integer, default=1920, nullable=False)
    screen_height: Mapped[int] = mapped_column(Integer, default=1080, nullable=False)
    geoip: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    clipboard_sync: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # t075: exactly "light" / "dark"; migration 0013 backfills legacy
    # null / "no-preference" rows to "light" before tightening.
    color_scheme: Mapped[str] = mapped_column(
        String(32), default="light", server_default="light", nullable=False
    )
    fingerprint_platform: Mapped[str] = mapped_column(
        String(16), default="windows", nullable=False
    )
    font_set_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    include_cjk_fonts: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default="1", nullable=False
    )
    allow_extensions: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    extension_ids: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    set_google_default: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    capture_preview: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    capture_preview_epoch: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    disable_idle_sleep: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    restore_session: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    mute_audio: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="0", nullable=False
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_data_dir: Mapped[str] = mapped_column(String(1024), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_config_version: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )

    # Relationships are never loaded implicitly: ordinary profile reads load
    # only what their DTO needs; immutable version history and artifact
    # collections are fetched by their dedicated queries. Profile deletion
    # cascades at the database level (FK ON DELETE CASCADE + foreign_keys pragma).
    versions: Mapped[list[ProfileConfigVersionModel]] = relationship(
        "ProfileConfigVersionModel",
        back_populates="profile",
        cascade="all, delete-orphan",
        lazy="raise",
        passive_deletes=True,
    )
    runtime: Mapped[ProfileRuntimeModel | None] = relationship(
        "ProfileRuntimeModel",
        back_populates="profile",
        uselist=False,
        cascade="all, delete-orphan",
        lazy="raise",
        passive_deletes=True,
    )
    artifacts: Mapped[list[ArtifactModel]] = relationship(
        "ArtifactModel",
        back_populates="profile",
        cascade="all, delete-orphan",
        lazy="raise",
        passive_deletes=True,
    )

    __table_args__ = (
        Index("uq_profiles_display_number", "display_number", unique=True),
        Index("idx_profiles_group_id", "group_id"),
        Index("idx_profiles_proxy_id", "proxy_id"),
    )


class ProfileConfigVersionModel(Base):
    __tablename__ = "profile_config_versions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    profile: Mapped[ProfileModel] = relationship(
        "ProfileModel", back_populates="versions"
    )

    __table_args__ = (
        UniqueConstraint("profile_id", "version", name="uq_profile_version"),
    )


class ProfileRuntimeModel(Base):
    __tablename__ = "profile_runtimes"

    profile_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True
    )
    desired_state: Mapped[str] = mapped_column(
        String(32), default="stopped", nullable=False
    )
    observed_state: Mapped[str] = mapped_column(
        String(32), default="stopped", nullable=False
    )
    runtime_instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    restart_blocked: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    last_exit_event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_stopped_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    browser_product: Mapped[str | None] = mapped_column(String(255), nullable=True)
    browser_user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    backoff_started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_retry_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    preview_captured_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # t083: per-Profile monotonic revision fencing the Supervisor's
    # minimal state protocol; incremented by the mapper event below on
    # every ORM update of this row.
    state_revision: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    # t112: increments only when desired_state is written by the user.
    # Observation reports, binds and event consumption never advance it,
    # so it is a stable fence for the business-level convergence deadline.
    intent_generation: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )
    desired_state_source: Mapped[str] = mapped_column(
        String(32), default="manual", nullable=False
    )
    # t115: intent-bound coordinator error. Stored with the domain row so
    # no independent lifetime (and no clear path) exists.
    last_error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    last_error_intent_generation: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    last_error_config_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )

    profile: Mapped[ProfileModel] = relationship(
        "ProfileModel", back_populates="runtime"
    )


@event.listens_for(ProfileRuntimeModel, "before_update", propagate=True)
def _increment_runtime_state_revision(
    mapper: Any, connection: Any, target: ProfileRuntimeModel
) -> None:
    """Every runtime row update advances its state revision (t083).

    Centralised on the mapper so no repository write path can forget
    the fence: bind, observed reports, desired-state changes and event
    consumption all mutate this row through the ORM.
    """
    target.state_revision = (target.state_revision or 0) + 1


class ArtifactModel(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="upload", nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="ready", nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    picker_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(4096), nullable=True)
    # Durable deletion intent: set before any file is touched so a failed
    # or interrupted delete can be resumed after a restart (A40).
    delete_requested_at: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    profile: Mapped[ProfileModel] = relationship(
        "ProfileModel", back_populates="artifacts"
    )

    __table_args__ = (
        Index("idx_artifacts_profile_id", "profile_id"),
        Index("idx_artifacts_profile_sha256", "profile_id", "sha256"),
    )


class SettingModel(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )


class RuntimeEventModel(Base):
    __tablename__ = "runtime_events"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    profile_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False
    )
    runtime_instance_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), default="exit", nullable=False)
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exit_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    config_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    payload: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    __table_args__ = (
        Index("idx_runtime_events_profile", "profile_id"),
        Index("idx_runtime_events_instance", "runtime_instance_id"),
    )


class AuditEventModel(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    details: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )


class AdminModel(Base):
    __tablename__ = "admins"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )


class SessionModel(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )

    __table_args__ = (Index("idx_sessions_token_hash", "token_hash"),)


class AutomationTokenModel(Base):
    __tablename__ = "automation_tokens"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    profile_ids: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    revoked_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (Index("idx_automation_tokens_token_hash", "token_hash"),)


class ProfileControlModel(Base):
    """Durable human-priority control state, one row per profile (t031).

    Only the API-side control service writes this table (ADR 019: the
    API is the sole business-DB writer). ``generation`` fences stale
    tunnels and control responses; ``agent_reclaim_allowed`` blocks
    silent re-claim after a takeover until an explicit human restore.
    """

    __tablename__ = "profile_controls"

    profile_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True
    )
    owner: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    generation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    agent_instance_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    agent_session_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    handoff_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    handoff_detail: Mapped[str | None] = mapped_column(String(256), nullable=True)
    agent_reclaim_allowed: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    pending_supervisor_close: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )


class ProfileDeletionBatchMemberModel(Base):
    """Batch membership of a deletion intent (p130/p136).

    One intent can be confirmed from several clients; each confirmation
    batch gets its own membership row so every poller observes the same
    intent. The intent's own ``batch_id`` stays the creation batch.
    """

    __tablename__ = "profile_deletion_batch_members"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operation_id: Mapped[str] = mapped_column(String(64), primary_key=True)

    __table_args__ = (
        Index("idx_deletion_batch_members_operation", "operation_id"),
    )


class ProfileDeletionModel(Base):
    """Durable profile deletion intent (t078).

    One row per deletion target. The intent is persisted before any
    stop or cleanup work happens, so an interrupted deletion (client
    closed, service restarted) can be queried and resumed instead of
    being lost. ``stage`` walks accepted -> stopping -> cleaning ->
    done, or lands in failed with ``failed_stage``/``error`` recorded;
    ``detail`` is a JSON object with the per-step cleanup outcomes and
    the runtime instance bound when the stop stage began, which fences
    the cleaning stage against deleting a *new* instance.
    """

    __tablename__ = "profile_deletions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stage: Mapped[str] = mapped_column(
        String(32), default="accepted", nullable=False
    )
    failed_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )

    __table_args__ = (
        Index("idx_profile_deletions_batch", "batch_id"),
        Index("idx_profile_deletions_profile", "profile_id"),
        # One open intent per profile at most (t078 AC-004); only
        # ``done`` closes an intent, so the partial index covers every
        # non-done stage including failed-and-retryable.
        Index(
            "uq_profile_deletions_open_profile",
            "profile_id",
            unique=True,
            sqlite_where=text("stage != 'done'"),
        ),
    )


class FontSetAssetModel(Base):
    """t081: durable catalog record for one published font set.

    The API is the only writer.  A row exists only after a full
    verification of the published directory; ``state`` is ``verified``
    or ``failed`` (an explicit audit revoked availability).  ``revision``
    increments on every applied catalog mutation and fences consumer
    verification results; ``state_seq`` fences audit verdicts: a verdict
    applies only while the sequence it captured at scheduling is still
    current, so a late audit can never overwrite a newer applied
    verdict or adoption (publishing/repair writes files only and takes
    effect through a subsequent audit).
    """

    __tablename__ = "font_set_assets"

    platform: Mapped[str] = mapped_column(String(32), primary_key=True)
    set_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_version: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    integrity: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="failed", nullable=False)
    revision: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    state_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verified_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    audited_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )


class ExtensionAssetModel(Base):
    """t104: durable catalog record for one managed Chromium extension package."""

    __tablename__ = "extension_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    chromium_id: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_version: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    package_format: Mapped[str] = mapped_column(String(16), nullable=False)
    identity_source: Mapped[str] = mapped_column(String(32), nullable=False)
    manifest_key_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    archive_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    icon_relpath: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    integrity: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="verified", nullable=False)
    created_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, nullable=False
    )
    updated_at: Mapped[str] = mapped_column(
        String(64), default=utc_now_iso, onupdate=utc_now_iso, nullable=False
    )

    __table_args__ = (
        Index("idx_extension_assets_chromium_id", "chromium_id"),
    )
