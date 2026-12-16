"""t0380: site adapter framework, shared runtime and ``site`` CLI entry."""

from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.registry import (
    ActionDef,
    SiteAdapter,
    SiteRegistry,
    load_registry,
)
from cbrowser.agent_executor.sites.runtime import (
    ProfileLock,
    SiteConfigStore,
    SiteContext,
    assert_confirmed,
    assert_network_policy,
    build_same_origin_fetch_js,
    check_network_policy,
    detect_risk_signal,
    parse_fetch_payload,
    resolve_credential,
    scrub_secrets,
    stringify_big_int_ids,
)


class FakeSession:
    """Minimal ExecutorSession surface used by SiteContext helpers."""

    def __init__(self, *, url: str = "about:blank") -> None:
        self.profile_id = "prf_fake"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = None
        self.url = url
        self.title = ""
        self.body = ""
        self.fetch_raw: object = (
            '{"status": 200, "ok": true, "empty": false, '
            '"data": {"id": 1234567890123456789}}'
        )
        self.calls: list[tuple[str, str]] = []
        self.closed = False
        self.cleaned = False

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-1", "url": self.url}]

    async def new_page(self, url: str | None = None) -> dict:
        self.calls.append(("new_page", url or ""))
        self.active_target_id = "t-1"
        if url:
            self.url = url
        return {"target_id": "t-1"}

    async def adopt(self, target_id: str) -> dict:
        self.calls.append(("adopt", target_id))
        self.active_target_id = target_id
        return {"target_id": target_id}

    async def navigate(self, target_id: str, url: str) -> dict:
        self.calls.append(("navigate", url))
        self.url = url
        return {}

    async def wait_for(self, target_id: str, expression: str, timeout_ms: int) -> dict:
        return {"value": True}

    async def extract(self, target_id: str, expression: str) -> dict:
        self.calls.append(("extract", expression))
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if "innerText.slice(0, 2000)" in expression:
            return {"value": f"{self.url}\n{self.title}\n{self.body}"}
        if "innerText.slice(0, 500)" in expression:
            return {"value": self.body}
        if "fetch(init.url" in expression:
            # The expression must be an invoked IIFE; a bare arrow
            # function literal evaluates to the function itself and
            # would never issue the request (code review f0001).
            stripped = expression.strip()
            assert stripped.startswith("(async () =>"), stripped[:40]
            assert stripped.endswith("})()"), stripped[-40:]
            return {"value": self.fetch_raw}
        return {"value": None}

    async def cleanup(self) -> dict:
        self.cleaned = True
        return {}

    async def close(self) -> None:
        self.closed = True


def _adapter(handler=None, *, level: str = "read") -> SiteAdapter:
    async def _default(ctx: SiteContext, params: dict) -> dict:
        return {"echo": params}

    return SiteAdapter(
        name="demo",
        network_policy="domestic_direct",
        description="demo site",
        actions=(
            ActionDef(
                "status",
                level="read",
                description="check login",
                params_schema={
                    "type": "object",
                    "properties": {"q": {"type": "string"}},
                    "required": [],
                },
                handler=handler or _default,
            ),
            ActionDef("publish-note", level="write", requires_confirm=True, handler=_default),
            ActionDef(
                "go-public",
                level="write",
                requires_confirm=True,
                requires_publish=True,
                handler=_default,
            ),
        ),
    )


def _registry(*adapters: SiteAdapter) -> SiteRegistry:
    registry = SiteRegistry()
    for adapter in adapters:
        registry.register(adapter)
    return registry


def _ctx(session: FakeSession, adapter: SiteAdapter | None = None) -> SiteContext:
    adapter = adapter or _adapter()
    return SiteContext(
        session=session,
        adapter=adapter,
        action=adapter.actions[0],
        profile_selector="Demo",
        profile_id="prf_fake",
        runtime_instance_id="rt-1",
        base_url="http://127.0.0.1:56661",
        poll_interval=0.01,
    )


async def _run_capture(argv: list[str], capsys, **kwargs) -> tuple[int, dict]:
    code = await run_site_command(argv, **kwargs)
    out = capsys.readouterr().out.strip()
    return code, json.loads(out) if out else {}


# -- AC-0001: list/info/schema envelope + unknown site --------------------


async def test_site_list_info_schema_envelopes(tmp_path: Path, capsys) -> None:
    registry = _registry(_adapter())
    code, payload = await _run_capture(
        ["list"], capsys, registry_factory=lambda dirs: registry
    )
    assert code == 0
    assert payload["ok"] is True
    sites = payload["data"]["sites"]
    assert sites[0]["name"] == "demo"
    assert sites[0]["network_policy"] == "domestic_direct"
    levels = {a["name"]: a["level"] for a in sites[0]["actions"]}
    assert levels["status"] == "read"
    assert levels["publish-note"] == "write"

    code, payload = await _run_capture(
        ["info", "demo"], capsys, registry_factory=lambda dirs: registry
    )
    assert code == 0 and payload["data"]["name"] == "demo"

    code, payload = await _run_capture(
        ["schema", "demo"], capsys, registry_factory=lambda dirs: registry
    )
    assert code == 0
    status = {a["name"]: a for a in payload["data"]["actions"]}["status"]
    assert status["params"]["properties"]["q"]["type"] == "string"

    code, payload = await _run_capture(
        ["info", "nope"], capsys, registry_factory=lambda dirs: registry
    )
    assert code != 0
    assert payload == {
        "ok": False,
        "error": payload["error"],
    }
    assert payload["error"]["code"] == "site_not_found"


# -- AC-0002: explicit --profile never guessed ----------------------------


async def test_site_action_requires_explicit_profile(tmp_path: Path, capsys) -> None:
    registry = _registry(_adapter())
    # A hand-written config carrying a profile key must be ignored entirely:
    # --profile is never read back from the site config (AC-0002).
    cfg = tmp_path / "sites.json"
    cfg.write_text(
        json.dumps({"demo": {"profile": "prf_from_config", "default_project": "p1"}}),
        encoding="utf-8",
    )
    session_factory_calls: list[dict] = []

    def _factory(**kw: object) -> FakeSession:
        session_factory_calls.append(kw)
        return FakeSession()

    code, payload = await _run_capture(
        ["demo", "status", "--config", str(cfg)],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=_factory,
    )
    assert code != 0
    assert payload["error"]["code"] == "profile_required"
    assert session_factory_calls == []


# -- AC-0003: --adapter-dir / env override loading ------------------------


def _write_external_adapter(directory: Path, marker: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "demo_ext.py").write_text(
        "from cbrowser.agent_executor.sites.registry import ActionDef, SiteAdapter\n"
        "async def _h(ctx, params):\n"
        f"    return {{'marker': {marker!r}, 'params': params}}\n"
        "ADAPTER = SiteAdapter(name='demo', network_policy='overseas_proxy', "
        "actions=(ActionDef('status', level='read', handler=_h),))\n",
        encoding="utf-8",
    )


async def test_adapter_dir_overrides_and_missing_dir_errors(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    ext = tmp_path / "ext"
    _write_external_adapter(ext, "external")
    repo_before = sorted(p.name for p in Path("src/backend/cbrowser/agent_executor/sites").glob("*.py"))

    # Via CLI flag with a fake session/control surface.
    session = FakeSession()
    fake_control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": "prx_1"})
    code, payload = await _run_capture(
        [
            "demo", "status", "--profile", "Demo", "--adapter-dir", str(ext),
            "--lock-dir", str(tmp_path / "locks"),
        ],
        capsys,
        session_factory=lambda **kw: session,
        control_factory=lambda **kw: fake_control,
    )
    assert code == 0, payload
    assert payload["data"]["marker"] == "external"

    # Env-var discovery also overrides.
    monkeypatch.setenv("CBROWSER_SITE_ADAPTER_DIR", str(ext))
    registry = load_registry()
    assert registry.require("demo").network_policy == "overseas_proxy"

    # Missing dir -> structured error, never silent.
    code, payload = await _run_capture(
        ["list", "--adapter-dir", str(tmp_path / "missing")], capsys
    )
    assert code != 0
    assert payload["error"]["code"] == "adapter_load_failed"

    repo_after = sorted(p.name for p in Path("src/backend/cbrowser/agent_executor/sites").glob("*.py"))
    assert repo_before == repo_after


class _FakeControl:
    def __init__(self, *, profile: dict) -> None:
        self._profile = profile

    async def get_profile(self, selector: str) -> dict:
        return dict(self._profile)


# -- AC-0004: network policy precheck --------------------------------------


def test_network_policy_check() -> None:
    assert check_network_policy("domestic_direct", {"proxy_id": None}) == {}
    assert check_network_policy("overseas_proxy", {"proxy_id": "prx_1"}) == {}
    mismatch = check_network_policy("domestic_direct", {"proxy_id": "prx_1"})
    assert mismatch["expected"] == "domestic_direct"
    with pytest.raises(SiteError) as exc:
        assert_network_policy("overseas_proxy", {"profile_id": "prf_1"})
    assert exc.value.code == "network_policy_mismatch"
    assert exc.value.details["expected"] == "overseas_proxy"


async def test_site_network_mismatch_blocks_and_override_allows(
    tmp_path: Path, capsys
) -> None:
    registry = _registry(_adapter())
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": "prx_1"})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "network_policy_mismatch"

    code, payload = await _run_capture(
        [
            "demo", "status", "--profile", "Demo",
            "--allow-network-policy-mismatch", "--lock-dir", str(tmp_path / "locks"),
        ],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code == 0, payload


# -- AC-0005: page helpers ---------------------------------------------------


async def test_wait_for_host_skips_about_blank() -> None:
    session = FakeSession(url="about:blank")
    ctx = _ctx(session)

    async def _flip() -> None:
        await asyncio.sleep(0.03)
        session.url = "https://example.com/home"

    task = asyncio.create_task(_flip())
    url = await ctx.wait_for_host("example.com", timeout_ms=2000)
    await task
    assert url == "https://example.com/home"


async def test_cloudflare_wait_and_timeout() -> None:
    session = FakeSession(url="https://example.com/")
    session.title = "Just a moment..."
    ctx = _ctx(session)

    async def _clear() -> None:
        await asyncio.sleep(0.03)
        session.title = "Home"

    task = asyncio.create_task(_clear())
    await ctx.wait_cloudflare_clear(timeout_ms=2000)
    await task

    session.title = "Attention Required! | Cloudflare"
    with pytest.raises(RiskBlockedError) as exc:
        await ctx.wait_cloudflare_clear(timeout_ms=30)
    assert exc.value.signal == "cloudflare_challenge"
    assert exc.value.collaboration_url == "http://127.0.0.1:56661/session/prf_fake"


async def test_warmup_then_in_page_navigate() -> None:
    import time

    session = FakeSession(url="about:blank")
    ctx = _ctx(session)
    started = time.monotonic()
    await ctx.warmup_then_navigate(
        "https://www.example.com/",
        "https://www.example.com/search?q=x",
        dwell_seconds=0.05,
    )
    elapsed = time.monotonic() - started
    assert session.url == "https://www.example.com/search?q=x"
    calls = session.calls
    home_idx = next(
        i for i, (method, arg) in enumerate(calls)
        if method == "new_page" and arg == "https://www.example.com/"
    )
    nav_idx = next(
        i for i, (method, arg) in enumerate(calls)
        if arg.startswith("location.href =")
    )
    # Homepage first (with a host poll in between), in-page nav second.
    assert home_idx < nav_idx
    assert any(
        method == "extract" and arg == "location.href"
        for method, arg in calls[home_idx:nav_idx]
    )
    assert elapsed >= 0.045


def test_same_origin_fetch_js_and_big_int_parse() -> None:
    js = build_same_origin_fetch_js("https://example.com/api", method="POST", body={"a": 1})
    assert "\\d{16,}" in js
    assert "JSON.parse(safeText)" in js
    assert "credentials: 'include'" in js
    # Invoked IIFE: a bare arrow literal never issues the request.
    assert js.strip().startswith("(async () =>")
    assert js.strip().endswith("})()")

    preserved = stringify_big_int_ids('{"id": 1234567890123456789, "n": 42}')
    assert json.loads(preserved) == {"id": "1234567890123456789", "n": 42}

    # Digits inside a JSON string literal are data, not ids (f0008).
    with_string = stringify_big_int_ids(
        '{"msg": "id:1234567890123456789,ok", "id": 1234567890123456789}'
    )
    decoded = json.loads(with_string)
    assert decoded["msg"] == "id:1234567890123456789,ok"
    assert decoded["id"] == "1234567890123456789"

    # Raw page-side strings (not pre-shaped dicts): empty / HTML / JSON.
    parsed = parse_fetch_payload('{"status": 200, "data": {"id": 1234567890123456789}}')
    assert parsed["data"]["id"] == "1234567890123456789"
    assert isinstance(parsed["data"]["id"], str)

    empty = parse_fetch_payload("")
    assert empty["empty"] is True and empty["data"] is None

    non_json = parse_fetch_payload("<html><body>412 Precondition Failed</body></html>")
    assert non_json["non_json"] is True  # structured, no exception
    assert non_json["body_preview"].startswith("<html>")


def test_same_origin_fetch_js_executes_in_node(tmp_path: Path) -> None:
    """Execute the generated JS in Node with a stubbed fetch (f0001)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node not available for JS execution evidence")
    expr = build_same_origin_fetch_js("https://example.com/api")
    (tmp_path / "expr.js").write_text(expr, encoding="utf-8")
    runner = tmp_path / "runner.mjs"
    runner.write_text(
        "import { readFileSync } from 'node:fs';\n"
        "const expr = readFileSync(new URL('./expr.js', import.meta.url), 'utf8');\n"
        "const bodies = [\n"
        "  '{\"msg\": \"id:1234567890123456789,ok\", \"id\": 1234567890123456789}',\n"
        "  '<html>412</html>',\n"
        "  '',\n"
        "];\n"
        "let i = 0;\n"
        "globalThis.fetch = async () => {\n"
        "  const text = bodies[i++];\n"
        "  return {status: 200, ok: true, text: async () => text};\n"
        "};\n"
        "for (let n = 0; n < bodies.length; n++) {\n"
        "  console.log(JSON.stringify(await eval(expr)));\n"
        "}\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [node, str(runner)], capture_output=True, text=True, timeout=30, check=False
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
    first = json.loads(lines[0])
    assert first["data"]["id"] == "1234567890123456789"
    assert first["data"]["msg"] == "id:1234567890123456789,ok"
    assert json.loads(lines[1])["non_json"] is True
    assert json.loads(lines[2])["empty"] is True


async def test_same_origin_fetch_via_context() -> None:
    session = FakeSession(url="https://example.com/")
    # Raw JSON text as the page would return it (stringified envelope).
    session.fetch_raw = (
        '{"status": 200, "ok": true, "empty": false, '
        '"data": {"id": 1234567890123456789}}'
    )
    ctx = _ctx(session)
    result = await ctx.same_origin_fetch("https://example.com/api")
    assert result["status"] == 200
    assert result["data"]["id"] == "1234567890123456789"
    assert isinstance(result["data"]["id"], str)


# -- AC-0006: risk breaker ---------------------------------------------------


def test_detect_risk_signal() -> None:
    assert detect_risk_signal("please verify captcha") == "captcha"
    assert detect_risk_signal("punish?x5secdata=1") == "punish"
    assert detect_risk_signal("HTTP 429 Too Many Requests") == "rate_limited"
    assert detect_risk_signal("https://passport.jd.com/new/login") == "login_wall"
    assert detect_risk_signal("Verify you are human — Turnstile") == "turnstile"
    assert detect_risk_signal("baxia-dialog-content") == "captcha"
    assert detect_risk_signal("risk_handler?uuid=1") == "punish"
    assert detect_risk_signal("ordinary article text") is None


async def test_risk_breaker_aborts_without_retry() -> None:
    session = FakeSession(url="https://example.com/login")
    session.body = "滑动验证 captcha"
    ctx = _ctx(session)
    with pytest.raises(RiskBlockedError) as exc:
        await ctx.assert_no_risk()
    assert exc.value.code == "risk_blocked"
    assert exc.value.details["collaboration_url"].endswith("/session/prf_fake")


# -- AC-0007: confirmation gate + serial lock --------------------------------


def test_confirmation_gate() -> None:
    adapter = _adapter()
    write = adapter.action("publish-note")
    assert write is not None
    with pytest.raises(SiteError) as exc:
        assert_confirmed(write, confirm=False)
    assert exc.value.code == "confirmation_required"
    assert_confirmed(write, confirm=True)

    pub = adapter.action("go-public")
    assert pub is not None
    with pytest.raises(SiteError) as exc2:
        assert_confirmed(pub, confirm=True, publish=False)
    assert exc2.value.details["missing"] == "publish"
    assert_confirmed(pub, confirm=True, publish=True)


def test_profile_lock_conflict(tmp_path: Path) -> None:
    lock_a = ProfileLock("prf_same", tmp_path)
    lock_b = ProfileLock("prf_same", tmp_path)
    lock_a.acquire()
    try:
        with pytest.raises(SiteError) as exc:
            lock_b.acquire()
        assert exc.value.code == "profile_lock_conflict"
    finally:
        lock_a.release()
    lock_b.acquire()
    lock_b.release()


# -- AC-0008: config 0600/no-profile + scrubbing -----------------------------


def test_site_config_atomic_0600_and_profile_rejection(tmp_path: Path) -> None:
    path = tmp_path / "sites.json"
    store = SiteConfigStore(path)
    store.set_value("demo", "default_project", "proj-1")
    assert store.get_value("demo", "default_project") == "proj-1"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with pytest.raises(SiteError) as exc:
        store.set_value("demo", "profile", "prf_x")
    assert exc.value.code == "invalid_site_config"
    with pytest.raises(SiteError):
        store.save({"demo": {"nested": [{"profile_id": "prf_y"}]}})
    # Existing good file untouched by rejected writes.
    assert store.get_value("demo", "default_project") == "proj-1"


def test_scrub_secrets_never_leaks() -> None:
    payload = {
        "password": "hunter2-secret",
        "nested": {"api_key": "sk-live-123"},
        "text": "token=abc123 card 4111-1111-1111-1111 cvv=123 card_number=4111222233334444 "
        "ss://ZXNjb3JlZA@host:8388#sub https://x/sub?token=zzz",
        "css": "--card: #171c36; .bet-card:hover { color: red; } const card = items[0];",
        "subscription_url": "https://example.com/sub?token=zzz",
        "normal": "visible",
    }
    scrubbed = scrub_secrets(payload, ("hunter2-secret",))
    blob = json.dumps(scrubbed)
    for leak in ("hunter2-secret", "sk-live-123", "4111", "ss://", "/sub?token="):
        assert leak not in blob
    assert scrubbed["normal"] == "visible"
    assert "--card: #171c36;" in scrubbed["css"]
    assert ".bet-card:hover" in scrubbed["css"]
    assert "const card = items[0];" in scrubbed["css"]
    assert "abc123" not in blob
    assert "cvv=123" not in blob


def test_credential_provider_repr_and_missing() -> None:
    from cbrowser.agent_executor.sites.runtime import (
        CallableCredentialProvider,
        Credential,
    )

    provider = CallableCredentialProvider(
        lambda alias: {"username": "u1", "password": "p1-secret"}
    )
    cred = resolve_credential("demo-main", provider)
    assert isinstance(cred, Credential)
    assert "p1-secret" not in repr(cred)
    with pytest.raises(SiteError) as exc:
        resolve_credential("demo-main", None)
    assert exc.value.code == "credential_unavailable"


# -- Round-1 review regressions (t0380 code/test f0002-f0009) ---------------


async def test_direct_endpoint_flags_do_not_bypass_network_policy(
    tmp_path: Path, capsys
) -> None:
    registry = _registry(_adapter())
    session_calls: list[dict] = []

    def _factory(**kw: object) -> FakeSession:
        session_calls.append(kw)
        return FakeSession()

    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": "prx_1"})
    code, payload = await _run_capture(
        [
            "demo", "status", "--profile", "Demo",
            "--endpoint", "ws://127.0.0.1:1/cdp", "--runtime-instance", "rt-1",
            "--lock-dir", str(tmp_path / "locks"),
        ],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=_factory,
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "network_policy_mismatch"
    assert session_calls == []


async def test_adapter_loader_callback_failures_are_structured(
    tmp_path: Path, capsys
) -> None:
    for name, body in (
        (
            "boom_create",
            "def create_adapter():\n    raise RuntimeError('create boom')\n",
        ),
        (
            "boom_register",
            "def register(registry):\n    raise ValueError('register boom')\n",
        ),
    ):
        ext = tmp_path / name
        ext.mkdir()
        (ext / "bad.py").write_text(body, encoding="utf-8")
        code, payload = await _run_capture(
            ["list", "--adapter-dir", str(ext)], capsys
        )
        assert code != 0
        assert payload["error"]["code"] == "adapter_load_failed"
        assert "boom" in payload["error"]["message"]


async def test_error_envelope_scrubs_registered_secrets(
    tmp_path: Path, capsys
) -> None:
    secret = "s3cr3t-registered-value"

    async def handler(ctx: SiteContext, params: dict) -> dict:
        ctx.register_secret(secret)
        raise RuntimeError(f"login failed for {secret}")

    registry = _registry(_adapter(handler=handler))
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert secret not in json.dumps(payload)


async def test_lock_is_keyed_by_resolved_profile_id(
    tmp_path: Path, capsys
) -> None:
    registry = _registry(_adapter())
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": "prx_1"})
    held = ProfileLock("prf_fake", tmp_path / "locks")
    held.acquire()
    try:
        code, payload = await _run_capture(
            [
                "demo", "status", "--profile", "Demo",
                "--allow-network-policy-mismatch",
                "--lock-dir", str(tmp_path / "locks"),
            ],
            capsys,
            registry_factory=lambda dirs: registry,
            session_factory=lambda **kw: FakeSession(),
            control_factory=lambda **kw: control,
        )
    finally:
        held.release()
    assert code != 0
    assert payload["error"]["code"] == "profile_lock_conflict"


async def test_cli_wires_env_credential_provider(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_DEMO_USERNAME", "env-user")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_DEMO_PASSWORD", "env-pass-secret")

    async def handler(ctx: SiteContext, params: dict) -> dict:
        cred = ctx.credential("demo")
        return {"has_username": bool(cred.username), "has_password": bool(cred.password)}

    registry = _registry(_adapter(handler=handler))
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code == 0, payload
    assert payload["data"] == {"has_username": True, "has_password": True}
    assert "env-pass-secret" not in json.dumps(payload)
    assert "env-user" not in json.dumps(payload)


async def test_non_serializable_handler_result_is_structured(
    tmp_path: Path, capsys
) -> None:
    async def handler(ctx: SiteContext, params: dict) -> dict:
        return {"bad": {1, 2}}

    registry = _registry(_adapter(handler=handler))
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "internal_error"


async def test_cli_risk_envelope_and_no_retry(tmp_path: Path, capsys) -> None:
    calls: list[int] = []

    async def handler(ctx: SiteContext, params: dict) -> dict:
        calls.append(1)
        await ctx.assert_no_risk()
        return {"unreachable": True}

    registry = _registry(_adapter(handler=handler))
    session = FakeSession(url="https://example.com/verify")
    session.body = "Turnstile captcha verify"
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: session,
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "risk_blocked"
    assert payload["error"]["details"]["collaboration_url"].endswith(
        "/session/prf_fake"
    )
    assert payload["error"]["details"]["signal"] in ("captcha", "turnstile")
    assert len(calls) == 1


async def test_cyclic_handler_result_and_lock_failure_are_enveloped(
    tmp_path: Path, capsys
) -> None:
    async def handler(ctx: SiteContext, params: dict) -> dict:
        cyclic: dict = {"name": "loop"}
        cyclic["self"] = cyclic
        return cyclic

    registry = _registry(_adapter(handler=handler))
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code == 0, payload
    assert payload["data"]["self"] == "[circular]"

    # --lock-dir pointing under a regular file -> structured lock error.
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    code, payload = await _run_capture(
        [
            "demo", "status", "--profile", "Demo",
            "--lock-dir", str(blocker / "locks"),
        ],
        capsys,
        registry_factory=lambda dirs: registry,
        session_factory=lambda **kw: FakeSession(),
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "profile_lock_failed"


async def test_missing_token_is_structured_not_systemexit(
    tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CBROWSER_AGENT_TOKEN", raising=False)
    monkeypatch.setenv("CBROWSER_TOKEN_FILE", str(tmp_path / "no-token"))
    registry = _registry(_adapter())
    control = _FakeControl(profile={"profile_id": "prf_fake", "proxy_id": None})
    code, payload = await _run_capture(
        ["demo", "status", "--profile", "Demo", "--lock-dir", str(tmp_path / "locks")],
        capsys,
        registry_factory=lambda dirs: registry,
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "missing_token"


def test_profile_lock_shared_vs_exclusive_modes(tmp_path: Path) -> None:
    """Shared profile locks coexist while remaining mutually exclusive with non-concurrent exclusive locks."""
    shared_a = ProfileLock("prf_mix", tmp_path, shared=True)
    shared_b = ProfileLock("prf_mix", tmp_path, shared=True)
    exclusive = ProfileLock("prf_mix", tmp_path, shared=False)

    shared_a.acquire()
    try:
        shared_b.acquire()
        try:
            with pytest.raises(SiteError) as exc:
                exclusive.acquire()
            assert exc.value.code == "profile_lock_conflict"
        finally:
            shared_b.release()
    finally:
        shared_a.release()

    exclusive.acquire()
    try:
        with pytest.raises(SiteError) as exc2:
            shared_a.acquire()
        assert exc2.value.code == "profile_lock_conflict"
    finally:
        exclusive.release()


async def test_ui_lock_enforces_timeout_invalidates_activation_and_flushes(tmp_path: Path) -> None:
    class _Sess(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.invalidated = 0

        def invalidate_activation(self) -> None:
            self.invalidated += 1

    sess = _Sess()
    flushed = 0

    async def _flush() -> None:
        nonlocal flushed
        flushed += 1

    ctx1 = SiteContext(
        session=sess,
        adapter=_adapter(),
        action=ActionDef("status", level="read", description="s", params_schema={}),
        profile_selector="Demo",
        profile_id="prf_ui",
        lock_dir=tmp_path / "locks",
        concurrent_sessions=True,
        on_ui_unlock=_flush,
    )
    ctx2 = SiteContext(
        session=sess,
        adapter=_adapter(),
        action=ActionDef("status", level="read", description="s", params_schema={}),
        profile_selector="Demo",
        profile_id="prf_ui",
        lock_dir=tmp_path / "locks",
        concurrent_sessions=True,
    )

    async with ctx1.ui_lock(timeout=1.0):
        assert sess.invalidated == 1
        with pytest.raises(SiteError) as exc:
            async with ctx2.ui_lock(timeout=0.08):
                pass
        assert exc.value.code == "profile_lock_conflict"
    assert sess.invalidated == 2
    assert flushed == 1

    # Nonexistent --token-file is also missing_token, not internal_error.
    code, payload = await _run_capture(
        [
            "demo", "status", "--profile", "Demo",
            "--token-file", str(tmp_path / "does-not-exist"),
            "--lock-dir", str(tmp_path / "locks"),
        ],
        capsys,
        registry_factory=lambda dirs: registry,
        control_factory=lambda **kw: control,
    )
    assert code != 0
    assert payload["error"]["code"] == "missing_token"


def test_profile_lock_shared_vs_exclusive_modes(tmp_path: Path) -> None:
    """Shared profile locks coexist while remaining mutually exclusive with non-concurrent exclusive locks."""
    shared_a = ProfileLock("prf_mix", tmp_path, shared=True)
    shared_b = ProfileLock("prf_mix", tmp_path, shared=True)
    exclusive = ProfileLock("prf_mix", tmp_path, shared=False)

    shared_a.acquire()
    try:
        shared_b.acquire()
        try:
            with pytest.raises(SiteError) as exc:
                exclusive.acquire()
            assert exc.value.code == "profile_lock_conflict"
        finally:
            shared_b.release()
    finally:
        shared_a.release()

    exclusive.acquire()
    try:
        with pytest.raises(SiteError) as exc2:
            shared_a.acquire()
        assert exc2.value.code == "profile_lock_conflict"
    finally:
        exclusive.release()


async def test_ui_lock_enforces_timeout_invalidates_activation_and_flushes(tmp_path: Path) -> None:
    class _Sess(FakeSession):
        def __init__(self) -> None:
            super().__init__()
            self.invalidated = 0

        def invalidate_activation(self) -> None:
            self.invalidated += 1

    sess = _Sess()
    flushed = 0

    async def _flush() -> None:
        nonlocal flushed
        flushed += 1

    ctx1 = SiteContext(
        session=sess,
        adapter=_adapter(),
        action=ActionDef("status", level="read", description="s", params_schema={}),
        profile_selector="Demo",
        profile_id="prf_ui",
        lock_dir=tmp_path / "locks",
        concurrent_sessions=True,
        on_ui_unlock=_flush,
    )
    ctx2 = SiteContext(
        session=sess,
        adapter=_adapter(),
        action=ActionDef("status", level="read", description="s", params_schema={}),
        profile_selector="Demo",
        profile_id="prf_ui",
        lock_dir=tmp_path / "locks",
        concurrent_sessions=True,
    )

    async with ctx1.ui_lock(timeout=1.0):
        assert sess.invalidated == 1
        with pytest.raises(SiteError) as exc:
            async with ctx2.ui_lock(timeout=0.08):
                pass
        assert exc.value.code == "profile_lock_conflict"
    assert sess.invalidated == 2
    assert flushed == 1
