"""t0384: vcc / flower utility site adapters."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.errors import RiskBlockedError, SiteError
from cbrowser.agent_executor.sites.flower import (
    FLOWER_ADAPTER,
    filter_active_services,
    parse_traffic,
    resolve_base,
)
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.sites.runtime import EnvCredentialProvider, SiteContext
from cbrowser.agent_executor.sites.vcc import (
    VCC_ADAPTER,
    mask_card_number,
    mask_cvv,
    mask_expiry,
    parse_balance,
)


def _envelope(data: Any, *, status: int = 200) -> str:
    return json.dumps({"status": status, "ok": status < 400, "empty": False, "data": data}, ensure_ascii=False)


class FakeSession:
    def __init__(self) -> None:
        self.profile_id = "prf_fake"
        self.runtime_instance_id = "rt-1"
        self.active_target_id: str | None = None
        self.url = "about:blank"
        self.title = ""
        self.body = ""
        self.cookie = ""
        self.calls: list[tuple[str, Any]] = []
        self.fetched_urls: list[str] = []
        self.fetch_queue: list[tuple[str, str]] = []
        self.snapshot_nodes: list[dict] = []
        self.dom_values: dict[str, Any] = {}
        self.last_input_text = ""
        self.login_form = True
        self.turnstile_present = False
        self.card_detail = {"card_number": "4111 1111 1111 1111", "expiry": "12/29", "cvv": "987"}

    async def list_targets(self) -> list[dict]:
        return [{"target_id": "t-1", "url": self.url}]

    async def new_page(self, url: str | None = None) -> dict:
        self.calls.append(("new_page", url))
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
        self.calls.append(("wait_for", expression))
        if "#inputEmail" in expression and "null" in expression:
            value = not self.login_form
        else:
            value = True
        if not value:
            raise SiteError("step_timeout", "fake wait_for unsatisfied")
        return {"value": value}

    async def wait_for_target_count(self, count: int, timeout_ms: int) -> dict:
        raise SiteError("step_timeout", "fake target count")

    async def snapshot(self, target_id: str) -> dict:
        self.calls.append(("snapshot", target_id))
        return {"target_id": target_id, "nodes": list(self.snapshot_nodes)}

    def _resolve(self, ref: str) -> dict | None:
        return next((n for n in self.snapshot_nodes if n.get("ref") == ref), None)

    async def click(self, target_id: str, ref: str) -> dict:
        self.calls.append(("click", ref))
        node = self._resolve(ref)
        name = str(node.get("name", "")) if node else ""
        if name == "登录":
            self.login_form = False
            if getattr(self, "two_step_after_login", False):
                self.url = "https://vcc.agency/auth/two-step"
        return {"x": 1, "y": 2}

    async def input_text(self, target_id: str, ref: str, text: str) -> dict:
        self.calls.append(("input", (ref, text)))
        self.last_input_text = text
        return {}

    async def press_key(self, target_id: str, key: str, ref: str | None = None) -> dict:
        self.calls.append(("press_key", key))
        return {"key": key}

    async def set_input_files(self, target_id: str, ref: str, files: list[str]) -> dict:
        self.calls.append(("set_input_files", (ref, list(files))))
        return {}

    async def extract(self, target_id: str, expression: str) -> dict:
        self.calls.append(("extract", expression))
        if expression.startswith("location.href ="):
            self.url = json.loads(expression.split("=", 1)[1].strip())
            return {"value": self.url}
        if expression == "location.href":
            return {"value": self.url}
        if expression == "document.title":
            return {"value": self.title}
        if expression == "document.cookie":
            return {"value": self.cookie}
        if "challenges.cloudflare.com" in expression and "querySelector" in expression:
            return {"value": {"present": bool(self.turnstile_present), "passed": False}}
        if "dologin.php" in expression:
            return {"value": {"login_form": self.login_form}}
        if "numMatch" in expression:
            return {"value": self.card_detail}
        if "innerText.slice(0, 2000)" in expression or expression == "(document.body ? document.body.innerText : '')":
            if expression == "(document.body ? document.body.innerText : '')":
                return {"value": self.body}
            return {"value": f"{self.url}\n{self.title}\n{self.body[:2000]}"}
        if "fetch(init.url" in expression:
            assert expression.strip().startswith("(async () =>")
            init = json.loads(expression.split("const init = ", 1)[1].split(";\n", 1)[0])
            url = str(init["url"])
            self.fetched_urls.append(url)
            for needle, raw in reversed(self.fetch_queue):
                if needle in url:
                    return {"value": raw}
            raise AssertionError(f"no fake fetch response queued for {url}")
        for marker, value in self.dom_values.items():
            if marker in expression:
                return {"value": value}
        return {"value": None}

    async def cleanup(self) -> dict:
        return {}

    async def close(self) -> None:
        return None


class FakeControl:
    def __init__(self, *, proxy_id: str | None = "prx_1") -> None:
        self._proxy_id = proxy_id
        self.pushed: list[tuple[str, str]] = []

    async def get_profile(self, selector: str) -> dict:
        return {"profile_id": "prf_fake", "proxy_id": self._proxy_id}

    async def push_artifact(self, selector: str, path: Any, remote_name: str | None = None) -> dict:
        name = remote_name or Path(str(path)).name
        self.pushed.append((selector, name))
        return {"sandbox_path": f"/exchange/uploads/{name}"}


def _ctx(session: FakeSession, adapter: Any, action_name: str, *, control: Any = None, **kw: Any) -> SiteContext:
    action = adapter.action(action_name)
    assert action is not None
    kw.setdefault("credential_provider", EnvCredentialProvider())
    return SiteContext(
        session=session,
        adapter=adapter,
        action=action,
        profile_selector="Demo",
        profile_id="prf_fake",
        runtime_instance_id="rt-1",
        base_url="http://127.0.0.1:56661",
        control_client=control or FakeControl(),
        poll_interval=0.01,
        **kw,
    )


def _handler(adapter: Any, name: str):
    action = adapter.action(name)
    assert action is not None and action.handler is not None
    return action.handler


def test_registry_and_no_money_actions() -> None:
    registry = load_registry(include_env=False)
    vcc = registry.require("vcc")
    assert vcc.network_policy == "overseas_proxy"
    assert {a.name for a in vcc.actions} == {
        "status", "login", "balance", "recharges", "daily-consume", "notifications", "cards", "orders"
    }
    flower = registry.require("flower")
    assert {a.name for a in flower.actions} == {"status", "login", "overview", "services", "traffic"}
    money_ops = {"open-card", "recharge", "roll-out", "rollout", "dispose", "cancel-card", "reset", "renew", "pay"}
    assert {a.name for a in vcc.actions}.isdisjoint(money_ops)
    assert {a.name for a in flower.actions}.isdisjoint(money_ops | {"reset-traffic", "renew-plan"})


def test_vcc_masking_and_balance_parse() -> None:
    assert mask_card_number("4111 1111 1111 1111") == "***1111"
    assert mask_card_number("*1234") == "*1234"
    assert mask_expiry("12/29") == "**/**"
    assert mask_cvv("987") == "***"
    parsed = parse_balance(
        {"balance": 10.5, "availableBalance": 9.0, "fundAmount": 100, "fundHandleAmount": 1, "openCardFeeAmount": 2, "rechargeFeeAmountRate": 0.03}
    )
    assert parsed["available_balance"] == 9.0
    assert parsed["recharge_fee_rate"] == 0.03


def test_flower_parse_traffic_redacts_subscriptions() -> None:
    text = (
        "套餐名称：Global Acceleration Max\n到期日：2027/01/02 (月付)\n下次重置日：2026/08/02\n"
        "总用量：120.50GB / 1000GB 上传 30.25GB 下载 90.25GB\n"
        "订阅 ss://ZXNjb3JlZA@host:8388#sub https://example.com/sub?token=sekret\n"
    )
    parsed = parse_traffic(text)
    assert parsed["expiry"] == "2027/01/02"
    assert parsed["billing_cycle"] == "月付"
    assert parsed["used_gb"] == "120.50" and parsed["total_gb"] == "1000"
    assert parsed["upload_gb"] == "30.25" and parsed["download_gb"] == "90.25"
    blob = json.dumps(parsed)
    assert "ss://" not in blob and "token=sekret" not in blob
    # Path-token subscription links (no token= marker) are redacted too.
    parsed2 = parse_traffic("套餐名称：PlanX https://x.example/link/AbC123tokenXYZ\n到期日：2027/01/02")
    assert "AbC123tokenXYZ" not in json.dumps(parsed2)
    assert parsed2["plan"].startswith("PlanX")
    # /clash/ and bare opaque path tokens are stripped wholesale too (f0010).
    parsed3 = parse_traffic("套餐名称：PlanY https://example.com/clash/AbC123tokenXYZ999\n到期日期：2027/01/02\n下次重置日期：2026/08/02")
    assert "AbC123tokenXYZ999" not in json.dumps(parsed3)
    assert parsed3["expiry"] == "2027/01/02"
    assert parsed3["next_reset"] == "2026/08/02"
    # Uppercase scheme / protocol-relative forms are stripped too (f0015).
    parsed4 = parse_traffic("套餐名称：PlanZ HTTPS://EXAMPLE.COM/CLASH/TOK3NABC999\n到期日：2027/01/02")
    assert "TOK3NABC999" not in json.dumps(parsed4)
    parsed5 = parse_traffic("套餐名称：PlanW //cdn.example.com/link/TOK3NABC9999\n到期日：2027/01/02")
    assert "TOK3NABC9999" not in json.dumps(parsed5)
    parsed6 = parse_traffic("套餐名称：PlanV www.example.com/clash/TOK3NABC9999\n到期日：2027/01/02")
    assert "TOK3NABC9999" not in json.dumps(parsed6)
    parsed7 = parse_traffic("套餐名称：PlanU example.com/clash/TOK3NABC9999\n到期日：2027/01/02")
    assert "TOK3NABC9999" not in json.dumps(parsed7)
    # Compact no-space usage ratio must NOT be mistaken for a bare host.
    parsed8 = parse_traffic("套餐名称：PlanT\n总用量 120.50GB/1000GB")
    assert parsed8["used_gb"] == "120.50" and parsed8["total_gb"] == "1000"


def test_flower_filter_active_services() -> None:
    rows = [
        {"status": "有效的", "href": "https://flower.yt/clientarea.php?action=productdetails&id=42", "text": "服务A"},
        {"status": "已删除", "href": "https://flower.yt/clientarea.php?action=productdetails&id=43", "text": "旧"},
        {"status": "Active", "href": "https://flower.yt/clientarea.php?action=productdetails&id=44", "text": "服务B"},
        {"status": "已取消", "href": "https://flower.yt/clientarea.php?action=productdetails&id=45", "text": "取消件"},
        {"status": "Cancelled", "href": "https://flower.yt/clientarea.php?action=productdetails&id=46", "text": "cancelled row"},
    ]
    active = filter_active_services(rows)
    assert [s["service_id"] for s in active] == ["42", "44"]


async def test_vcc_cards_reveal_gate_and_scrubbed_stdout(tmp_path: Path, capsys) -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1, "username": "u"}}))
    ]
    session.dom_values = {
        "table tbody tr": [
            {"card_number": "4111 1111 1111 1111", "organization": "VISA", "balance": "10.00 USD", "expiry": "12/29", "cvv": "987", "state": "valid", "remark": "", "total_consume": "0", "create_time": "2026-01-01"}
        ]
    }
    session.snapshot_nodes = [
        {"ref": "r-detail", "role": "button", "name": "Detail", "tag": "button", "attrs": {}},
    ]

    def _factory(**kw: Any) -> FakeSession:
        return session

    code = await run_site_command(
        ["vcc", "cards", "--profile", "Demo", "--reveal-detail", "--lock-dir", str(tmp_path / "l")],
        session_factory=_factory,
        control_factory=lambda **kw: FakeControl(),
    )
    payload = json.loads(capsys.readouterr().out.strip())
    assert code != 0
    assert payload["error"]["code"] == "confirmation_required"

    code = await run_site_command(
        ["vcc", "cards", "--profile", "Demo", "--reveal-detail", "--confirm", "--lock-dir", str(tmp_path / "l")],
        session_factory=_factory,
        control_factory=lambda **kw: FakeControl(),
    )
    out = capsys.readouterr().out
    payload = json.loads(out.strip())
    assert code == 0, payload
    # Full PAN/expiry/CVV never reach stdout even on the reveal path.
    assert "4111" not in out and "12/29" not in out and "987" not in out
    # Framework scrubber redacts the sensitive card_number key wholesale.
    assert payload["data"]["cards"][0]["card_number"] == "[redacted]"


async def test_vcc_orders_routing_and_login_wall() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 401, "msg": "unauthorized"}))
    ]
    ctx = _ctx(session, VCC_ADAPTER, "balance")
    with pytest.raises(RiskBlockedError) as excinfo:
        await _handler(VCC_ADAPTER, "balance")(ctx, {})
    assert excinfo.value.signal == "login_wall"

    session2 = FakeSession()
    session2.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}}))
    ]
    session2.dom_values = {
        "querySelectorAll('table')": {"headers": ["订单号", "金额"], "rows": [{"订单号": "o1", "金额": "10"}]},
    }
    ctx2 = _ctx(session2, VCC_ADAPTER, "orders")
    result = await _handler(VCC_ADAPTER, "orders")(ctx2, {"kind": "consumption-history"})
    assert result["rows"][0]["订单号"] == "o1"
    assert any("/consumption-history" in str(a) for _, a in session2.calls if isinstance(a, str))

    session3 = FakeSession()
    ctx3 = _ctx(session3, VCC_ADAPTER, "orders")
    with pytest.raises(SiteError) as exc:
        await _handler(VCC_ADAPTER, "orders")(ctx3, {"kind": "bogus"})
    assert exc.value.code == "invalid_params"
    assert session3.calls == []


async def test_vcc_balance_login_code_maps_to_wall() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}})),
        ("/bc/api_client/current", _envelope({"code": 10111, "msg": "未登录, 需要先登录"})),
    ]
    ctx = _ctx(session, VCC_ADAPTER, "balance")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(VCC_ADAPTER, "balance")(ctx, {})
    assert exc.value.signal == "login_wall"


async def test_vcc_login_two_step_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC2_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC2_PASSWORD", "p1-secret")
    session = FakeSession()
    session.two_step_after_login = True
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1, "username": "u1"}}))
    ]
    session.snapshot_nodes = [
        {"ref": "r-email", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "邮箱", "type": "email"}},
        {"ref": "r-pass", "role": "textbox", "name": "", "tag": "input", "attrs": {"type": "password"}},
        {"ref": "r-login", "role": "button", "name": "登录", "tag": "button", "attrs": {}},
        {"ref": "r-code", "role": "textbox", "name": "", "tag": "input", "attrs": {"type": "text"}},
        {"ref": "r-verify", "role": "button", "name": "验证", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, VCC_ADAPTER, "login")
    result = await _handler(VCC_ADAPTER, "login")(
        ctx, {"credential_alias": "vcc2", "email_code": "123456"}
    )
    assert result == {"logged_in": True}
    assert ("input", ("r-code", "123456")) in session.calls


async def test_vcc_login_totp_branch() -> None:
    from cbrowser.agent_executor.sites.runtime import CallableCredentialProvider

    session = FakeSession()
    session.two_step_after_login = True
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1, "username": "u1"}}))
    ]
    session.snapshot_nodes = [
        {"ref": "r-email", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "邮箱", "type": "email"}},
        {"ref": "r-pass", "role": "textbox", "name": "", "tag": "input", "attrs": {"type": "password"}},
        {"ref": "r-login", "role": "button", "name": "登录", "tag": "button", "attrs": {}},
        {"ref": "r-code", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "验证码"}},
        {"ref": "r-verify", "role": "button", "name": "验证", "tag": "button", "attrs": {}},
    ]
    provider = CallableCredentialProvider(
        lambda alias: {"username": "u1", "password": "p1-secret", "totp_code": "654321"}
    )
    ctx = _ctx(session, VCC_ADAPTER, "login", credential_provider=provider)
    result = await _handler(VCC_ADAPTER, "login")(ctx, {"credential_alias": "vcc-totp"})
    assert result == {"logged_in": True}
    assert ("input", ("r-code", "654321")) in session.calls
    assert ("click", "r-verify") in session.calls


async def test_vcc_10111_code_alone_maps_login_wall() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}})),
        ("/bc/api_client/current", _envelope({"code": 10111, "msg": "expired"})),
    ]
    ctx = _ctx(session, VCC_ADAPTER, "balance")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(VCC_ADAPTER, "balance")(ctx, {})
    assert exc.value.signal == "login_wall"


async def test_vcc_notifications_read_filter_and_cards_pagination() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}})),
        ("/bc/api_client_inform", _envelope({"code": 0, "content": [{"title": "未读"}]})),
    ]
    ctx = _ctx(session, VCC_ADAPTER, "notifications")
    result = await _handler(VCC_ADAPTER, "notifications")(ctx, {"read": "true", "page": 3})
    assert result["items"][0]["title"] == "未读"
    assert any("pageNumber=3" in u and "read=true" in u for u in session.fetched_urls)

    session2 = FakeSession()
    session2.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}}))
    ]
    session2.dom_values = {"table tbody tr": []}
    session2.snapshot_nodes = [
        {"ref": "r-page2", "role": "button", "name": "2", "tag": "button", "attrs": {}},
    ]
    ctx2 = _ctx(session2, VCC_ADAPTER, "cards")
    result2 = await _handler(VCC_ADAPTER, "cards")(ctx2, {"page": 2})
    assert result2["page"] == 2
    assert ("click", "r-page2") in session2.calls


async def test_vcc_status_login_redirect_false() -> None:
    session = FakeSession()
    orig_new_page = session.new_page

    async def _new_page(url: str | None = None) -> dict:
        result = await orig_new_page(url)
        if url and "dashboard" in url:
            session.url = "https://vcc.agency/auth/login"
        return result

    session.new_page = _new_page  # type: ignore[method-assign]
    ctx = _ctx(session, VCC_ADAPTER, "status")
    result = await _handler(VCC_ADAPTER, "status")(ctx, {})
    assert result["logged_in"] is False


async def test_vcc_orders_header_scrub_and_pagination() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}}))
    ]
    session.dom_values = {
        "querySelectorAll('table')": {
            "headers": ["卡号", "安全码", "有效期", "备注"],
            "rows": [{"卡号": "4111111111111111", "安全码": "987", "有效期": "2029-12", "过期时间": "12/29", "备注": "4111111111111111 Dec-29 2029年12月"}],
        }
    }
    session.snapshot_nodes = [
        {"ref": "r-page2", "role": "button", "name": "2", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, VCC_ADAPTER, "orders")
    result = await _handler(VCC_ADAPTER, "orders")(ctx, {"kind": "open-card", "page": 2})
    row = result["rows"][0]
    assert row["卡号"] == "***1111"
    assert row["安全码"] == "***"
    assert row["有效期"] == "**/**"
    assert row["过期时间"] == "**/**"
    assert "4111" not in row["备注"] and "Dec-29" not in row["备注"] and "2029年12月" not in row["备注"]
    assert ("click", "r-page2") in session.calls


async def test_schema_and_profile_both_sites(capsys) -> None:
    from cbrowser.agent_executor.sites.flower import FLOWER_ADAPTER as _F
    from cbrowser.agent_executor.sites.vcc import VCC_ADAPTER as _V

    for site, adapter in (("vcc", _V), ("flower", _F)):
        assert adapter.network_policy == "overseas_proxy"
        code = await run_site_command(["schema", site])
        payload = json.loads(capsys.readouterr().out.strip())
        assert code == 0
        assert {a["name"] for a in payload["data"]["actions"]} == {a.name for a in adapter.actions}
        code = await run_site_command(
            [site, "status"],
            session_factory=lambda **kw: FakeSession(),
            control_factory=lambda **kw: FakeControl(),
        )
        payload = json.loads(capsys.readouterr().out.strip())
        assert code != 0 and payload["error"]["code"] == "profile_required"


async def test_vcc_login_turnstile_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC_PASSWORD", "p1-secret")
    session = FakeSession()
    session.turnstile_present = True
    ctx = _ctx(session, VCC_ADAPTER, "login")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(VCC_ADAPTER, "login")(ctx, {"credential_alias": "vcc"})
    assert exc.value.signal == "turnstile"
    assert not [c for c in session.calls if c[0] == "input"]


async def test_flower_domain_override_and_status() -> None:
    session = FakeSession()
    session.login_form = False
    ctx = _ctx(session, FLOWER_ADAPTER, "status")
    result = await _handler(FLOWER_ADAPTER, "status")(ctx, {"domain": "custom.example.com"})
    assert result["logged_in"] is True
    assert any("custom.example.com" in str(a) for _, a in session.calls if isinstance(a, str))

    ctx2 = _ctx(FakeSession(), FLOWER_ADAPTER, "status")
    with pytest.raises(SiteError) as exc:
        await _handler(FLOWER_ADAPTER, "status")(ctx2, {"domain": "not a host!!"})
    assert exc.value.code == "invalid_params"


async def test_flower_services_login_wall() -> None:
    session = FakeSession()
    session.login_form = True
    ctx = _ctx(session, FLOWER_ADAPTER, "services")
    with pytest.raises(RiskBlockedError) as exc:
        await _handler(FLOWER_ADAPTER, "services")(ctx, {})
    assert exc.value.signal == "login_wall"


async def test_vcc_login_success_no_plaintext(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_VCC_PASSWORD", "p1-secret")
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 7, "username": "u1"}}))
    ]
    session.snapshot_nodes = [
        {"ref": "r-email", "role": "textbox", "name": "", "tag": "input", "attrs": {"placeholder": "邮箱", "type": "email"}},
        {"ref": "r-pass", "role": "textbox", "name": "", "tag": "input", "attrs": {"type": "password"}},
        {"ref": "r-login", "role": "button", "name": "登录", "tag": "button", "attrs": {}},
    ]
    ctx = _ctx(session, VCC_ADAPTER, "login")
    result = await _handler(VCC_ADAPTER, "login")(ctx, {"credential_alias": "vcc"})
    assert result == {"logged_in": True}
    assert ("input", ("r-email", "u1")) in session.calls
    assert ("input", ("r-pass", "p1-secret")) in session.calls
    assert "p1-secret" not in json.dumps(result)


async def test_vcc_lists_and_status_success_paths() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 7, "username": "u1", "email": "e@x.com", "sessionSecret": "should-not-leak"}})),
        ("/bc/api_client/current", _envelope({"code": 0, "content": {"balance": 12.5, "availableBalance": 10.0, "fundAmount": 100, "fundHandleAmount": 0, "openCardFeeAmount": 1, "rechargeFeeAmountRate": 0.02}})),
        ("/bc/api_client/recharge_record", _envelope({"code": 0, "content": [{"amount": "50", "date": "2026-01-01"}]})),
        ("/bc/consume/daily", _envelope({"code": 0, "content": [{"date": "2026-01-02", "amount": "3"}]})),
        ("/bc/api_client_inform", _envelope({"code": 0, "content": [{"title": "通知"}]})),
    ]
    ctx = _ctx(session, VCC_ADAPTER, "status")
    status = await _handler(VCC_ADAPTER, "status")(ctx, {})
    assert status["logged_in"] is True
    assert "should-not-leak" not in json.dumps(status)

    ctx_b = _ctx(session, VCC_ADAPTER, "balance")
    balance = await _handler(VCC_ADAPTER, "balance")(ctx_b, {})
    assert balance["available_balance"] == 10.0

    ctx_r = _ctx(session, VCC_ADAPTER, "recharges")
    recharges = await _handler(VCC_ADAPTER, "recharges")(ctx_r, {})
    assert recharges["items"][0]["amount"] == "50"

    ctx_d = _ctx(session, VCC_ADAPTER, "daily-consume")
    daily = await _handler(VCC_ADAPTER, "daily-consume")(ctx_d, {})
    assert daily["items"][0]["amount"] == "3"

    ctx_n = _ctx(session, VCC_ADAPTER, "notifications")
    notes = await _handler(VCC_ADAPTER, "notifications")(ctx_n, {})
    assert notes["items"][0]["title"] == "通知"
    notes2 = await _handler(VCC_ADAPTER, "notifications")(ctx_n, {"page": 2, "page_size": 5})
    assert notes2["page"] == 2
    assert any("pageNumber=2" in u and "pageSize=5" in u for u in session.fetched_urls)


async def test_vcc_reveal_gate_zero_side_effects() -> None:
    session = FakeSession()
    ctx = _ctx(session, VCC_ADAPTER, "cards", confirm=False)
    with pytest.raises(SiteError) as exc:
        await _handler(VCC_ADAPTER, "cards")(ctx, {"reveal_detail": True})
    assert exc.value.code == "confirmation_required"
    assert session.calls == []


async def test_vcc_cards_default_masking_handler_level() -> None:
    session = FakeSession()
    session.fetch_queue = [
        ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}}))
    ]
    session.dom_values = {
        "table tbody tr": [
            {"card_number": "4111 1111 1111 1111", "organization": "VISA", "balance": "1", "expiry": "12/2029", "cvv": "987", "state": "valid", "remark": "", "total_consume": "", "create_time": ""}
        ]
    }
    ctx = _ctx(session, VCC_ADAPTER, "cards")
    result = await _handler(VCC_ADAPTER, "cards")(ctx, {})
    assert result["cards"][0]["card_number"] == "***1111"
    assert result["cards"][0]["expiry"] == "**/**"
    assert result["cards"][0]["cvv"] == "***"


async def test_vcc_orders_all_routes() -> None:
    for kind, route in [
        ("open-card", "/open-card-order"),
        ("card-recharge", "/card-recharge-order"),
        ("account-recharge", "/account-recharge-order"),
        ("consumption-history", "/consumption-history"),
        ("financial-details", "/financial-details"),
    ]:
        session = FakeSession()
        session.fetch_queue = [
            ("/um/user/current", _envelope({"code": 0, "content": {"id": 1}}))
        ]
        session.dom_values = {
            "querySelectorAll('table')": {"headers": ["订单号"], "rows": [{"订单号": "o1"}]},
        }
        ctx = _ctx(session, VCC_ADAPTER, "orders")
        result = await _handler(VCC_ADAPTER, "orders")(ctx, {"kind": kind})
        assert result["rows"][0]["订单号"] == "o1", kind
        assert any(route in str(a) for _, a in session.calls if isinstance(a, str)), kind


async def test_flower_services_overview_traffic_success(tmp_path: Path) -> None:
    session = FakeSession()
    session.login_form = False
    session.dom_values = {
        "action=services": [
            {"status": "有效的", "href": "https://flower.yt/clientarea.php?action=productdetails&id=42", "text": "服务A"},
            {"status": "已取消", "href": "https://flower.yt/clientarea.php?action=productdetails&id=43", "text": "旧"},
        ]
    }
    ctx = _ctx(session, FLOWER_ADAPTER, "services")
    result = await _handler(FLOWER_ADAPTER, "services")(ctx, {})
    assert [s["service_id"] for s in result["services"]] == ["42"]

    session2 = FakeSession()
    session2.login_form = False
    session2.body = "可用余额 ￥12.50 未付款订单 2"
    ctx2 = _ctx(session2, FLOWER_ADAPTER, "overview")
    overview = await _handler(FLOWER_ADAPTER, "overview")(ctx2, {})
    assert overview["balance"] == "￥12.50"
    assert overview["unpaid_invoices"] == 2

    session3 = FakeSession()
    session3.login_form = False
    session3.body = "套餐名称：Max\n到期日：2027/01/02 (月付)\n下次重置日：2026/08/02\n总用量 10GB / 100GB 上传 1GB 下载 9GB\n订阅 https://x.example/link/AbC123tokenXYZ"
    session3.dom_values = {
        "action=services": [
            {"status": "Active", "href": "https://flower.yt/clientarea.php?action=productdetails&id=42", "text": "服务A"}
        ]
    }
    ctx3 = _ctx(session3, FLOWER_ADAPTER, "traffic")
    traffic = await _handler(FLOWER_ADAPTER, "traffic")(ctx3, {})
    assert traffic["service_id"] == "42"
    assert traffic["plan"] == "Max"
    assert "AbC123tokenXYZ" not in json.dumps(traffic)

    # Domain from site config beats the default.
    from cbrowser.agent_executor.sites.runtime import SiteConfigStore

    cfg = SiteConfigStore(tmp_path / "sites.json")
    cfg.set_value("flower", "domain", "cfg.example.com")
    ctx4 = _ctx(FakeSession(), FLOWER_ADAPTER, "status", config=cfg)
    assert resolve_base(ctx4, {}) == "https://cfg.example.com"


async def test_flower_login_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_FLOWER_YT_USERNAME", "u1")
    monkeypatch.setenv("CBROWSER_SITE_CREDENTIAL_FLOWER_YT_PASSWORD", "p1-secret")
    session = FakeSession()
    session.snapshot_nodes = [
        {"ref": "r-email", "role": "textbox", "name": "", "tag": "input", "attrs": {"id": "inputEmail", "type": "email"}},
        {"ref": "r-pass", "role": "textbox", "name": "", "tag": "input", "attrs": {"id": "inputPassword", "type": "password"}},
        {"ref": "r-login", "role": "button", "name": "登录", "tag": "button", "attrs": {"type": "submit"}},
    ]
    ctx = _ctx(session, FLOWER_ADAPTER, "login")
    result = await _handler(FLOWER_ADAPTER, "login")(ctx, {"credential_alias": "flower.yt"})
    assert result["logged_in"] is True
    assert ("input", ("r-email", "u1")) in session.calls
    assert ("input", ("r-pass", "p1-secret")) in session.calls
    assert "p1-secret" not in json.dumps(result)
    assert ("click", "r-login") in session.calls
