"""Control-plane HTTP client and session/token custody for ``cbrowser-agent``.

Provides zero-boilerplate local control over the ``cbrowser`` single-core hub:
- Profile lifecycle & identity configuration (list, get, create, update, start, stop, restart, delete)
- Proxy inventory & exit-IP probing (list, add, probe, delete)
- Automation ``cbat_`` token lifecycle (list, issue with 0600 file custody, revoke)
- Host <-> isolated sandbox ``/exchange`` file bridge (list, push -> ``/exchange/uploads``, pull <- ``/exchange/downloads``, delete)
- ``cbat_``-authenticated automation session bootstrap (``POST /api/v1/automation/profiles/{selector}/session``)

Security invariants:
- Loopback HTTP calls always set ``trust_env=False`` (never leak through ambient proxy env vars).
- Mutating requests automatically supply ``Cookie: cbrowser_session``, ``X-CSRF-Token``, and same-origin ``Origin``.
- Cached admin sessions and saved ``cbat_`` tokens are written atomically with ``0600`` permissions.
"""

from __future__ import annotations

import asyncio
import http.cookies
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx

from cbrowser.next_core.state_store import DEFAULT_HTTPS_PORT
from cbrowser.shared.atomic_write import atomic_write_text
from cbrowser.shared.error_response import parse_error_response

DEFAULT_BASE_URL = f"http://127.0.0.1:{DEFAULT_HTTPS_PORT}"


class ControlApiError(Exception):
    """Structured control-plane error carrying HTTP status and ErrorResponse code."""

    def __init__(
        self,
        status_code: int,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.details = details


def normalize_base_url(raw: str | None = None) -> str:
    val = (raw or os.environ.get("CBROWSER_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    parts = urlsplit(val)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ControlApiError(400, "invalid_base_url", f"invalid base URL: {val!r}")
    return f"{parts.scheme}://{parts.netloc}"


def base_url_to_ws_origin(base_url: str) -> str:
    parts = urlsplit(base_url)
    ws_scheme = "wss" if parts.scheme == "https" else "ws"
    return f"{ws_scheme}://{parts.netloc}"


def default_admin_session_cache_path() -> Path:
    cache_root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return cache_root / "cbrowser" / "admin_session.json"


def default_agent_token_path() -> Path:
    override = os.environ.get("CBROWSER_TOKEN_FILE", "").strip()
    if override:
        return Path(override)
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return cfg_root / "cbrowser" / "agent_token"


def _load_cached_session(cache_path: Path, base_url: str) -> tuple[str, str] | None:
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    sessions = raw.get("sessions")
    if not isinstance(sessions, dict):
        return None
    entry = sessions.get(base_url)
    if not isinstance(entry, dict):
        return None
    s_tok = entry.get("session_token")
    c_tok = entry.get("csrf_token")
    if isinstance(s_tok, str) and s_tok and isinstance(c_tok, str) and c_tok:
        return s_tok, c_tok
    return None


def _save_cached_session(
    cache_path: Path,
    base_url: str,
    session_token: str,
    csrf_token: str,
) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(cache_path.parent, 0o700)
    except OSError:
        pass
    existing: dict[str, Any] = {}
    try:
        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("sessions"), dict):
            existing = dict(loaded["sessions"])
    except (OSError, ValueError):
        existing = {}
    existing[base_url] = {
        "session_token": session_token,
        "csrf_token": csrf_token,
        "updated_at": int(time.time()),
    }
    atomic_write_text(
        cache_path,
        json.dumps({"version": 1, "sessions": existing}, ensure_ascii=False),
        mode=0o600,
    )


def discover_admin_password(password_file: str | Path | None = None) -> str | None:
    """Resolve admin password from explicit file, env vars, or local deploy secret."""
    candidates: list[Path] = []
    if password_file:
        p = Path(password_file)
        if not p.is_file():
            raise ControlApiError(400, "password_file_not_found", f"password file not found: {p}")
        return p.read_text(encoding="utf-8").strip()

    env_file = os.environ.get("CBROWSER_ADMIN_PASSWORD_FILE", "").strip()
    if env_file:
        candidates.append(Path(env_file))

    env_pw = os.environ.get("CBROWSER_PASSWORD", "").strip()
    if env_pw:
        return env_pw

    candidates.append(Path.cwd() / "config" / "deploy" / "secrets" / "admin_password")
    for cand in candidates:
        try:
            if cand.is_file():
                val = cand.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            continue
    return None


def _extract_session_cookie(resp: httpx.Response) -> str | None:
    for raw_sc in resp.headers.get_list("set-cookie"):
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(raw_sc)
        except http.cookies.CookieError:
            continue
        if "cbrowser_session" in jar:
            val = jar["cbrowser_session"].value
            if val:
                return val
    return None


def _raise_for_error_response(resp: httpx.Response) -> None:
    if 200 <= resp.status_code < 300:
        return
    try:
        body = resp.json()
    except ValueError:
        body = None
    parsed = parse_error_response(body)
    if parsed is not None:
        raise ControlApiError(
            resp.status_code,
            parsed.error,
            parsed.message,
            parsed.details if isinstance(parsed.details, dict) else None,
        )
    text_preview = resp.text.strip()[:240] if resp.text else f"HTTP {resp.status_code}"
    raise ControlApiError(resp.status_code, f"http_{resp.status_code}", text_preview)


class ControlPlaneClient:
    """Authenticated client for ``cbrowser`` single-core control APIs."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        password_file: str | Path | None = None,
        session_cache_path: Path | None = None,
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self.password_file = password_file
        self.session_cache_path = session_cache_path or default_admin_session_cache_path()
        self.timeout = timeout
        self._transport = transport
        self._session_pair: tuple[str, str] | None = None

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            trust_env=False,
            transport=self._transport,
        )

    async def _ensure_session(self, *, force_refresh: bool = False) -> tuple[str, str]:
        if not force_refresh:
            if self._session_pair is not None:
                return self._session_pair
            cached = _load_cached_session(self.session_cache_path, self.base_url)
            if cached is not None:
                self._session_pair = cached
                return cached

        pw = discover_admin_password(self.password_file)
        if not pw:
            raise ControlApiError(
                401,
                "auth_required",
                "admin authentication required: pass --password-file, set "
                "CBROWSER_ADMIN_PASSWORD_FILE / CBROWSER_PASSWORD, or run in workspace "
                "with config/deploy/secrets/admin_password",
            )
        async with self._client() as client:
            resp = await client.post(
                "/api/v1/auth/login",
                json={"password": pw},
                headers={"Origin": self.base_url},
            )
        _raise_for_error_response(resp)
        data = resp.json()
        sess_tok = _extract_session_cookie(resp) or str(data.get("session_token") or "")
        csrf_tok = str(data.get("csrf_token") or "")
        if not sess_tok or not csrf_tok:
            raise ControlApiError(500, "login_protocol_error", "login response missing session or csrf token")
        self._session_pair = (sess_tok, csrf_tok)
        try:
            _save_cached_session(self.session_cache_path, self.base_url, sess_tok, csrf_tok)
        except OSError:
            pass
        return self._session_pair

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        query: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        raw_body: bytes | None = None,
        content_type: str | None = None,
        auth: bool = True,
    ) -> Any:
        url_path = path
        if query:
            clean_q = {k: v for k, v in query.items() if v is not None and v != ""}
            if clean_q:
                url_path = f"{path}?{urlencode(clean_q)}"

        for attempt in range(2):
            headers: dict[str, str] = {}
            if auth:
                sess_tok, csrf_tok = await self._ensure_session(force_refresh=(attempt > 0))
                headers["Cookie"] = f"cbrowser_session={sess_tok}; cbrowser_csrf={csrf_tok}"
                if method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
                    headers["X-CSRF-Token"] = csrf_tok
                    headers["Origin"] = self.base_url
            if content_type:
                headers["Content-Type"] = content_type

            try:
                async with self._client() as client:
                    if raw_body is not None:
                        resp = await client.request(method, url_path, content=raw_body, headers=headers)
                    elif json_body is not None:
                        resp = await client.request(method, url_path, json=json_body, headers=headers)
                    else:
                        resp = await client.request(method, url_path, headers=headers)
            except httpx.RequestError as exc:
                raise ControlApiError(0, "connection_failed", f"cannot reach cbrowser at {self.base_url}: {exc}") from None

            if resp.status_code == 401 and auth and attempt == 0 and discover_admin_password(self.password_file):
                continue
            _raise_for_error_response(resp)
            if not resp.content:
                return {}
            return resp.json()
        raise ControlApiError(401, "unauthorized", "authentication failed")

    async def request_bytes(self, path: str, *, headers: dict[str, str] | None = None) -> bytes:
        for attempt in range(2):
            sess_tok, _ = await self._ensure_session(force_refresh=(attempt > 0))
            req_headers = {"Cookie": f"cbrowser_session={sess_tok}"}
            if headers:
                req_headers.update(headers)
            try:
                async with self._client() as client:
                    resp = await client.get(path, headers=req_headers)
            except httpx.RequestError as exc:
                raise ControlApiError(0, "connection_failed", f"cannot reach cbrowser at {self.base_url}: {exc}") from None
            if resp.status_code == 401 and attempt == 0 and discover_admin_password(self.password_file):
                continue
            _raise_for_error_response(resp)
            return resp.content
        raise ControlApiError(401, "unauthorized", "authentication failed")

    # -- System & Bootstrap --------------------------------------------------

    async def session_headers(self) -> tuple[str, str, str]:
        """Verify or refresh the cached admin session and return Cookie/CSRF/Origin headers."""
        await self.request_json("GET", "/api/v1/auth/me", auth=True)
        assert self._session_pair is not None
        sess_tok, csrf_tok = self._session_pair
        return (f"cbrowser_session={sess_tok}", csrf_tok, self.base_url)

    async def status(self) -> dict[str, Any]:
        health = await self.request_json("GET", "/api/v1/health", auth=False)
        out: dict[str, Any] = {"base_url": self.base_url, "health": health}
        try:
            resources = await self.request_json("GET", "/api/v1/system/resources", auth=True)
            col = await self.request_json("GET", "/api/v1/profiles/collection", query={"page_size": 1}, auth=True)
            running_col = await self.request_json(
                "GET",
                "/api/v1/profiles/collection",
                query={"status": "running_exact", "page_size": 1},
                auth=True,
            )
            out["authenticated"] = True
            out["profiles_total"] = col.get("total", 0)
            out["profiles_running"] = running_col.get("total", 0)
            out["resources"] = resources
        except ControlApiError:
            out["authenticated"] = False
        return out

    async def prepare_automation_session(self, selector: str, bearer_token: str) -> dict[str, Any]:
        """Wake/ensure target profile running using ``cbat_`` token and return WS endpoint + runtime_instance_id."""
        encoded = quote(selector.strip(), safe="")
        try:
            async with self._client() as client:
                resp = await client.post(
                    f"/api/v1/automation/profiles/{encoded}/session",
                    headers={"Authorization": f"Bearer {bearer_token}"},
                )
        except httpx.RequestError as exc:
            raise ControlApiError(0, "connection_failed", f"cannot reach cbrowser at {self.base_url}: {exc}") from None
        _raise_for_error_response(resp)
        data = resp.json()
        ws_origin = base_url_to_ws_origin(self.base_url)
        ws_path = str(data.get("cdp_ws_path") or f"/api/v1/automation/profiles/{data['profile_id']}/cdp")
        return {
            **data,
            "endpoint": f"{ws_origin}{ws_path}",
        }

    # -- Profiles ------------------------------------------------------------

    async def resolve_profile_id(self, selector: str) -> str:
        raw = selector.strip()
        if not raw:
            raise ControlApiError(400, "invalid_profile_selector", "profile selector cannot be empty")
        if raw.startswith("prf_"):
            prof = await self.request_json("GET", f"/api/v1/profiles/{quote(raw, safe='')}")
            return str(prof["profile_id"])
        all_profiles = await self.request_json("GET", "/api/v1/profiles")
        if not isinstance(all_profiles, list):
            raise ControlApiError(500, "protocol_error", "unexpected profiles list response")
        for p in all_profiles:
            if p.get("profile_id") == raw:
                return str(p["profile_id"])
        num_str = raw[1:] if raw.startswith("#") else raw
        if num_str.isdigit():
            num = int(num_str)
            for p in all_profiles:
                if p.get("display_number") == num:
                    return str(p["profile_id"])
        by_name = [p for p in all_profiles if p.get("name") == raw]
        if len(by_name) == 1:
            return str(by_name[0]["profile_id"])
        if len(by_name) > 1:
            ids = ", ".join(str(p.get("profile_id")) for p in by_name)
            raise ControlApiError(
                409,
                "ambiguous_profile_name",
                f"multiple profiles share name {raw!r} ({ids}); pass explicit profile_id",
            )
        raise ControlApiError(404, "not_found", f"profile not found: {raw!r}")

    async def resolve_stopped_profile(self, selector: str) -> dict[str, Any]:
        """Resolve a profile by id, ``#display_number``, or unique name and require stopped state."""
        pid = await self.resolve_profile_id(selector)
        prof = await self.request_json("GET", f"/api/v1/profiles/{quote(pid, safe='')}")
        observed = prof.get("observed_state")
        if observed is not None and str(observed) != "stopped":
            raise ControlApiError(
                409,
                "target_not_stopped",
                f"target environment must be stopped before import (observed_state={observed})",
                details={"profile_id": pid, "observed_state": observed},
            )
        return prof

    async def get_import_job(self, job_id: str) -> dict[str, Any]:
        """Fetch status of one chrome import job."""
        return await self.request_json("GET", f"/api/v1/import-jobs/{quote(job_id, safe='')}")

    async def wait_for_import_job(
        self,
        job_id: str,
        *,
        timeout_seconds: float = 600.0,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        """Poll an import job until terminal completion/failure or timeout."""
        from cbrowser.next_core.chrome_import_bundle import ImportJobStatus

        deadline = time.monotonic() + timeout_seconds
        last: dict[str, Any] = {}
        while True:
            try:
                body = await self.get_import_job(job_id)
                if isinstance(body, dict):
                    last = body
            except ControlApiError:
                pass
            if str(last.get("status") or "") in ImportJobStatus.TERMINAL:
                return last
            if time.monotonic() >= deadline:
                return {**last, "_wait": "timeout"}
            await asyncio.sleep(poll_interval)

    async def list_profiles(
        self,
        *,
        status: str | None = None,
        search: str | None = None,
        proxy_id: str | None = None,
        group_id: str | None = None,
        sort: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        col = await self.request_json(
            "GET",
            "/api/v1/profiles/collection",
            query={
                "status": status,
                "search": search,
                "proxy_id": proxy_id,
                "group_id": group_id,
                "sort": sort,
                "page": page,
                "page_size": page_size,
            },
        )
        items = [
            {
                "profile_id": p.get("profile_id"),
                "display_number": p.get("display_number"),
                "name": p.get("name"),
                "observed_state": p.get("observed_state"),
                "runtime_instance_id": (p.get("runtime") or {}).get("runtime_instance_id"),
                "proxy_id": p.get("proxy_id"),
                "proxy_name": p.get("proxy_name"),
                "fingerprint_platform": p.get("fingerprint_platform"),
                "locale": p.get("locale"),
                "timezone": p.get("timezone"),
                "effective_timezone": p.get("effective_timezone"),
                "disable_idle_sleep": p.get("disable_idle_sleep"),
                "notes": p.get("notes"),
            }
            for p in col.get("items", [])
        ]
        return {
            "total": col.get("total", len(items)),
            "page": col.get("page", page),
            "page_size": col.get("page_size", page_size),
            "items": items,
        }

    async def get_profile(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        detail = await self.request_json("GET", f"/api/v1/profiles/{pid}")
        auto = await self.request_json("GET", f"/api/v1/profiles/{pid}/automation")
        return {**detail, "automation": auto}

    async def create_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self.request_json("POST", "/api/v1/profiles", json_body=payload)

    async def update_profile(self, selector: str, patch: dict[str, Any]) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        return await self.request_json("PATCH", f"/api/v1/profiles/{pid}", json_body=patch)

    async def start_profile(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        return await self.request_json(
            "PATCH",
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            json_body={"desired_state": "running"},
        )

    async def stop_profile(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        return await self.request_json("POST", f"/api/v1/profiles/{pid}/stop", json_body={})

    async def restart_profile(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        await self.request_json("POST", f"/api/v1/profiles/{pid}/stop", json_body={})
        return await self.request_json(
            "PATCH",
            f"/api/v1/profiles/{pid}/runtime/desired-state",
            json_body={"desired_state": "running"},
        )

    async def delete_profile(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        return await self.request_json(
            "POST",
            "/api/v1/profile-deletions",
            json_body={"profile_ids": [pid]},
        )

    # -- Proxies -------------------------------------------------------------

    async def list_proxies(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        country_code: str | None = None,
        scheme: str | None = None,
        sort: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        return await self.request_json(
            "GET",
            "/api/v1/proxies/collection",
            query={
                "search": search,
                "status": status,
                "country_code": country_code,
                "scheme": scheme,
                "sort": sort,
                "page": page,
                "page_size": page_size,
            },
        )

    async def add_proxy(
        self,
        *,
        name: str,
        proxy_url: str,
        notes: str = "",
        region_label: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"name": name, "proxy_url": proxy_url, "notes": notes}
        if region_label:
            body["region_label"] = region_label
        return await self.request_json("POST", "/api/v1/proxies", json_body=body)

    async def probe_proxies(
        self,
        proxy_ids: list[str] | None = None,
        *,
        wait_sec: float = 15.0,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"proxy_ids": proxy_ids} if proxy_ids else {"filters": {}}
        job = await self.request_json("POST", "/api/v1/proxies/probe-jobs", json_body=body)
        job_id = str(job.get("job_id") or job.get("id") or "")
        if job_id and wait_sec > 0:
            deadline = time.monotonic() + wait_sec
            while time.monotonic() < deadline:
                state = str(job.get("status") or job.get("state") or "")
                if state in {"completed", "succeeded", "failed", "partial"}:
                    break
                await asyncio.sleep(0.15)
                job = await self.request_json("GET", f"/api/v1/proxies/probe-jobs/{job_id}")
        proxies = await self.request_json("GET", "/api/v1/proxies")
        if proxy_ids and isinstance(proxies, list):
            wanted = set(proxy_ids)
            proxies = [p for p in proxies if p.get("id") in wanted]
        return {"job": job, "proxies": proxies}

    async def delete_proxy(self, proxy_id: str) -> dict[str, Any]:
        return await self.request_json("DELETE", f"/api/v1/proxies/{quote(proxy_id, safe='')}")

    # -- Automation Tokens ---------------------------------------------------

    async def list_tokens(self) -> dict[str, Any]:
        return await self.request_json("GET", "/api/v1/automation/tokens")

    async def issue_token(self, *, name: str = "agent", save_to: Path | None = None) -> dict[str, Any]:
        created = await self.request_json(
            "POST",
            "/api/v1/automation/tokens",
            json_body={"name": name},
        )
        plaintext = str(created.get("bearer_token") or "")
        if save_to is not None and plaintext:
            target = Path(save_to)
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(target.parent, 0o700)
            except OSError:
                pass
            atomic_write_text(target, plaintext + "\n", mode=0o600)
            redacted = {k: v for k, v in created.items() if k != "bearer_token"}
            redacted["saved_to"] = str(target)
            return redacted
        return created

    async def revoke_token(self, token_id: str) -> dict[str, Any]:
        return await self.request_json("DELETE", f"/api/v1/automation/tokens/{quote(token_id, safe='')}")

    # -- Sandbox Exchange Artifacts ------------------------------------------

    @staticmethod
    def _with_sandbox_path(item: dict[str, Any]) -> dict[str, Any]:
        direction = str(item.get("direction") or "")
        name = str(item.get("name") or item.get("filename") or "")
        subdir = "uploads" if direction == "upload" else "downloads"
        return {**item, "sandbox_path": f"/exchange/{subdir}/{name}" if name else None}

    async def list_artifacts(self, selector: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        items = await self.request_json("GET", f"/api/v1/profiles/{pid}/artifacts")
        enriched = [self._with_sandbox_path(i) for i in (items if isinstance(items, list) else [])]
        pending = await self.request_json(
            "GET",
            "/api/v1/pending-downloads",
            query={"profile_id": pid},
        )
        for item in pending if isinstance(pending, list) else []:
            if item.get("state") != "pending":
                continue
            did = str(item.get("id") or item.get("download_id") or "")
            name = str(item.get("name") or item.get("filename") or "")
            enriched.append(
                {
                    **item,
                    "artifact_id": did,
                    "id": did,
                    "name": name,
                    "filename": name,
                    "direction": "download",
                    "kind": "download",
                    "pending_download": True,
                    "sandbox_path": f"/exchange/downloads/{name}" if name else None,
                }
            )
        return {"profile_id": pid, "items": enriched}

    async def push_artifact(
        self,
        selector: str,
        local_path: Path,
        *,
        remote_name: str | None = None,
    ) -> dict[str, Any]:
        src = Path(local_path)
        if not src.is_file():
            raise ControlApiError(400, "file_not_found", f"local file not found: {src}")
        pid = await self.resolve_profile_id(selector)
        fname = remote_name or src.name
        created = await self.request_json(
            "POST",
            f"/api/v1/profiles/{pid}/artifacts",
            query={"filename": fname},
            raw_body=src.read_bytes(),
            content_type="application/octet-stream",
        )
        return self._with_sandbox_path(created)

    async def pull_artifact(
        self,
        selector: str,
        artifact_selector: str,
        out_path: Path,
    ) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        listing = await self.list_artifacts(pid)
        items = listing["items"]
        chosen: dict[str, Any] | None = None
        for item in items:
            if item.get("artifact_id") == artifact_selector or item.get("id") == artifact_selector:
                chosen = item
                break
        if chosen is None:
            matches = [i for i in items if i.get("name") == artifact_selector]
            if matches:
                chosen = matches[-1]
        if chosen is None:
            raise ControlApiError(404, "artifact_not_found", f"artifact not found: {artifact_selector!r}")
        aid = str(chosen.get("artifact_id") or chosen.get("id"))
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if chosen.get("pending_download"):
            raw_bytes, claim_token = await self._pull_pending_download(aid)
            # Persist verified bytes before confirming deletion so a lost ack
            # response can never discard a successfully downloaded file.
            dest.write_bytes(raw_bytes)
            await self._ack_pending_download(aid, claim_token)
        else:
            raw_bytes = await self.request_bytes(
                f"/api/v1/profiles/{pid}/artifacts/{quote(aid, safe='')}/download"
            )
            dest.write_bytes(raw_bytes)
        return {
            "profile_id": pid,
            "artifact_id": aid,
            "name": chosen.get("name"),
            "direction": chosen.get("direction"),
            "saved_to": str(dest),
            "bytes": len(raw_bytes),
        }

    async def _pull_pending_download(self, download_id: str) -> tuple[bytes, str]:
        encoded = quote(download_id, safe="")
        claim = await self.request_json(
            "POST", f"/api/v1/pending-downloads/{encoded}/claim"
        )
        token = str(claim.get("claim_token") or "")
        try:
            raw_bytes = await self.request_bytes(
                f"/api/v1/pending-downloads/{encoded}/content",
                headers={"X-Download-Claim": token},
            )
            expected = int(claim.get("size") or claim.get("size_bytes") or 0)
            if len(raw_bytes) != expected:
                raise ControlApiError(
                    502,
                    "download_incomplete",
                    f"pending download size mismatch: expected {expected}, got {len(raw_bytes)}",
                )
            return raw_bytes, token
        except Exception:
            try:
                await self.request_json(
                    "POST",
                    f"/api/v1/pending-downloads/{encoded}/release",
                    json_body={"claim_token": token},
                )
            except Exception:
                pass
            raise

    async def _ack_pending_download(self, download_id: str, token: str) -> None:
        encoded = quote(download_id, safe="")
        for attempt in range(3):
            try:
                await self.request_json(
                    "POST",
                    f"/api/v1/pending-downloads/{encoded}/ack",
                    json_body={"claim_token": token},
                )
                return
            except ControlApiError as exc:
                if exc.status_code == 404:
                    return
                if exc.status_code == 409:
                    try:
                        reclaim = await self.request_json(
                            "POST", f"/api/v1/pending-downloads/{encoded}/claim"
                        )
                        token = str(reclaim.get("claim_token") or "")
                        await self.request_json(
                            "POST",
                            f"/api/v1/pending-downloads/{encoded}/ack",
                            json_body={"claim_token": token},
                        )
                        return
                    except ControlApiError as reclaim_exc:
                        if reclaim_exc.status_code == 404:
                            return
                    except Exception:
                        pass
                if attempt < 2:
                    await asyncio.sleep(0.05 * (attempt + 1))
                    continue
                try:
                    await self.request_json(
                        "POST",
                        f"/api/v1/pending-downloads/{encoded}/release",
                        json_body={"claim_token": token},
                    )
                except Exception:
                    pass
                raise

    async def delete_artifact(self, selector: str, artifact_id: str) -> dict[str, Any]:
        pid = await self.resolve_profile_id(selector)
        return await self.request_json(
            "DELETE",
            f"/api/v1/profiles/{pid}/artifacts/{quote(artifact_id, safe='')}",
        )
