"""Repository implementation for Profile and Runtime operations in SQLite."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from cbrowser.adapters.database.models import (
    AuditEventModel,
    ExtensionAssetModel,
    ProfileConfigVersionModel,
    ProfileDeletionBatchMemberModel,
    ProfileDeletionModel,
    ProfileGroupModel,
    ProfileModel,
    ProfileRuntimeModel,
    ProxyEgressObservationModel,
    ProxyModel,
    ProxyProbeJobMemberModel,
    ProxyProbeJobModel,
    RuntimeEventModel,
    SettingModel,
)
from cbrowser.adapters.database.session import write_transaction
from cbrowser.domain.egress_observation import (
    EgressObservation,
    observation_is_current,
)
from cbrowser.domain.models import (
    CandidateEntry,
    CollectionPage,
    ConfigVersionSnapshot,
    GroupResponse,
    Profile,
    ProfileConfig,
    ProfileDeletionOperation,
    ProfileRuntime,
    ProxyCandidateEntry,
    ProxyCountryRange,
    ProxyProbeJob,
    ProxyProbeJobAccepted,
    ProxyProbeJobMember,
    ProxyResponse,
    ProxyUsedByEntry,
    ProxyUsedByResponse,
    RuntimeEvent,
    UserSettingsResponse,
    UserSettingsUpdateRequest,
    utc_now_iso,
)
from cbrowser.shared.state_protocol import IdleSleepPolicy
from cbrowser.domain.proxy_endpoint import ProxyEndpoint
from cbrowser.domain.runtime_policy import (
    AUTO_RETRY_DELAYS,
    BLOCK_AFTER_RUNTIME_FAILURES,
)
from sqlalchemy import func, or_, select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


class MissingExtensionReferenceError(ValueError):
    """Raised inside a write transaction when a referenced extension asset is missing or unverified."""

    def __init__(self, asset_id: str) -> None:
        super().__init__(
            f"Managed extension asset {asset_id} does not exist or is not verified"
        )
        self.asset_id = asset_id


async def _assert_verified_extensions_in_tx(
    session: AsyncSession, extension_ids: list[str]
) -> None:
    if not extension_ids:
        return
    unique_ids = list(dict.fromkeys(extension_ids))
    rows = (
        await session.execute(
            select(ExtensionAssetModel.id, ExtensionAssetModel.state).where(
                ExtensionAssetModel.id.in_(unique_ids)
            )
        )
    ).all()
    by_id = {str(aid): str(state) for aid, state in rows}
    for asset_id in unique_ids:
        if by_id.get(asset_id) != "verified":
            raise MissingExtensionReferenceError(asset_id)


class IdempotencyConflictError(Exception):
    def __init__(
        self, message: str = "Operation ID reused with different request payload"
    ):
        super().__init__(message)


class InvalidConfigVersionError(Exception):
    def __init__(self, message: str = "Config version does not exist"):
        super().__init__(message)


class InstanceConflictError(Exception):
    def __init__(self, message: str = "Active instance conflict on runtime"):
        super().__init__(message)


def _hash_request(action: str, target: str, payload: Any) -> str:
    signature = {"action": action, "target": target, "payload": payload}
    serialized = json.dumps(signature, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# t035 AC-006: only a value change in one of these fields creates a new
# config version.  Metadata and the instant preview policy are written
# directly to the profile row without producing a "pending apply" state.
METADATA_FIELDS = frozenset({"name", "notes", "sort_order", "group_id"})
INSTANT_FIELDS = frozenset({"capture_preview", "disable_idle_sleep"})
CONFIG_VERSION_FIELDS = frozenset(
    set(ProfileConfig.model_fields) - METADATA_FIELDS - INSTANT_FIELDS
)
# Connection fields of a proxy: changing one of these regenerates a config
# version for every profile referencing the proxy (AC-006).  Name, region
# and notes are presentation metadata and do not.
PROXY_CONNECTION_FIELDS = frozenset(
    {"scheme", "host", "port", "username", "password"}
)


class _CommitGuardFailed(Exception):
    """Internal signal: a consumer arrived before the sleep commit."""


class ProfileRepository:
    def __init__(self, session_maker: async_sessionmaker[AsyncSession]):
        self._session_maker = session_maker

    @staticmethod
    async def _match_operation_audit(
        session: AsyncSession,
        operation_id: str | None,
        sig_hash: str,
    ) -> AuditEventModel | None:
        """Return the recorded audit row for *operation_id*.

        A reused operation id whose stored request signature differs is an
        idempotency conflict, never a replay. This is the single place that
        interprets audit signatures for create/update/desired-state.
        """
        if not operation_id:
            return None
        audit = await session.get(AuditEventModel, operation_id)
        if audit is None:
            return None
        audit_details = json.loads(audit.details)
        if audit_details.get("sig_hash") != sig_hash:
            raise IdempotencyConflictError(
                f"Operation ID {operation_id} reused with different request payload"
            )
        return audit

    async def find_recorded_operation(
        self, operation_id: str | None, action: str, target: str, payload: Any
    ) -> str | None:
        """Return the entity id recorded for a past operation, or None.

        t056 A23: the service-side replay pre-check for the proxy methods
        (which must skip their probe side effects on replay).  The
        signature is interpreted here — the single place — never in the
        service; a mismatched payload raises IdempotencyConflictError.
        """
        if not operation_id:
            return None
        sig_hash = _hash_request(action, target, payload)
        async with self._session_maker() as session:
            audit = await self._match_operation_audit(session, operation_id, sig_hash)
        return audit.entity_id if audit is not None else None

    @staticmethod
    def _record_operation_audit(
        session: AsyncSession,
        *,
        operation_id: str,
        entity_type: str,
        entity_id: str,
        action: str,
        sig_hash: str,
        now: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Stage the audit row that makes a write replayable (t056 A23)."""
        details: dict[str, Any] = {"sig_hash": sig_hash}
        if extra:
            details.update(extra)
        session.add(
            AuditEventModel(
                id=operation_id,
                entity_type=entity_type,
                entity_id=entity_id,
                action=action,
                actor="system",
                details=json.dumps(details),
                created_at=now,
            )
        )

    @staticmethod
    async def _load_profile_model(
        session: AsyncSession, profile_id: str
    ) -> ProfileModel | None:
        """Load one profile row.

        Immutable config versions and artifact history are never loaded by
        ordinary profile reads; dedicated repository methods query them.
        """
        stmt = select(ProfileModel).where(ProfileModel.id == profile_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_profile(
        self,
        config: ProfileConfig,
        *,
        profile_id: str | None = None,
        user_data_dir: str | None = None,
        operation_id: str | None = None,
        req_payload: dict[str, Any] | None = None,
        audit_source: str | None = None,
    ) -> Profile:
        pid = profile_id or str(uuid.uuid4())
        udd = user_data_dir or f"/data/profiles/{pid}/profile"
        now = utc_now_iso()
        fallback_payload = {"config": config.model_dump()}
        sig_hash = _hash_request(
            "create_profile",
            "",
            req_payload if req_payload is not None else fallback_payload,
        )

        audit_recorded = False
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    audit_recorded = True
                    existing = await self._load_profile_model(
                        session, audit.entity_id
                    )
                    if existing is not None:
                        return self._to_domain_profile(existing)
                    # The recorded create's target was deleted afterwards.
                    # Replaying the create deterministically restores the
                    # same profile identity instead of leaking a PK conflict
                    # for the already-recorded operation id.
                    pid = audit.entity_id
                    udd = user_data_dir or f"/data/profiles/{pid}/profile"

                await session.execute(
                    text(
                        "INSERT OR IGNORE INTO profile_display_sequence "
                        "(id, value) VALUES (1, 0)"
                    )
                )
                next_number = int(
                    (
                        await session.execute(
                            text(
                                "UPDATE profile_display_sequence "
                                "SET value = value + 1 WHERE id = 1 "
                                "RETURNING value"
                            )
                        )
                    ).scalar_one()
                )
                await _assert_verified_extensions_in_tx(session, config.extension_ids)

                p_model = ProfileModel(
                    id=pid,
                    display_number=next_number,
                    name=config.name,
                    fingerprint_seed=config.fingerprint_seed,
                    group_id=config.group_id,
                    proxy_id=config.proxy_id,
                    timezone=config.timezone,
                    locale=config.locale,
                    screen_width=config.screen_width,
                    screen_height=config.screen_height,
                    geoip=config.geoip,
                    clipboard_sync=config.clipboard_sync,
                    color_scheme=config.color_scheme,
                    fingerprint_platform=config.fingerprint_platform,
                    font_set_id=config.font_set_id,
                    include_cjk_fonts=config.include_cjk_fonts,
                    allow_extensions=config.allow_extensions,
                    extension_ids=json.dumps(config.extension_ids),
                    set_google_default=config.set_google_default,
                    capture_preview=config.capture_preview,
                    disable_idle_sleep=config.disable_idle_sleep,
                    restore_session=config.restore_session,
                    mute_audio=config.mute_audio,
                    notes=config.notes,
                    user_data_dir=udd,
                    sort_order=config.sort_order,
                    current_config_version=1,
                    created_at=now,
                    updated_at=now,
                )
                session.add(p_model)

                proxy_credential_revision: int | None = None
                if config.proxy_id:
                    proxy_model = await session.get(ProxyModel, config.proxy_id)
                    if proxy_model is not None:
                        proxy_credential_revision = proxy_model.credential_revision
                snapshot_data = {
                    "config": config.model_dump(),
                    "proxy_credential_revision": proxy_credential_revision,
                }
                v_model = ProfileConfigVersionModel(
                    id=str(uuid.uuid4()),
                    profile_id=pid,
                    version=1,
                    snapshot=json.dumps(snapshot_data),
                    created_at=now,
                )
                session.add(v_model)

                rt_model = ProfileRuntimeModel(
                    profile_id=pid,
                    desired_state="stopped",
                    observed_state="stopped",
                    runtime_instance_id=None,
                    config_version=1,
                    failure_count=0,
                    restart_blocked=False,
                    last_exit_event_id=None,
                    last_started_at=None,
                    last_stopped_at=None,
                    browser_product=None,
                    browser_user_agent=None,
                    updated_at=now,
                )
                session.add(rt_model)

                if operation_id and not audit_recorded:
                    audit = AuditEventModel(
                        id=operation_id,
                        entity_type="profile",
                        entity_id=pid,
                        action="create_profile",
                        actor="system",
                        details=json.dumps(
                            {
                                "sig_hash": sig_hash,
                                "name": config.name,
                                "source": audit_source,
                            }
                        ),
                        created_at=now,
                    )
                    session.add(audit)

            return await self.get_profile(pid)
        except IntegrityError:
            # A concurrent submission of the same operation won the commit
            # race: resolve through the same audit contract as the pre-check.
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                existing = (
                    await self._load_profile_model(session, audit.entity_id)
                    if audit is not None
                    else None
                )
            if audit is not None:
                if existing is not None:
                    return self._to_domain_profile(existing)
                return await self.create_profile(
                    config,
                    profile_id=audit.entity_id,
                    user_data_dir=user_data_dir,
                    operation_id=None,
                    req_payload=req_payload,
                    audit_source=audit_source,
                )
            raise

    async def get_audit_event(self, operation_id: str) -> dict | None:
        async with self._session_maker() as session:
            audit = await session.get(AuditEventModel, operation_id)
            if audit is None:
                return None
            return {
                "action": audit.action,
                "entity_id": audit.entity_id,
                "entity_type": audit.entity_type,
                "details": audit.details,
            }

    async def get_profile(self, profile_id: str) -> Profile | None:
        async with self._session_maker() as session:
            model = await self._load_profile_model(session, profile_id)
            if not model:
                return None
            return self._to_domain_profile(model)

    async def list_profiles(self) -> list[Profile]:
        async with self._session_maker() as session:
            stmt = select(ProfileModel).order_by(
                ProfileModel.sort_order.asc(), ProfileModel.created_at.desc()
            )
            result = await session.execute(stmt)
            models = result.scalars().all()
            return [self._to_domain_profile(m) for m in models]

    @staticmethod
    def _escape_like(term: str) -> str:
        """Escape LIKE wildcards so a search term matches literally
        (t076 review f007): ``%``/``_`` in the term must not act as
        wildcards. The backslash itself is escaped first so a literal
        backslash in the term survives. Callers pass ``escape="\\\\"``
        to ``ilike``."""
        return (
            term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )

    @staticmethod
    def _clamp_page(page: int, page_size: int) -> tuple[int, int]:
        """t076 AC-001: page sizes are bounded (1..100) so an out-of-range
        request can never silently return the whole collection."""
        return max(1, page), min(100, max(1, page_size))

    async def list_profiles_page(
        self,
        *,
        search: str | None = None,
        group_id: str | None = None,
        proxy_id: str | None = None,
        status: str | None = None,
        platform: str | None = None,
        sort: str = "default",
        page: int = 1,
        page_size: int = 50,
    ) -> CollectionPage[Profile]:
        """Bounded, server-filtered profile page (t076 AC-001/AC-007).

        Search/sort run against the full filtered set in the database;
        the stable order (sort_order, created_at desc, id) makes pages
        disjoint and gap-free.  ``group_id="ungrouped"`` / ``proxy_id=
        "direct"`` select the no-group / no-proxy sentinels the list UI
        offers; ``status`` buckets the runtime observed state
        (running = running/starting, stopped = stopped/stopping,
        error = error) via the runtime row, so the status filter also
        applies to the whole set, not just the loaded page.
        ``running_exact`` matches only observed_state="running" (t076
        review f008): the entry page needs exactly the running rows,
        and a bucket page can be crowded out by starting rows.
        """
        page, page_size = self._clamp_page(page, page_size)
        async with self._session_maker() as session:
            base = select(ProfileModel)
            if search:
                term = f"%{self._escape_like(search)}%"
                proxy_name_ids = select(ProxyModel.id).where(
                    ProxyModel.name.ilike(term, escape="\\")
                )
                base = base.where(
                    or_(
                        ProfileModel.name.ilike(term, escape="\\"),
                        ProfileModel.notes.ilike(term, escape="\\"),
                        ProfileModel.proxy_id.in_(proxy_name_ids),
                    )
                )
            if group_id is not None and group_id != "all":
                if group_id == "ungrouped":
                    base = base.where(ProfileModel.group_id.is_(None))
                else:
                    base = base.where(ProfileModel.group_id == group_id)
            if proxy_id is not None and proxy_id != "all":
                if proxy_id == "direct":
                    base = base.where(ProfileModel.proxy_id.is_(None))
                else:
                    base = base.where(ProfileModel.proxy_id == proxy_id)
            if platform is not None and platform != "all":
                base = base.where(
                    ProfileModel.fingerprint_platform == platform
                )
            joined_runtime = False
            if status is not None:
                buckets = {
                    "running": ("running", "starting"),
                    "running_exact": ("running",),
                    "stopped": ("stopped", "stopping"),
                    "error": ("error",),
                }
                states = buckets.get(status)
                if states is not None:
                    base = base.join(
                        ProfileRuntimeModel,
                        ProfileRuntimeModel.profile_id == ProfileModel.id,
                    ).where(ProfileRuntimeModel.observed_state.in_(states))
                    joined_runtime = True
            total = (
                await session.execute(
                    select(func.count()).select_from(base.subquery())
                )
            ).scalar_one()
            if sort == "name":
                order = [ProfileModel.name.asc(), ProfileModel.id.asc()]
            elif sort == "recent":
                # SQLite multi-arg max() is NULL if any arg is NULL, so
                # coalesce each side to '' first (below any timestamp).
                order = [
                    func.max(
                        func.coalesce(
                            ProfileRuntimeModel.last_started_at, ""
                        ),
                        func.coalesce(
                            ProfileRuntimeModel.last_stopped_at, ""
                        ),
                    ).desc(),
                    ProfileModel.id.asc(),
                ]
                if not joined_runtime:
                    base = base.outerjoin(
                        ProfileRuntimeModel,
                        ProfileRuntimeModel.profile_id == ProfileModel.id,
                    )
            elif sort == "created":
                order = [
                    ProfileModel.created_at.desc(),
                    ProfileModel.id.asc(),
                ]
            else:
                order = [
                    ProfileModel.sort_order.asc(),
                    ProfileModel.created_at.desc(),
                    ProfileModel.id.asc(),
                ]
            models = (
                await session.execute(
                    base.order_by(*order)
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()
            items = [self._to_domain_profile(m) for m in models]
            # t076 review f006: one bounded lookup per referenced table
            # fills the row display names, so the list page never fetches
            # the whole group/proxy tables to name a row.
            group_ids = {m.group_id for m in models if m.group_id}
            proxy_ids = {m.proxy_id for m in models if m.proxy_id}
            group_names: dict[str, tuple[str, str]] = {}
            if group_ids:
                group_names = {
                    gid: (name, color)
                    for gid, name, color in (
                        await session.execute(
                            select(
                                ProfileGroupModel.id,
                                ProfileGroupModel.name,
                                ProfileGroupModel.color,
                            ).where(ProfileGroupModel.id.in_(group_ids))
                        )
                    ).all()
                }
            proxy_names: dict[str, str] = {}
            if proxy_ids:
                proxy_names = dict(
                    (
                        await session.execute(
                            select(ProxyModel.id, ProxyModel.name).where(
                                ProxyModel.id.in_(proxy_ids)
                            )
                        )
                    ).all()
                )
            for item in items:
                gid = item.config.group_id
                if gid is not None and gid in group_names:
                    item.group_name, item.group_color = group_names[gid]
                pid = item.config.proxy_id
                if pid is not None and pid in proxy_names:
                    item.proxy_name = proxy_names[pid]
            return CollectionPage(
                items=items,
                total=total,
                page=page,
                page_size=page_size,
            )

    async def list_profile_candidates(
        self, search: str = "", limit: int = 20
    ) -> list[CandidateEntry]:
        """Bounded name search over profiles (t076 AC-006)."""
        limit = min(50, max(1, limit))
        async with self._session_maker() as session:
            stmt = select(ProfileModel.id, ProfileModel.name)
            if search:
                stmt = stmt.where(
                    ProfileModel.name.ilike(
                        f"%{self._escape_like(search)}%", escape="\\"
                    )
                )
            rows = (
                await session.execute(
                    stmt.order_by(ProfileModel.name.asc(), ProfileModel.id.asc())
                    .limit(limit)
                )
            ).all()
            return [CandidateEntry(id=r[0], name=r[1]) for r in rows]

    async def list_runtime_error_profile_ids(self) -> list[str]:
        """Ids whose runtime row carries an error (t115): replaces the
        former in-memory candidate set for the compact alerts read model."""
        async with self._session_maker() as session:
            rows = (
                await session.execute(
                    select(ProfileRuntimeModel.profile_id).where(
                        ProfileRuntimeModel.last_error.is_not(None)
                    )
                )
            ).scalars().all()
        return sorted(rows)

    async def set_runtime_error(
        self,
        profile_id: str,
        message: str,
        *,
        config_version: int | None = None,
    ) -> ProfileRuntime | None:
        """Bind a business-level error to the current intent (t115)."""
        now = utc_now_iso()
        async with self._session_maker() as session, write_transaction(session):
            m = await session.get(ProfileRuntimeModel, profile_id)
            if not m:
                return None
            m.last_error = message
            m.last_error_intent_generation = m.intent_generation
            m.last_error_config_version = (
                config_version if config_version is not None else m.config_version
            )
            m.updated_at = now
            return await self._runtime_with_number(session, m)

    async def list_runtimes_by_ids(
        self, profile_ids: list[str]
    ) -> dict[str, ProfileRuntime]:
        """Runtime rows for an explicit id set in ONE SELECT (t098):
        the bounded collection page resolves its rows' projections
        with this single batch read, so the query count stays fixed
        no matter how large the profile table grows."""
        if not profile_ids:
            return {}
        async with self._session_maker() as session:
            models = (
                await session.execute(
                    select(ProfileRuntimeModel).where(
                        ProfileRuntimeModel.profile_id.in_(profile_ids)
                    )
                )
            ).scalars().all()
            if not models:
                return {}
            numbers = dict(
                (
                    await session.execute(
                        select(ProfileModel.id, ProfileModel.display_number)
                        .where(ProfileModel.id.in_(profile_ids))
                    )
                ).all()
            )
            idle_flags = dict(
                (
                    await session.execute(
                        select(ProfileModel.id, ProfileModel.disable_idle_sleep)
                        .where(ProfileModel.id.in_(profile_ids))
                    )
                ).all()
            )
            return {
                m.profile_id: self._to_domain_runtime(
                    m,
                    display_number=numbers[m.profile_id],
                    disable_idle_sleep=bool(idle_flags.get(m.profile_id, False)),
                )
                for m in models
            }

    async def list_runtimes(self) -> list[ProfileRuntime]:
        """Every profile's runtime row in one SELECT (t076 AC-002)."""
        async with self._session_maker() as session:
            models = (
                await session.execute(
                    select(ProfileRuntimeModel).order_by(
                        ProfileRuntimeModel.profile_id.asc()
                    )
                )
            ).scalars().all()
            if not models:
                return []
            profile_meta = {
                row[0]: (row[1], bool(row[2]))
                for row in (
                    await session.execute(
                        select(
                            ProfileModel.id,
                            ProfileModel.display_number,
                            ProfileModel.disable_idle_sleep,
                        )
                    )
                ).all()
            }
            return [
                self._to_domain_runtime(
                    m,
                    display_number=profile_meta[m.profile_id][0],
                    disable_idle_sleep=profile_meta[m.profile_id][1],
                )
                for m in models
            ]

    async def font_set_usage_counts(self) -> dict[tuple[str, str], int]:
        """Count profiles bound to each non-empty font set id (t041 AC-002).

        Keyed by (fingerprint_platform, font_set_id) (t053 A20): the same
        content-addressed id can exist under both platforms, and their
        reference counts are independent.
        """
        async with self._session_maker() as session:
            stmt = (
                select(
                    ProfileModel.fingerprint_platform,
                    ProfileModel.font_set_id,
                    func.count(),
                )
                .where(
                    ProfileModel.font_set_id.is_not(None),
                    ProfileModel.font_set_id != "",
                )
                .group_by(
                    ProfileModel.fingerprint_platform, ProfileModel.font_set_id
                )
            )
            result = await session.execute(stmt)
            return {
                (row[0], row[1]): row[2] for row in result.all() if row[1]
            }

    @staticmethod
    def _profile_config_from_model(m: Any) -> ProfileConfig:
        """Read the whole config from the model using the model field set."""
        data: dict[str, Any] = {}
        for name in ProfileConfig.model_fields:
            value = getattr(m, name)
            if name == "extension_ids":
                value = json.loads(value) if value else []
            elif name in ("allow_extensions", "disable_idle_sleep"):
                value = bool(value)
            data[name] = value
        return ProfileConfig(**data)

    @staticmethod
    def _apply_config_to_model(
        m: Any,
        merged: ProfileConfig,
        old: ProfileConfig,
        new_version: int,
        now: str,
    ) -> None:
        for name in ProfileConfig.model_fields:
            value = getattr(merged, name)
            if name == "extension_ids":
                value = json.dumps(value)
            setattr(m, name, value)
        if old.capture_preview != merged.capture_preview:
            m.capture_preview_epoch = (m.capture_preview_epoch or 0) + 1
        m.current_config_version = new_version
        m.updated_at = now

    @staticmethod
    async def _next_config_version(
        session: Any,
        profile_id: str,
        old: ProfileConfig,
        merged: ProfileConfig,
        current_version: int,
    ) -> tuple[int, bool]:
        runtime_changed = any(
            getattr(old, key) != getattr(merged, key)
            for key in CONFIG_VERSION_FIELDS
        )
        if not runtime_changed:
            return current_version, False
        max_v_stmt = select(
            func.max(ProfileConfigVersionModel.version)
        ).where(ProfileConfigVersionModel.profile_id == profile_id)
        max_v = (await session.execute(max_v_stmt)).scalar() or 0
        return max_v + 1, True

    @staticmethod
    async def _write_config_version_snapshot(
        session: Any, profile_id: str, merged: ProfileConfig, version: int, now: str
    ) -> None:
        proxy_credential_revision: int | None = None
        if merged.proxy_id:
            proxy_model = await session.get(ProxyModel, merged.proxy_id)
            if proxy_model is not None:
                proxy_credential_revision = proxy_model.credential_revision
        session.add(
            ProfileConfigVersionModel(
                id=str(uuid.uuid4()),
                profile_id=profile_id,
                version=version,
                snapshot=json.dumps(
                    {
                        "config": merged.model_dump(),
                        "proxy_credential_revision": proxy_credential_revision,
                    }
                ),
                created_at=now,
            )
        )

    async def _replay_profile_update(
        self, session: Any, operation_id: str | None, sig_hash: str, profile_id: str
    ) -> tuple[bool, Profile | None]:
        audit = await self._match_operation_audit(
            session, operation_id, sig_hash
        )
        if audit is None:
            return False, None
        existing = await self._load_profile_model(session, profile_id)
        if existing is None:
            return True, None
        return True, self._to_domain_profile(existing)

    async def _maybe_assert_verified_extensions_in_tx(
        self,
        session: AsyncSession,
        patch_dict: dict[str, Any],
        merged_cfg: ProfileConfig,
    ) -> None:
        if merged_cfg.extension_ids and (
            "extension_ids" in patch_dict
            or patch_dict.get("allow_extensions") is True
        ):
            await _assert_verified_extensions_in_tx(
                session, merged_cfg.extension_ids
            )

    async def _refresh_runtime_revision_if_needed(
        self,
        session: AsyncSession,
        profile_id: str,
        old_cfg: ProfileConfig,
        merged_cfg: ProfileConfig,
        now: str,
    ) -> None:
        if old_cfg.disable_idle_sleep == merged_cfg.disable_idle_sleep:
            return
        rt_model = await session.get(ProfileRuntimeModel, profile_id)
        if rt_model is not None:
            # Trigger mapper's state_revision bump so pushed
            # StateChangeNotice passes the Supervisor cache fence.
            rt_model.updated_at = now

    async def update_profile(
        self,
        profile_id: str,
        patch_data: dict[str, Any] | ProfileConfig,
        *,
        operation_id: str | None = None,
        audit_action: str = "update_profile",
    ) -> Profile | None:
        """Atomically merge supplied patch fields into latest profile state.

        Only a change to an actual runtime-config field creates a new config
        version (t035 AC-006): metadata (name/notes/sort_order/group_id) and
        INSTANT_FIELDS (capture_preview, disable_idle_sleep) are written
        directly. Performs update under write_transaction.
        """
        patch_dict = (
            patch_data.model_dump()
            if isinstance(patch_data, ProfileConfig)
            else dict(patch_data)
        )
        sig_hash = _hash_request(audit_action, profile_id, {"patch": patch_dict})
        now = utc_now_iso()
        try:
            async with self._session_maker() as session, write_transaction(session):
                replay_exists, replayed = await self._replay_profile_update(
                    session, operation_id, sig_hash, profile_id
                )
                if replay_exists:
                    return replayed

                p_model = await self._load_profile_model(session, profile_id)
                if not p_model:
                    return None

                old_cfg = self._profile_config_from_model(p_model)
                current_dict = old_cfg.model_dump()
                current_dict.update(patch_dict)
                merged_cfg = ProfileConfig(**current_dict)
                await self._maybe_assert_verified_extensions_in_tx(
                    session, patch_dict, merged_cfg
                )

                new_version, runtime_changed = await self._next_config_version(
                    session,
                    profile_id,
                    old_cfg,
                    merged_cfg,
                    p_model.current_config_version,
                )
                self._apply_config_to_model(
                    p_model, merged_cfg, old_cfg, new_version, now
                )
                await self._refresh_runtime_revision_if_needed(
                    session, profile_id, old_cfg, merged_cfg, now
                )
                if runtime_changed:
                    await self._write_config_version_snapshot(
                        session, profile_id, merged_cfg, new_version, now
                    )
                if operation_id:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="profile",
                        entity_id=profile_id,
                        action=audit_action,
                        sig_hash=sig_hash,
                        now=now,
                        extra={"version": new_version},
                    )

            return await self.get_profile(profile_id)
        except IntegrityError:
            async with self._session_maker() as session:
                replay_exists, replayed = await self._replay_profile_update(
                    session, operation_id, sig_hash, profile_id
                )
                if replay_exists:
                    return replayed
            raise

    async def delete_profile(self, profile_id: str) -> bool:
        async with self._session_maker() as session, write_transaction(session):
            p_model = await session.get(ProfileModel, profile_id)
            if not p_model:
                return False
            await session.delete(p_model)
            return True

    # --- Profile deletion lifecycle (t078) ---

    @staticmethod
    def _to_domain_deletion(
        m: ProfileDeletionModel,
    ) -> ProfileDeletionOperation:
        detail: dict[str, Any] = {}
        if m.detail:
            try:
                parsed = json.loads(m.detail)
            except ValueError:
                parsed = {}
            if isinstance(parsed, dict):
                detail = parsed
        return ProfileDeletionOperation(
            id=m.id,
            batch_id=m.batch_id,
            profile_id=m.profile_id,
            profile_name=m.profile_name,
            stage=m.stage,  # type: ignore[arg-type]
            failed_stage=m.failed_stage,
            error=m.error,
            detail=detail,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def create_deletion(
        self, *, batch_id: str, profile_id: str, profile_name: str
    ) -> ProfileDeletionOperation:
        model = ProfileDeletionModel(
            id=uuid.uuid4().hex,
            batch_id=batch_id,
            profile_id=profile_id,
            profile_name=profile_name,
            stage="accepted",
        )
        async with self._session_maker() as session, write_transaction(session):
            session.add(model)
            session.add(
                ProfileDeletionBatchMemberModel(
                    batch_id=batch_id, operation_id=model.id
                )
            )
            await session.flush()
            return self._to_domain_deletion(model)

    async def add_batch_member(self, batch_id: str, operation_id: str) -> None:
        """Make an existing intent visible in another batch (p130).

        Idempotent: re-confirming from the same batch does not duplicate
        membership, and the intent's own batch_id is never moved.
        """
        async with self._session_maker() as session, write_transaction(session):
            existing = await session.get(
                ProfileDeletionBatchMemberModel,
                (batch_id, operation_id),
            )
            if existing is None:
                session.add(
                    ProfileDeletionBatchMemberModel(
                        batch_id=batch_id, operation_id=operation_id
                    )
                )
                await session.flush()

    async def get_deletion(
        self, operation_id: str
    ) -> ProfileDeletionOperation | None:
        async with self._session_maker() as session:
            model = await session.get(ProfileDeletionModel, operation_id)
            return self._to_domain_deletion(model) if model else None

    async def list_deletions_for_batch(
        self, batch_id: str
    ) -> list[ProfileDeletionOperation]:
        async with self._session_maker() as session:
            stmt = (
                select(ProfileDeletionModel)
                .join(
                    ProfileDeletionBatchMemberModel,
                    ProfileDeletionBatchMemberModel.operation_id
                    == ProfileDeletionModel.id,
                )
                .where(ProfileDeletionBatchMemberModel.batch_id == batch_id)
                .order_by(ProfileDeletionModel.created_at.asc())
            )
            result = await session.execute(stmt)
            return [self._to_domain_deletion(m) for m in result.scalars().all()]

    async def find_deletion_for_profile(
        self, profile_id: str
    ) -> ProfileDeletionOperation | None:
        """Latest intent for a profile, any stage (p136).

        A request arriving after a concurrent deletion finished must
        re-join that finished intent instead of creating a spurious
        ``profile_not_found`` intent.
        """
        async with self._session_maker() as session:
            stmt = (
                select(ProfileDeletionModel)
                .where(ProfileDeletionModel.profile_id == profile_id)
                .order_by(ProfileDeletionModel.created_at.desc())
                .limit(1)
            )
            result = await session.execute(stmt)
            model = result.scalar_one_or_none()
            return self._to_domain_deletion(model) if model else None

    async def find_sibling_deletion(
        self, profile_id: str, *, exclude_operation_id: str
    ) -> ProfileDeletionOperation | None:
        """Latest intent for a profile other than ``exclude_operation_id``.

        t085 (p139): when a deletion driver's accepted-stage guard finds
        the profile row already gone, a sibling intent is the evidence
        that another deletion pass for this profile exists — the case
        the guard treats as already deleted. ``find_open`` /
        ``find_deletion_for_profile`` cannot answer this: the latest
        intent may be the operation itself.
        """
        async with self._session_maker() as session:
            stmt = (
                select(ProfileDeletionModel)
                .where(
                    ProfileDeletionModel.profile_id == profile_id,
                    ProfileDeletionModel.id != exclude_operation_id,
                )
                .order_by(ProfileDeletionModel.created_at.desc())
                .limit(1)
            )
            result = await session.execute(stmt)
            model = result.scalar_one_or_none()
            return self._to_domain_deletion(model) if model else None

    async def find_open_deletion(
        self, profile_id: str
    ) -> ProfileDeletionOperation | None:
        """Latest non-done intent for a profile, if any.

        A repeat deletion request must join the existing intent (in
        flight or failed-and-retryable) instead of creating a second
        one (t078 AC-004); only ``done`` closes an intent.
        """
        async with self._session_maker() as session:
            stmt = (
                select(ProfileDeletionModel)
                .where(
                    ProfileDeletionModel.profile_id == profile_id,
                    ProfileDeletionModel.stage != "done",
                )
                .order_by(ProfileDeletionModel.created_at.desc())
                .limit(1)
            )
            result = await session.execute(stmt)
            model = result.scalar_one_or_none()
            return self._to_domain_deletion(model) if model else None

    async def list_unfinished_deletions(self) -> list[ProfileDeletionOperation]:
        """In-flight intents (accepted/stopping/cleaning) for startup
        resume; failed intents wait for an explicit retry."""
        async with self._session_maker() as session:
            stmt = (
                select(ProfileDeletionModel)
                .where(
                    ProfileDeletionModel.stage.in_(
                        ["accepted", "stopping", "cleaning"]
                    )
                )
                .order_by(ProfileDeletionModel.created_at.asc())
            )
            result = await session.execute(stmt)
            return [self._to_domain_deletion(m) for m in result.scalars().all()]

    async def update_deletion(
        self,
        operation_id: str,
        *,
        stage: str,
        failed_stage: str | None,
        error: str | None,
        detail: dict[str, Any],
        batch_id: str | None = None,
    ) -> ProfileDeletionOperation | None:
        async with self._session_maker() as session, write_transaction(session):
            model = await session.get(ProfileDeletionModel, operation_id)
            if model is None:
                return None
            model.stage = stage
            model.failed_stage = failed_stage
            model.error = error
            model.detail = json.dumps(detail, ensure_ascii=False)
            if batch_id is not None:
                model.batch_id = batch_id
            await session.flush()
            return self._to_domain_deletion(model)

    async def list_config_versions(
        self, profile_id: str
    ) -> list[ConfigVersionSnapshot]:
        async with self._session_maker() as session:
            stmt = (
                select(ProfileConfigVersionModel)
                .where(ProfileConfigVersionModel.profile_id == profile_id)
                .order_by(ProfileConfigVersionModel.version.asc())
            )
            result = await session.execute(stmt)
            models = result.scalars().all()
            return [self._to_domain_snapshot(m) for m in models]

    async def get_config_version(
        self, profile_id: str, version: int
    ) -> ConfigVersionSnapshot | None:
        async with self._session_maker() as session:
            stmt = select(ProfileConfigVersionModel).where(
                ProfileConfigVersionModel.profile_id == profile_id,
                ProfileConfigVersionModel.version == version,
            )
            result = await session.execute(stmt)
            m = result.scalar_one_or_none()
            if not m:
                return None
            return self._to_domain_snapshot(m)

    async def get_runtime(self, profile_id: str) -> ProfileRuntime | None:
        async with self._session_maker() as session:
            m = await session.get(ProfileRuntimeModel, profile_id)
            if not m:
                return None
            profile = await session.get(ProfileModel, profile_id)
            if profile is None or profile.display_number is None:
                raise RuntimeError("Profile is missing its display number")
            return self._to_domain_runtime(
                m,
                display_number=profile.display_number,
                disable_idle_sleep=bool(profile.disable_idle_sleep),
            )

    async def list_runtimes_batch(
        self, *, after_profile_id: str | None, limit: int
    ) -> list[ProfileRuntime]:
        """One keyset batch of runtimes for the Supervisor state snapshot.

        A single SELECT joining the display number and instant exemption
        flag, ordered by profile_id; the caller pages with
        ``after_profile_id`` so a full alignment costs one SELECT per
        declared batch (t083, t119).
        """
        async with self._session_maker() as session:
            stmt = (
                select(
                    ProfileRuntimeModel,
                    ProfileModel.display_number,
                    ProfileModel.disable_idle_sleep,
                )
                .join(
                    ProfileModel,
                    ProfileModel.id == ProfileRuntimeModel.profile_id,
                )
                .order_by(ProfileRuntimeModel.profile_id.asc())
                .limit(limit)
            )
            if after_profile_id is not None:
                stmt = stmt.where(
                    ProfileRuntimeModel.profile_id > after_profile_id
                )
            rows = (await session.execute(stmt)).all()
            result: list[ProfileRuntime] = []
            for m, display_number, disable_idle_sleep in rows:
                if display_number is None:
                    raise RuntimeError(
                        "Profile is missing its display number"
                    )
                result.append(
                    self._to_domain_runtime(
                        m,
                        display_number=display_number,
                        disable_idle_sleep=bool(disable_idle_sleep),
                    )
                )
            return result

    async def bind_runtime_instance(
        self,
        profile_id: str,
        runtime_instance_id: str,
        config_version: int = 1,
        expected_current_instance: str | None = None,
    ) -> ProfileRuntime | None:
        """Supervisor binds container instance with applied config version.

        Marks observed starting under write_transaction.
        """
        now = utc_now_iso()
        async with self._session_maker() as session, write_transaction(session):
            m = await session.get(ProfileRuntimeModel, profile_id)
            if not m:
                return None

            # Validate config_version exists for this profile
            v_exists = (
                await session.execute(
                    select(1).where(
                        ProfileConfigVersionModel.profile_id == profile_id,
                        ProfileConfigVersionModel.version == config_version,
                    )
                )
            ).scalar()
            if not v_exists:
                raise InvalidConfigVersionError(
                    f"Config version {config_version} does not exist "
                    f"for profile {profile_id}"
                )

            # Idempotent re-bind of same instance
            if m.runtime_instance_id == runtime_instance_id:
                if m.config_version != config_version:
                    raise InvalidConfigVersionError(
                        f"Cannot change bound config_version for existing "
                        f"instance {runtime_instance_id} from {m.config_version} "
                        f"to {config_version}"
                    )
                # MUST NOT regress observed_state from running back to starting!
                return await self._runtime_with_number(session, m)

            # Check if runtime_instance_id was previously bound or exited
            prev_seen = (
                await session.execute(
                    select(1).where(
                        RuntimeEventModel.profile_id == profile_id,
                        RuntimeEventModel.runtime_instance_id == runtime_instance_id,
                    )
                )
            ).scalar()
            if prev_seen:
                raise InstanceConflictError(
                    f"Cannot bind stale instance {runtime_instance_id}: "
                    "instance was already superseded"
                )

            # Active instance guard: cannot overwrite an already active instance
            # unless expected_current_instance matches!
            if (
                m.runtime_instance_id is not None
                and m.observed_state in ("starting", "running")
                and (
                    expected_current_instance is None
                    or expected_current_instance != m.runtime_instance_id
                )
            ):
                raise InstanceConflictError(
                    f"Cannot bind instance {runtime_instance_id}: profile "
                    f"currently has active instance {m.runtime_instance_id}"
                )

            m.runtime_instance_id = runtime_instance_id
            m.config_version = config_version
            m.observed_state = "starting"
            m.backoff_started_at = None
            m.next_retry_at = None
            m.updated_at = now

            # Record bind lifecycle event
            session.add(
                RuntimeEventModel(
                    event_id=f"bind_{uuid.uuid4().hex}",
                    profile_id=profile_id,
                    runtime_instance_id=runtime_instance_id,
                    event_type="lifecycle",
                    exit_code=None,
                    exit_reason=None,
                    config_version=config_version,
                    payload=json.dumps({"action": "bind"}),
                    created_at=now,
                )
            )

        return await self.get_runtime(profile_id)

    async def get_preview_policy(self, profile_id: str) -> tuple[bool, int] | None:
        """Return (enabled, epoch) for the API-authoritative preview policy."""
        async with self._session_maker() as session:
            profile = await session.get(ProfileModel, profile_id)
            if profile is None:
                return None
            return profile.capture_preview, profile.capture_preview_epoch

    async def record_preview_capture(
        self,
        profile_id: str,
        captured_at: str,
        runtime_instance_id: str,
        policy_epoch: int,
    ) -> bool:
        """Persist preview_captured_at only for a live policy epoch and instance.

        Revocations, epoch bumps and stale instance callbacks are dropped, so a
        late write can never resurrect a deleted preview (t040 AC-004).
        """
        async with self._session_maker() as session, write_transaction(session):
            profile = await session.get(ProfileModel, profile_id)
            runtime = await session.get(ProfileRuntimeModel, profile_id)
            if (
                profile is None
                or runtime is None
                or not profile.capture_preview
                or profile.capture_preview_epoch != policy_epoch
                or runtime.runtime_instance_id != runtime_instance_id
            ):
                return False
            # t113 AC-002: monotonic watermark — a late/retried report of
            # an older frame must not move the timestamp backwards.
            current = runtime.preview_captured_at
            if current is not None and captured_at < current:
                return True  # already persisted a newer frame; idempotent ACK
            runtime.preview_captured_at = captured_at
            return True

    async def clear_preview_capture(self, profile_id: str) -> None:
        async with self._session_maker() as session, write_transaction(session):
            runtime = await session.get(ProfileRuntimeModel, profile_id)
            if runtime is not None:
                runtime.preview_captured_at = None

    async def report_observed_state(
        self,
        profile_id: str,
        runtime_instance_id: str,
        observed_state: str,
        config_version: int | None = None,
        reason: str | None = None,
        *,
        browser_product: str | None = None,
        browser_user_agent: str | None = None,
    ) -> ProfileRuntime | None:
        """Supervisor reports authoritative observed state for an instance.

        Observation is the only lifecycle authority: a terminal error keeps the
        user's running intent, counts one failure and releases the instance so
        the recovery coordinator can start a fresh generation. A clean browser
        close (``reason="normal_exit"``) clears running intent like a user stop.
        """
        now = utc_now_iso()
        async with self._session_maker() as session, write_transaction(session):
            m = await session.get(ProfileRuntimeModel, profile_id)
            if not m or m.runtime_instance_id != runtime_instance_id:
                return None
            if config_version is not None and config_version != m.config_version:
                raise InvalidConfigVersionError(
                    f"Reported config_version {config_version} does not "
                    f"match instance's bound version {m.config_version}"
                )
            previous = m.observed_state
            m.observed_state = observed_state
            if observed_state == "running":
                m.last_started_at = now
                m.backoff_started_at = None
                m.next_retry_at = None
                if browser_product is not None:
                    m.browser_product = browser_product
                if browser_user_agent is not None:
                    m.browser_user_agent = browser_user_agent
            elif observed_state in ("stopped", "error"):
                m.last_stopped_at = now
                m.browser_product = None
                m.browser_user_agent = None
            observation_id = f"observed_error:{runtime_instance_id}"
            already_counted = (
                previous == "error" or m.last_exit_event_id == observation_id
            )
            if observed_state == "error" and not already_counted:
                m.failure_count += 1
                m.last_exit_event_id = f"observed_error:{runtime_instance_id}"
                if m.failure_count >= BLOCK_AFTER_RUNTIME_FAILURES:
                    m.restart_blocked = True
                if m.desired_state == "running":
                    m.last_error = (
                        "Runtime start failed; retry required"
                        if m.restart_blocked
                        else "Runtime start failed"
                    )
                    m.last_error_intent_generation = m.intent_generation
                    m.last_error_config_version = m.config_version
                m.runtime_instance_id = None
                m.backoff_started_at = now
                if m.failure_count <= len(AUTO_RETRY_DELAYS):
                    m.next_retry_at = (
                        datetime.fromisoformat(now)
                        + timedelta(seconds=AUTO_RETRY_DELAYS[m.failure_count - 1])
                    ).isoformat()
                else:
                    m.next_retry_at = None
                session.add(
                    RuntimeEventModel(
                        event_id=f"observed_error:{runtime_instance_id}",
                        profile_id=profile_id,
                        runtime_instance_id=runtime_instance_id,
                        event_type="lifecycle",
                        exit_code=None,
                        exit_reason=reason,
                        config_version=m.config_version,
                        payload=json.dumps(
                            {"source": "supervisor_observation", "reason": reason}
                        ),
                        created_at=now,
                    )
                )
            elif observed_state == "stopped":
                m.runtime_instance_id = None
                if reason == "normal_exit" and m.desired_state == "running":
                    m.desired_state = "stopped"
                    m.desired_state_source = "manual"
                    m.failure_count = 0
            m.updated_at = now
            return await self._runtime_with_number(session, m)

    async def _allow_idle_sleep_in_tx(
        self,
        session: AsyncSession,
        profile_id: str,
        runtime_model: ProfileRuntimeModel,
        expected_intent_generation: int | None,
    ) -> bool:
        """Authoritative transactional fence for source='idle_sleep' (t113/t119)."""
        # A sleep intent without an authoritative generation is a guess, not an
        # intent. It must not override a newer manual start/stop, nor sleep
        # when globally disabled or exempted per profile in the same transaction.
        if expected_intent_generation is None:
            return False
        if (runtime_model.intent_generation or 0) != expected_intent_generation:
            return False
        if (
            runtime_model.desired_state == "stopped"
            and getattr(runtime_model, "desired_state_source", "manual") == "manual"
        ):
            return False
        profile_row = await session.get(ProfileModel, profile_id)
        if profile_row is None or bool(getattr(profile_row, "disable_idle_sleep", False)):
            return False
        existing_models = await self._load_settings_models_in_tx(session)
        _, policy = self._parse_settings_values(
            {k: m.value for k, m in existing_models.items()}
        )
        return policy.enabled

    async def set_desired_state(
        self,
        profile_id: str,
        desired_state: str,
        *,
        operation_id: str | None = None,
        source: str = "manual",
        expected_intent_generation: int | None = None,
        commit_guard: Callable[[], bool] | None = None,
    ) -> ProfileRuntime | None:
        """Set desired state with explicit intent provenance (manual/idle_sleep/wake).

        Replay of same operation_id returns state without resetting failures.
        Manual stop always takes priority over idle_sleep, and an in-flight
        idle_sleep fenced by ``expected_intent_generation`` never overrides a
        newer manual start.
        """
        if source not in ("manual", "idle_sleep", "wake"):
            raise ValueError(f"Unsupported desired_state source: {source!r}")
        now = utc_now_iso()
        sig_hash = _hash_request(
            "set_desired_state",
            profile_id,
            {"desired_state": desired_state, "source": source},
        )

        try:
            async with self._session_maker() as session, write_transaction(session):
                m = await session.get(ProfileRuntimeModel, profile_id)
                if not m:
                    return None

                if operation_id:
                    audit = await self._match_operation_audit(
                        session, operation_id, sig_hash
                    )
                    if audit is not None:
                        # Idempotent replay: return current state without resetting failures
                        return await self._runtime_with_number(session, m)

                    session.add(
                        AuditEventModel(
                            id=operation_id,
                            entity_type="profile_runtime",
                            entity_id=profile_id,
                            action="set_desired_state",
                            actor="system",
                            details=json.dumps(
                                {
                                    "sig_hash": sig_hash,
                                    "desired_state": desired_state,
                                    "source": source,
                                }
                            ),
                            created_at=now,
                        )
                    )

                if source == "idle_sleep":
                    if not await self._allow_idle_sleep_in_tx(
                        session, profile_id, m, expected_intent_generation
                    ):
                        return await self._runtime_with_number(session, m)
                elif source == "wake":
                    if (
                        desired_state != "running"
                        or m.desired_state != "stopped"
                        or getattr(m, "desired_state_source", "manual") != "idle_sleep"
                    ):
                        return await self._runtime_with_number(session, m)
                    if (
                        expected_intent_generation is not None
                        and (m.intent_generation or 0) != expected_intent_generation
                    ):
                        return await self._runtime_with_number(session, m)

                # Fresh manual user intent: an errored profile with no bound
                # instance converges to stopped when the user asks it to stop
                # (t035 AC-011).
                # t115: every user intent write advances the generation, so a
                # retry is a fresh intent and the previous intent's error becomes
                # invisible on read. There is no explicit error clear path.
                m.intent_generation = (m.intent_generation or 0) + 1
                m.desired_state = desired_state
                m.desired_state_source = source
                if desired_state == "running":
                    m.failure_count = 0
                    m.restart_blocked = False
                    m.backoff_started_at = None
                    m.next_retry_at = None
                elif (
                    desired_state == "stopped"
                    and m.observed_state == "error"
                    and m.runtime_instance_id is None
                ):
                    m.observed_state = "stopped"
                    m.last_stopped_at = now
                m.updated_at = now
                if commit_guard is not None and not commit_guard():
                    # Raise inside write_transaction so SQLAlchemy rolls the
                    # transaction back before any idle_sleep stopped state is
                    # durable.
                    raise _CommitGuardFailed
            return await self.get_runtime(profile_id)
        except _CommitGuardFailed:
            return await self.get_runtime(profile_id)

    async def consume_runtime_event(self, event: RuntimeEvent) -> str:
        """Process runtime event atomically.

        Matches bound config version and handles parallel duplicates.
        """
        now = utc_now_iso()

        if event.event_type == "exit" and event.exit_code is None:
            raise ValueError("exit_code cannot be None for exit event")

        try:
            async with self._session_maker() as session, write_transaction(session):
                # 1. Deduplication check by event_id
                existing_event = await session.get(RuntimeEventModel, event.event_id)
                if existing_event:
                    return "duplicate"

                # 2. Find profile runtime
                rt = await session.get(ProfileRuntimeModel, event.profile_id)
                if not rt:
                    return "profile_not_found"

                # 3. Instance guard: reject events from older instances
                if rt.runtime_instance_id != event.runtime_instance_id:
                    session.add(
                        RuntimeEventModel(
                            event_id=event.event_id,
                            profile_id=event.profile_id,
                            runtime_instance_id=event.runtime_instance_id,
                            event_type=event.event_type,
                            exit_code=event.exit_code,
                            exit_reason=event.exit_reason,
                            config_version=event.config_version,
                            payload=json.dumps(event.payload),
                            created_at=now,
                        )
                    )
                    return "stale_instance"

                # 4. Bound config version match: event must match bound version!
                if event.config_version != rt.config_version:
                    session.add(
                        RuntimeEventModel(
                            event_id=event.event_id,
                            profile_id=event.profile_id,
                            runtime_instance_id=event.runtime_instance_id,
                            event_type=event.event_type,
                            exit_code=event.exit_code,
                            exit_reason=event.exit_reason,
                            config_version=event.config_version,
                            payload=json.dumps(event.payload),
                            created_at=now,
                        )
                    )
                    return "invalid_config_version"

                # 5. Events are diagnostics only. Lifecycle authority comes from
                # the Supervisor's Docker/Agent observations, never from files
                # writable by the sandboxed Profile.
                session.add(
                    RuntimeEventModel(
                        event_id=event.event_id,
                        profile_id=event.profile_id,
                        runtime_instance_id=event.runtime_instance_id,
                        event_type=event.event_type,
                        exit_code=event.exit_code,
                        exit_reason=event.exit_reason,
                        config_version=event.config_version,
                        payload=json.dumps(event.payload),
                        created_at=now,
                    )
                )
                return "applied"
        except IntegrityError:
            # Concurrent race on duplicate event_id PK: check if already committed
            async with self._session_maker() as read_session:
                existing = await read_session.get(RuntimeEventModel, event.event_id)
                if existing:
                    return "duplicate"
            raise

    async def _runtime_with_number(self, session, m):
        profile = await session.get(ProfileModel, m.profile_id)
        if profile is None or profile.display_number is None:
            raise RuntimeError("Profile is missing its display number")
        return self._to_domain_runtime(
            m,
            display_number=profile.display_number,
            disable_idle_sleep=bool(profile.disable_idle_sleep),
        )

    @staticmethod
    def _to_domain_runtime(
        m: ProfileRuntimeModel,
        *,
        display_number: int,
        disable_idle_sleep: bool = False,
    ) -> ProfileRuntime:
        return ProfileRuntime(
            profile_id=m.profile_id,
            display_number=display_number,
            desired_state=m.desired_state,  # type: ignore
            observed_state=m.observed_state,  # type: ignore
            runtime_instance_id=m.runtime_instance_id,
            config_version=m.config_version,
            failure_count=m.failure_count,
            restart_blocked=m.restart_blocked,
            last_exit_event_id=m.last_exit_event_id,
            last_started_at=m.last_started_at,
            last_stopped_at=m.last_stopped_at,
            browser_product=m.browser_product,
            browser_user_agent=m.browser_user_agent,
            backoff_started_at=m.backoff_started_at,
            next_retry_at=m.next_retry_at,
            preview_captured_at=m.preview_captured_at,
            state_revision=m.state_revision or 0,
            intent_generation=m.intent_generation or 0,
            desired_state_source=getattr(m, "desired_state_source", "manual"),
            disable_idle_sleep=disable_idle_sleep,
            last_error=m.last_error,
            last_error_intent_generation=m.last_error_intent_generation,
            last_error_config_version=m.last_error_config_version,
            updated_at=m.updated_at,
        )

    @staticmethod
    def _to_domain_snapshot(m: ProfileConfigVersionModel) -> ConfigVersionSnapshot:
        parsed = json.loads(m.snapshot)
        cfg = parsed["config"] if isinstance(parsed, dict) and "config" in parsed else parsed
        proxy_credential_revision = (
            parsed.get("proxy_credential_revision")
            if isinstance(parsed, dict)
            else None
        )
        return ConfigVersionSnapshot(
            id=m.id,
            profile_id=m.profile_id,
            version=m.version,
            config=cfg,
            proxy_credential_revision=proxy_credential_revision,
            created_at=m.created_at,
        )

    @staticmethod
    def _to_domain_profile(m: ProfileModel) -> Profile:
        cfg = ProfileRepository._profile_config_from_model(m)
        if m.display_number is None:
            # t056 A21: display_number is NOT NULL since 0009; a NULL row
            # is a corrupt database, never a defaultable 1.
            raise RuntimeError(
                f"Profile {m.id} is missing its display number"
            )
        return Profile(
            id=m.id,
            display_number=m.display_number,
            config=cfg,
            user_data_dir=m.user_data_dir,
            sort_order=m.sort_order,
            current_config_version=m.current_config_version,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    # ---- Groups (t035 AC-003) -------------------------------------------

    @staticmethod
    def _to_domain_group(m: ProfileGroupModel) -> GroupResponse:
        return GroupResponse(
            id=m.id,
            name=m.name,
            color=m.color,  # type: ignore
            sort_order=m.sort_order,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    async def list_groups(self) -> list[GroupResponse]:
        async with self._session_maker() as session:
            stmt = select(ProfileGroupModel).order_by(
                ProfileGroupModel.sort_order.asc(), ProfileGroupModel.created_at.asc()
            )
            result = await session.execute(stmt)
            return [self._to_domain_group(m) for m in result.scalars().all()]

    async def list_groups_page(
        self,
        *,
        search: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> CollectionPage[GroupResponse]:
        """Bounded, server-filtered group page (t076 AC-001/AC-007)."""
        page, page_size = self._clamp_page(page, page_size)
        async with self._session_maker() as session:
            base = select(ProfileGroupModel)
            if search:
                base = base.where(
                    ProfileGroupModel.name.ilike(
                        f"%{self._escape_like(search)}%", escape="\\"
                    )
                )
            total = (
                await session.execute(
                    select(func.count()).select_from(base.subquery())
                )
            ).scalar_one()
            models = (
                await session.execute(
                    base.order_by(
                        ProfileGroupModel.sort_order.asc(),
                        ProfileGroupModel.created_at.asc(),
                        ProfileGroupModel.id.asc(),
                    )
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()
            return CollectionPage(
                items=[self._to_domain_group(m) for m in models],
                total=total,
                page=page,
                page_size=page_size,
            )

    async def list_group_candidates(
        self, search: str = "", limit: int = 20
    ) -> list[CandidateEntry]:
        """Bounded name search over groups (t076 AC-006)."""
        limit = min(50, max(1, limit))
        async with self._session_maker() as session:
            stmt = select(ProfileGroupModel.id, ProfileGroupModel.name)
            if search:
                stmt = stmt.where(
                    ProfileGroupModel.name.ilike(
                        f"%{self._escape_like(search)}%", escape="\\"
                    )
                )
            rows = (
                await session.execute(
                    stmt.order_by(
                        ProfileGroupModel.name.asc(), ProfileGroupModel.id.asc()
                    ).limit(limit)
                )
            ).all()
            return [CandidateEntry(id=r[0], name=r[1]) for r in rows]

    async def get_group(self, group_id: str) -> GroupResponse | None:
        """One group by id (t056 A28: reference validation)."""
        async with self._session_maker() as session:
            model = await session.get(ProfileGroupModel, group_id)
            if model is None:
                return None
            return self._to_domain_group(model)

    async def create_group(
        self, name: str, color: str, sort_order: int, *, operation_id: str | None = None,
        _allow_rebuild: bool = True,
    ) -> GroupResponse:
        """Create a group (t056 A23: replayable via Idempotency-Key, like
        create_profile).  A replay returns the first group; a replay after
        deletion restores the same id."""
        now = utc_now_iso()
        payload = {"name": name, "color": color, "sort_order": sort_order}
        sig_hash = _hash_request("create_group", "", payload)
        gid = str(uuid.uuid4())
        audit_recorded = False
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    audit_recorded = True
                    existing = await session.get(ProfileGroupModel, audit.entity_id)
                    if existing is not None:
                        return self._to_domain_group(existing)
                    gid = audit.entity_id
                model = ProfileGroupModel(
                    id=gid,
                    name=name,
                    color=color,
                    sort_order=sort_order,
                    created_at=now,
                    updated_at=now,
                )
                session.add(model)
                if operation_id and not audit_recorded:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="group",
                        entity_id=gid,
                        action="create_group",
                        sig_hash=sig_hash,
                        now=now,
                        extra={"name": name},
                    )
            return self._to_domain_group(model)
        except IntegrityError as exc:
            # A concurrent submission of the same operation won the commit
            # race: resolve through the same audit contract.
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    existing = await session.get(ProfileGroupModel, audit.entity_id)
                    if existing is not None:
                        return self._to_domain_group(existing)
                    # The recorded entity was deleted: rebuild it under
                    # the same id — unless the name is now taken by
                    # another entity (t056_code_f002). Re-inserting
                    # would hit the same unique-name constraint again,
                    # so an unconditional retry recurses until
                    # RecursionError and surfaces as 500 instead of a
                    # clean 409 group_name_in_use. A rebuild is
                    # attempted at most once.
                    name_taken = (
                        await session.execute(
                            select(ProfileGroupModel.id)
                            .where(ProfileGroupModel.name == name)
                            .limit(1)
                        )
                    ).scalars().first() is not None
                    if name_taken or not _allow_rebuild:
                        raise ValueError("group name already exists") from exc
                    return await self.create_group(
                        name,
                        color,
                        sort_order,
                        operation_id=operation_id,
                        _allow_rebuild=False,
                    )
            raise ValueError("group name already exists") from exc

    async def update_group(
        self, group_id: str, patch: dict[str, Any], *, operation_id: str | None = None
    ) -> GroupResponse | None:
        """Update a group (t056 A23: replayable via Idempotency-Key)."""
        now = utc_now_iso()
        sig_hash = _hash_request("update_group", group_id, {"patch": patch})
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    model = await session.get(ProfileGroupModel, group_id)
                    if model is None:
                        return None
                    return self._to_domain_group(model)
                model = await session.get(ProfileGroupModel, group_id)
                if model is None:
                    return None
                for key, value in patch.items():
                    setattr(model, key, value)
                model.updated_at = now
                if operation_id:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="group",
                        entity_id=group_id,
                        action="update_group",
                        sig_hash=sig_hash,
                        now=now,
                    )
                return self._to_domain_group(model)
        except IntegrityError as exc:
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    model = await session.get(ProfileGroupModel, group_id)
                    if model is not None:
                        return self._to_domain_group(model)
                    return None
            raise ValueError("group name already exists") from exc

    async def delete_group(
        self, group_id: str, *, operation_id: str | None = None
    ) -> bool:
        """Delete a group (t056 A23: replayable via Idempotency-Key — a
        replay returns the recorded success, not 404)."""
        now = utc_now_iso()
        sig_hash = _hash_request("delete_group", group_id, {})
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    return True
                model = await session.get(ProfileGroupModel, group_id)
                if model is None:
                    return False
                await session.delete(model)
                if operation_id:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="group",
                        entity_id=group_id,
                        action="delete_group",
                        sig_hash=sig_hash,
                        now=now,
                    )
                return True
        except IntegrityError:
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    return True
            raise

    async def reorder_groups(self, ordered_ids: list[str]) -> list[GroupResponse]:
        now = utc_now_iso()
        async with self._session_maker() as session, write_transaction(session):
            for index, group_id in enumerate(ordered_ids):
                model = await session.get(ProfileGroupModel, group_id)
                if model is None:
                    raise ValueError(f"unknown group {group_id}")
                model.sort_order = index
                model.updated_at = now
        return await self.list_groups()

    # ---- Proxies (t035 AC-004 / AC-005 / AC-006) -----------------------

    @staticmethod
    def _to_domain_proxy(
        m: ProxyModel,
        used_by_count: int,
        observation: EgressObservation | None = None,
    ) -> ProxyResponse:
        endpoint = ProxyEndpoint(
            scheme=m.scheme,  # type: ignore[arg-type]
            host=m.host,
            port=m.port,
            username=m.username,
            password=None,
        )
        return ProxyResponse(
            id=m.id,
            name=m.name,
            scheme=m.scheme,  # type: ignore
            host=m.host,
            port=m.port,
            username=m.username,
            has_password=bool(m.password),
            credential_revision=m.credential_revision,
            proxy_url=endpoint.redacted_link(),
            country_code=observation.country_code if observation else None,
            country_name=observation.country_name if observation else None,
            city=observation.city if observation else None,
            egress_ip=observation.egress_ip if observation else None,
            observation_status=observation.status if observation else "unknown",  # type: ignore[arg-type]
            latency_ms=observation.latency_ms if observation else None,
            observation_error_code=observation.error_code if observation else None,
            observed_at=observation.observed_at.isoformat()
            if observation and observation.observed_at
            else None,
            region_label=m.region_label,
            notes=m.notes,
            used_by_count=used_by_count,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )

    @staticmethod
    def _observation_to_domain(m: ProxyEgressObservationModel) -> EgressObservation:
        def _parse(value: str | None) -> datetime.datetime | None:
            return datetime.fromisoformat(value) if value else None

        return EgressObservation(
            proxy_id=m.proxy_id,
            endpoint_fingerprint=m.endpoint_fingerprint,
            credential_revision=m.credential_revision,
            perspective=m.perspective,
            egress_ip=m.egress_ip,
            country_code=m.country_code,
            country_name=m.country_name,
            city=m.city,
            latency_ms=m.latency_ms,
            source=m.source,
            status=m.status,  # type: ignore[arg-type]
            error_code=m.error_code,
            observed_at=_parse(m.observed_at),
        )

    @staticmethod
    def _visible_observation(
        obs: EgressObservation, proxy: ProxyModel
    ) -> EgressObservation | None:
        """Apply the endpoint-identity rule to one row: every status is
        surfaced only while it belongs to the proxy's present endpoint and
        credential revision.  An ``ok`` row without egress IP / country is
        invalid; pending and failed rows carry no geography (t105, t118)."""
        if observation_is_current(
            obs, proxy.endpoint_fingerprint, proxy.credential_revision
        ):
            return obs
        return None

    async def _current_observation(
        self, session: AsyncSession, proxy: ProxyModel
    ) -> EgressObservation | None:
        """Newest observation that still belongs to the proxy's present
        endpoint fingerprint and credential revision.  Endpoint / credential
        change invalidates older rows; observations do not expire."""
        stmt = (
            select(ProxyEgressObservationModel)
            .where(
                ProxyEgressObservationModel.proxy_id == proxy.id,
                ProxyEgressObservationModel.endpoint_fingerprint
                == proxy.endpoint_fingerprint,
                ProxyEgressObservationModel.credential_revision
                == proxy.credential_revision,
            )
            .order_by(
                ProxyEgressObservationModel.observed_at.desc(),
                ProxyEgressObservationModel.created_at.desc(),
                ProxyEgressObservationModel.id.desc(),
            )
            .limit(1)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        obs = self._observation_to_domain(row)
        return self._visible_observation(obs, proxy)

    async def _current_observations(
        self, session: AsyncSession, models: list[ProxyModel]
    ) -> dict[str, EgressObservation | None]:
        """Current observation per proxy in a single bounded query
        (code f005/f007).

        The per-row ``_current_observation`` inside ``list_proxies`` was
        one SELECT per proxy; this fetches every proxy's latest row with
        one bounded identity-filtered query.  The first batch version
        fetched *all* history rows and picked the latest in Python, so the
        transfer grew with history (code f007).  The query below keeps only
        rows matching each proxy's present endpoint fingerprint and
        credential revision, ranks them per proxy with ``ROW_NUMBER()`` and
        returns one row per proxy, with the same ordering as the single-row
        path (``observed_at`` desc, ``created_at`` desc; ``id`` desc only
        breaks exact ties deterministically).
        """
        result: dict[str, EgressObservation | None] = {m.id: None for m in models}
        if not models:
            return result
        ranked = (
            select(
                ProxyEgressObservationModel.id,
                func.row_number()
                .over(
                    partition_by=ProxyEgressObservationModel.proxy_id,
                    order_by=[
                        ProxyEgressObservationModel.observed_at.desc(),
                        ProxyEgressObservationModel.created_at.desc(),
                        ProxyEgressObservationModel.id.desc(),
                    ],
                )
                .label("rn"),
            )
            .join(
                ProxyModel,
                ProxyModel.id == ProxyEgressObservationModel.proxy_id,
            )
            .where(
                ProxyEgressObservationModel.proxy_id.in_(
                    [m.id for m in models]
                ),
                ProxyEgressObservationModel.endpoint_fingerprint
                == ProxyModel.endpoint_fingerprint,
                ProxyEgressObservationModel.credential_revision
                == ProxyModel.credential_revision,
            )
            .subquery()
        )
        stmt = select(ProxyEgressObservationModel).where(
            ProxyEgressObservationModel.id.in_(
                select(ranked.c.id).where(ranked.c.rn == 1)
            )
        )
        rows = (await session.execute(stmt)).scalars().all()
        by_id = {m.id: m for m in models}
        for row in rows:
            obs = self._observation_to_domain(row)
            result[row.proxy_id] = self._visible_observation(
                obs, by_id[row.proxy_id]
            )
        return result

    async def _proxy_reference_map(
        self, session: AsyncSession, proxy_ids: set[str] | None = None
    ) -> dict[str, dict[str, str]]:
        """Batch proxy -> {profile_id: kind} for ALL proxies at once (t076
        AC-004/AC-005).

        Old shape: ``list_proxies`` called ``_proxy_used_by`` per proxy,
        which re-scanned every runtime row and re-queried every bound
        version per proxy — 2 + P x (2 + R) SELECTs (p121).  This runs
        exactly three SELECTs no matter how many proxies or bindings
        exist: current references, all runtime rows, and the bound
        config versions for those runtimes in one ``IN`` query.  The
        union semantics are unchanged: a bound-only reference still
        counts and still blocks deletion; a profile referencing the
        same proxy both ways appears once with kind ``both``.
        """
        result: dict[str, dict[str, str]] = {}

        def _mark(proxy_id: str | None, profile_id: str, kind: str) -> None:
            if not proxy_id:
                return
            if proxy_ids is not None and proxy_id not in proxy_ids:
                return
            per_proxy = result.setdefault(proxy_id, {})
            prev = per_proxy.get(profile_id)
            if prev is None:
                per_proxy[profile_id] = kind
            elif prev != kind:
                per_proxy[profile_id] = "both"

        current_rows = (
            await session.execute(
                select(ProfileModel.id, ProfileModel.proxy_id).where(
                    ProfileModel.proxy_id.is_not(None)
                )
            )
        ).all()
        for profile_id, proxy_id in current_rows:
            _mark(proxy_id, profile_id, "current")

        runtimes = (
            await session.execute(select(ProfileRuntimeModel))
        ).scalars().all()
        if runtimes:
            versions = (
                await session.execute(
                    select(ProfileConfigVersionModel).where(
                        tuple_(
                            ProfileConfigVersionModel.profile_id,
                            ProfileConfigVersionModel.version,
                        ).in_(
                            [(rt.profile_id, rt.config_version) for rt in runtimes]
                        )
                    )
                )
            ).scalars().all()
            for version in versions:
                parsed = json.loads(version.snapshot)
                cfg = (
                    parsed.get("config", parsed)
                    if isinstance(parsed, dict)
                    else parsed
                )
                if isinstance(cfg, dict):
                    _mark(cfg.get("proxy_id"), version.profile_id, "bound")
        return result

    async def _proxy_used_by_current(
        self,
        session: AsyncSession,
        proxy_id: str,
        refs: dict[str, dict[str, str]] | None = None,
    ) -> set[str]:
        """Profiles whose CURRENT config references the proxy.

        t076 review f005: pass an already-computed reference map to
        share one map across the callers of a single request instead
        of re-scanning the whole map per helper."""
        if refs is None:
            refs = await self._proxy_reference_map(session, {proxy_id})
        return {
            pid
            for pid, kind in refs.get(proxy_id, {}).items()
            if kind in ("current", "both")
        }

    async def _proxy_used_by_bound(
        self,
        session: AsyncSession,
        proxy_id: str,
        refs: dict[str, dict[str, str]] | None = None,
    ) -> set[str]:
        """Profiles whose RUNNING bound version snapshot references the proxy."""
        if refs is None:
            refs = await self._proxy_reference_map(session, {proxy_id})
        return {
            pid
            for pid, kind in refs.get(proxy_id, {}).items()
            if kind in ("bound", "both")
        }

    async def _proxy_used_by(
        self,
        session: AsyncSession,
        proxy_id: str,
        refs: dict[str, dict[str, str]] | None = None,
    ) -> list[str]:
        """Profiles whose current config OR runtime-bound version reference it.

        Union semantics are kept for delete-refusal and the used_by count:
        a bound-only reference still blocks deletion (t056 A17).
        """
        if refs is None:
            refs = await self._proxy_reference_map(session, {proxy_id})
        return sorted(refs.get(proxy_id, {}))

    async def _proxy_used_by_bound_only(
        self,
        session: AsyncSession,
        proxy_id: str,
        refs: dict[str, dict[str, str]] | None = None,
    ) -> list[str]:
        """Profiles whose ONLY reference is in a running bound version.

        t056 A17: a password change on this proxy sends these profiles a
        runtime event only — no new config version.
        """
        if refs is None:
            refs = await self._proxy_reference_map(session, {proxy_id})
        return sorted(
            pid
            for pid, kind in refs.get(proxy_id, {}).items()
            if kind == "bound"
        )

    async def get_proxy_used_by(self, proxy_id: str) -> list[ProxyUsedByEntry]:
        """Used-by detail with kind labels, from the same union the count
        and delete protection use (t076 AC-004)."""
        async with self._session_maker() as session:
            refs = await self._proxy_reference_map(session, {proxy_id})
            per_proxy = refs.get(proxy_id, {})
            if not per_proxy:
                return []
            names = dict(
                (
                    await session.execute(
                        select(ProfileModel.id, ProfileModel.name).where(
                            ProfileModel.id.in_(list(per_proxy))
                        )
                    )
                ).all()
            )
            # t098: each referenced profile's observed state travels
            # with the reference data (one bounded SELECT for the
            # entry set); a missing runtime row stays an explicit
            # ``None`` instead of a guessed state.
            states = dict(
                (
                    await session.execute(
                        select(
                            ProfileRuntimeModel.profile_id,
                            ProfileRuntimeModel.observed_state,
                        ).where(
                            ProfileRuntimeModel.profile_id.in_(list(per_proxy))
                        )
                    )
                ).all()
            )
            return [
                ProxyUsedByEntry(
                    profile_id=pid,
                    name=names.get(pid, pid),
                    kind=kind,  # type: ignore[arg-type]
                    observed_state=states.get(pid),  # type: ignore[arg-type]
                )
                for pid, kind in sorted(per_proxy.items())
            ]

    async def list_proxies(self) -> list[ProxyResponse]:
        async with self._session_maker() as session:
            models = (
                await session.execute(select(ProxyModel))
            ).scalars().all()
            observations = await self._current_observations(session, models)
            refs = await self._proxy_reference_map(session)
            return [
                self._to_domain_proxy(
                    m,
                    len(refs.get(m.id, {})),
                    observations[m.id],
                )
                for m in models
            ]

    async def get_proxy(self, proxy_id: str) -> ProxyResponse | None:
        async with self._session_maker() as session:
            m = await session.get(ProxyModel, proxy_id)
            if m is None:
                return None
            return self._to_domain_proxy(
                m,
                len(await self._proxy_used_by(session, proxy_id)),
                await self._current_observation(session, m),
            )

    def _latest_observation_geo_subquery(self):
        """Latest current-identity observation geo per proxy (t076, t105,
        t118).

        Same recency order as ``_current_observations``.  Only rows whose
        endpoint fingerprint and credential revision match the proxy row
        participate, so a late result from an old endpoint/credential never
        surfaces here either.  Ranking all matching rows (not just rows with
        geography) keeps this in step with the list: a newer pending /
        failed row hides an older ok row's country until the next successful
        observation.  Observations never expire, so no time filter applies.
        """
        ranked = (
            select(
                ProxyEgressObservationModel.proxy_id,
                ProxyEgressObservationModel.status,
                ProxyEgressObservationModel.country_code,
                ProxyEgressObservationModel.country_name,
                ProxyEgressObservationModel.city,
                func.row_number()
                .over(
                    partition_by=ProxyEgressObservationModel.proxy_id,
                    order_by=[
                        ProxyEgressObservationModel.observed_at.desc(),
                        ProxyEgressObservationModel.created_at.desc(),
                        ProxyEgressObservationModel.id.desc(),
                    ],
                )
                .label("rn"),
            )
            .join(
                ProxyModel,
                ProxyModel.id == ProxyEgressObservationModel.proxy_id,
            )
            .where(
                ProxyEgressObservationModel.endpoint_fingerprint
                == ProxyModel.endpoint_fingerprint,
                ProxyEgressObservationModel.credential_revision
                == ProxyModel.credential_revision,
            )
            .subquery()
        )
        return (
            select(
                ranked.c.proxy_id,
                ranked.c.country_code,
                ranked.c.country_name,
                ranked.c.city,
            )
            .where(
                ranked.c.rn == 1,
                ranked.c.status == "ok",
                ranked.c.country_code.is_not(None),
            )
            .subquery()
        )

    async def list_proxies_page(
        self,
        *,
        search: str | None = None,
        country_code: str | None = None,
        city: str | None = None,
        scheme: str | None = None,
        sort: str = "default",
        page: int = 1,
        page_size: int = 50,
    ) -> CollectionPage[ProxyResponse]:
        """Bounded, server-filtered proxy page (t076 AC-001/AC-006)."""
        page, page_size = self._clamp_page(page, page_size)
        async with self._session_maker() as session:
            base = select(ProxyModel)
            if search:
                term = f"%{self._escape_like(search)}%"
                geo = self._latest_observation_geo_subquery()
                geo_match = select(geo.c.proxy_id).where(
                    or_(
                        geo.c.country_name.ilike(term, escape="\\"),
                        geo.c.city.ilike(term, escape="\\"),
                    )
                )
                base = base.where(
                    or_(
                        ProxyModel.name.ilike(term, escape="\\"),
                        ProxyModel.host.ilike(term, escape="\\"),
                        ProxyModel.region_label.ilike(term, escape="\\"),
                        ProxyModel.id.in_(geo_match),
                    )
                )
            if scheme is not None:
                base = base.where(ProxyModel.scheme == scheme)
            if country_code is not None or city is not None:
                geo = self._latest_observation_geo_subquery()
                geo_filter = select(geo.c.proxy_id)
                if country_code is not None:
                    geo_filter = geo_filter.where(
                        geo.c.country_code == country_code
                    )
                if city is not None:
                    geo_filter = geo_filter.where(geo.c.city == city)
                base = base.where(ProxyModel.id.in_(geo_filter))
            total = (
                await session.execute(
                    select(func.count()).select_from(base.subquery())
                )
            ).scalar_one()
            order = (
                [ProxyModel.name.asc(), ProxyModel.id.asc()]
                if sort == "name"
                else [ProxyModel.created_at.desc(), ProxyModel.id.asc()]
            )
            models = (
                await session.execute(
                    base.order_by(*order)
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).scalars().all()
            observations = await self._current_observations(session, models)
            refs = await self._proxy_reference_map(
                session, {m.id for m in models}
            )
            return CollectionPage(
                items=[
                    self._to_domain_proxy(
                        m, len(refs.get(m.id, {})), observations[m.id]
                    )
                    for m in models
                ],
                total=total,
                page=page,
                page_size=page_size,
            )

    async def list_proxy_candidates(
        self, search: str = "", limit: int = 20
    ) -> list[ProxyCandidateEntry]:
        """Bounded name/host search over proxies (t076 AC-006)."""
        limit = min(50, max(1, limit))
        async with self._session_maker() as session:
            stmt = select(ProxyModel)
            if search:
                term = f"%{self._escape_like(search)}%"
                stmt = stmt.where(
                    or_(
                        ProxyModel.name.ilike(term, escape="\\"),
                        ProxyModel.host.ilike(term, escape="\\"),
                    )
                )
            models = (
                await session.execute(
                    stmt.order_by(ProxyModel.name.asc(), ProxyModel.id.asc())
                    .limit(limit)
                )
            ).scalars().all()
            observations = await self._current_observations(session, models)
            out: list[ProxyCandidateEntry] = []
            for m in models:
                obs = observations[m.id]
                out.append(
                    ProxyCandidateEntry(
                        id=m.id,
                        name=m.name,
                        country_code=obs.country_code if obs else None,
                        country_name=obs.country_name if obs else None,
                        city=obs.city if obs else None,
                    )
                )
            return out

    async def proxy_country_ranges(self) -> list[ProxyCountryRange]:
        """Country -> sorted city ranges from observations (t076 AC-006).

        t076 review f004 / t105: aggregate over the same current rows the
        collection filter uses (``_latest_observation_geo_subquery``): the
        newest row per proxy, which must be an ok observation with a country.
        A newer non-ok row hides older geography in both paths, so no filter
        ever offers a dead option that resolves to zero rows."""
        async with self._session_maker() as session:
            geo = self._latest_observation_geo_subquery()
            rows = (
                await session.execute(
                    select(
                        geo.c.country_code,
                        geo.c.country_name,
                        geo.c.city,
                    )
                )
            ).all()
        by_code: dict[str, ProxyCountryRange] = {}
        for code, name, city in rows:
            entry = by_code.setdefault(
                code,
                ProxyCountryRange(
                    country_code=code, country_name=name, cities=[]
                ),
            )
            if entry.country_name is None and name:
                entry.country_name = name
            if city and city not in entry.cities:
                entry.cities.append(city)
        for entry in by_code.values():
            entry.cities.sort()
        return [by_code[k] for k in sorted(by_code)]

    async def get_proxy_credentials(self, proxy_id: str) -> dict[str, Any] | None:
        """Raw connection + credentials for the Supervisor's Browser sandbox.

        Internal service-plane only: the password lives solely in the proxy
        library and is never returned by the public proxy API or written into
        a config-version snapshot.
        """
        async with self._session_maker() as session:
            m = await session.get(ProxyModel, proxy_id)
            if m is None:
                return None
            return {
                "scheme": m.scheme,
                "host": m.host,
                "port": m.port,
                "username": m.username,
                "password": m.password,
                "credential_revision": m.credential_revision,
            }

    async def get_proxy_endpoint(self, proxy_id: str) -> dict[str, Any] | None:
        """Endpoint + fingerprint for the egress probe runner (t052).

        Service-plane only: includes the password (the probe must present
        it to the upstream proxy).  Never returned by the public API.
        """
        async with self._session_maker() as session:
            m = await session.get(ProxyModel, proxy_id)
            if m is None:
                return None
            endpoint = ProxyEndpoint(
                scheme=m.scheme,  # type: ignore[arg-type]
                host=m.host,
                port=m.port,
                username=m.username,
                password=m.password,
            )
            return {
                "scheme": endpoint.scheme,
                "host": endpoint.host,
                "port": endpoint.port,
                "username": endpoint.username,
                "password": endpoint.password,
                "credential_revision": m.credential_revision,
                "endpoint_fingerprint": endpoint.fingerprint,
                "is_loopback": endpoint.is_loopback,
            }

    async def record_egress_observation(
        self, proxy_id: str, observation: EgressObservation
    ) -> EgressObservation:
        """Append one observation row (history is kept; currency is
        computed on read).  Returns the recorded observation."""
        now = utc_now_iso()
        model = ProxyEgressObservationModel(
            id=str(uuid.uuid4()),
            proxy_id=proxy_id,
            endpoint_fingerprint=observation.endpoint_fingerprint,
            credential_revision=observation.credential_revision,
            perspective=observation.perspective,
            egress_ip=observation.egress_ip,
            country_code=observation.country_code,
            country_name=observation.country_name,
            city=observation.city,
            latency_ms=observation.latency_ms,
            source=observation.source,
            status=observation.status,
            error_code=observation.error_code,
            observed_at=(
                observation.observed_at.isoformat()
                if observation.observed_at
                else now
            ),
            created_at=now,
        )
        async with self._session_maker() as session, write_transaction(session):
            session.add(model)
        return observation

    async def fail_latest_pending_observation(
        self, proxy_id: str, *, error_code: str
    ) -> bool:
        """Append a terminal failed row only when the newest observation is
        still pending.

        Used by runtime probe failure/rejection paths: a result that already
        reached ok/failed must never be overwritten by a later fallback
        record.  Returns whether a pending row was converged.
        """
        now = utc_now_iso()
        async with self._session_maker() as session, write_transaction(session):
            proxy = await session.get(ProxyModel, proxy_id)
            if proxy is None:
                return False
            stmt = (
                select(ProxyEgressObservationModel)
                .where(
                    ProxyEgressObservationModel.proxy_id == proxy_id,
                    ProxyEgressObservationModel.endpoint_fingerprint
                    == proxy.endpoint_fingerprint,
                    ProxyEgressObservationModel.credential_revision
                    == proxy.credential_revision,
                )
                .order_by(
                    ProxyEgressObservationModel.observed_at.desc(),
                    ProxyEgressObservationModel.created_at.desc(),
                    ProxyEgressObservationModel.id.desc(),
                )
                .limit(1)
            )
            row = (await session.execute(stmt)).scalar_one_or_none()
            if row is None or row.status != "pending":
                return False
            session.add(
                ProxyEgressObservationModel(
                    id=str(uuid.uuid4()),
                    proxy_id=row.proxy_id,
                    endpoint_fingerprint=row.endpoint_fingerprint,
                    credential_revision=row.credential_revision,
                    perspective=row.perspective,
                    source=row.source,
                    status="failed",
                    error_code=error_code,
                    observed_at=now,
                    created_at=now,
                )
            )
        return True

    async def converge_orphaned_pending_observations(
        self, *, error_code: str = "probe_interrupted"
    ) -> int:
        """Append a terminal row for each proxy whose newest observation is
        still pending (t118 AC-004).

        Only the latest row per proxy is considered: an older pending row
        followed by a terminal result is history, not an orphan, and must
        not be resurrected as a late failure.  History stays append-only;
        the pending row itself is never deleted or rewritten.
        """
        now = utc_now_iso()
        ranked = (
            select(
                ProxyEgressObservationModel.id,
                func.row_number()
                .over(
                    partition_by=ProxyEgressObservationModel.proxy_id,
                    order_by=[
                        ProxyEgressObservationModel.observed_at.desc(),
                        ProxyEgressObservationModel.created_at.desc(),
                        ProxyEgressObservationModel.id.desc(),
                    ],
                )
                .label("rn"),
            )
            .join(ProxyModel, ProxyModel.id == ProxyEgressObservationModel.proxy_id)
            .where(
                ProxyEgressObservationModel.endpoint_fingerprint
                == ProxyModel.endpoint_fingerprint,
                ProxyEgressObservationModel.credential_revision
                == ProxyModel.credential_revision,
            )
            .subquery()
        )
        latest = (
            select(ProxyEgressObservationModel)
            .join(ranked, ranked.c.id == ProxyEgressObservationModel.id)
            .where(ranked.c.rn == 1)
        )
        converged = 0
        async with self._session_maker() as session, write_transaction(session):
            rows = (
                await session.execute(
                    latest.where(ProxyEgressObservationModel.status == "pending")
                )
            ).scalars().all()
            for row in rows:
                session.add(
                    ProxyEgressObservationModel(
                        id=str(uuid.uuid4()),
                        proxy_id=row.proxy_id,
                        endpoint_fingerprint=row.endpoint_fingerprint,
                        credential_revision=row.credential_revision,
                        perspective=row.perspective,
                        source=row.source,
                        status="failed",
                        error_code=error_code,
                        observed_at=now,
                        created_at=now,
                    )
                )
                converged += 1
        return converged

    _SETTING_KEYS = {
        "theme": "ui.theme",
        "locale": "ui.locale",
        "idle_sleep_enabled": "runtime.idle_sleep_enabled",
        "idle_sleep_minutes": "runtime.idle_sleep_minutes",
        "idle_sleep_revision": "runtime.idle_sleep_revision",
    }

    @staticmethod
    def _parse_settings_values(
        values: dict[str, str],
    ) -> tuple[UserSettingsResponse, IdleSleepPolicy]:
        theme = values.get("ui.theme", "dark")
        locale = values.get("ui.locale", "zh")
        raw_enabled = values.get("runtime.idle_sleep_enabled", "1").strip().lower()
        idle_enabled = raw_enabled not in ("0", "false", "no")
        raw_minutes = values.get("runtime.idle_sleep_minutes", "15").strip()
        try:
            idle_minutes = int(raw_minutes)
        except ValueError:
            idle_minutes = 15
        if not 1 <= idle_minutes <= 1440:
            idle_minutes = 15
        raw_rev = values.get("runtime.idle_sleep_revision", "0").strip()
        try:
            idle_revision = max(0, int(raw_rev))
        except ValueError:
            idle_revision = 0
        settings = UserSettingsResponse(
            theme=theme if theme in ("system", "light", "dark") else "dark",  # type: ignore[arg-type]
            locale=locale if locale in ("en", "zh") else "zh",  # type: ignore[arg-type]
            idle_sleep_enabled=idle_enabled,
            idle_sleep_minutes=idle_minutes,
        )
        policy = IdleSleepPolicy(
            enabled=idle_enabled,
            minutes=idle_minutes,
            revision=idle_revision,
        )
        return settings, policy

    async def _load_settings_models_in_tx(
        self, session: AsyncSession
    ) -> dict[str, SettingModel]:
        stmt = select(SettingModel).where(
            SettingModel.key.in_(tuple(self._SETTING_KEYS.values()))
        )
        rows = (await session.execute(stmt)).scalars().all()
        return {row.key: row for row in rows}

    async def get_settings_with_policy(
        self,
    ) -> tuple[UserSettingsResponse, IdleSleepPolicy]:
        async with self._session_maker() as session:
            models = await self._load_settings_models_in_tx(session)
        return self._parse_settings_values({k: m.value for k, m in models.items()})

    async def get_idle_sleep_policy(self) -> IdleSleepPolicy:
        _, policy = await self.get_settings_with_policy()
        return policy

    async def get_settings(self) -> UserSettingsResponse:
        settings, _ = await self.get_settings_with_policy()
        return settings

    @staticmethod
    def _build_updated_settings(
        current: UserSettingsResponse,
        current_policy: IdleSleepPolicy,
        payload: UserSettingsUpdateRequest,
    ) -> tuple[UserSettingsResponse, IdleSleepPolicy]:
        theme = payload.theme if payload.theme is not None else current.theme
        locale = payload.locale if payload.locale is not None else current.locale
        idle_enabled = (
            payload.idle_sleep_enabled
            if payload.idle_sleep_enabled is not None
            else current.idle_sleep_enabled
        )
        idle_minutes = (
            payload.idle_sleep_minutes
            if payload.idle_sleep_minutes is not None
            else current.idle_sleep_minutes
        )
        idle_changed = (
            idle_enabled != current_policy.enabled
            or idle_minutes != current_policy.minutes
        )
        idle_revision = (
            current_policy.revision + 1 if idle_changed else current_policy.revision
        )
        return (
            UserSettingsResponse(
                theme=theme,
                locale=locale,
                idle_sleep_enabled=idle_enabled,
                idle_sleep_minutes=idle_minutes,
            ),
            IdleSleepPolicy(
                enabled=idle_enabled,
                minutes=idle_minutes,
                revision=idle_revision,
            ),
        )

    async def update_settings_with_policy(
        self, payload: UserSettingsUpdateRequest
    ) -> tuple[UserSettingsResponse, IdleSleepPolicy]:
        async with self._session_maker() as session, write_transaction(session):
            existing_models = await self._load_settings_models_in_tx(session)
            current, current_policy = self._parse_settings_values(
                {k: m.value for k, m in existing_models.items()}
            )
            next_settings, next_policy = self._build_updated_settings(
                current, current_policy, payload
            )
            updates = (
                ("ui.theme", next_settings.theme),
                ("ui.locale", next_settings.locale),
                ("runtime.idle_sleep_enabled", "1" if next_policy.enabled else "0"),
                ("runtime.idle_sleep_minutes", str(next_policy.minutes)),
                ("runtime.idle_sleep_revision", str(next_policy.revision)),
            )
            for key, value in updates:
                model = existing_models.get(key)
                if model is None:
                    session.add(SettingModel(key=key, value=value))
                else:
                    model.value = value
        return next_settings, next_policy

    async def update_settings(
        self, payload: UserSettingsUpdateRequest
    ) -> UserSettingsResponse:
        settings, _ = await self.update_settings_with_policy(payload)
        return settings

    async def get_egress_observations(
        self, proxy_id: str
    ) -> list[EgressObservation]:
        """Observation history, latest first (diagnostics / review)."""
        async with self._session_maker() as session:
            stmt = (
                select(ProxyEgressObservationModel)
                .where(ProxyEgressObservationModel.proxy_id == proxy_id)
                .order_by(
                    ProxyEgressObservationModel.observed_at.desc(),
                    ProxyEgressObservationModel.created_at.desc(),
                )
            )
            rows = (await session.execute(stmt)).scalars().all()
            return [self._observation_to_domain(r) for r in rows]

    async def proxy_impact(self, proxy_id: str) -> tuple[list[str], list[str]]:
        """Current-config refs and bound-only refs for a proxy (t056 A17).

        Read-only impact lists, used by the service when replaying a
        proxy update: the replay returns these lists without creating a
        new version for anyone.
        """
        async with self._session_maker() as session:
            refs = await self._proxy_reference_map(session)
            current = sorted(
                await self._proxy_used_by_current(session, proxy_id, refs)
            )
            bound_only = await self._proxy_used_by_bound_only(
                session, proxy_id, refs
            )
        return current, bound_only

    async def create_proxy(
        self, payload: dict[str, Any], *, operation_id: str | None = None,
        _allow_rebuild: bool = True,
    ) -> ProxyResponse:
        """Create a proxy (t056 A23: replayable via Idempotency-Key, like
        create_profile)."""
        now = utc_now_iso()
        sig_hash = _hash_request("create_proxy", "", payload)
        pid = str(uuid.uuid4())
        endpoint_fingerprint = ProxyEndpoint(
            scheme=payload["scheme"],
            host=payload["host"],
            port=payload["port"],
            username=payload.get("username"),
        ).fingerprint
        audit_recorded = False
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    audit_recorded = True
                    existing = await session.get(ProxyModel, audit.entity_id)
                    if existing is not None:
                        return self._to_domain_proxy(
                            existing,
                            len(await self._proxy_used_by(session, existing.id)),
                            await self._current_observation(session, existing),
                        )
                    pid = audit.entity_id
                model = ProxyModel(
                    **{
                        **payload,
                        "id": pid,
                        "created_at": now,
                        "updated_at": now,
                        "endpoint_fingerprint": endpoint_fingerprint,
                    }
                )
                session.add(model)
                if operation_id and not audit_recorded:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="proxy",
                        entity_id=pid,
                        action="create_proxy",
                        sig_hash=sig_hash,
                        now=now,
                        extra={"name": payload.get("name")},
                    )
            return self._to_domain_proxy(model, 0)
        except IntegrityError as exc:
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    existing = await session.get(ProxyModel, audit.entity_id)
                    if existing is not None:
                        return self._to_domain_proxy(
                            existing,
                            len(await self._proxy_used_by(session, existing.id)),
                            await self._current_observation(session, existing),
                        )
                    # The recorded entity was deleted: rebuild it under
                    # the same id — unless the name is now taken by
                    # another entity (t056_code_f002). Re-inserting
                    # would hit the same unique-name constraint again,
                    # so an unconditional retry recurses until
                    # RecursionError and surfaces as 500 instead of a
                    # clean 409 proxy_name_in_use. A rebuild is
                    # attempted at most once.
                    name_taken = (
                        await session.execute(
                            select(ProxyModel.id)
                            .where(ProxyModel.name == payload.get("name"))
                            .limit(1)
                        )
                    ).scalars().first() is not None
                    if name_taken or not _allow_rebuild:
                        raise ValueError("proxy name already exists") from exc
                    return await self.create_proxy(
                        payload, operation_id=operation_id, _allow_rebuild=False
                    )
            raise ValueError("proxy name already exists") from exc

    async def update_proxy(
        self,
        proxy_id: str,
        patch: dict[str, Any],
        password_supplied: bool,
        *,
        operation_id: str | None = None,
    ) -> tuple[ProxyResponse | None, list[str], list[str]]:
        """Update a proxy; when a connection field changes, regenerate a
        config version only for profiles whose CURRENT config references
        it (t056 A17).  Profiles whose only reference is in a running
        bound version get no new version — they are returned separately
        so the caller can notify them with a runtime event instead.

        Returns (proxy, versioned_profile_ids, runtime_only_profile_ids).
        The caller broadcasts SSE for both lists after the commit.

        t056 A23: replayable via Idempotency-Key.  A replay returns the
        current proxy with recomputed impact lists and creates no new
        version for anyone.
        """
        now = utc_now_iso()
        sig_hash = _hash_request(
            "update_proxy",
            proxy_id,
            {"patch": patch, "password_supplied": password_supplied},
        )
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    model = await session.get(ProxyModel, proxy_id)
                    if model is None:
                        return None, [], []
                    refs = await self._proxy_reference_map(session)
                    return (
                        self._to_domain_proxy(
                            model,
                            len(
                                await self._proxy_used_by(
                                    session, proxy_id, refs
                                )
                            ),
                            await self._current_observation(session, model),
                        ),
                        sorted(
                            await self._proxy_used_by_current(
                                session, proxy_id, refs
                            )
                        ),
                        await self._proxy_used_by_bound_only(
                            session, proxy_id, refs
                        ),
                    )
                model = await session.get(ProxyModel, proxy_id)
                if model is None:
                    return None, [], []
                connection_changed = False
                old_password = model.password
                for key, value in patch.items():
                    if key in PROXY_CONNECTION_FIELDS and getattr(model, key) != value:
                        connection_changed = True
                    setattr(model, key, value)
                if password_supplied and patch.get("password") != old_password:
                    model.credential_revision += 1
                    connection_changed = True
                model.endpoint_fingerprint = ProxyEndpoint(
                    scheme=model.scheme,  # type: ignore[arg-type]
                    host=model.host,
                    port=model.port,
                    username=model.username,
                ).fingerprint
                model.updated_at = now

                versioned: list[str] = []
                runtime_only: list[str] = []
                if connection_changed:
                    # t076 review f005: one reference map for both
                    # impact lists — the old shape re-scanned the whole
                    # map once per helper.
                    refs = await self._proxy_reference_map(session)
                    versioned = sorted(
                        await self._proxy_used_by_current(
                            session, proxy_id, refs
                        )
                    )
                    runtime_only = await self._proxy_used_by_bound_only(
                        session, proxy_id, refs
                    )
                    for pid in versioned:
                        p_model = await session.get(ProfileModel, pid)
                        if p_model is None:
                            continue
                        max_v = (
                            await session.execute(
                                select(func.max(ProfileConfigVersionModel.version)).where(
                                    ProfileConfigVersionModel.profile_id == pid
                                )
                            )
                        ).scalar() or 0
                        new_version = max_v + 1
                        cfg = self._profile_config_from_model(p_model)
                        # The frozen revision is the revision of the proxy
                        # this snapshot's config actually references (t056
                        # A17) — never the proxy being updated, which may
                        # be a different proxy for a bound-only profile.
                        proxy_credential_revision: int | None = None
                        if cfg.proxy_id:
                            proxy_model = await session.get(ProxyModel, cfg.proxy_id)
                            if proxy_model is not None:
                                proxy_credential_revision = (
                                    proxy_model.credential_revision
                                )
                        snapshot = {
                            "config": cfg.model_dump(),
                            "proxy_credential_revision": proxy_credential_revision,
                        }
                        session.add(
                            ProfileConfigVersionModel(
                                id=str(uuid.uuid4()),
                                profile_id=pid,
                                version=new_version,
                                snapshot=json.dumps(snapshot),
                                created_at=now,
                            )
                        )
                        p_model.current_config_version = new_version
                        p_model.updated_at = now
                if operation_id:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="proxy",
                        entity_id=proxy_id,
                        action="update_proxy",
                        sig_hash=sig_hash,
                        now=now,
                    )
                return (
                    self._to_domain_proxy(
                        model,
                        len(versioned) + len(runtime_only),
                        await self._current_observation(session, model),
                    ),
                    versioned,
                    runtime_only,
                )
        except IntegrityError as exc:
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    model = await session.get(ProxyModel, proxy_id)
                    if model is not None:
                        refs = await self._proxy_reference_map(session)
                        return (
                            self._to_domain_proxy(
                                model,
                                len(
                                    await self._proxy_used_by(
                                        session, proxy_id, refs
                                    )
                                ),
                                await self._current_observation(session, model),
                            ),
                            sorted(
                                await self._proxy_used_by_current(
                                    session, proxy_id, refs
                                )
                            ),
                            await self._proxy_used_by_bound_only(
                                session, proxy_id, refs
                            ),
                        )
                    return None, [], []
            raise ValueError("proxy name already exists") from exc

    async def delete_proxy(
        self, proxy_id: str, *, operation_id: str | None = None
    ) -> tuple[bool, int]:
        """Return (deleted, used_by_count).  A referenced proxy is refused.

        t056 A23: replayable via Idempotency-Key — a replay returns the
        recorded success, not 404.  The audit row is recorded only when
        the delete actually succeeds.
        """
        now = utc_now_iso()
        sig_hash = _hash_request("delete_proxy", proxy_id, {})
        try:
            async with self._session_maker() as session, write_transaction(session):
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    return True, 0
                model = await session.get(ProxyModel, proxy_id)
                if model is None:
                    return False, 0
                used_by = await self._proxy_used_by(session, proxy_id)
                if used_by:
                    return False, len(used_by)
                await session.delete(model)
                if operation_id:
                    self._record_operation_audit(
                        session,
                        operation_id=operation_id,
                        entity_type="proxy",
                        entity_id=proxy_id,
                        action="delete_proxy",
                        sig_hash=sig_hash,
                        now=now,
                    )
                return True, 0
        except IntegrityError:
            async with self._session_maker() as session:
                audit = await self._match_operation_audit(
                    session, operation_id, sig_hash
                )
                if audit is not None:
                    return True, 0
            raise

    # ---- egress probe jobs (t094) -------------------------------------

    @staticmethod
    def _job_model_to_domain(
        job: ProxyProbeJobModel, members: list[ProxyProbeJobMemberModel]
    ) -> ProxyProbeJob:
        return ProxyProbeJob(
            job_id=job.id,
            state=job.state,  # type: ignore[arg-type]
            total=job.total,
            completed=job.completed,
            failed=job.failed,
            created_at=job.created_at,
            updated_at=job.updated_at,
            members=[
                ProxyProbeJobMember(
                    proxy_id=m.proxy_id,
                    state=m.state,  # type: ignore[arg-type]
                    error_code=m.error_code,
                    observed_at=m.observation_at,
                )
                for m in members
            ],
        )

    async def create_probe_job(
        self,
        *,
        job_id: str,
        proxy_ids: list[str],
        kind: str = "probe",
        detail: str | None = None,
    ) -> ProxyProbeJob:
        """Persist a job with a frozen target set before any work runs.

        ``kind``/``detail`` let the same durable job carry non-probe batch
        work (t094 AC-007 environment actions) without a second table.
        """
        now = utc_now_iso()
        # A frozen empty target set has nothing to drive: converge it to a
        # terminal state at creation so it never lingers as a ghost job
        # (t094 AC-003 zero-item semantics / AC-004 convergence).
        state = "done" if not proxy_ids else "running"
        async with self._session_maker() as session, write_transaction(session):
            session.add(
                ProxyProbeJobModel(
                    id=job_id,
                    state=state,
                    total=len(proxy_ids),
                    completed=0,
                    failed=0,
                    kind=kind,
                    detail=detail,
                    created_at=now,
                    updated_at=now,
                )
            )
            # Flush the parent before members so the FK is satisfiable even
            # without an ORM relationship declaring the dependency.
            await session.flush()
            for pid in proxy_ids:
                session.add(
                    ProxyProbeJobMemberModel(
                        job_id=job_id,
                        proxy_id=pid,
                        state="pending",
                        created_at=now,
                    )
                )
            await session.flush()
            return ProxyProbeJob(
                job_id=job_id,
                state=state,
                total=len(proxy_ids),
                completed=0,
                failed=0,
                created_at=now,
                updated_at=now,
                members=[
                    ProxyProbeJobMember(proxy_id=pid, state="pending")
                    for pid in proxy_ids
                ],
            )

    async def get_probe_job(self, job_id: str) -> ProxyProbeJob | None:
        async with self._session_maker() as session:
            job = await session.get(ProxyProbeJobModel, job_id)
            if job is None:
                return None
            stmt = (
                select(ProxyProbeJobMemberModel)
                .where(ProxyProbeJobMemberModel.job_id == job_id)
                .order_by(ProxyProbeJobMemberModel.created_at, ProxyProbeJobMemberModel.proxy_id)
            )
            members = list((await session.execute(stmt)).scalars().all())
            return self._job_model_to_domain(job, members)

    async def get_job_meta(self, job_id: str) -> tuple[str, str | None] | None:
        """Return ``(kind, detail_json)`` for a job, or None if missing."""
        async with self._session_maker() as session:
            job = await session.get(ProxyProbeJobModel, job_id)
            return (job.kind, job.detail) if job is not None else None

    async def list_unfinished_jobs(self, kind: str | None = None) -> list[str]:
        async with self._session_maker() as session:
            stmt = select(ProxyProbeJobModel.id).where(
                ProxyProbeJobModel.state == "running"
            )
            if kind is not None:
                stmt = stmt.where(ProxyProbeJobModel.kind == kind)
            return list((await session.execute(stmt)).scalars().all())

    async def list_unfinished_probe_jobs(self) -> list[str]:
        return await self.list_unfinished_jobs(kind="probe")

    async def update_probe_job_member(
        self,
        *,
        job_id: str,
        proxy_id: str,
        state: str,
        error_code: str | None,
        observation_at: str,
        completed: int,
        failed: int,
        done: bool,
    ) -> None:
        """Update one member and the job aggregate atomically.

        A member that is already terminal is not overwritten: this fences
        late/overlapping attempts so a stale result cannot replace a newer
        terminal one (t094 AC-004).
        """
        async with self._session_maker() as session, write_transaction(session):
            member = await session.get(
                ProxyProbeJobMemberModel, (job_id, proxy_id)
            )
            if member is None or member.state != "pending":
                return
            member.state = state
            member.error_code = error_code
            member.observation_at = observation_at
            job = await session.get(ProxyProbeJobModel, job_id)
            if job is not None:
                job.completed = completed
                job.failed = failed
                job.updated_at = utc_now_iso()
                if done:
                    job.state = "done"
            await session.flush()

    async def finalize_probe_job(
        self, job_id: str, completed: int, failed: int
    ) -> None:
        """Converge all remaining pending members to failed and close a job.

        Used by the driver's fault path so no member stays pending forever.
        The pending observation row recorded when each member started is
        superseded by an appended failed row (history is append-only), so a
        job-level failure is also a terminal *observation* state (t118
        AC-004).
        """
        async with self._session_maker() as session, write_transaction(session):
            stmt = select(ProxyProbeJobMemberModel).where(
                ProxyProbeJobMemberModel.job_id == job_id,
                ProxyProbeJobMemberModel.state == "pending",
            )
            pending_members = list(
                (await session.execute(stmt)).scalars().all()
            )
            now = utc_now_iso()
            for member in pending_members:
                member.state = "failed"
                member.error_code = "driver_interrupted"
                member.observation_at = now
                proxy = await session.get(ProxyModel, member.proxy_id)
                if proxy is None:
                    continue
                session.add(
                    ProxyEgressObservationModel(
                        id=str(uuid.uuid4()),
                        proxy_id=member.proxy_id,
                        endpoint_fingerprint=proxy.endpoint_fingerprint,
                        credential_revision=proxy.credential_revision,
                        status="failed",
                        error_code="driver_interrupted",
                        observed_at=now,
                        created_at=now,
                    )
                )
            job = await session.get(ProxyProbeJobModel, job_id)
            if job is not None:
                job.completed = completed
                job.failed = failed
                job.state = "done"
                job.updated_at = utc_now_iso()
            await session.flush()

    async def list_proxy_ids_for_filters(
        self,
        *,
        search: str | None = None,
        country_code: str | None = None,
        city: str | None = None,
        scheme: str | None = None,
    ) -> list[str]:
        """All proxy ids matching the given filters (t094 AC-006).

        Same filter semantics as ``list_proxies_page`` but unbounded: the
        job scope is the filtered whole set, not the current page.
        """
        async with self._session_maker() as session:
            base = select(ProxyModel.id)
            if search:
                term = f"%{self._escape_like(search)}%"
                geo = self._latest_observation_geo_subquery()
                geo_match = select(geo.c.proxy_id).where(
                    or_(
                        geo.c.country_name.ilike(term, escape="\\"),
                        geo.c.city.ilike(term, escape="\\"),
                    )
                )
                base = base.where(
                    or_(
                        ProxyModel.name.ilike(term, escape="\\"),
                        ProxyModel.host.ilike(term, escape="\\"),
                        ProxyModel.region_label.ilike(term, escape="\\"),
                        ProxyModel.id.in_(geo_match),
                    )
                )
            if scheme is not None:
                base = base.where(ProxyModel.scheme == scheme)
            if country_code is not None or city is not None:
                geo = self._latest_observation_geo_subquery()
                geo_filter = select(geo.c.proxy_id)
                if country_code is not None:
                    geo_filter = geo_filter.where(geo.c.country_code == country_code)
                if city is not None:
                    geo_filter = geo_filter.where(geo.c.city == city)
                base = base.where(ProxyModel.id.in_(geo_filter))
            return list((await session.execute(base)).scalars().all())
