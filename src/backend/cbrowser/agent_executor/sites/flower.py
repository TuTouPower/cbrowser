"""FlowerCloud (WHMCS) adapter (t0384, read-only).

No reset/renew/pay actions exist.  Subscription URLs are stripped
from every extracted text by the shared redactor before parsing.
"""

from __future__ import annotations

import re
from typing import Any

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext, redact_sensitive_text

DEFAULT_DOMAIN = "flower.yt"


def resolve_base(ctx: SiteContext, params: dict) -> str:
    domain = str(
        params.get("domain")
        or (ctx.config.get_value("flower", "domain") if ctx.config else None)
        or DEFAULT_DOMAIN
    ).strip().removeprefix("https://").removeprefix("http://").strip("/")
    if not re.fullmatch(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", domain):
        raise SiteError(
            "invalid_params", f"invalid flower domain {domain!r}", details={"domain": domain}
        )
    return f"https://{domain}"


def filter_active_services(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        status = str(row.get("status", ""))
        if "有效的" not in status and "Active" not in status:
            continue
        href = str(row.get("href", ""))
        m = re.search(r"productdetails&id=(\d+)", href) or re.search(r"id=(\d+)", href)
        if not m:
            continue
        out.append(
            {
                "service_id": m.group(1),
                "status": strip_urls(redact_sensitive_text(status)),
                "text": strip_urls(redact_sensitive_text(str(row.get("text", ""))))[:200],
                "url": href,
            }
        )
    return out


def strip_urls(text: str) -> str:
    """Remove every http(s) URL substring from flower free-text fields.

    Subscription links come in many path shapes (/link/, /clash/,
    bare opaque tokens, …); flower text outputs never need URLs, so
    strip them wholesale rather than enumerating shapes (f0010).
    """
    text = re.sub(
        r"(?i)(?:https?://|//)[^\s\"'<>]+", "[redacted-url]", text or ""
    )
    # Bare-host forms (www.example.com/…, example.com/clash/<token>)
    # carry no scheme; flower text never needs them either (f0017).
    # Require a www. prefix or an attached path so plain numbers with
    # dots (120.50GB) are never mistaken for hosts.
    return re.sub(
        r"(?i)(?:www\.[^\s\"'<>]+|[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/[^\s\"'<>]*)?)",
        "[redacted-url]",
        text,
    )


def parse_traffic(text: str) -> dict[str, Any]:
    clean = strip_urls(redact_sensitive_text(text or ""))

    def _find(pattern: str) -> str:
        m = re.search(pattern, clean)
        return m.group(1).strip() if m else ""

    usage = re.search(r"([\d.,]+)\s*GB\s*/\s*([\d.,]+)\s*GB", clean)
    up_m = re.search(r"上传[^0-9]*([\d.,]+)\s*GB", clean)
    down_m = re.search(r"下载[^0-9]*([\d.,]+)\s*GB", clean)
    plan = (
        _find(r"当前套餐名称[：:\s]*([^\n]+)")
        or _find(r"套餐名称[：:\s]*([^\n]+)")
        or _find(r"当前套餐[：:\s]*([^\n]+)")
        or _find(r"套餐[：:\s]*([^\n]+)")
    )
    return {
        "plan": plan,
        "expiry": _find(r"到期日(?:期)?[：:\s]*([0-9]{4}[/-][0-9]{1,2}[/-][0-9]{1,2})"),
        "billing_cycle": _find(r"\((月付|季付|半年付|年付|两年付|三年付)\)"),
        "next_reset": _find(r"下次重置日(?:期)?[：:\s]*([0-9]{4}[/-][0-9]{1,2}[/-][0-9]{1,2})"),
        "used_gb": usage.group(1) if usage else "",
        "total_gb": usage.group(2) if usage else "",
        "upload_gb": up_m.group(1) if up_m else "",
        "download_gb": down_m.group(1) if down_m else "",
    }


def _param(params: dict, *names: str, required: bool = False, action: str = "") -> Any:
    for name in names:
        if params.get(name) not in (None, ""):
            return params[name]
    if required:
        raise SiteError(
            "invalid_params",
            f"action {action!r} missing required param ({'/'.join(names)})",
            details={"missing": list(names)},
        )
    return None


async def _open(ctx: SiteContext, base: str, path: str = "/clientarea.php") -> None:
    await ctx.open_page(f"{base}{path}")
    from urllib.parse import urlsplit

    await ctx.wait_for_host(urlsplit(base).hostname)
    await ctx.wait_cloudflare_clear(timeout_ms=30000)
    try:
        await ctx.wait_for_expression(
            "document.readyState === 'complete'", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - settled-wait is best-effort
        pass
    await ctx.assert_no_risk()


_LOGIN_FORM_JS = """
(() => {
  const form = document.querySelector('form[action*="dologin.php"]');
  const email = document.querySelector('#inputEmail');
  return {login_form: !!(form || email)};
})()
"""


async def _status(ctx: SiteContext, params: dict) -> dict:
    base = resolve_base(ctx, params)
    await _open(ctx, base)
    state = await ctx.evaluate(_LOGIN_FORM_JS)
    state = state if isinstance(state, dict) else {}
    return {"logged_in": not bool(state.get("login_form")), "domain": base.removeprefix("https://")}


async def _login(ctx: SiteContext, params: dict) -> dict:
    alias = str(_param(params, "credential_alias", "alias", required=True, action="login"))
    credential = ctx.credential(alias)
    base = resolve_base(ctx, params)
    await _open(ctx, base)
    state = await ctx.evaluate(_LOGIN_FORM_JS)
    if isinstance(state, dict) and not state.get("login_form"):
        return {"logged_in": True, "already": True}
    email_ref = await ctx.locate_ref(attr_contains=("id", "inputEmail"))
    pass_ref = await ctx.locate_ref(attr_contains=("id", "inputPassword"))
    if not email_ref or not pass_ref:
        raise SiteError("target_not_found", "flower login fields not found")
    await ctx.click_ref(email_ref)
    await ctx.input_ref(email_ref, credential.username)
    await ctx.click_ref(pass_ref)
    await ctx.input_ref(pass_ref, credential.password)
    submit_ref = (
        await ctx.locate_ref(text="登录", role="button")
        or await ctx.locate_ref(tag="button", attr_contains=("type", "submit"))
    )
    if not submit_ref:
        raise SiteError("target_not_found", "flower login button not found")
    await ctx.click_ref(submit_ref)
    try:
        await ctx.wait_for_expression(
            "document.querySelector('#inputEmail') === null", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - verified below with a fresh read
        pass
    state = await ctx.evaluate(_LOGIN_FORM_JS)
    if isinstance(state, dict) and state.get("login_form"):
        raise SiteError("verification_failed", "flower login form still present after submit")
    return {"logged_in": True}


async def _require_logged_in(ctx: SiteContext) -> None:
    state = await ctx.evaluate(_LOGIN_FORM_JS)
    if isinstance(state, dict) and state.get("login_form"):
        raise ctx.risk_error("login_wall", "flower session expired; login required")


async def _overview(ctx: SiteContext, params: dict) -> dict:
    base = resolve_base(ctx, params)
    await _open(ctx, base)
    await _require_logged_in(ctx)
    text = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
    clean = strip_urls(redact_sensitive_text(text))
    balance_m = re.search(r"可用余额[^\d¥￥]*([¥￥][\d.,]+)", clean)
    unpaid_m = re.search(r"未付款[^\d]*(\d+)", clean)
    return {
        "balance": balance_m.group(1) if balance_m else "",
        "unpaid_invoices": int(unpaid_m.group(1)) if unpaid_m else None,
        "excerpt": clean[:500],
    }


_SERVICES_JS = """
(async () => {
  const resp = await fetch(location.origin + '/clientarea.php?action=services', {credentials: 'include'});
  const html = await resp.text();
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const rows = [];
  for (const tr of doc.querySelectorAll('table tbody tr')) {
    const cells = Array.from(tr.querySelectorAll('td')).map(td => (td.innerText || '').trim());
    const a = tr.querySelector('a[href*="productdetails"]');
    rows.push({status: cells[cells.length - 2] || cells[cells.length - 1] || '', href: a ? a.href : '', text: cells.join(' | ').slice(0, 300)});
  }
  return rows;
})()
"""


async def _services(ctx: SiteContext, params: dict) -> dict:
    base = resolve_base(ctx, params)
    await _open(ctx, base)
    state = await ctx.evaluate(_LOGIN_FORM_JS)
    if isinstance(state, dict) and state.get("login_form"):
        raise ctx.risk_error("login_wall", "flower session expired; login required")
    rows = await ctx.evaluate(_SERVICES_JS)
    return {"services": filter_active_services(rows or [])}


async def _traffic(ctx: SiteContext, params: dict) -> dict:
    base = resolve_base(ctx, params)
    await _open(ctx, base)
    await _require_logged_in(ctx)
    service_id = params.get("service_id")
    if service_id is not None and not re.fullmatch(r"\d+", str(service_id)):
        raise SiteError(
            "invalid_params",
            f"invalid service_id {service_id!r} (expected digits)",
            details={"service_id": str(service_id)},
        )
    if not service_id:
        found = await _services(ctx, params)
        services = found.get("services") or []
        if not services:
            raise SiteError("target_not_found", "no active flower service found")
        service_id = services[0]["service_id"]
    await _open(ctx, base, f"/clientarea.php?action=productdetails&id={service_id}")
    await _require_logged_in(ctx)
    text = str(await ctx.evaluate("(document.body ? document.body.innerText : '')") or "")
    return {"service_id": str(service_id), **parse_traffic(text)}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


FLOWER_ADAPTER = SiteAdapter(
    name="flower",
    network_policy="overseas_proxy",
    description="FlowerCloud 套餐/流量只读查询（无重置/续费）",
    aliases=("flower_yt",),
    base_url=f"https://{DEFAULT_DOMAIN}",
    actions=(
        ActionDef("status", level="read", description="登录态验活（过期表单检测）", params_schema=_p(domain="string"), handler=_status),
        ActionDef("login", level="auth", description="凭据登录（别名必填）", params_schema=_p(credential_alias="string", alias="string", domain="string", required=["credential_alias"]), handler=_login),
        ActionDef("overview", level="read", description="客户中心概览（余额/未付款）", params_schema=_p(domain="string"), handler=_overview),
        ActionDef("services", level="read", description="有效服务列表", params_schema=_p(domain="string"), handler=_services),
        ActionDef("traffic", level="read", description="套餐流量（订阅链接强脱敏）", params_schema=_p(service_id="string", domain="string"), handler=_traffic),
    ),
)
