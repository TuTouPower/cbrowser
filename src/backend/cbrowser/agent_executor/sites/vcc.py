"""VCC virtual-card agency adapter (t0384, read-only fund queries).

Red line: no money-moving actions exist here at all (no open-card,
recharge, roll-out, dispose).  Card detail reveal requires explicit
``--reveal-detail --confirm`` and its raw values never reach stdout:
the framework output scrubber redacts sensitive keys.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import quote

from .errors import SiteError
from .registry import ActionDef, SiteAdapter
from .runtime import SiteContext

BASE = "https://vcc.agency"

ORDER_ROUTES = {
    "open-card": "/open-card-order",
    "card-recharge": "/card-recharge-order",
    "account-recharge": "/account-recharge-order",
    "consumption-history": "/consumption-history",
    "financial-details": "/financial-details",
}


def mask_card_number(value: Any) -> str:
    text = str(value or "")
    digits = re.sub(r"\D", "", text)
    if len(digits) <= 4:
        return text
    return "***" + digits[-4:]


def mask_expiry(value: Any) -> str:
    # Any non-empty expiry-shaped value is masked wholesale: partial
    # formats (12/2029, 2029-12) must never pass through (f0001).
    text = str(value or "").strip()
    if not text or text == "**/**":
        return text
    return "**/**"


def mask_cvv(value: Any) -> str:
    text = str(value or "").strip()
    if not text or text == "***":
        return text
    return "***"


_SENSITIVE_HEADER_RE = re.compile(
    r"卡号|有效期|过期|安全码|CVV|CVC|PAN|expiry|card|valid", re.IGNORECASE
)


def scrub_order_cell(value: Any) -> str:
    """Mask PAN/expiry shapes inside free-text order cells (f0006/f0013)."""
    text = str(value or "")
    text = re.sub(r"\b\d{13,19}\b", lambda m: "***" + m.group(0)[-4:], text)
    text = re.sub(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b", "***", text)
    text = re.sub(r"\b(?:0[1-9]|1[0-2])[/-]\d{2,4}\b", "**/**", text)
    text = re.sub(r"\b\d{4}[/-](?:0[1-9]|1[0-2])\b", "**/**", text)
    text = re.sub(
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?[,\s-]*\d{2,4}\b",
        "**/**",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b\d{4}年\d{1,2}月\b", "**/**", text)
    text = re.sub(r"(?i)\bCVV[^0-9]*([0-9]{3,4})\b", "CVV ***", text)
    return text


def scrub_order_row(row: dict) -> dict:
    """Header-aware masking: sensitive columns mask their whole value."""
    out = {}
    for key, value in row.items():
        header = str(key)
        text = str(value or "")
        if _SENSITIVE_HEADER_RE.search(header):
            lowered = header.lower()
            if "cvv" in lowered or "cvc" in lowered or "安全码" in header:
                out[key] = "***" if text.strip() else text
            elif "有效期" in header or "过期" in header or "expiry" in lowered or "valid" in lowered:
                out[key] = "**/**" if text.strip() else text
            else:
                digits = re.sub(r"\D", "", text)
                out[key] = "***" + digits[-4:] if len(digits) > 4 else text
        else:
            out[key] = scrub_order_cell(text)
    return out


def parse_cards_table(rows: list[dict]) -> list[dict[str, Any]]:
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        out.append(
            {
                "card_number": mask_card_number(row.get("card_number", "")),
                "organization": str(row.get("organization", "")),
                "balance": str(row.get("balance", "")),
                "expiry": mask_expiry(row.get("expiry", "")),
                "cvv": mask_cvv(row.get("cvv", "")),
                "state": str(row.get("state", "")),
                "remark": str(row.get("remark", "")),
                "total_consume": str(row.get("total_consume", "")),
                "create_time": str(row.get("create_time", "")),
            }
        )
    return out


def parse_balance(content: Any) -> dict[str, Any]:
    if not isinstance(content, dict):
        content = {}
    return {
        "balance": content.get("balance"),
        "available_balance": content.get("availableBalance"),
        "total_deposit": content.get("fundAmount"),
        "funds_processing": content.get("fundHandleAmount"),
        "open_card_fee": content.get("openCardFeeAmount"),
        "recharge_fee_rate": content.get("rechargeFeeAmountRate"),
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


async def _open(ctx: SiteContext, url: str = BASE) -> None:
    await ctx.open_page(url)
    await ctx.wait_for_host("vcc.agency")
    await ctx.wait_cloudflare_clear(timeout_ms=30000)
    try:
        await ctx.wait_for_expression(
            "document.readyState === 'complete' && location.hostname.includes('vcc.agency')",
            timeout_ms=15000,
        )
    except Exception:  # noqa: BLE001 - settled-wait is best-effort
        pass
    await ctx.assert_no_risk()


async def _api(ctx: SiteContext, path: str) -> dict:
    payload = await ctx.same_origin_fetch(f"{BASE}{path}")
    if payload.get("non_json"):
        raise ctx.risk_error(
            f"http_{payload.get('status')}_risk",
            f"vcc {path} returned a non-JSON risk response (HTTP {payload.get('status')})",
        )
    if payload.get("empty"):
        raise ctx.risk_error("login_wall", f"vcc {path} empty response (session expired?)")
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    code = data.get("code")
    if code not in (0, None):
        # Login-class business codes from ANY endpoint (not just the
        # session probe) map to the standard login_wall envelope (f0011).
        if code in (10111, 401, 10001) or "未登录" in str(data.get("msg", "")):
            raise ctx.risk_error(
                "login_wall", f"vcc session expired at {path}; login required"
            )
        raise SiteError(
            "cdp_error",
            f"vcc API {path} returned code={code} msg={data.get('msg', '')}",
            details={"path": path, "code": code},
        )
    content = data.get("content")
    if isinstance(content, (dict, list)):
        return content
    return {}


async def _session_user(ctx: SiteContext) -> dict:
    try:
        result = await _api(ctx, "/um/user/current")
    except SiteError as exc:
        # Business codes from /um/user/current (e.g. 10111 未登录)
        # mean an expired session, not a transport failure: report
        # logged-out so callers raise the login_wall envelope.
        # Transport failures carry no business code and propagate.
        if (exc.details or {}).get("code") is not None or "未登录" in exc.message:
            return {}
        raise
    return result if isinstance(result, dict) else {}


async def _require_logged_in(ctx: SiteContext) -> dict:
    user = await _session_user(ctx)
    if not any(user.get(key) for key in ("id", "userId", "user_id", "username")):
        raise ctx.risk_error("login_wall", "vcc session expired; login required")
    return user


async def _status(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx, f"{BASE}/dashboard")
    url = str(await ctx.evaluate("location.href") or "")
    if "/auth/login" in url or url.rstrip("/").endswith("/login"):
        return {"logged_in": False}
    try:
        user = await _session_user(ctx)
    except SiteError:
        return {"logged_in": False}
    safe = {
        key: user.get(key)
        for key in ("id", "username", "email", "status", "userId")
        if key in user
    }
    return {"logged_in": bool(safe), "user": safe}


async def _login(ctx: SiteContext, params: dict) -> dict:
    alias = str(_param(params, "credential_alias", "alias", required=True, action="login"))
    credential = ctx.credential(alias)
    await _open(ctx, f"{BASE}/auth/login")
    # Turnstile: wait briefly for auto-pass; a lingering manual
    # challenge aborts to a human (never bypassed).
    deadline = time.monotonic() + 8.0
    polls = 0
    while True:
        # Passed signal = the hidden cf-turnstile-response token has a
        # value (the container's aria-checked is not a reliable proxy).
        state = await ctx.evaluate(
            "(() => { const present = !!document.querySelector('.cf-turnstile, [src*=\"challenges.cloudflare.com\"]');"
            " const resp = document.querySelector('input[name=\"cf-turnstile-response\"], textarea[name=\"cf-turnstile-response\"]');"
            " const passed = !!resp && !!(resp.value || '').trim();"
            " return {present: present, passed: passed}; })()"
        )
        state = state if isinstance(state, dict) else {}
        if not state.get("present") or state.get("passed"):
            break
        polls += 1
        if polls >= 200 or time.monotonic() >= deadline:
            raise ctx.risk_error(
                "turnstile", "vcc login Turnstile challenge requires human completion"
            )
        await asyncio.sleep(ctx.poll_interval)
    email_ref = (
        await ctx.locate_ref(attr_contains=("placeholder", "邮箱"))
        or await ctx.locate_ref(attr_contains=("placeholder", "email"))
        or await ctx.locate_ref(tag="input", attr_contains=("type", "email"))
    )
    pass_ref = await ctx.locate_ref(tag="input", attr_contains=("type", "password"))
    if not email_ref or not pass_ref:
        raise SiteError("target_not_found", "vcc login fields not found")
    await ctx.click_ref(email_ref)
    await ctx.input_ref(email_ref, credential.username)
    await ctx.click_ref(pass_ref)
    await ctx.input_ref(pass_ref, credential.password)
    ref = await ctx.locate_ref(text="登录", role="button") or await ctx.locate_ref(text="登录")
    if not ref:
        raise SiteError("target_not_found", "vcc login button not found")
    await ctx.click_ref(ref)
    # Optional second step: TOTP/email code via provider extra or param.
    current_url = str(await ctx.evaluate("location.href") or "")
    if "two-step" in current_url or "need_verify" in current_url:
        code_value = str(params.get("email_code") or credential.extra.get("totp_code") or "")
        if not code_value:
            raise SiteError(
                "verification_failed",
                "vcc second-step verification required; supply email_code or provider totp_code",
            )
        # Prefer a dedicated code field; never reuse the login inputs.
        code_ref = (
            await ctx.locate_ref(attr_contains=("placeholder", "验证码"))
            or await ctx.locate_ref(attr_contains=("placeholder", "code"))
        )
        if not code_ref:
            candidates = [
                str(n.get("ref", ""))
                for n in await ctx.snapshot_nodes()
                if n.get("role") == "textbox" and str(n.get("ref", "")) not in (email_ref, pass_ref)
            ]
            code_ref = candidates[0] if len(candidates) == 1 else None
        if not code_ref:
            raise SiteError("target_not_found", "v2 step code field not found")
        await ctx.click_ref(code_ref)
        await ctx.input_ref(code_ref, code_value)
        submit_ref = await ctx.locate_ref(text="验证", role="button") or await ctx.locate_ref(text="确认", role="button")
        if submit_ref:
            await ctx.click_ref(submit_ref)
    user = await _session_user(ctx)
    if not user:
        raise SiteError("verification_failed", "vcc login did not establish a session")
    return {"logged_in": True}


async def _balance(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    await _require_logged_in(ctx)
    return parse_balance(await _api(ctx, "/bc/api_client/current"))


async def _recharges(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    await _require_logged_in(ctx)
    content = await _api(ctx, "/bc/api_client/recharge_record")
    items = content if isinstance(content, list) else content.get("list") or content.get("records") or []
    return {"items": items if isinstance(items, list) else []}


async def _daily_consume(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    await _require_logged_in(ctx)
    content = await _api(ctx, "/bc/consume/daily")
    items = content if isinstance(content, list) else content.get("list") or content.get("records") or []
    return {"items": items if isinstance(items, list) else []}


async def _notifications(ctx: SiteContext, params: dict) -> dict:
    await _open(ctx)
    await _require_logged_in(ctx)
    page = int(params.get("page", 1))
    size = int(params.get("page_size", 10))
    read = str(params.get("read", "false")).lower()
    content = await _api(
        ctx, f"/bc/api_client_inform?pageNumber={page}&pageSize={size}&read={read}"
    )
    items = content if isinstance(content, list) else content.get("list") or content.get("informList") or []
    return {"items": items if isinstance(items, list) else [], "page": page}


_CARDS_JS = """
(() => {
  const rows = [];
  for (const tr of document.querySelectorAll('table tbody tr')) {
    const cells = Array.from(tr.querySelectorAll('td')).map(td => (td.innerText || '').trim());
    if (cells.length >= 6) {
      rows.push({
        card_number: cells[0] || '', organization: cells[1] || '',
        balance: cells[2] || '', expiry: cells[3] || '', cvv: cells[4] || '',
        state: cells[5] || '', remark: cells[6] || '',
        total_consume: cells[7] || '', create_time: cells[8] || '',
      });
    }
  }
  return rows;
})()
"""

_CARD_DETAIL_JS = """
(() => {
  const dialog = document.querySelector('[role="dialog"], [class*="modal"], [class*="dialog"]');
  if (!dialog) return null;
  const text = dialog.innerText || '';
  const numMatch = text.match(/\\d[\\d -]{12,}\\d/);
  const expMatch = text.match(/\\b(0[1-9]|1[0-2])\\s*\\/\\s*\\d{2}\\b/);
  const cvvMatch = text.match(/CVV[^0-9]*([0-9]{3,4})/i);
  return {
    card_number: numMatch ? numMatch[0] : '',
    expiry: expMatch ? expMatch[0] : '',
    cvv: cvvMatch ? cvvMatch[1] : '',
  };
})()
"""


async def _cards(ctx: SiteContext, params: dict) -> dict:
    reveal = bool(params.get("reveal_detail"))
    if reveal and not ctx.confirm:
        raise SiteError(
            "confirmation_required",
            "revealing full card detail requires --reveal-detail --confirm",
            details={"action": "cards", "missing": "confirm"},
        )
    await _open(ctx, f"{BASE}/bin-manage")
    await _require_logged_in(ctx)
    page = int(params.get("page", 1))
    if page > 1:
        ref = await ctx.locate_ref(text=str(page), role="button") or await ctx.locate_ref(text=str(page))
        if not ref:
            raise SiteError("target_not_found", f"cards page button {page} not found")
        await ctx.click_ref(ref)
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('table tbody tr').length > 0", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - empty card list is a legitimate result
        pass
    rows = await ctx.evaluate(_CARDS_JS)
    cards = parse_cards_table(rows or [])
    result: dict[str, Any] = {"page": page, "cards": cards}
    if reveal:
        index = int(params.get("card_index", 0))
        details = [n for n in await ctx.snapshot_nodes() if str(n.get("name", "")) == "Detail"]
        if index >= len(details):
            raise SiteError(
                "target_not_found",
                f"card Detail button at index {index} not found",
                details={"index": index, "count": len(details)},
            )
        await ctx.click_ref(str(details[index].get("ref", "")))
        detail = await ctx.evaluate(_CARD_DETAIL_JS)
        detail = detail if isinstance(detail, dict) else {}
        # Raw values are returned under sensitive keys; the framework
        # output scrubber redacts them from stdout (zero plaintext).
        for raw in (detail.get("card_number"), detail.get("expiry"), detail.get("cvv")):
            if raw:
                ctx.register_secret(str(raw))
        result["revealed"] = {
            "card_number": str(detail.get("card_number", "")),
            "expiry": str(detail.get("expiry", "")),
            "cvv": str(detail.get("cvv", "")),
        }
    return result


_ORDERS_TABLE_JS = """
(() => {
  const tables = Array.from(document.querySelectorAll('table'));
  const table = tables.find(t => t.querySelectorAll('tbody tr').length > 0) || tables[0];
  if (!table) return {headers: [], rows: []};
  const headers = Array.from(table.querySelectorAll('thead th')).map(th => (th.innerText || '').trim());
  const rows = [];
  for (const tr of table.querySelectorAll('tbody tr')) {
    const cells = Array.from(tr.querySelectorAll('td')).map(td => (td.innerText || '').trim());
    const row = {};
    headers.forEach((h, i) => { if (h) row[h] = cells[i] || ''; });
    if (!headers.length) row.text = cells.join(' | ');
    rows.push(row);
  }
  return {headers: headers, rows: rows};
})()
"""


async def _orders(ctx: SiteContext, params: dict) -> dict:
    kind = str(_param(params, "kind", "type", required=True, action="orders"))
    route = ORDER_ROUTES.get(kind)
    if not route:
        raise SiteError(
            "invalid_params",
            f"unknown orders kind {kind!r}; expected one of {sorted(ORDER_ROUTES)}",
            details={"kind": kind},
        )
    await _open(ctx, f"{BASE}{route}")
    await _require_logged_in(ctx)
    page = int(params.get("page", 1))
    if page > 1:
        ref = await ctx.locate_ref(text=str(page), role="button") or await ctx.locate_ref(text=str(page))
        if not ref:
            raise SiteError("target_not_found", f"orders page button {page} not found")
        await ctx.click_ref(ref)
    try:
        await ctx.wait_for_expression(
            "document.querySelectorAll('table tbody tr').length > 0", timeout_ms=15000
        )
    except Exception:  # noqa: BLE001 - empty order lists are legitimate
        pass
    data = await ctx.evaluate(_ORDERS_TABLE_JS)
    data = data if isinstance(data, dict) else {}
    rows = [
        scrub_order_row({str(k): v for k, v in row.items()})
        for row in data.get("rows") or []
        if isinstance(row, dict)
    ]
    return {"kind": kind, "page": page, "headers": data.get("headers") or [], "rows": rows}


def _p(**kw: Any) -> dict:
    required = kw.pop("required", [])
    return {"type": "object", "properties": {n: {"type": t} for n, t in kw.items()}, "required": required}


VCC_ADAPTER = SiteAdapter(
    name="vcc",
    network_policy="overseas_proxy",
    description="VCC 虚拟卡余额/卡片/订单只读查询（无资金写操作）",
    aliases=("vcc_agency",),
    base_url=BASE,
    actions=(
        ActionDef("status", level="read", description="会话验活", handler=_status),
        ActionDef("login", level="auth", description="凭据登录（Turnstile 熔断）", params_schema=_p(credential_alias="string", alias="string", email_code="string", required=["credential_alias"]), handler=_login),
        ActionDef("balance", level="read", description="账户余额概览", handler=_balance),
        ActionDef("recharges", level="read", description="充值记录", handler=_recharges),
        ActionDef("daily-consume", level="read", description="每日消费汇总", handler=_daily_consume),
        ActionDef("notifications", level="read", description="站内通知", params_schema=_p(page="integer", page_size="integer", read="string"), handler=_notifications),
        ActionDef("cards", level="read", description="名下卡片（默认掩码；--reveal-detail --confirm 才读详情）", params_schema=_p(page="integer", card_index="integer", reveal_detail="boolean"), handler=_cards),
        ActionDef("orders", level="read", description="五类订单/明细表格", params_schema=_p(kind="string", page="integer", required=["kind"]), handler=_orders),
    ),
)
