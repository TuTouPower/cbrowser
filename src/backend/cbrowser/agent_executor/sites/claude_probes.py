"""Pure parsers, state classifiers, and JavaScript DOM probes for Claude Web (t0407)."""

from __future__ import annotations

import json
import re
from typing import Any

from .image_headers import looks_like_image as looks_like_image

CLAUDE_HOME = "https://claude.ai/new"
CLAUDE_INCOGNITO = "https://claude.ai/new?incognito=true"

_CHAT_ID_URL_RE = re.compile(
    r"^(?:https?://[^/]+)?/chat/([0-9a-fA-F-]{8,64})(?:[/?#].*)?$"
)
_BARE_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

EFFORT_LEVELS = ("Low", "Medium", "High", "Extra", "Max")

_ERROR_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "risk_rejected",
        (
            "429",
            "too many requests",
            "rate limit",
            "unusual activity",
            "captcha",
            "verify you are human",
            "just a moment",
            "attention required",
            "cloudflare",
            "请求过于频繁",
            "人机验证",
        ),
    ),
    (
        "quota_exceeded",
        (
            "usage limit",
            "message limit",
            "reached your limit",
            "limit reached",
            "out of messages",
            "remaining messages",
            "upgrade to pro",
            "upgrade to max",
            "quota",
            "配额",
            "上限",
            "次数已用完",
        ),
    ),
    (
        "safety_rejected",
        (
            "acceptable use",
            "safety",
            "violate",
            "policy",
            "harmful",
            "cannot assist with",
            "unable to fulfill",
            "政策",
            "安全",
            "无法协助",
        ),
    ),
    (
        "upload_failed",
        (
            "file too large",
            "exceeds maximum",
            "unsupported file",
            "failed to upload",
            "upload failed",
            "could not upload",
            "上传失败",
            "文件过大",
        ),
    ),
)


def extract_chat_id(value: str | None) -> str | None:
    """Extract a Claude conversation UUID from a ``/chat/<id>`` URL or bare UUID."""
    raw = str(value or "").strip()
    if not raw:
        return None
    m = _CHAT_ID_URL_RE.match(raw)
    if m:
        return m.group(1)
    if _BARE_UUID_RE.match(raw):
        return raw
    return None


def classify_claude_error(text: str | None) -> str:
    """Map Claude failure/refusal/quota copy to structured error codes."""
    raw = str(text or "").strip().lower()
    for code, keywords in _ERROR_KEYWORD_RULES:
        if any(k in raw for k in keywords):
            return code
    return "generation_failed"


def parse_model_effort_label(label: str | None) -> tuple[str, str]:
    """Parse ``Model: Sonnet 5.5 Extra`` or ``Sonnet 5.5\\nExtra`` into ``(model, effort)``."""
    raw = str(label or "").strip()
    if raw.lower().startswith("model:"):
        raw = raw.split(":", 1)[1].strip()
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if len(lines) >= 2:
        last_tok = lines[-1]
        if last_tok.lower() in {lvl.lower() for lvl in EFFORT_LEVELS}:
            return " ".join(lines[:-1]).strip(), last_tok.capitalize()
        return lines[0], " ".join(lines[1:]).strip()
    tokens = raw.split()
    if len(tokens) >= 2 and tokens[-1].lower() in {lvl.lower() for lvl in EFFORT_LEVELS}:
        return " ".join(tokens[:-1]), tokens[-1].capitalize()
    return raw, ""


def _format_error_status(base: dict[str, Any], errors: list[dict[str, Any]]) -> dict[str, Any]:
    parts = [str(e.get("text") or e.get("source") or "").strip() for e in errors]
    msg = " | ".join(p for p in parts if p) or "Claude reported a turn error"
    sources = [str(e.get("source") or "") for e in errors if e.get("source")]
    return {
        **base,
        "state": "error",
        "error_code": classify_claude_error(msg),
        "error_message": msg,
        "error_sources": sources,
    }


def _is_generating_state(data: dict[str, Any]) -> bool:
    user_turns = int(data.get("user_turns") or 0)
    asst_turns = int(data.get("assistant_turns") or 0)
    stopped = bool(data.get("stopped_by_user"))
    if bool(data.get("has_stop_button")) or bool(data.get("is_streaming")):
        return True
    if user_turns > asst_turns:
        return True
    return asst_turns > 0 and not bool(data.get("last_has_actions")) and not stopped


def classify_chat_status(probe: dict[str, Any] | None) -> dict[str, Any]:
    """Classify a Claude conversation DOM probe into idle/generating/completed/error."""
    data = probe or {}
    user_turns = int(data.get("user_turns") or 0)
    asst_turns = int(data.get("assistant_turns") or 0)
    last_actions = bool(data.get("last_has_actions"))
    is_streaming = bool(data.get("is_streaming"))
    has_stop = bool(data.get("has_stop_button"))
    errors = list(data.get("error_signals") or [])
    base = {
        "chat_id": data.get("chat_id"),
        "url": data.get("url") or "",
        "title": data.get("title") or "",
        "user_turns": user_turns,
        "assistant_turns": asst_turns,
        "has_stop_button": has_stop,
        "is_streaming": is_streaming,
        "has_turn_status": bool(data.get("has_turn_status")),
        "has_message_actions": last_actions,
        "stopped_by_user": bool(data.get("stopped_by_user")),
        "last_text": data.get("last_text") or "",
    }
    if errors and not has_stop and not is_streaming:
        return _format_error_status(base, errors)
    if _is_generating_state(data):
        return {**base, "state": "generating"}
    if user_turns == 0 and asst_turns == 0:
        return {**base, "state": "idle"}
    return {**base, "state": "completed"}


# ---------------------------------------------------------------------------
# JavaScript DOM probes (keep __CLAUDE_*__ markers intact for FakeSession)
# ---------------------------------------------------------------------------

_JS_HELPERS = r"""
const _SKIP_SEL = '.sr-only, [data-testid="TurnStatus"], [data-testid="message-actions"], [data-testid="user-message-actions"], [data-testid="file-card-open"], svg, button';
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
  if (divBreaks || (node.querySelector && node.querySelector('p, li, pre, h1, h2, h3, h4, blockquote, br'))) {
    return _extractFormattedText(node, divBreaks);
  }
  const c = node.cloneNode(true);
  c.querySelectorAll(_SKIP_SEL).forEach((el) => el.remove());
  return (c.innerText || c.textContent || '').trim();
};
const _plainText = (node) => {
  if (!node) return '';
  return (node.innerText || node.textContent || '').replace(/[\ue000-\uf8ff]/g, '').trim();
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
  const m = String(href || '').match(/\/chat\/([0-9a-fA-F-]{8,64})/);
  return m ? m[1] : null;
};
"""

_JS_ACCOUNT_PROBE = (
    "(() => { /* __CLAUDE_ACCOUNT_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const href = location.href;
const path = location.pathname || '';
const onAuth = /\/login\b|\/signup\b|\/oauth/i.test(path);
const userBtn = document.querySelector('button[data-testid="user-menu-button"]');
const textbox = document.querySelector('[data-testid="chat-input"]');
const loginCta = document.querySelector('a[href*="/login"], button[data-testid="login-button"]');
const loggedIn = !onAuth && (!!userBtn || (!!textbox && !loginCta));
const userBtnText = userBtn ? _plainText(userBtn) : '';
const userLines = userBtnText.split(/\n|·/).map((s) => s.trim()).filter(Boolean);
const account = userLines[0] || '';
let plan = '';
const planMatch = userBtnText.match(/\b(Free|Pro|Max|Ultra|Team|Enterprise)\b/i);
if (planMatch) {
  plan = planMatch[1];
} else {
  const headerEls = Array.from(document.querySelectorAll('header a, header span, header div'));
  for (const el of headerEls) {
    const t = _plainText(el);
    const m = t.match(/\b(Free|Pro|Max|Ultra|Team|Enterprise)(?:\s+plan)?\b/i);
    if (m && t.length <= 32) { plan = m[1]; break; }
  }
}
const modelBtn = document.querySelector('button[data-testid="model-selector-dropdown"]');
const modelLabel = modelBtn ? (modelBtn.getAttribute('aria-label') || _plainText(modelBtn)) : '';
const incognito = !!document.querySelector('[data-testid="incognito-frame"]')
  || /incognito=true|incognito\b/.test(location.search || '');
return {
  logged_in: loggedIn,
  account,
  plan,
  model_label: modelLabel,
  incognito,
  url: href,
  chat_id: _cid(path),
  has_textbox: !!textbox,
};
})()"""
)

_JS_MODEL_MENU_PROBE = (
    "(() => { /* __CLAUDE_MODEL_MENU_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const menus = Array.from(document.querySelectorAll('[role="menu"]')).filter(_visible);
if (!menus.length) return { menu_open: false, models: [], has_effort: false, has_more_models: false };
const primary = menus[0];
const items = Array.from(primary.querySelectorAll('[role="menuitem"], [role="menuitemradio"]'));
const models = [];
let hasEffort = false;
let hasMoreModels = false;
let effortLabel = '';
for (const el of items) {
  if (el.tagName === 'A') continue;
  const role = el.getAttribute('role') || '';
  const rawText = _plainText(el);
  const lines = rawText.split('\n').map((s) => s.trim()).filter(Boolean);
  const first = lines[0] || '';
  const low = first.toLowerCase();
  if (low === 'effort' || low.startsWith('effort ')) {
    hasEffort = true;
    effortLabel = lines.slice(1).join(' ');
    continue;
  }
  if (low === 'more models' || low.includes('more models')) {
    hasMoreModels = true;
    continue;
  }
  const hasUpgrade = lines.some((ln) => /^upgrade$/i.test(ln) || /\bpro\b|\bmax\b|\bultra\b/i.test(ln)) && role !== 'menuitemradio';
  const locked = hasUpgrade || el.getAttribute('aria-disabled') === 'true';
  const tierLine = lines.slice(1).find((ln) => /^(pro|max|ultra|pro, max, or ultra)$/i.test(ln)) || '';
  const descLines = lines.slice(1).filter((ln) => !/^upgrade$/i.test(ln) && ln !== tierLine);
  models.push({
    name: first,
    description: descLines.join(' '),
    tier_hint: tierLine,
    selected: el.getAttribute('aria-checked') === 'true',
    locked,
    available: !locked,
    submenu: false,
  });
}
return {
  menu_open: true,
  models,
  has_effort: hasEffort,
  effort_label: effortLabel,
  has_more_models: hasMoreModels,
};
})()"""
)

_JS_SUBMENU_PROBE = (
    "(() => { /* __CLAUDE_SUBMENU_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const menus = Array.from(document.querySelectorAll('[role="menu"]')).filter(_visible);
if (menus.length < 2) return [];
const sub = menus[menus.length - 1];
const items = Array.from(sub.querySelectorAll('[role="menuitem"], [role="menuitemradio"]'));
return items.filter((el) => el.tagName !== 'A').map((el) => {
  const role = el.getAttribute('role') || '';
  const lines = _plainText(el).split('\n').map((s) => s.trim()).filter(Boolean);
  const name = lines[0] || '';
  const hasUpgrade = lines.some((ln) => /^upgrade$/i.test(ln) || /\bpro\b|\bmax\b|\bultra\b/i.test(ln)) && role !== 'menuitemradio';
  const locked = hasUpgrade || el.getAttribute('aria-disabled') === 'true';
  const tierLine = lines.slice(1).find((ln) => /^(pro|max|ultra|pro, max, or ultra)$/i.test(ln)) || '';
  const descLines = lines.slice(1).filter((ln) => !/^upgrade$/i.test(ln) && ln !== tierLine);
  return {
    name,
    description: descLines.join(' '),
    tier_hint: tierLine,
    selected: el.getAttribute('aria-checked') === 'true',
    locked,
    available: !locked,
    submenu: true,
  };
});
})()"""
)

_JS_CHATS_PROBE = (
    "(async () => { /* __CLAUDE_CHATS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const currentCid = _cid(location.pathname);
const apiChats = [];
try {
  const orgR = await fetch('/api/organizations', { credentials: 'include' });
  if (orgR.ok) {
    const orgs = await orgR.json();
    const orgId = Array.isArray(orgs) && orgs[0]?.uuid ? orgs[0].uuid : '';
    if (orgId) {
      const chR = await fetch(`/api/organizations/${orgId}/chat_conversations?limit=200`, { credentials: 'include' });
      if (chR.ok) {
        const rows = await chR.json();
        if (Array.isArray(rows)) {
          for (const c of rows) {
            if (!c || !c.uuid) continue;
            apiChats.push({
              chat_id: String(c.uuid),
              title: String(c.name || ''),
              href: `/chat/${c.uuid}`,
              url: `${location.origin}/chat/${c.uuid}`,
              pinned: Boolean(c.is_starred),
              active: String(c.uuid) === currentCid,
              model: c.model || '',
              effort: c.settings?.effort_level || '',
              updated_at: c.updated_at || '',
            });
          }
        }
      }
    }
  }
} catch (e) {}
if (apiChats.length) {
  return { chats: apiChats, source: 'api' };
}
const seen = new Set();
const domChats = [];
const pinnedRoot = document.querySelector('[data-testid="sidebar-pinned"]');
const scanLinks = (root, forcePinned) => {
  if (!root) return;
  for (const a of root.querySelectorAll('a[href*="/chat/"]')) {
    const href = a.getAttribute('href') || '';
    const cid = _cid(href);
    if (!cid || seen.has(cid)) continue;
    seen.add(cid);
    domChats.push({
      chat_id: cid,
      title: _plainText(a),
      href,
      url: new URL(href, location.origin).href,
      pinned: forcePinned || !!(pinnedRoot && pinnedRoot.contains(a)),
      active: a.getAttribute('aria-current') === 'page' || cid === currentCid,
      model: '',
      effort: '',
      updated_at: '',
    });
  }
};
scanLinks(pinnedRoot, true);
scanLinks(document.querySelector('[data-testid="sidebar-recents"]') || document.querySelector('[data-testid="sidebar"]'), false);
return { chats: domChats, source: 'dom' };
})()"""
)

_JS_STATUS_PROBE = (
    "(() => { /* __CLAUDE_STATUS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const userEls = Array.from(document.querySelectorAll('[data-testid="user-message"]'));
const asstEls = Array.from(document.querySelectorAll('[data-testid="assistant-message"]'));
const lastAsst = asstEls.length ? asstEls[asstEls.length - 1] : null;
const lastRow = lastAsst ? (lastAsst.closest('[data-testid="transcript-row"]') || lastAsst.parentElement) : null;
const stopBtn = document.querySelector('button[data-testid="chat-input-stop"], button[aria-label*="Stop response" i], button[aria-label*="停止"]');
const hasStop = !!stopBtn && _visible(stopBtn) && !stopBtn.disabled;
const isStreaming = !!(lastAsst && lastAsst.getAttribute('data-is-streaming') === 'true');
const hasTurnStatus = !!(lastAsst && lastAsst.querySelector('[data-testid="TurnStatus"]'));
const hasActions = !!(lastRow && lastRow.querySelector('[data-testid="message-actions"] button, button[data-testid="action-bar-copy"]'));
const rawRowText = lastRow ? _plainText(lastRow) : '';
const stoppedByUser = /You stopped Claude|已停止 Claude/i.test(rawRowText);
const errSignals = [];
const pushErr = (source, el) => {
  if (!el || !_visible(el)) return;
  const txt = _plainText(el);
  if (txt) errSignals.push({ source, text: txt });
};
for (const sel of [
  '[data-testid="failed-send-status-region"]',
  '[data-testid="hub-turn-failure-announcer"]',
  '[data-testid="hub-composer-notices"] [role="alert"]',
  '[role="alert"]',
]) {
  document.querySelectorAll(sel).forEach((el) => pushErr(sel, el));
}
let lastText = '';
if (lastAsst) {
  const mds = Array.from(lastAsst.querySelectorAll('.standard-markdown, .progressive-markdown'));
  lastText = mds.length ? mds.map((m) => _clean(m)).filter(Boolean).join('\n\n') : _clean(lastAsst);
}
return {
  url: location.href,
  title: document.title,
  chat_id: _cid(location.pathname),
  user_turns: userEls.length,
  assistant_turns: asstEls.length,
  has_stop_button: hasStop,
  is_streaming: isStreaming,
  has_turn_status: hasTurnStatus,
  last_has_actions: hasActions,
  stopped_by_user: stoppedByUser,
  last_text: lastText,
  error_signals: errSignals,
};
})()"""
)

_JS_TURNS_PROBE = (
    "(() => { /* __CLAUDE_TURNS_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const rows = Array.from(document.querySelectorAll('[data-testid="transcript-row"]'));
const extractUser = (row) => {
  const um = row.querySelector('[data-testid="user-message"]');
  const promptText = um ? _clean(um, true) : '';
  const files = Array.from(row.querySelectorAll('[data-testid="file-thumbnail"]')).map((f) => _plainText(f).replace(/\n+/g, ' ').trim()).filter(Boolean);
  const images = Array.from(row.querySelectorAll('img')).map((img) => ({
    src: img.currentSrc || img.src || '',
    alt: img.alt || '',
    width: img.naturalWidth || 0,
    height: img.naturalHeight || 0,
  }));
  return { user_prompt: promptText, uploaded_files: files, uploaded_images: images };
};
const extractAssistant = (row) => {
  const am = row.querySelector('[data-testid="assistant-message"]');
  if (!am) return null;
  const statuses = Array.from(am.querySelectorAll('[data-testid="TurnStatus"]')).map((s) => _plainText(s)).filter(Boolean);
  const mds = Array.from(am.querySelectorAll('.standard-markdown, .progressive-markdown'));
  const reply = mds.length ? mds.map((m) => _clean(m)).filter(Boolean).join('\n\n') : _clean(am);
  const artifacts = Array.from(row.querySelectorAll('[data-testid="file-card-open"], button[aria-label^="Download "]')).map((el) => ({
    label: el.getAttribute('aria-label') || _plainText(el),
    text: _plainText(el),
  }));
  const hasActions = !!row.querySelector('[data-testid="message-actions"] button, button[data-testid="action-bar-copy"]');
  const rawText = _plainText(row);
  return {
    reply,
    thinking: statuses.join('\n'),
    turn_statuses: statuses,
    artifacts,
    has_actions: hasActions,
    is_streaming: am.getAttribute('data-is-streaming') === 'true',
    stopped_by_user: /You stopped Claude|已停止 Claude/i.test(rawText),
  };
};
const turns = [];
let pendingUser = null;
for (const row of rows) {
  if (row.querySelector('[data-testid="user-message"]')) {
    if (pendingUser) turns.push({ ...pendingUser, reply: '', thinking: '', turn_statuses: [], artifacts: [], has_actions: false, is_streaming: false, stopped_by_user: false });
    pendingUser = extractUser(row);
    continue;
  }
  const asst = extractAssistant(row);
  if (asst) {
    turns.push({ ...(pendingUser || { user_prompt: '', uploaded_files: [], uploaded_images: [] }), ...asst });
    pendingUser = null;
  }
}
if (pendingUser) {
  turns.push({ ...pendingUser, reply: '', thinking: '', turn_statuses: [], artifacts: [], has_actions: false, is_streaming: true, stopped_by_user: false });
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
    "(() => { /* __CLAUDE_UPLOAD_PREVIEW__ */\n"
    + _JS_HELPERS
    + r"""
const chatInput = document.querySelector('[data-testid="chat-input"]');
const scope = (chatInput && (chatInput.closest('form') || chatInput.closest('fieldset') || chatInput.parentElement?.parentElement?.parentElement)) || document;
const thumbs = Array.from(scope.querySelectorAll('[data-testid="file-thumbnail"]'));
const removeBtns = Array.from(scope.querySelectorAll('button[aria-label^="Remove "]'));
const imgs = Array.from(scope.querySelectorAll('img[src^="blob:"], img[src^="data:"]'));
let imgReady = 0;
let imgPending = 0;
for (const img of imgs) {
  if (img.complete && img.naturalWidth > 0) imgReady++;
  else imgPending++;
}
const spinners = Array.from(scope.querySelectorAll('[role="progressbar"], [aria-busy="true"]')).filter(_visible).length + imgPending;
let uploadErr = '';
for (const sel of ['[data-testid="failed-send-status-region"]', '[data-testid="hub-composer-notices"] [role="alert"]', '[role="alert"]']) {
  const el = document.querySelector(sel);
  if (el && _visible(el)) {
    const t = _plainText(el);
    if (t) { uploadErr = t; break; }
  }
}
const names = removeBtns.map((b) => (b.getAttribute('aria-label') || '').replace(/^Remove\s+/i, '').trim()).filter(Boolean);
const readyCount = Math.max(thumbs.length, removeBtns.length);
return {
  ready_count: readyCount,
  img_ready: imgReady,
  img_count: imgs.length,
  spinner_count: spinners,
  file_names: names,
  upload_error: uploadErr,
};
})()"""
)

_JS_HYDRATION_STATE = r"""(() => { /* __CLAUDE_HYDRATION_STATE__ */
const hasInput = !!document.querySelector('[data-testid="chat-input"]');
const hasSpinner = Array.from(document.querySelectorAll('[role="progressbar"], [aria-busy="true"]')).some((el) => {
  const st = window.getComputedStyle(el);
  return st && st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0';
});
return { ready: document.readyState, has_input: hasInput, loading_visible: hasSpinner };
})()"""

_JS_FILES_PROBE = (
    "(async () => { /* __CLAUDE_FILES_PROBE__ */\n"
    + _JS_HELPERS
    + r"""
const cid = _cid(location.pathname);
const out = { chat_id: cid, files: [], sources: [] };
const seen = new Set();
const addFile = (entry) => {
  const key = entry.path || entry.id || entry.name;
  if (!key || seen.has(key)) return;
  seen.add(key);
  out.files.push(entry);
};
if (cid) {
  try {
    const orgR = await fetch('/api/organizations', { credentials: 'include' });
    if (orgR.ok) {
      const orgs = await orgR.json();
      const orgId = Array.isArray(orgs) && orgs[0]?.uuid ? orgs[0].uuid : '';
      if (orgId) {
        const wlR = await fetch(`/api/organizations/${orgId}/conversations/${cid}/wiggle/list-files`, { credentials: 'include' });
        if (wlR.ok) {
          const wl = await wlR.json();
          out.sources.push('wiggle');
          const metas = Array.isArray(wl.files_metadata) ? wl.files_metadata : [];
          for (const m of metas) {
            const p = String(m.path || '');
            const fn = String(m.custom_metadata?.filename || p.split('/').pop() || '');
            addFile({
              name: fn,
              path: p,
              kind: p.includes('/uploads/') ? 'upload' : 'output',
              size: m.size || 0,
              content_type: m.content_type || '',
              created_at: m.created_at || '',
              downloadable: true,
              source: 'wiggle',
            });
          }
          for (const p of (Array.isArray(wl.files) ? wl.files : [])) {
            const sp = String(p || '');
            addFile({
              name: sp.split('/').pop() || sp,
              path: sp,
              kind: sp.includes('/uploads/') ? 'upload' : 'output',
              size: 0,
              content_type: '',
              created_at: '',
              downloadable: true,
              source: 'wiggle',
            });
          }
        }
        const verR = await fetch(`/api/organizations/${orgId}/artifacts/${cid}/versions`, { credentials: 'include' });
        if (verR.ok) {
          const vd = await verR.json();
          out.sources.push('artifacts');
          for (const a of (Array.isArray(vd.artifact_versions) ? vd.artifact_versions : [])) {
            addFile({
              id: a.uuid || a.id || '',
              name: a.title || a.file_name || a.identifier || 'artifact',
              path: a.identifier || a.uuid || '',
              kind: 'artifact',
              size: 0,
              content_type: a.type || '',
              created_at: a.created_at || '',
              downloadable: true,
              source: 'artifact_api',
            });
          }
        }
      }
    }
  } catch (e) {}
}
document.querySelectorAll('[data-chat-files-list] [data-testid="file-thumbnail"]').forEach((el) => {
  const txt = _plainText(el).split('\n').map((s) => s.trim()).filter(Boolean);
  const name = txt[0] || '';
  if (name) {
    addFile({ name, path: name, kind: 'drawer_file', size: 0, content_type: txt[1] || '', created_at: '', downloadable: true, source: 'files_drawer' });
  }
});
document.querySelectorAll('button[aria-label^="Download "], [data-testid="file-card-open"]').forEach((el) => {
  const aria = el.getAttribute('aria-label') || '';
  const name = aria.replace(/^(?:Download|View)\s+/i, '').trim() || _plainText(el);
  if (name) {
    addFile({ name, path: name, kind: 'inline_card', size: 0, content_type: '', created_at: '', downloadable: true, source: 'dom_card' });
  }
});
return out;
})()"""
)


def build_wiggle_download_js(cid: str, remote_path: str) -> str:
    """Build same-origin wiggle download-file JS snippet for ``cid`` and ``remote_path``."""
    return f"""(async () => {{ /* __CLAUDE_WIGGLE_DOWNLOAD__ */
  try {{
    const orgR = await fetch('/api/organizations', {{ credentials: 'include' }});
    if (!orgR.ok) return {{ ok: false, status: orgR.status }};
    const orgs = await orgR.json();
    const orgId = Array.isArray(orgs) && orgs[0]?.uuid ? orgs[0].uuid : '';
    if (!orgId) return {{ ok: false, status: 0 }};
    const cid = {json.dumps(cid)};
    const rp = {json.dumps(remote_path)};
    const url = `/api/organizations/${{orgId}}/conversations/${{encodeURIComponent(cid)}}/wiggle/download-file?path=${{encodeURIComponent(rp)}}`;
    const resp = await fetch(url, {{ credentials: 'include' }});
    if (!resp.ok) return {{ ok: false, status: resp.status }};
    const buf = await resp.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let bin = '';
    for (let i = 0; i < bytes.length; i += 0x8000) {{
      bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }}
    return {{ ok: true, status: resp.status, b64: btoa(bin), len: bytes.length }};
  }} catch (e) {{
    return {{ ok: false, error: String(e) }};
  }}
}})()"""
