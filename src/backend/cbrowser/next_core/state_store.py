"""Single-core authoritative in-memory state graph with append-only WAL & checkpoints.

Eliminates multi-service RPC drift, 40-second cache authority blind spots, and
read-to-write lock upgrade conflicts (Loophole #07), delivering sub-0.3ms queries
and live view delta streaming.
"""

from __future__ import annotations

import json
import os
import uuid
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import Any

from .identity_guard import (
    CloneMode,
    HardwareProfile,
    derive_hardware_profile,
    derive_seed_from_key,
    infer_proxy_timezone,
    resolve_effective_timezone,
)
from .storage_cow import CowSnapshotStore, atomic_write_bytes, utc_now_iso

METADATA_FIELDS = frozenset({"name", "notes", "sort_order", "group_id"})
INSTANT_FIELDS = frozenset({"capture_preview", "disable_idle_sleep", "clipboard_mode"})
RUNTIME_CONFIG_FIELDS = frozenset(
    {
        "proxy_id",
        "fingerprint_seed",
        "fingerprint_platform",
        "font_set_id",
        "color_scheme",
        "locale",
        "timezone",
        "mute_audio",
        "allow_extensions",
        "extension_ids",
        "restore_session",
        "set_google_default",
        "screen_width",
        "screen_height",
    }
)


@dataclass(frozen=True)
class GroupRecord:
    group_id: str
    name: str
    color: str
    sort_order: int
    created_at: str = "2026-01-01T00:00:00+00:00"
    updated_at: str = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class ProxyObservation:
    status: str  # "unknown" | "pending" | "ok" | "failed"
    endpoint_fingerprint: str
    credential_revision: int
    egress_ip: str | None = None
    country_code: str | None = None
    country_name: str | None = None
    city: str | None = None
    latency_ms: int | None = None
    error_code: str | None = None
    observed_at: str | None = None


@dataclass(frozen=True)
class ProxyRecord:
    proxy_id: str
    name: str
    scheme: str
    host: str
    port: int
    username: str | None
    password_secret: str | None
    endpoint_fingerprint: str
    credential_revision: int
    notes: str = ""
    observation: ProxyObservation | None = None
    region_label: str | None = None
    created_at: str = "2026-01-01T00:00:00+00:00"
    updated_at: str = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class RuntimeProjection:
    desired_state: str = "stopped"
    observed_state: str = "stopped"
    bound_config_version: int | None = None
    bound_proxy_id: str | None = None
    bound_proxy_credential_revision: int | None = None
    runtime_instance_id: str | None = None
    state_revision: int = 1
    last_error: str | None = None
    sleep_defer_reason: str | None = None
    preview_captured_at: str | None = None
    last_started_at: str | None = None
    last_stopped_at: str | None = None
    browser_product: str | None = None
    browser_user_agent: str | None = None
    updated_at: str = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class ProfileRecord:
    profile_id: str
    display_number: int
    name: str
    group_id: str | None = None
    proxy_id: str | None = None
    notes: str = ""
    sort_order: int = 0
    fingerprint_seed: int = 123456
    fingerprint_platform: str = "windows"
    font_set_id: str = "default_windows"
    color_scheme: str = "light"
    locale: str = "en-US"
    timezone: str | None = None
    mute_audio: bool = False
    clipboard_mode: str = "paste_only"
    capture_preview: bool = True
    disable_idle_sleep: bool = False
    allow_extensions: bool = False
    extension_ids: tuple[str, ...] = ()
    restore_session: bool = True
    set_google_default: bool = True
    screen_width: int = 1920
    screen_height: int = 1080
    current_config_version: int = 1
    lineage_root_id: str | None = None
    created_at: str = "2026-01-01T00:00:00+00:00"
    updated_at: str = "2026-01-01T00:00:00+00:00"
    runtime: RuntimeProjection = field(default_factory=RuntimeProjection)

    @property
    def config_pending(self) -> bool:
        rt = self.runtime
        if rt.observed_state in {"stopped", "sleeping"} or rt.bound_config_version is None:
            return False
        return self.current_config_version > rt.bound_config_version

    @property
    def hardware_profile(self) -> HardwareProfile:
        return derive_hardware_profile(
            self.fingerprint_seed,
            self.fingerprint_platform,
            screen_width=self.screen_width,
            screen_height=self.screen_height,
        )


@dataclass(frozen=True)
class StoredAutomationToken:
    token_id: str
    name: str
    token_prefix_hint: str
    sha256_digest: str
    created_at: str
    revoked: bool = False


@dataclass(frozen=True)
class UserSettingsRecord:
    theme: str = "dark"
    locale: str = "zh"
    idle_sleep_enabled: bool = True
    idle_sleep_minutes: int = 15
    allow_lan_access: bool = True
    revision: int = 1


@dataclass(frozen=True)
class ImportSourceBinding:
    """Persistent provenance record linking a Profile to a Chrome import source."""

    profile_id: str
    browser: str
    profile_identifier: str
    source_platform: str
    chrome_version: str = ""
    source_path: str | None = None
    last_imported_at: str = "2026-01-01T00:00:00+00:00"
    type_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    created_at: str = "2026-01-01T00:00:00+00:00"
    updated_at: str = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class ImportIdempotencyRecord:
    """Durable idempotency mapping for a Chrome import submission."""

    key: str
    job_id: str
    target_mode: str
    profile_id: str | None
    fingerprint: str
    status: str = "running"
    result_json: str = ""
    writer_epoch: str = ""
    created_at: str = "2026-01-01T00:00:00+00:00"
    updated_at: str = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class ViewDeltaEvent:
    seq: int
    entity_kind: str
    entity_id: str
    change_type: str
    payload: dict[str, Any] | None


_GROUP_FIELD_NAMES = frozenset(f.name for f in fields(GroupRecord))
_PROXY_OBS_FIELD_NAMES = frozenset(f.name for f in fields(ProxyObservation))
_PROXY_FIELD_NAMES = frozenset(f.name for f in fields(ProxyRecord))
_RUNTIME_FIELD_NAMES = frozenset(f.name for f in fields(RuntimeProjection))
_PROFILE_FIELD_NAMES = frozenset(f.name for f in fields(ProfileRecord))
_SETTINGS_FIELD_NAMES = frozenset(f.name for f in fields(UserSettingsRecord))
_TOKEN_FIELD_NAMES = frozenset(f.name for f in fields(StoredAutomationToken))
_IMPORT_BINDING_FIELD_NAMES = frozenset(f.name for f in fields(ImportSourceBinding))
_IMPORT_IDEMPOTENCY_FIELD_NAMES = frozenset(f.name for f in fields(ImportIdempotencyRecord))


def _pick_fields(raw: dict[str, Any], allowed: frozenset[str]) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if k in allowed}


def _deserialize_profile_record(raw: dict[str, Any]) -> ProfileRecord:
    rt_raw = raw.get("runtime") or {}
    rt = RuntimeProjection(**_pick_fields(rt_raw, _RUNTIME_FIELD_NAMES))
    ext_ids = tuple(raw.get("extension_ids", ()))
    cleaned = _pick_fields(raw, _PROFILE_FIELD_NAMES)
    cleaned["runtime"] = rt
    cleaned["extension_ids"] = ext_ids
    return ProfileRecord(**cleaned)


class AuthoritativeStateStore:
    """Single-writer in-memory state graph backed by CRC32 append-only WAL + checkpoints."""

    def __init__(self, storage_dir: Path, *, checkpoint_every: int = 500) -> None:
        self.storage_dir = storage_dir
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoint_path = self.storage_dir / "state_checkpoint.json"
        self.wal_path = self.storage_dir / "state_wal.jsonl"
        self.checkpoint_every = checkpoint_every

        self.seq: int = 0
        self.next_display_number: int = 1
        self.settings = UserSettingsRecord()
        self.groups: dict[str, GroupRecord] = {}
        self.proxies: dict[str, ProxyRecord] = {}
        self.profiles: dict[str, ProfileRecord] = {}
        self.automation_tokens: dict[str, StoredAutomationToken] = {}
        self.import_bindings: dict[str, ImportSourceBinding] = {}
        self.import_idempotency: dict[str, ImportIdempotencyRecord] = {}
        self._subscribers: list[Callable[[ViewDeltaEvent], None]] = []
        self._wal_fd: int | None = None
        self._uncheckpointed_ops = 0

        self._recover()

    def close(self) -> None:
        if self._wal_fd is not None:
            os.close(self._wal_fd)
            self._wal_fd = None

    def subscribe_view(self, callback: Callable[[ViewDeltaEvent], None]) -> Callable[[], None]:
        self._subscribers.append(callback)
        return lambda: self._subscribers.remove(callback) if callback in self._subscribers else None

    def export_checkpoint_bytes(self) -> bytes:
        snapshot = {
            "seq": self.seq,
            "next_display_number": self.next_display_number,
            "settings": asdict(self.settings),
            "groups": [asdict(g) for g in self.groups.values()],
            "proxies": [asdict(p) for p in self.proxies.values()],
            "profiles": [
                {**asdict(p), "extension_ids": list(p.extension_ids)}
                for p in self.profiles.values()
            ],
            "automation_tokens": [asdict(t) for t in self.automation_tokens.values()],
            "import_bindings": [asdict(b) for b in self.import_bindings.values()],
            "import_idempotency": [asdict(r) for r in self.import_idempotency.values()],
        }
        return json.dumps(snapshot, ensure_ascii=False, sort_keys=True).encode("utf-8")

    def load_checkpoint_bytes(self, raw_bytes: bytes) -> None:
        self.load_checkpoint_bytes_in_memory(raw_bytes)
        self.write_checkpoint()

    def write_checkpoint(self) -> None:
        if self._wal_fd is not None:
            os.close(self._wal_fd)
            self._wal_fd = None
        atomic_write_bytes(self.checkpoint_path, self.export_checkpoint_bytes())
        atomic_write_bytes(self.wal_path, b"")
        self._uncheckpointed_ops = 0

    def _recover(self) -> None:
        if self.checkpoint_path.is_file():
            self.load_checkpoint_bytes_in_memory(self.checkpoint_path.read_bytes())
        if self.wal_path.is_file():
            for raw_line in self.wal_path.read_bytes().splitlines():
                if not raw_line.strip():
                    continue
                try:
                    envelope = json.loads(raw_line.decode("utf-8"))
                    body = json.dumps(envelope["frame"], ensure_ascii=False, sort_keys=True).encode("utf-8")
                    if (zlib.crc32(body) & 0xFFFFFFFF) != envelope["crc32"]:
                        break
                    frame = envelope["frame"]
                    if int(frame["seq"]) > self.seq:
                        self._apply_mutation_frame(frame)
                except (KeyError, ValueError, json.JSONDecodeError):
                    break

    def load_checkpoint_bytes_in_memory(self, raw_bytes: bytes) -> None:
        data = json.loads(raw_bytes.decode("utf-8"))
        self.seq = int(data["seq"])
        self.next_display_number = int(data["next_display_number"])
        self.settings = UserSettingsRecord(**_pick_fields(data["settings"], _SETTINGS_FIELD_NAMES))
        self.groups = {
            g["group_id"]: GroupRecord(**_pick_fields(g, _GROUP_FIELD_NAMES))
            for g in data["groups"]
        }
        self.proxies = {}
        for p in data["proxies"]:
            obs = (
                ProxyObservation(**_pick_fields(p["observation"], _PROXY_OBS_FIELD_NAMES))
                if p.get("observation")
                else None
            )
            p_clean = _pick_fields(p, _PROXY_FIELD_NAMES)
            p_clean["observation"] = obs
            self.proxies[p["proxy_id"]] = ProxyRecord(**p_clean)
        self.profiles = {
            pr["profile_id"]: _deserialize_profile_record(pr)
            for pr in data["profiles"]
        }
        self.automation_tokens = {
            t["token_id"]: StoredAutomationToken(**_pick_fields(t, _TOKEN_FIELD_NAMES))
            for t in data.get("automation_tokens", [])
        }
        self.import_bindings = {
            b["profile_id"]: ImportSourceBinding(**_pick_fields(b, _IMPORT_BINDING_FIELD_NAMES))
            for b in data.get("import_bindings", [])
            if b.get("profile_id")
        }
        self.import_idempotency = {
            r["key"]: ImportIdempotencyRecord(**_pick_fields(r, _IMPORT_IDEMPOTENCY_FIELD_NAMES))
            for r in data.get("import_idempotency", [])
            if r.get("key")
        }

    def _commit_frame(self, op: str, payload: dict[str, Any], delta: ViewDeltaEvent) -> None:
        self.seq += 1
        frame = {"seq": self.seq, "op": op, "payload": payload}
        body = json.dumps(frame, ensure_ascii=False, sort_keys=True).encode("utf-8")
        envelope = json.dumps(
            {"crc32": zlib.crc32(body) & 0xFFFFFFFF, "frame": frame},
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8") + b"\n"

        if self._wal_fd is None:
            self._wal_fd = os.open(
                str(self.wal_path),
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )
        os.write(self._wal_fd, envelope)
        self._apply_mutation_frame(frame)
        self._uncheckpointed_ops += 1
        if self._uncheckpointed_ops >= self.checkpoint_every:
            os.fsync(self._wal_fd)
            self.write_checkpoint()

        final_delta = replace(delta, seq=self.seq)
        for sub in tuple(self._subscribers):
            sub(final_delta)

    def _apply_mutation_frame(self, frame: dict[str, Any]) -> None:
        self.seq = int(frame["seq"])
        op = frame["op"]
        pl = frame["payload"]
        if op == "upsert_group":
            self.groups[pl["group_id"]] = GroupRecord(**_pick_fields(pl, _GROUP_FIELD_NAMES))
        elif op == "delete_group":
            gid = pl["group_id"]
            self.groups.pop(gid, None)
            for pid, prof in list(self.profiles.items()):
                if prof.group_id == gid:
                    self.profiles[pid] = replace(prof, group_id=None)
        elif op == "upsert_proxy":
            obs = (
                ProxyObservation(**_pick_fields(pl["observation"], _PROXY_OBS_FIELD_NAMES))
                if pl.get("observation")
                else None
            )
            p_clean = _pick_fields(pl, _PROXY_FIELD_NAMES)
            p_clean["observation"] = obs
            self.proxies[pl["proxy_id"]] = ProxyRecord(**p_clean)
        elif op == "delete_proxy":
            self.proxies.pop(pl["proxy_id"], None)
        elif op == "upsert_profile":
            self.profiles[pl["profile_id"]] = _deserialize_profile_record(pl)
            self.next_display_number = max(self.next_display_number, int(pl["display_number"]) + 1)
        elif op == "delete_profile":
            self.profiles.pop(pl["profile_id"], None)
            self.import_bindings.pop(pl["profile_id"], None)
        elif op == "update_settings":
            self.settings = UserSettingsRecord(**_pick_fields(pl, _SETTINGS_FIELD_NAMES))
        elif op == "upsert_automation_token":
            self.automation_tokens[pl["token_id"]] = StoredAutomationToken(**_pick_fields(pl, _TOKEN_FIELD_NAMES))
        elif op == "delete_automation_token":
            self.automation_tokens.pop(pl["token_id"], None)
        elif op == "upsert_import_binding":
            self.import_bindings[pl["profile_id"]] = ImportSourceBinding(
                **_pick_fields(pl, _IMPORT_BINDING_FIELD_NAMES)
            )
        elif op == "delete_import_binding":
            self.import_bindings.pop(pl["profile_id"], None)
        elif op == "upsert_import_idempotency":
            self.import_idempotency[pl["key"]] = ImportIdempotencyRecord(
                **_pick_fields(pl, _IMPORT_IDEMPOTENCY_FIELD_NAMES)
            )
        elif op == "delete_import_idempotency":
            self.import_idempotency.pop(pl["key"], None)

    def create_group(self, *, name: str, color: str, group_id: str | None = None, sort_order: int | None = None) -> GroupRecord:
        if any(g.name == name for g in self.groups.values()):
            raise ValueError(f"group name already exists: {name!r}")
        now = utc_now_iso()
        rec = GroupRecord(
            group_id=group_id or f"grp_{uuid.uuid4().hex[:12]}",
            name=name,
            color=color,
            sort_order=len(self.groups) if sort_order is None else sort_order,
            created_at=now,
            updated_at=now,
        )
        data = asdict(rec)
        self._commit_frame("upsert_group", data, ViewDeltaEvent(0, "group", rec.group_id, "upserted", data))
        return rec

    def update_group(
        self,
        group_id: str,
        *,
        name: str | None = None,
        color: str | None = None,
        sort_order: int | None = None,
    ) -> GroupRecord:
        grp = self.groups[group_id]
        next_name = grp.name if name is None else name.strip()
        if not next_name:
            raise ValueError("group name cannot be empty")
        if any(g.group_id != group_id and g.name == next_name for g in self.groups.values()):
            raise ValueError(f"group name already exists: {next_name!r}")
        updated = replace(
            grp,
            name=next_name,
            color=grp.color if color is None else color,
            sort_order=grp.sort_order if sort_order is None else sort_order,
            updated_at=utc_now_iso(),
        )
        data = asdict(updated)
        self._commit_frame("upsert_group", data, ViewDeltaEvent(0, "group", group_id, "upserted", data))
        return updated

    def delete_group(self, group_id: str) -> None:
        if group_id not in self.groups:
            raise KeyError(f"unknown group_id: {group_id}")
        self._commit_frame("delete_group", {"group_id": group_id}, ViewDeltaEvent(0, "group", group_id, "deleted", None))

    def reorder_groups(self, ordered_group_ids: list[str]) -> list[GroupRecord]:
        for idx, gid in enumerate(ordered_group_ids):
            if gid in self.groups:
                self.update_group(gid, sort_order=idx)
        return self.list_groups()

    def list_groups(self) -> list[GroupRecord]:
        return sorted(self.groups.values(), key=lambda g: (g.sort_order, g.name))

    def upsert_automation_token(self, record: StoredAutomationToken) -> StoredAutomationToken:
        data = asdict(record)
        self._commit_frame(
            "upsert_automation_token",
            data,
            ViewDeltaEvent(0, "automation_token", record.token_id, "upserted", {**data, "sha256_digest": "***"}),
        )
        return record

    def delete_automation_token(self, token_id: str) -> None:
        if token_id not in self.automation_tokens:
            raise KeyError(f"unknown token_id: {token_id}")
        self._commit_frame(
            "delete_automation_token",
            {"token_id": token_id},
            ViewDeltaEvent(0, "automation_token", token_id, "deleted", None),
        )

    def upsert_import_binding(self, record: ImportSourceBinding) -> ImportSourceBinding:
        if record.profile_id not in self.profiles:
            raise ValueError(f"unknown profile_id: {record.profile_id!r}")
        data = asdict(record)
        self._commit_frame(
            "upsert_import_binding",
            data,
            ViewDeltaEvent(0, "import_binding", record.profile_id, "upserted", data),
        )
        return record

    def delete_import_binding(self, profile_id: str) -> None:
        if profile_id not in self.import_bindings:
            raise KeyError(f"unknown import binding for profile: {profile_id}")
        self._commit_frame(
            "delete_import_binding",
            {"profile_id": profile_id},
            ViewDeltaEvent(0, "import_binding", profile_id, "deleted", None),
        )

    def get_import_binding(self, profile_id: str) -> ImportSourceBinding | None:
        return self.import_bindings.get(profile_id)

    def find_binding_by_source(
        self, browser: str, profile_identifier: str
    ) -> ImportSourceBinding | None:
        browser_l = browser.strip().lower()
        for binding in self.import_bindings.values():
            if (
                binding.browser.lower() == browser_l
                and binding.profile_identifier == profile_identifier
            ):
                return binding
        return None

    def list_import_bindings(self) -> list[ImportSourceBinding]:
        return sorted(self.import_bindings.values(), key=lambda b: b.profile_id)

    def upsert_import_idempotency(
        self, record: ImportIdempotencyRecord, *, retention: int = 200
    ) -> ImportIdempotencyRecord:
        data = asdict(record)
        self._commit_frame(
            "upsert_import_idempotency",
            data,
            ViewDeltaEvent(0, "import_idempotency", record.key, "upserted", {"key": record.key}),
        )
        overflow = len(self.import_idempotency) - max(1, retention)
        if overflow > 0:
            victims = sorted(
                (r for r in self.import_idempotency.values() if r.key != record.key),
                key=lambda r: (r.updated_at, r.created_at),
            )[:overflow]
            for victim in victims:
                self._commit_frame(
                    "delete_import_idempotency",
                    {"key": victim.key},
                    ViewDeltaEvent(0, "import_idempotency", victim.key, "deleted", None),
                )
        return record

    def get_import_idempotency(self, key: str) -> ImportIdempotencyRecord | None:
        return self.import_idempotency.get(key)

    def delete_import_idempotency(self, key: str) -> None:
        if key not in self.import_idempotency:
            return
        self._commit_frame(
            "delete_import_idempotency",
            {"key": key},
            ViewDeltaEvent(0, "import_idempotency", key, "deleted", None),
        )

    def upsert_proxy(
        self,
        *,
        proxy_id: str | None = None,
        name: str | None = None,
        scheme: str,
        host: str,
        port: int,
        username: str | None = None,
        password: str | None = None,
        notes: str = "",
        region_label: str | None = None,
    ) -> ProxyRecord:
        import hashlib

        scheme_l = scheme.lower()
        if scheme_l not in {"http", "https", "socks5"}:
            raise ValueError(f"unsupported proxy scheme: {scheme!r}")
        if not (1 <= port <= 65535):
            raise ValueError(f"invalid proxy port: {port}")
        fp = hashlib.sha256(f"{scheme_l}://{username or ''}@{host}:{port}".encode("utf-8")).hexdigest()
        existing = self.proxies.get(proxy_id) if proxy_id else None
        pid = existing.proxy_id if existing else (proxy_id or f"prx_{uuid.uuid4().hex[:12]}")
        cred_rev = 1
        obs: ProxyObservation | None = None
        now = utc_now_iso()
        if existing:
            cred_rev = existing.credential_revision + (1 if password != existing.password_secret else 0)
            if existing.observation and existing.observation.endpoint_fingerprint == fp and cred_rev == existing.credential_revision:
                obs = existing.observation
        rec = ProxyRecord(
            proxy_id=pid,
            name=name or f"{host}:{port}",
            scheme=scheme_l,
            host=host,
            port=port,
            username=username,
            password_secret=password,
            endpoint_fingerprint=fp,
            credential_revision=cred_rev,
            notes=notes,
            observation=obs,
            region_label=region_label if region_label is not None else (existing.region_label if existing else None),
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        data = asdict(rec)
        self._commit_frame("upsert_proxy", data, ViewDeltaEvent(0, "proxy", rec.proxy_id, "upserted", data))

        if existing and (existing.endpoint_fingerprint != fp or existing.credential_revision != cred_rev):
            for prof in list(self.profiles.values()):
                if prof.proxy_id == pid:
                    bumped = replace(prof, current_config_version=prof.current_config_version + 1)
                    pdata = {**asdict(bumped), "extension_ids": list(bumped.extension_ids)}
                    self._commit_frame("upsert_profile", pdata, ViewDeltaEvent(0, "profile", bumped.profile_id, "upserted", pdata))
        return rec

    def record_proxy_observation(self, proxy_id: str, obs: ProxyObservation) -> ProxyRecord:
        proxy = self.proxies[proxy_id]
        if obs.endpoint_fingerprint != proxy.endpoint_fingerprint or obs.credential_revision != proxy.credential_revision:
            return proxy
        updated = replace(proxy, observation=obs)
        data = asdict(updated)
        self._commit_frame("upsert_proxy", data, ViewDeltaEvent(0, "proxy", proxy_id, "upserted", data))
        return updated

    def proxy_used_by(self, proxy_id: str) -> list[tuple[str, str]]:
        usage: list[tuple[str, str]] = []
        for prof in self.profiles.values():
            cur = prof.proxy_id == proxy_id
            bnd = prof.runtime.bound_proxy_id == proxy_id and prof.runtime.observed_state not in {"stopped", "error"}
            if cur and bnd:
                usage.append((prof.profile_id, "both"))
            elif cur:
                usage.append((prof.profile_id, "current"))
            elif bnd:
                usage.append((prof.profile_id, "bound"))
        return usage

    def delete_proxy(self, proxy_id: str) -> None:
        in_use = self.proxy_used_by(proxy_id)
        if in_use:
            raise RuntimeError(f"proxy_in_use:{len(in_use)}")
        self._commit_frame("delete_proxy", {"proxy_id": proxy_id}, ViewDeltaEvent(0, "proxy", proxy_id, "deleted", None))

    def _allocate_display_number(self) -> int:
        used = {p.display_number for p in self.profiles.values()}
        candidate = 1
        while candidate in used:
            candidate += 1
        return candidate

    def create_profile(
        self,
        *,
        name: str,
        profile_id: str | None = None,
        display_number: int | None = None,
        group_id: str | None = None,
        proxy_id: str | None = None,
        notes: str = "",
        sort_order: int = 0,
        fingerprint_platform: str = "windows",
        fingerprint_seed: int | None = None,
        locale: str = "en-US",
        timezone: str | None = None,
        color_scheme: str = "light",
        mute_audio: bool = False,
        clipboard_mode: str = "paste_only",
        capture_preview: bool = True,
        disable_idle_sleep: bool = False,
        allow_extensions: bool = False,
        extension_ids: tuple[str, ...] | list[str] = (),
        restore_session: bool = True,
        set_google_default: bool = True,
        screen_width: int = 1920,
        screen_height: int = 1080,
        font_set_id: str | None = None,
        lineage_root_id: str | None = None,
    ) -> ProfileRecord:
        if group_id and group_id not in self.groups:
            raise ValueError(f"unknown group_id: {group_id!r}")
        if proxy_id and proxy_id not in self.proxies:
            raise ValueError(f"unknown proxy_id: {proxy_id!r}")
        if locale not in {"en-US", "zh-CN"}:
            raise ValueError(f"invalid locale: {locale!r}")
        if color_scheme not in {"light", "dark"}:
            raise ValueError(f"invalid color_scheme: {color_scheme!r}")
        pid = profile_id or f"prf_{uuid.uuid4().hex[:12]}"
        if pid in self.profiles:
            raise ValueError(f"duplicate profile_id: {pid!r}")
        disp_num = display_number if display_number is not None else self._allocate_display_number()
        seed = fingerprint_seed if fingerprint_seed is not None else derive_seed_from_key(pid)
        now = utc_now_iso()
        rec = ProfileRecord(
            profile_id=pid,
            display_number=disp_num,
            name=name,
            group_id=group_id,
            proxy_id=proxy_id,
            notes=notes,
            sort_order=sort_order,
            fingerprint_seed=seed,
            fingerprint_platform=fingerprint_platform,
            font_set_id=font_set_id or f"default_{fingerprint_platform}",
            color_scheme=color_scheme,
            locale=locale,
            timezone=timezone,
            mute_audio=mute_audio,
            clipboard_mode=clipboard_mode,
            capture_preview=capture_preview,
            disable_idle_sleep=disable_idle_sleep,
            allow_extensions=allow_extensions,
            extension_ids=tuple(extension_ids),
            restore_session=restore_session,
            set_google_default=set_google_default,
            screen_width=screen_width,
            screen_height=screen_height,
            lineage_root_id=lineage_root_id or pid,
            created_at=now,
            updated_at=now,
            runtime=RuntimeProjection(updated_at=now),
        )
        data = {**asdict(rec), "extension_ids": list(rec.extension_ids)}
        self._commit_frame("upsert_profile", data, ViewDeltaEvent(0, "profile", rec.profile_id, "upserted", data))
        return rec

    def reset_profile(
        self,
        profile_id: str,
        *,
        snapshot_store: CowSnapshotStore | None = None,
    ) -> tuple[ProfileRecord, str | None]:
        """Reset browser state & roll a new identity seed while preserving artifacts and taking a CoW safety snapshot."""
        prof = self.profiles[profile_id]
        if prof.runtime.observed_state not in {"stopped", "error"} or prof.runtime.runtime_instance_id is not None:
            raise RuntimeError("profile_running")
        safety_snapshot_id: str | None = None
        if snapshot_store is not None:
            safety_snapshot_id = snapshot_store.reset_profile_state_with_safety_snapshot(profile_id)
        new_seed = derive_seed_from_key(f"{profile_id}:reset:{uuid.uuid4().hex}")
        updated = replace(
            prof,
            fingerprint_seed=new_seed,
            lineage_root_id=profile_id,
            current_config_version=prof.current_config_version + 1,
            runtime=(
                replace(prof.runtime, preview_captured_at=None, updated_at=utc_now_iso())
                if prof.runtime.preview_captured_at is not None
                else prof.runtime
            ),
        )
        data = {**asdict(updated), "extension_ids": list(updated.extension_ids)}
        self._commit_frame("upsert_profile", data, ViewDeltaEvent(0, "profile", profile_id, "upserted", data))
        return updated, safety_snapshot_id

    def update_profile(self, profile_id: str, **changes: Any) -> ProfileRecord:
        prof = self.profiles[profile_id]
        unknown = set(changes) - METADATA_FIELDS - INSTANT_FIELDS - RUNTIME_CONFIG_FIELDS
        if unknown:
            raise ValueError(f"unsupported profile fields: {sorted(unknown)}")
        if "group_id" in changes and changes["group_id"] is not None and changes["group_id"] not in self.groups:
            raise ValueError("unknown group_id")
        if "proxy_id" in changes and changes["proxy_id"] is not None and changes["proxy_id"] not in self.proxies:
            raise ValueError("unknown proxy_id")

        bump_config = any(
            k in RUNTIME_CONFIG_FIELDS and getattr(prof, k) != v
            for k, v in changes.items()
        )
        bump_rev = any(
            k in INSTANT_FIELDS and getattr(prof, k) != v
            for k, v in changes.items()
        )
        if "extension_ids" in changes:
            changes["extension_ids"] = tuple(changes["extension_ids"])

        now = utc_now_iso()
        updated = replace(
            prof,
            **changes,
            updated_at=now,
            current_config_version=prof.current_config_version + (1 if bump_config else 0),
            runtime=replace(
                prof.runtime,
                state_revision=prof.runtime.state_revision + (1 if bump_rev else 0),
                updated_at=now,
            ),
        )
        data = {**asdict(updated), "extension_ids": list(updated.extension_ids)}
        self._commit_frame("upsert_profile", data, ViewDeltaEvent(0, "profile", profile_id, "upserted", data))
        return updated

    def clone_profile(
        self,
        source_profile_id: str,
        *,
        mode: CloneMode,
        new_name: str,
        snapshot_store: CowSnapshotStore | None = None,
    ) -> ProfileRecord:
        src = self.profiles[source_profile_id]
        if mode == CloneMode.STATEFUL_MIGRATION:
            if src.runtime.observed_state != "stopped" or src.runtime.runtime_instance_id is not None:
                raise RuntimeError("stateful_clone_requires_stopped_source")
            cloned = self.create_profile(
                name=new_name,
                group_id=src.group_id,
                proxy_id=src.proxy_id,
                fingerprint_platform=src.fingerprint_platform,
                fingerprint_seed=src.fingerprint_seed,
                locale=src.locale,
                timezone=src.timezone,
                clipboard_mode=src.clipboard_mode,
                disable_idle_sleep=src.disable_idle_sleep,
                font_set_id=src.font_set_id,
                lineage_root_id=src.lineage_root_id or src.profile_id,
            )
            if snapshot_store is not None:
                snapshot_store.clone_profile_state(src.profile_id, cloned.profile_id)
            return cloned

        cloned = self.create_profile(
            name=new_name,
            group_id=src.group_id,
            proxy_id=src.proxy_id,
            fingerprint_platform=src.fingerprint_platform,
            fingerprint_seed=None,
            locale=src.locale,
            timezone=src.timezone,
            clipboard_mode=src.clipboard_mode,
            disable_idle_sleep=src.disable_idle_sleep,
            font_set_id=src.font_set_id,
            lineage_root_id=None,
        )
        if snapshot_store is not None:
            snapshot_store.profile_dir(cloned.profile_id).mkdir(parents=True, exist_ok=True)
        return cloned

    def transition_runtime(self, profile_id: str, **rt_updates: Any) -> ProfileRecord:
        prof = self.profiles[profile_id]
        now = utc_now_iso()
        if rt_updates.get("observed_state") == "running" and "last_started_at" not in rt_updates:
            rt_updates["last_started_at"] = now
        if rt_updates.get("observed_state") in {"stopped", "sleeping"} and "last_stopped_at" not in rt_updates:
            rt_updates["last_stopped_at"] = now
        rt_updates.setdefault("updated_at", now)
        next_rt = replace(
            prof.runtime,
            **rt_updates,
            state_revision=prof.runtime.state_revision + 1,
        )
        updated = replace(prof, updated_at=now, runtime=next_rt)
        data = {**asdict(updated), "extension_ids": list(updated.extension_ids)}
        self._commit_frame("upsert_profile", data, ViewDeltaEvent(0, "profile", profile_id, "upserted", data))
        return updated

    def remove_profile_record(self, profile_id: str) -> None:
        prof = self.profiles.get(profile_id)
        if prof is None:
            return
        if prof.runtime.observed_state not in {"stopped", "error"} or prof.runtime.runtime_instance_id is not None:
            raise RuntimeError("profile_running")
        self._commit_frame("delete_profile", {"profile_id": profile_id}, ViewDeltaEvent(0, "profile", profile_id, "deleted", None))

    def update_settings(self, **changes: Any) -> UserSettingsRecord:
        if "allow_lan_access" in changes and not isinstance(
            changes["allow_lan_access"], bool
        ):
            raise ValueError("allow_lan_access must be boolean")
        if "idle_sleep_minutes" in changes:
            mins = changes["idle_sleep_minutes"]
            if isinstance(mins, bool) or not isinstance(mins, int) or not (1 <= mins <= 1440):
                raise ValueError("idle_sleep_minutes must be integer 1..1440")
        updated = replace(self.settings, **changes, revision=self.settings.revision + 1)
        data = asdict(updated)
        self._commit_frame("update_settings", data, ViewDeltaEvent(0, "settings", "global", "upserted", data))
        return updated

    def resolve_profile_effective_timezone(
        self,
        profile_id: str,
        *,
        host_timezone: str | None = None,
    ) -> tuple[str, str]:
        prof = self.profiles[profile_id]
        prx = self.proxies.get(prof.proxy_id) if prof.proxy_id else None
        obs = prx.observation if prx is not None else None
        return resolve_effective_timezone(
            timezone=prof.timezone,
            proxy_id=prof.proxy_id,
            country_code=obs.country_code if obs else None,
            city=obs.city if obs else None,
            region_label=prx.region_label if prx else None,
            proxy_name=prx.name if prx else None,
            locale=prof.locale,
            host_timezone=host_timezone,
        )

    def resolve_proxy_inferred_timezone(self, proxy_id: str) -> str | None:
        prx = self.proxies[proxy_id]
        obs = prx.observation
        return infer_proxy_timezone(
            country_code=obs.country_code if obs else None,
            city=obs.city if obs else None,
            region_label=prx.region_label,
            name=prx.name,
        )

    def query_profiles(
        self,
        *,
        search: str = "",
        state: str | None = None,
        group_id: str | None = None,
        platform: str | None = None,
        proxy_id: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[int, list[dict[str, Any]]]:
        q = search.strip().lower()
        page_size = max(1, min(200, page_size))
        matched: list[ProfileRecord] = []
        for prof in self.profiles.values():
            if state and prof.runtime.observed_state != state:
                continue
            if group_id and prof.group_id != group_id:
                continue
            if platform and prof.fingerprint_platform != platform:
                continue
            if proxy_id == "direct" and prof.proxy_id is not None:
                continue
            if proxy_id and proxy_id != "direct" and prof.proxy_id != proxy_id:
                continue
            if q and q not in prof.name.lower() and q not in prof.notes.lower():
                continue
            matched.append(prof)

        matched.sort(key=lambda p: (p.sort_order, p.display_number))
        total = len(matched)
        start = (max(1, page) - 1) * page_size
        items: list[dict[str, Any]] = []
        for p in matched[start : start + page_size]:
            grp = self.groups.get(p.group_id) if p.group_id else None
            prx = self.proxies.get(p.proxy_id) if p.proxy_id else None
            items.append(
                {
                    "profile_id": p.profile_id,
                    "name": p.name,
                    "group_name": grp.name if grp else None,
                    "group_color": grp.color if grp else None,
                    "proxy_name": prx.name if prx else None,
                    "fingerprint_platform": p.fingerprint_platform,
                    "screen_width": p.screen_width,
                    "screen_height": p.screen_height,
                    "config_pending": p.config_pending,
                    "observed_state": p.runtime.observed_state,
                    "sleep_defer_reason": p.runtime.sleep_defer_reason,
                }
            )
        return total, items
