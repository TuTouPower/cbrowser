"""Pure parsers, state classifiers, and JavaScript DOM probes for Gemini Web (t0402)."""

from __future__ import annotations

import re
import struct
from typing import Any

GEMINI_HOME = "https://gemini.google.com/app"

_CHAT_ID_URL_RE = re.compile(
    r"^(?:https?://[^/]+)?/app/([A-Za-z0-9_-]{6,64})(?:[/?#].*)?$"
)
# Gemini conversation IDs are lowercase hex (typically 16 chars); strict matching
# ensures titles containing digits/underscores resolve via sidebar title search.
_BARE_CHAT_ID_RE = re.compile(r"^[0-9a-f]{12,32}$")

_ERROR_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "risk_rejected",
        (
            "429",
            "too many requests",
            "rate limit",
            "unusual traffic",
            "captcha",
            "verify you are human",
            "suspicious activity",
            "请求过于频繁",
            "异常流量",
            "人机验证",
        ),
    ),
    (
        "quota_exceeded",
        (
            "quota",
            "freemium",
            "reached your image",
            "limit for",
            "upgrade to",
            "配额",
            "上限",
            "次数已用完",
            "用量已达",
        ),
    ),
    (
        "safety_rejected",
        (
            "safety",
            "violate",
            "policy",
            "policies",
            "guideline",
            "cannot generate",
            "can't generate",
            "unable to generate",
            "cannot create",
            "can't create",
            "inappropriate",
            "harmful",
            "unsafe",
            "安全",
            "违反",
            "政策",
            "无法生成",
            "不能生成",
        ),
    ),
)

_SOF_MARKERS = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


def extract_chat_id(value: str | None) -> str | None:
    """Extract a Gemini conversation ID from an ``/app/<id>`` URL or bare ID."""
    raw = str(value or "").strip()
    if not raw:
        return None
    m = _CHAT_ID_URL_RE.match(raw)
    if m:
        return m.group(1)
    if _BARE_CHAT_ID_RE.match(raw):
        return raw
    return None


def looks_like_image(data: bytes) -> bool:
    """Return True when ``data`` starts with PNG, JPEG, GIF, or WebP magic bytes."""
    webp = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return (
        data.startswith(b"\x89PNG\r\n\x1a\n")
        or data.startswith(b"\xff\xd8\xff")
        or data.startswith((b"GIF87a", b"GIF89a"))
        or webp
    )


def _parse_webp_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 30:
        return None
    chunk = data[12:16]
    if chunk == b"VP8X":
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return (w, h)
    if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
        w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return (w, h)
    if chunk == b"VP8L" and data[20] == 0x2F:
        bits = struct.unpack("<I", data[21:25])[0]
        return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
    return None


def _next_jpeg_marker(data: bytes, idx: int) -> tuple[int, int] | None:
    n = len(data)
    while idx < n and data[idx] != 0xFF:
        idx += 1
    while idx < n and data[idx] == 0xFF:
        idx += 1
    if idx >= n:
        return None
    return (data[idx], idx + 1)


def _parse_jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    idx, n = 2, len(data)
    while idx + 1 < n:
        found = _next_jpeg_marker(data, idx)
        if found is None:
            return None
        marker, idx = found
        if marker == 0xD9:
            return None
        if marker in (0xD8, 0x00, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            return None
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if marker in _SOF_MARKERS and idx + 7 <= n:
            h, w = struct.unpack(">HH", data[idx + 3 : idx + 7])
            return (w, h)
        if seg_len < 2:
            return None
        idx += seg_len
    return None


def parse_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Parse ``(width, height)`` from PNG, JPEG, GIF, or WebP bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        return struct.unpack(">II", data[16:24])
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _parse_webp_dimensions(data)
    if data.startswith(b"\xff\xd8\xff"):
        return _parse_jpeg_dimensions(data)
    return None


def classify_gemini_error(text: str | None) -> str:
    """Map Gemini failure/refusal copy to structured diagnostic error codes."""
    raw = str(text or "").strip().lower()
    for code, keywords in _ERROR_KEYWORD_RULES:
        if any(k in raw for k in keywords):
            return code
    return "generation_failed"


def _format_error_status(base: dict[str, Any], errors: list[dict[str, Any]]) -> dict[str, Any]:
    parts = [str(e.get("text") or e.get("source") or "").strip() for e in errors]
    msg = " | ".join(p for p in parts if p) or "Gemini reported a turn error"
    sources = [str(e.get("source") or "") for e in errors if e.get("source")]
    return {
        **base,
        "state": "error",
        "error_code": classify_gemini_error(msg),
        "error_message": msg,
        "error_sources": sources,
    }


def _is_generating_state(data: dict[str, Any]) -> bool:
    user_turns = int(data.get("user_turns") or 0)
    model_turns = int(data.get("model_turns") or 0)
    has_img = bool(data.get("last_has_generated_image"))
    img_pending = bool(data.get("last_image_loading")) or not bool(
        data.get("last_image_ready")
    )
    checks = (
        bool(data.get("has_stop_button")),
        bool(data.get("has_busy_markdown")),
        user_turns > model_turns,
        model_turns > 0 and not bool(data.get("last_has_actions")),
        has_img and img_pending,
    )
    return any(checks)


def classify_chat_status(probe: dict[str, Any] | None) -> dict[str, Any]:
    """Classify a Gemini conversation DOM probe into idle/generating/completed/error."""
    data = probe or {}
    user_turns = int(data.get("user_turns") or 0)
    model_turns = int(data.get("model_turns") or 0)
    last_actions = bool(data.get("last_has_actions"))
    last_has_img = bool(data.get("last_has_generated_image"))
    errors = list(data.get("error_signals") or [])

    base = {
        "chat_id": data.get("chat_id"),
        "url": data.get("url") or "",
        "title": data.get("title") or "",
        "user_turns": user_turns,
        "model_turns": model_turns,
        "has_stop_button": bool(data.get("has_stop_button")),
        "has_busy_markdown": bool(data.get("has_busy_markdown")),
        "last_has_actions": last_actions,
        "has_response_actions": last_actions,
        "last_has_generated_image": last_has_img,
        "has_generated_image": last_has_img,
        "last_image_ready": bool(data.get("last_image_ready")),
        "last_image_loading": bool(data.get("last_image_loading")),
    }

    if errors and not base["has_stop_button"] and not base["has_busy_markdown"]:
        return _format_error_status(base, errors)
    if _is_generating_state(data):
        return {**base, "state": "generating"}
    if user_turns == 0 and model_turns == 0:
        return {**base, "state": "idle"}
    return {**base, "state": "completed"}


# ---------------------------------------------------------------------------
# JavaScript DOM probes (keep __GEMINI_*__ markers intact for FakeSession)
# ---------------------------------------------------------------------------

_JS_HELPERS = r"""
const _SKIP_SEL = 'mat-icon, .mat-icon, .cdk-visually-hidden, source-inline-chip, source-footnote, generated-image, sup';
const _BLOCK_TAGS = new Set([
  'ADDRESS', 'ARTICLE', 'ASIDE', 'BLOCKQUOTE', 'DD', 'DIV', 'DL', 'DT',
  'FIGCAPTION', 'FIGURE', 'FOOTER', 'FORM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6',
  'HEADER', 'HR', 'LI', 'MAIN', 'NAV', 'OL', 'P', 'PRE', 'SECTION', 'TABLE', 'TR', 'UL'
]);
const _extractFormattedText = (root, divBreaks = false) => {
  if (!root) return '';
  const out = [];
  const pushNewline = () => {
    const tail = out.length ? out[out.length - 1] : '';
    if (out.length && !tail.endsWith('\n') && !/\d+\. $|^- $/.test(tail)) {
      out.push('\n');
    }
  };
  const walk = (node, listKind, listIdxRef, inListItem) => {
    if (!node) return;
    if (node.nodeType === 3) {
      const txt = node.nodeValue || '';
      if (txt) out.push(txt);
      return;
    }
    if (node.nodeType !== 1) return;
    const tag = node.tagName;
    if (node.matches && node.matches(_SKIP_SEL)) return;
    if (tag === 'BR') { out.push('\n'); return; }
    if (tag === 'LI') {
      pushNewline();
      out.push(listKind === 'OL' ? (String(++listIdxRef.n) + '. ') : '- ');
      for (const ch of (node.childNodes || [])) walk(ch, null, { n: 0 }, true);
      pushNewline();
      return;
    }
    if (tag === 'OL' || tag === 'UL') {
      pushNewline();
      const idxRef = { n: Number(node.getAttribute('start') || '1') - 1 };
      for (const ch of (node.childNodes || [])) walk(ch, tag, idxRef, false);
      pushNewline();
      return;
    }
    const isBlock = _BLOCK_TAGS.has(tag) && (divBreaks || tag !== 'DIV');
    const suppressLead = inListItem && tag === 'P';
    if (isBlock && !suppressLead) pushNewline();
    for (const ch of (node.childNodes || [])) walk(ch, listKind, listIdxRef, false);
    if (isBlock) pushNewline();
  };
  walk(root, null, { n: 0 }, false);
  return out.join('').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
};
const _clean = (node, divBreaks = false) => {
  if (!node) return '';
  if (
    divBreaks ||
    (node.querySelector && node.querySelector('p, li, pre, h1, h2, h3, h4, blockquote, br')) ||
    (node.matches && node.matches('message-content'))
  ) {
    return _extractFormattedText(node, divBreaks);
  }
  const c = node.cloneNode(true);
  c.querySelectorAll(_SKIP_SEL).forEach((el) => el.remove());
  return (c.innerText || c.textContent || '').trim();
};
const _visible = (el) => {
  if (!el) return false;
  const st = window.getComputedStyle(el);
  if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') {
    return false;
  }
  const r = el.getBoundingClientRect();
  return r.width > 0 || r.height > 0;
};
const _cid = (href) => {
  const m = String(href || '').match(/\/app\/([A-Za-z0-9_-]{6,64})/);
  return m ? m[1] : null;
};
"""

_JS_ACCOUNT_PROBE = (
    "(() => { /* __GEMINI_ACCOUNT_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const href = location.href;
const host = location.hostname || '';
const onAuthHost = host.includes('accounts.google.com') || /ServiceLogin/i.test(href);
const signOutEl = document.querySelector(
  'a.mavatar-footer-left, a[href*="SignOutOptions"], a[aria-label*="Google 账号"], a[aria-label*="Google Account"]'
);
const loginCta = document.querySelector(
  'a[href*="accounts.google.com/ServiceLogin"], a[href*="ServiceLogin"]'
);
const textbox = document.querySelector('div.ql-editor[role="textbox"]');
const loggedIn = !onAuthHost && (!!signOutEl || (!!textbox && !loginCta));
const accountLabel = signOutEl
  ? (signOutEl.getAttribute('aria-label') || _clean(signOutEl) || '')
  : '';
let plan = '';
const planCandidates = Array.from(
  document.querySelectorAll('a.mavatar-footer-left, .pill, [data-test-id*="pill"], top-bar-actions span, top-bar-actions a, header span, button')
);
for (const el of planCandidates) {
  const t = _clean(el);
  const m = t.match(/\b(Ultra|Pro|Plus|Advanced)\b/);
  if (m && t.length <= 48) { plan = m[1]; break; }
}
const modeBtn = document.querySelector('button[data-test-id="bard-mode-menu-button"]');
return {
  logged_in: loggedIn,
  account: accountLabel,
  plan,
  active_mode: modeBtn ? _clean(modeBtn) : '',
  url: href,
  chat_id: _cid(location.pathname),
  has_textbox: !!textbox,
};
})()"""
)

_JS_MODES_PROBE = (
    "(() => { /* __GEMINI_MODES_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const items = Array.from(
  document.querySelectorAll(
    'gem-menu[data-test-id="gem-mode-menu"] gem-menu-item[role="menuitemradio"], ' +
    'gem-menu-item[data-test-id^="bard-mode-option-"]'
  )
);
return items.map((el) => {
  const dt = el.getAttribute('data-test-id') || '';
  const id = dt.replace(/^bard-mode-option-/, '');
  const locked = !!el.querySelector('mat-icon[fonticon="lock"], mat-icon[data-mat-icon-name="lock"]')
    || id.startsWith('upsell_')
    || el.getAttribute('aria-disabled') === 'true';
  const titleEl = el.querySelector('.mode-title, .gds-title-s, .title-and-description > :first-child');
  const descEl = el.querySelector('.mode-desc, .mode-description, .gds-body-s, .title-and-description > :nth-child(2)');
  let name = titleEl ? _clean(titleEl) : '';
  let desc = descEl ? _clean(descEl) : '';
  if (!name || !desc) {
    const lines = _clean(el, true).split('\n').map((s) => s.trim()).filter(Boolean);
    if (!name) name = lines[0] || '';
    if (!desc && lines.length > 1) desc = lines.slice(1).join(' ');
  }
  return {
    id,
    name,
    description: desc,
    selected: el.getAttribute('aria-checked') === 'true',
    locked,
    available: !locked,
  };
});
})()"""
)

_JS_MODE_MENU_EXTRAS_PROBE = (
    "(() => { /* __GEMINI_MODE_MENU_EXTRAS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const menus = Array.from(
  document.querySelectorAll('gem-menu[data-test-id="gem-mode-menu"], gem-menu-item[data-test-id^="bard-mode-option-"]')
).filter(_visible);
const modeMenu = Array.from(document.querySelectorAll('gem-menu[data-test-id="gem-mode-menu"]')).find(_visible);
const scope = modeMenu || document;
const triggers = Array.from(
  scope.querySelectorAll('gem-menu-item[role="menuitem"], [role="menu"] gem-menu-item[role="menuitem"]')
).filter(_visible);
const thinkingTrigger = triggers.find((el) => {
  const t = _clean(el).toLowerCase();
  return t.includes('thinking level') || t.includes('思考');
});
return {
  menu_open: menus.length > 0,
  has_thinking_level: !!thinkingTrigger,
  thinking_trigger_text: thinkingTrigger ? _clean(thinkingTrigger) : '',
};
})()"""
)

_JS_THINKING_OPTIONS_PROBE = (
    "(() => { /* __GEMINI_THINKING_OPTIONS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const menus = Array.from(document.querySelectorAll('gem-menu, [role="menu"]'));
const subMenu = menus.find((m) => m.getAttribute('data-test-id') !== 'gem-mode-menu' && _visible(m));
if (!subMenu) return [];
const items = Array.from(subMenu.querySelectorAll('gem-menu-item[role="menuitemradio"]')).filter(
  (el) => !(el.getAttribute('data-test-id') || '').startsWith('bard-mode-option-') && _visible(el)
);
return items.map((el) => {
  const lines = _clean(el, true).split('\n').map((s) => s.trim()).filter(Boolean);
  const name = lines[0] || _clean(el);
  const desc = lines.length > 1 ? lines.slice(1).join(' ') : '';
  const locked = !!el.querySelector('mat-icon[fonticon="lock"], mat-icon[data-mat-icon-name="lock"]')
    || el.getAttribute('aria-disabled') === 'true';
  return {
    name,
    description: desc,
    selected: el.getAttribute('aria-checked') === 'true',
    locked,
    available: !locked,
  };
});
})()"""
)

_JS_CHATS_PROBE = (
    "(() => { /* __GEMINI_CHATS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const list = document.querySelector('conversations-list[data-test-id="all-conversations"], conversations-list');
const links = list ? Array.from(list.querySelectorAll('a[href*="/app/"]')) : [];
const currentCid = _cid(location.pathname);
const seen = new Set();
const chats = [];
for (const a of links) {
  const href = a.getAttribute('href') || '';
  let resolved;
  try {
    resolved = new URL(href, location.origin);
  } catch {
    continue;
  }
  if (resolved.hostname !== location.hostname) continue;
  const cid = _cid(resolved.pathname);
  if (!cid || seen.has(cid)) continue;
  seen.add(cid);
  const row = a.closest('.conversation, [data-test-id*="conversation"]') || a.parentElement || a;
  const pinned = !!row.querySelector('mat-icon[fonticon="push_pin"], mat-icon[data-mat-icon-name="push_pin"]');
  const active = a.classList.contains('is-active')
    || a.getAttribute('aria-current') === 'page'
    || (currentCid && cid === currentCid);
  chats.push({
    chat_id: cid,
    title: _clean(a),
    href,
    url: resolved.href,
    pinned,
    active: !!active,
  });
}
const sc = list ? (list.closest('infinite-scroller') || list.parentElement) : null;
const sidebarVisible = !!list && _visible(list);
const loadingSpinner = !!document.querySelector('.loading-content-spinner-container mat-progress-spinner');
return {
  chats,
  sidebar_visible: sidebarVisible,
  loading_spinner: loadingSpinner,
  has_scroller: !!sc,
  scrolled_more: !!sc && sc.scrollHeight > sc.clientHeight + 4,
};
})()"""
)

_JS_SCROLL_CHATS = r"""(() => { /* __GEMINI_SCROLL_CHATS__ */
const list = document.querySelector('conversations-list[data-test-id="all-conversations"], conversations-list');
const sc = list ? (list.closest('infinite-scroller') || list.parentElement) : null;
if (sc) {
  sc.scrollTop = sc.scrollHeight;
  sc.dispatchEvent(new Event('scroll', { bubbles: true }));
}
return document.querySelectorAll('conversations-list a[href*="/app/"]').length;
})()"""

_JS_STATUS_PROBE = (
    "(() => { /* __GEMINI_STATUS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const userEls = Array.from(document.querySelectorAll('user-query'));
const modelEls = Array.from(document.querySelectorAll('model-response'));
const lastResp = modelEls.length ? modelEls[modelEls.length - 1] : null;
const inputArea = document.querySelector('input-area-v2') || document;
const stopBtns = Array.from(inputArea.querySelectorAll('button')).filter((b) => {
  if (!_visible(b) || b.disabled) return false;
  if (b.querySelector('mat-icon[fonticon="stop"], mat-icon[data-mat-icon-name="stop"]')) return true;
  const al = (b.getAttribute('aria-label') || '').toLowerCase();
  return al.includes('stop') || al.includes('停止');
});
const hasBusyMd = lastResp ? !!lastResp.querySelector('[aria-busy="true"]') : false;
const hasHiddenAnim = !!document.querySelector('chat-loading-animation');
const lastActions = lastResp
  ? !!lastResp.querySelector('copy-button button, message-actions button, button[data-test-id="copy-button"]')
  : false;
const imgHosts = lastResp ? Array.from(lastResp.querySelectorAll('single-image.generated-image')) : [];
const imgs = imgHosts.length ? imgHosts : (lastResp ? Array.from(lastResp.querySelectorAll('generated-image')) : []);
let lastImgReady = false;
let lastImgLoading = false;
const errSignals = [];
const pushErr = (source, el) => {
  if (!el || !_visible(el)) return;
  const txt = _clean(el);
  if (txt) errSignals.push({ source, text: txt });
};
if (imgs.length) {
  let allReady = true;
  let anyLoading = false;
  for (const h of imgs) {
    const errEl = h.querySelector('.placeholder.error .message-container, .placeholder.error');
    if (errEl && _clean(errEl)) {
      pushErr('single-image.generated-image .placeholder.error', errEl);
      allReady = false;
      continue;
    }
    const img = h.querySelector('img');
    const busy = h.querySelector('mat-progress-spinner, [role="progressbar"], .loading, luma-veil-loader');
    const dl = h.querySelector('[data-test-id="download-generated-image-button"] button, button[data-test-id="download-generated-image-button"], [data-test-id="download-generated-image-button"]');
    if (!img || !img.complete || img.naturalWidth <= 0 || !dl) allReady = false;
    if (busy || !img || !img.complete || img.naturalWidth <= 0 || !dl) anyLoading = true;
  }
  lastImgReady = allReady && errSignals.length === 0;
  lastImgLoading = anyLoading && !lastImgReady && errSignals.length === 0;
}
for (const sel of [
  '.load-turn-error',
  'image-generation-quota-disclaimer',
  'freemium-file-upload-quota-exceeded-disclaimer',
  'gemini-quota-banner',
  '.jfk-butterBar-error',
  '.menu-error-message',
]) {
  document.querySelectorAll(sel).forEach((el) => pushErr(sel, el));
}
if (lastResp) {
  for (const sel of [
    '.response-footer.has-inline-failure-notice',
    '.stopped-draft-message',
    '.stopped-task-message',
    'gxu-usage-warning-disclaimer',
  ]) {
    lastResp.querySelectorAll(sel).forEach((el) => pushErr(sel, el));
  }
}
let lastText = '';
if (lastResp) {
  const mc = lastResp.querySelector('message-content') || lastResp;
  lastText = _clean(mc);
}
return {
  url: location.href,
  title: document.title,
  chat_id: _cid(location.pathname),
  user_turns: userEls.length,
  model_turns: modelEls.length,
  has_stop_button: stopBtns.length > 0,
  has_busy_markdown: hasBusyMd,
  has_hidden_loading_animation: hasHiddenAnim,
  last_has_actions: lastActions,
  last_has_generated_image: imgs.length > 0,
  last_image_ready: lastImgReady,
  last_image_loading: lastImgLoading,
  last_text: lastText,
  error_signals: errSignals,
};
})()"""
)

_JS_TURNS_PROBE = (
    "(() => { /* __GEMINI_TURNS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const containers = Array.from(document.querySelectorAll('conversation-container'));
const extractTurn = (uq, mr) => {
  let promptText = '';
  if (uq) {
    const lines = Array.from(uq.querySelectorAll('p.query-text-line')).map((p) => (p.innerText || p.textContent || '').trim()).filter(Boolean);
    promptText = lines.length ? lines.join('\n') : _clean(uq);
  }
  const uploaded = uq
    ? Array.from(uq.querySelectorAll('img')).map((img) => ({
        src: img.currentSrc || img.src || '',
        alt: img.alt || '',
        width: img.naturalWidth || 0,
        height: img.naturalHeight || 0,
      }))
    : [];
  let reply = '';
  const genImgs = [];
  let hasActions = false;
  let busy = false;
  if (mr) {
    const mc = mr.querySelector('message-content') || mr;
    reply = _clean(mc);
    const hosts = Array.from(mr.querySelectorAll('single-image.generated-image'));
    const items = hosts.length ? hosts : Array.from(mr.querySelectorAll('generated-image'));
    items.forEach((h, gIdx) => {
      const img = h.querySelector('img');
      const dl = h.querySelector('gem-icon-button[data-test-id="download-generated-image-button"] button, button[data-test-id="download-generated-image-button"]');
      const errEl = h.querySelector('.placeholder.error .message-container, .placeholder.error');
      genImgs.push({
        index: gIdx,
        alt: img ? (img.alt || '') : '',
        width: img ? (img.naturalWidth || 0) : 0,
        height: img ? (img.naturalHeight || 0) : 0,
        ready: !!(img && img.complete && img.naturalWidth > 0),
        has_download_button: !!dl,
        error: errEl ? _clean(errEl) : '',
      });
    });
    hasActions = !!mr.querySelector('copy-button button, message-actions button, button[data-test-id="copy-button"]');
    busy = !!mr.querySelector('[aria-busy="true"]');
  }
  return {
    user_prompt: promptText,
    reply,
    uploaded_images: uploaded,
    generated_images: genImgs,
    has_actions: hasActions,
    busy,
  };
};
let turns = [];
if (containers.length) {
  turns = containers.map((c) => extractTurn(c.querySelector('user-query'), c.querySelector('model-response')));
} else {
  const uqs = Array.from(document.querySelectorAll('user-query'));
  const mrs = Array.from(document.querySelectorAll('model-response'));
  const n = Math.max(uqs.length, mrs.length);
  for (let i = 0; i < n; i++) turns.push(extractTurn(uqs[i], mrs[i]));
}
return {
  chat_id: _cid(location.pathname),
  title: document.title,
  url: location.href,
  turns,
};
})()"""
)

_JS_UPLOAD_PREVIEW = (
    "(() => { /* __GEMINI_UPLOAD_PREVIEW__ */\n"
    + _JS_HELPERS
    + r"""
const area = document.querySelector('input-area-v2') || document;
const imgs = Array.from(
  area.querySelectorAll('img[src^="blob:"], img[src^="data:"], uploader-file-preview img, [data-test-id*="file-preview"] img')
);
const seen = new Set();
let ready = 0;
for (const img of imgs) {
  if (seen.has(img)) continue;
  seen.add(img);
  if (img.complete && img.naturalWidth > 0) ready++;
}
const spinners = Array.from(
  area.querySelectorAll('mat-progress-spinner, [role="progressbar"], .loading-spinner')
).filter(_visible).length;
let quotaErr = '';
for (const sel of ['freemium-file-upload-quota-exceeded-disclaimer', '.menu-error-message', '.jfk-butterBar-error']) {
  const el = document.querySelector(sel);
  if (el && _visible(el)) {
    const t = _clean(el);
    if (t) { quotaErr = t; break; }
  }
}
return {
  ready_count: ready,
  spinner_count: spinners,
  quota_error: quotaErr,
};
})()"""
)

_JS_HYDRATION_STATE = r"""(() => { /* __GEMINI_HYDRATION_STATE__ */
const _vis = (el) => {
  if (!el) return false;
  const st = window.getComputedStyle(el);
  if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 || r.height > 0;
};
const spinnerVisible = _vis(document.querySelector('.loading-content-spinner-container mat-progress-spinner'));
const animVisible = _vis(document.querySelector('chat-loading-animation'));
return { ready: document.readyState, loading_visible: spinnerVisible || animVisible };
})()"""

_JS_PLUS_MENU_ITEMS = (
    "(() => { /* __GEMINI_PLUS_MENU_ITEMS__ */\n"
    + _JS_HELPERS
    + r"""
const items = Array.from(document.querySelectorAll('gem-menu gem-menu-item, [role="menu"] gem-menu-item, [role="menuitem"], [role="menuitemcheckbox"]'));
return items.map((el) => {
  const ico = el.querySelector('mat-icon');
  const iconName = ico
    ? (ico.getAttribute('data-mat-icon-name') || ico.getAttribute('fonticon') || (ico.textContent || '').trim())
    : '';
  return {
    icon: iconName,
    text: _clean(el),
    checked: el.getAttribute('aria-checked') === 'true',
    disabled: el.getAttribute('aria-disabled') === 'true' || iconName === 'lock',
  };
});
})()"""
)
