"""t0402: real execution of Gemini page JS probes against a stub DOM (Node).

Round-1 review (test_f0001) showed FakeSession short-circuits every
``__GEMINI_*__`` probe, leaving ``_JS_HELPERS`` cleaning, the status state
machine inputs, chats extraction and modes parsing without any execution
coverage. These tests run the production probe strings in Node against a
minimal DOM implementing the selector subset the probes use.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from cbrowser.agent_executor.sites.gemini import classify_chat_status
from cbrowser.agent_executor.sites.gemini_probes import (
    _JS_ACCOUNT_PROBE,
    _JS_CHATS_PROBE,
    _JS_HYDRATION_STATE,
    _JS_MODE_MENU_EXTRAS_PROBE,
    _JS_MODES_PROBE,
    _JS_PLUS_MENU_ITEMS,
    _JS_STATUS_PROBE,
    _JS_THINKING_OPTIONS_PROBE,
    _JS_TURNS_PROBE,
    _JS_UPLOAD_PREVIEW,
)

_MINI_DOM = r"""
globalThis.window = globalThis;
globalThis.getComputedStyle = (e) => e._style || { display: "block", visibility: "visible", opacity: "1" };

function splitTop(s, sepChar) {
  const parts = []; let depth = 0, br = 0, cur = "";
  for (const ch of s) {
    if (ch === "(") depth++; else if (ch === ")") depth--;
    else if (ch === "[") br++; else if (ch === "]") br--;
    if (ch === sepChar && depth === 0 && br === 0) { if (cur.trim()) parts.push(cur.trim()); cur = ""; }
    else cur += ch;
  }
  if (cur.trim()) parts.push(cur.trim());
  return parts;
}
function parseComplex(sel) {
  const toks = []; let depth = 0, br = 0, cur = "";
  const flush = () => { if (cur.trim()) toks.push(cur.trim()); cur = ""; };
  for (const ch of sel) {
    if (ch === "(") depth++; else if (ch === ")") depth--;
    else if (ch === "[") br++; else if (ch === "]") br--;
    if (depth === 0 && br === 0 && ch === ">") { flush(); toks.push(">"); }
    else if (depth === 0 && br === 0 && /\s/.test(ch)) flush();
    else cur += ch;
  }
  flush();
  const out = []; let comb = " ";
  for (const t of toks) {
    if (t === ">") comb = ">";
    else { out.push({ compound: t, comb: out.length ? comb : null }); comb = " "; }
  }
  return out;
}
function matchCompound(node, compound) {
  if (!node || node.nodeType !== 1) return false;
  let rest = compound, m;
  if ((m = rest.match(/^([a-zA-Z][\w-]*|\*)/))) {
    if (m[1] !== "*" && node.tagName !== m[1].toUpperCase()) return false;
    rest = rest.slice(m[1].length);
  }
  while (rest.length) {
    if ((m = rest.match(/^\.([\w-]+)/))) {
      if (!String(node.attrs.class || "").split(/\s+/).includes(m[1])) return false;
    } else if ((m = rest.match(/^#([\w-]+)/))) {
      if (node.attrs.id !== m[1]) return false;
    } else if ((m = rest.match(/^\[\s*([\w-]+)\s*(?:([*^$|~]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\s*\]/))) {
      const actual = node.attrs[m[1]];
      if (actual === undefined) return false;
      const op = m[2], val = m[3] ?? m[4] ?? (m[5] !== undefined ? m[5].trim() : undefined);
      if (op === "=" && String(actual) !== val) return false;
      if (op === "*=" && !String(actual).includes(val)) return false;
      if (op === "^=" && !String(actual).startsWith(val)) return false;
      if (op === "$=" && !String(actual).endsWith(val)) return false;
    } else if ((m = rest.match(/^:(first-child|last-child|nth-child\((\d+)\))/))) {
      const sibs = node.parentElement ? node.parentElement.childNodes.filter((c) => c.nodeType === 1) : [node];
      const idx = sibs.indexOf(node);
      if (m[1] === "first-child" && idx !== 0) return false;
      if (m[1] === "last-child" && idx !== sibs.length - 1) return false;
      if (m[2] !== undefined && idx + 1 !== Number(m[2])) return false;
    } else {
      return false; // unsupported pseudo etc: never match
    }
    rest = rest.slice(m[0].length);
  }
  return true;
}
function matchComplexAt(node, parts, i) {
  if (!matchCompound(node, parts[i].compound)) return false;
  if (i === 0) return true;
  if (parts[i].comb === ">") {
    const p = node.parentElement;
    return !!p && p.nodeType === 1 && matchComplexAt(p, parts, i - 1);
  }
  let anc = node.parentElement;
  while (anc && anc.nodeType === 1) {
    if (matchComplexAt(anc, parts, i - 1)) return true;
    anc = anc.parentElement;
  }
  return false;
}
function matchAny(node, sel) {
  return splitTop(sel, ",").some((part) => {
    const parts = parseComplex(part);
    return parts.length > 0 && matchComplexAt(node, parts, parts.length - 1);
  });
}
function queryAll(root, sel) {
  const out = [];
  const walk = (n) => {
    for (const c of n.childNodes || []) {
      if (c.nodeType === 1 && matchAny(c, sel)) out.push(c);
      walk(c);
    }
  };
  walk(root);
  return out;
}
function detach(node) {
  if (node.parentElement) {
    const p = node.parentElement;
    p.childNodes = p.childNodes.filter((x) => x !== node);
    node.parentElement = null;
  }
}
function txt(s) {
  return { nodeType: 3, nodeValue: String(s), childNodes: [], parentElement: null, remove() { detach(this); } };
}
function cloneNodeOf(n) {
  if (n.nodeType === 3) return txt(n.nodeValue);
  const c = elNow(n.tagName.toLowerCase(), { ...n.attrs }, [], { style: n._style });
  for (const k of ["complete", "naturalWidth", "naturalHeight", "alt", "src", "currentSrc", "disabled", "scrollHeight", "clientHeight", "scrollTop"]) {
    if (k in n) c[k] = n[k];
  }
  for (const ch of n.childNodes) appendTo(c, cloneNodeOf(ch));
  return c;
}
function appendTo(p, c) { c.parentElement = p; p.childNodes.push(c); }
function elNow(tag, attrs = {}, children = [], opts = {}) {
  const e = {
    nodeType: 1, tagName: tag.toUpperCase(), childNodes: [], parentElement: null,
    attrs: { ...attrs }, _style: opts.style || null,
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    matches(sel) { return matchAny(this, sel); },
    querySelector(sel) { return queryAll(this, sel)[0] || null; },
    querySelectorAll(sel) { return queryAll(this, sel); },
    closest(sel) {
      let n = this;
      while (n && n.nodeType === 1) { if (matchAny(n, sel)) return n; n = n.parentElement; }
      return null;
    },
    cloneNode() { return cloneNodeOf(this); },
    remove() { detach(this); },
    getBoundingClientRect() { return { width: 100, height: 20 }; },
    get classList() {
      const self = this;
      const list = () => String(self.attrs.class || "").split(/\s+/).filter(Boolean);
      return { contains: (c) => list().includes(c) };
    },
  };
  Object.defineProperty(e, "textContent", {
    get() { return this.childNodes.map((c) => (c.nodeType === 3 ? c.nodeValue : c.textContent)).join(""); },
  });
  Object.defineProperty(e, "innerText", { get() { return this.textContent; } });
  for (const ch of children) appendTo(e, ch);
  Object.assign(e, opts.props || {});
  return e;
}
const el = elNow;
function makeDocument(rootEl) {
  const doc = {
    nodeType: 9, childNodes: [rootEl], title: "Google Gemini",
    querySelector(sel) { return queryAll(this, sel)[0] || null; },
    querySelectorAll(sel) { return queryAll(this, sel); },
  };
  rootEl.parentElement = doc;
  return doc;
}
globalThis.location = {
  href: "https://gemini.google.com/app/abc123def456",
  pathname: "/app/abc123def456",
  origin: "https://gemini.google.com",
  hostname: "gemini.google.com",
};
"""

_SCENARIO_TURNS = r"""
const imgUp = el("img", {}, [], { props: { src: "blob:x/1", currentSrc: "blob:x/1", alt: "up", complete: true, naturalWidth: 128, naturalHeight: 128 } });
const uq = el("user-query", {}, [
  el("span", { class: "cdk-visually-hidden" }, [txt("You said:")]),
  el("p", { class: "query-text-line" }, [txt("你好，")]),
  el("p", { class: "query-text-line" }, [txt("世界")]),
  el("div", {}, [imgUp]),
]);
const genImg = el("img", {}, [], { props: { alt: "compass", complete: true, naturalWidth: 2048, naturalHeight: 2048, src: "blob:y" } });
const dlBtn = el("button", { "data-test-id": "download-generated-image-button" }, [el("mat-icon", { "data-mat-icon-name": "download" })]);
const host = el("single-image", { class: "generated-image" }, [
  genImg,
  el("gem-icon-button", { "data-test-id": "download-generated-image-button" }, [dlBtn]),
]);
const mc = el("message-content", {}, [
  el("span", { class: "cdk-visually-hidden" }, [txt("Gemini said:")]),
  el("source-inline-chip", {}, [txt("CHIPXYZ")]),
  el("source-footnote", {}, [txt("FOOTNOTEZZ")]),
  el("p", {}, [txt("第一段。"), el("sup", {}, [txt("2")]), txt("完。")]),
  el("ol", {}, [
    el("li", {}, [el("p", {}, [txt("Python")])]),
    el("li", {}, [el("p", {}, [txt("Go")])]),
  ]),
  host,
]);
const mr = el("model-response", {}, [mc, el("message-actions", {}, [el("button", {}, [txt("复制")])])]);
globalThis.document = makeDocument(el("conversation-container", {}, [uq, mr]));
"""

_SCENARIO_STATUS_GENERATING = r"""
const stopBtn = el("button", {}, [el("mat-icon", { fonticon: "stop" })]);
const area = el("input-area-v2", {}, [stopBtn]);
const mr = el("model-response", {}, [
  el("div", { "aria-busy": "true" }, [el("message-content", {}, [el("p", {}, [txt("streaming…")])])]),
]);
const uq = el("user-query", {}, [el("p", { class: "query-text-line" }, [txt("hi")])]);
const anim = el("chat-loading-animation", {}, [], { style: { opacity: "0", display: "block" } });
globalThis.document = makeDocument(el("div", {}, [area, mr, uq, anim]));
"""

_SCENARIO_STATUS_IMAGE_ERROR = r"""
const img = el("img", {}, [], { props: { alt: "pending", complete: false, naturalWidth: 0 } });
const host = el("single-image", { class: "generated-image" }, [img, el("mat-progress-spinner", {})]);
const mr = el("model-response", {}, [el("message-content", {}, [el("p", {}, [txt("making image")])]), host]);
const uq = el("user-query", {}, [el("p", { class: "query-text-line" }, [txt("draw")])]);
const banner = el("gemini-quota-banner", {}, [txt("quota exceeded")]);
const area = el("input-area-v2", {}, [el("button", {}, [el("mat-icon", { fonticon: "mic" })])]);
globalThis.document = makeDocument(el("div", {}, [area, mr, uq, banner]));
"""

_SCENARIO_CHATS = r"""
globalThis.location = {
  href: "https://gemini.google.com/app/cccc3333dddd4444",
  pathname: "/app/cccc3333dddd4444",
  origin: "https://gemini.google.com",
  hostname: "gemini.google.com",
};
const row1 = el("div", { class: "conversation" }, [
  el("a", { href: "/app/aaaa1111bbbb2222" }, [txt("Pinned Research")]),
  el("mat-icon", { fonticon: "push_pin" }),
]);
const row2 = el("div", { class: "conversation" }, [
  el("a", { href: "/app/cccc3333dddd4444", class: "is-active" }, [txt("Python Tips")]),
]);
const ext = el("a", { href: "https://accounts.google.com/SignOutOptions" }, [txt("Sign out")]);
const list = el("conversations-list", { "data-test-id": "all-conversations" }, [row1, row2, ext]);
const scroller = el("infinite-scroller", {}, [list], { props: { scrollHeight: 900, clientHeight: 300 } });
globalThis.document = makeDocument(el("div", {}, [scroller]));
"""

_SCENARIO_MODES = r"""
const item1 = el("gem-menu-item", { role: "menuitemradio", "data-test-id": "bard-mode-option-abc123", "aria-checked": "true" }, [
  el("div", { class: "mode-title" }, [txt("日常帮助")]),
  el("div", { class: "mode-desc" }, [txt("4 Hydrogen")]),
]);
const item2 = el("gem-menu-item", { role: "menuitemradio", "data-test-id": "bard-mode-option-upsell_MODE_CATEGORY_ULTRA", "aria-checked": "false" }, [
  el("div", { class: "mode-title" }, [txt("代码和复杂工作")]),
  el("div", { class: "mode-desc" }, [txt("4 Carbon")]),
  el("mat-icon", { fonticon: "lock" }),
]);
const menu = el("gem-menu", { "data-test-id": "gem-mode-menu" }, [item1, item2]);
globalThis.document = makeDocument(el("div", {}, [menu]));
"""


def _run_probe(tmp_path: Path, expr: str, scenario: str) -> Any:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available for JS probe execution evidence")
    (tmp_path / "expr.js").write_text(expr, encoding="utf-8")
    runner = tmp_path / "runner.mjs"
    runner.write_text(
        "import { readFileSync } from 'node:fs';\n"
        "const expr = readFileSync(new URL('./expr.js', import.meta.url), 'utf8');\n"
        f"{_MINI_DOM}\n{scenario}\n"
        "console.log(JSON.stringify(await eval(expr)));\n",
        encoding="utf-8",
    )
    proc = subprocess.run([node, str(runner)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_turns_probe_js_cleans_hidden_chips_and_lists(tmp_path: Path) -> None:
    result = _run_probe(tmp_path, _JS_TURNS_PROBE, _SCENARIO_TURNS)
    assert result["chat_id"] == "abc123def456"
    assert len(result["turns"]) == 1
    turn = result["turns"][0]
    assert turn["user_prompt"] == "你好，\n世界"
    assert turn["uploaded_images"] == [
        {"src": "blob:x/1", "alt": "up", "width": 128, "height": 128}
    ]
    # Accessibility prefixes, citation chips and <sup> markers never leak into reply.
    assert turn["reply"] == "第一段。完。\n1. Python\n2. Go"
    assert "Gemini said" not in turn["reply"]
    assert "CHIPXYZ" not in turn["reply"]
    assert "FOOTNOTEZZ" not in turn["reply"]
    assert turn["generated_images"][0]["ready"] is True
    assert turn["generated_images"][0]["width"] == 2048
    assert turn["generated_images"][0]["has_download_button"] is True
    assert turn["has_actions"] is True


def test_status_probe_js_generating_signals(tmp_path: Path) -> None:
    raw = _run_probe(tmp_path, _JS_STATUS_PROBE, _SCENARIO_STATUS_GENERATING)
    assert raw["has_stop_button"] is True
    assert raw["has_busy_markdown"] is True
    # The hidden loading animation is reported by the probe but ignored by the classifier.
    assert raw["has_hidden_loading_animation"] is True
    assert raw["user_turns"] == 1 and raw["model_turns"] == 1
    assert classify_chat_status(raw)["state"] == "generating"


def test_status_probe_js_image_loading_and_error_banner(tmp_path: Path) -> None:
    raw = _run_probe(tmp_path, _JS_STATUS_PROBE, _SCENARIO_STATUS_IMAGE_ERROR)
    assert raw["has_stop_button"] is False
    assert raw["last_has_generated_image"] is True
    assert raw["last_image_ready"] is False
    assert raw["last_image_loading"] is True
    assert raw["error_signals"] == [{"source": "gemini-quota-banner", "text": "quota exceeded"}]
    classified = classify_chat_status(raw)
    assert classified["state"] == "error"
    assert classified["error_code"] == "quota_exceeded"


def test_chats_probe_js_excludes_external_links(tmp_path: Path) -> None:
    result = _run_probe(tmp_path, _JS_CHATS_PROBE, _SCENARIO_CHATS)
    chats = result["chats"]
    assert [c["chat_id"] for c in chats] == ["aaaa1111bbbb2222", "cccc3333dddd4444"]
    assert chats[0]["title"] == "Pinned Research"
    assert chats[0]["pinned"] is True and chats[0]["active"] is False
    assert chats[1]["title"] == "Python Tips"
    assert chats[1]["pinned"] is False and chats[1]["active"] is True
    assert result["sidebar_visible"] is True
    assert result["scrolled_more"] is True


def test_modes_probe_js_splits_name_and_description(tmp_path: Path) -> None:
    modes = _run_probe(tmp_path, _JS_MODES_PROBE, _SCENARIO_MODES)
    assert modes == [
        {
            "id": "abc123",
            "name": "日常帮助",
            "description": "4 Hydrogen",
            "selected": True,
            "locked": False,
            "available": True,
        },
        {
            "id": "upsell_MODE_CATEGORY_ULTRA",
            "name": "代码和复杂工作",
            "description": "4 Carbon",
            "selected": False,
            "locked": True,
            "available": False,
        },
    ]


# --- t0404 (Round 2 minor follow-ups): filters + remaining four probes ---

_SCENARIO_STATUS_FILTERED = r"""
const disabledStop = el("button", {}, [el("mat-icon", { fonticon: "stop" })], { props: { disabled: true } });
const hiddenStop = el("button", {}, [el("mat-icon", { fonticon: "stop" })], { style: { opacity: "0" } });
const area = el("input-area-v2", {}, [disabledStop, hiddenStop]);
const mr = el("model-response", {}, [
  el("message-content", {}, [el("p", {}, [txt("done")])]),
  el("message-actions", {}, [el("button", {}, [txt("复制")])]),
]);
const uq = el("user-query", {}, [el("p", { class: "query-text-line" }, [txt("hi")])]);
const banner = el("gemini-quota-banner", {}, [txt("quota exceeded")], { style: { opacity: "0" } });
globalThis.document = makeDocument(el("div", {}, [area, mr, uq, banner]));
"""

_SCENARIO_ACCOUNT_LOGGED_IN = r"""
const signOut = el("a", { class: "mavatar-footer-left", "aria-label": "Google 账号：Test User" }, [txt("Test User")]);
const pill = el("button", { class: "pill" }, [txt("Pro")]);
const modeBtn = el("button", { "data-test-id": "bard-mode-menu-button" }, [txt("自动")]);
const textbox = el("div", { class: "ql-editor", role: "textbox" }, [txt("")]);
globalThis.document = makeDocument(el("div", {}, [signOut, pill, modeBtn, textbox]));
"""

_SCENARIO_ACCOUNT_SIGNED_OUT = r"""
const loginCta = el("a", { href: "https://accounts.google.com/ServiceLogin" }, [txt("登录")]);
const modeBtn = el("button", { "data-test-id": "bard-mode-menu-button" }, [txt("自动")]);
const textbox = el("div", { class: "ql-editor", role: "textbox" }, [txt("")]);
globalThis.document = makeDocument(el("div", {}, [loginCta, modeBtn, textbox]));
"""

_SCENARIO_UPLOAD_PREVIEW = r"""
const readyImg = el("img", { src: "blob:x/1" }, [], { props: { complete: true, naturalWidth: 128 } });
const pendingImg = el("img", { src: "data:image/png;base64,AAA" }, [], { props: { complete: false, naturalWidth: 0 } });
const spinner = el("mat-progress-spinner", {});
const area = el("input-area-v2", {}, [readyImg, pendingImg, spinner]);
const quota = el("freemium-file-upload-quota-exceeded-disclaimer", {}, [txt("quota")], { style: { opacity: "0" } });
globalThis.document = makeDocument(el("div", {}, [area, quota]));
"""

_SCENARIO_HYDRATION_LOADING = r"""
const spin = el("mat-progress-spinner", {});
const wrap = el("div", { class: "loading-content-spinner-container" }, [spin]);
globalThis.document = makeDocument(el("div", {}, [wrap]));
globalThis.document.readyState = "interactive";
"""

_SCENARIO_HYDRATION_SETTLED = r"""
const spin = el("mat-progress-spinner", {}, [], { style: { opacity: "0" } });
const wrap = el("div", { class: "loading-content-spinner-container" }, [spin]);
globalThis.document = makeDocument(el("div", {}, [wrap]));
globalThis.document.readyState = "complete";
"""

_SCENARIO_PLUS_MENU = r"""
const item1 = el("gem-menu-item", { role: "menuitemcheckbox" }, [
  el("mat-icon", { fonticon: "image_create" }),
  el("span", {}, [txt("制作图片")]),
]);
const item2 = el("gem-menu-item", { role: "menuitemcheckbox", "aria-checked": "true" }, [
  el("mat-icon", {}, [txt("lock")]),
  el("span", {}, [txt("已锁定工具")]),
]);
const menu = el("gem-menu", {}, [item1, item2]);
globalThis.document = makeDocument(el("div", {}, [menu]));
"""


def test_status_probe_js_filters_disabled_hidden_stop_and_banner(tmp_path: Path) -> None:
    """f0006: disabled/hidden stop buttons and hidden banners never count."""
    raw = _run_probe(tmp_path, _JS_STATUS_PROBE, _SCENARIO_STATUS_FILTERED)
    assert raw["has_stop_button"] is False
    assert raw["error_signals"] == []
    assert classify_chat_status(raw)["state"] == "completed"


def test_account_probe_js_logged_in_and_signed_out(tmp_path: Path) -> None:
    """f0007: account probe extracts identity/plan/mode and gates sign-out state."""
    logged = _run_probe(tmp_path, _JS_ACCOUNT_PROBE, _SCENARIO_ACCOUNT_LOGGED_IN)
    assert logged["logged_in"] is True
    assert logged["account"] == "Google 账号：Test User"
    assert logged["plan"] == "Pro"
    assert logged["active_mode"] == "自动"
    assert logged["chat_id"] == "abc123def456"
    assert logged["has_textbox"] is True

    signed_out = _run_probe(tmp_path, _JS_ACCOUNT_PROBE, _SCENARIO_ACCOUNT_SIGNED_OUT)
    assert signed_out["logged_in"] is False
    assert signed_out["plan"] == ""
    assert signed_out["has_textbox"] is True


def test_upload_preview_probe_js_counts_ready_and_spinner(tmp_path: Path) -> None:
    """f0007: preview probe counts only loaded images; hidden quota banner ignored."""
    result = _run_probe(tmp_path, _JS_UPLOAD_PREVIEW, _SCENARIO_UPLOAD_PREVIEW)
    assert result == {"ready_count": 1, "spinner_count": 1, "quota_error": ""}


def test_hydration_state_probe_js_loading_vs_settled(tmp_path: Path) -> None:
    """f0007: hydration probe distinguishes visible loading from settled page."""
    loading = _run_probe(tmp_path, _JS_HYDRATION_STATE, _SCENARIO_HYDRATION_LOADING)
    assert loading == {"ready": "interactive", "loading_visible": True}
    settled = _run_probe(tmp_path, _JS_HYDRATION_STATE, _SCENARIO_HYDRATION_SETTLED)
    assert settled == {"ready": "complete", "loading_visible": False}


def test_plus_menu_items_probe_js_extracts_icons(tmp_path: Path) -> None:
    """f0007: plus-menu probe reads icon names and lock/disabled state."""
    items = _run_probe(tmp_path, _JS_PLUS_MENU_ITEMS, _SCENARIO_PLUS_MENU)
    assert items == [
        {"icon": "image_create", "text": "制作图片", "checked": False, "disabled": False},
        {"icon": "lock", "text": "已锁定工具", "checked": True, "disabled": True},
    ]


_SCENARIO_THINKING_MENU = r"""
const m1 = el("gem-menu-item", { role: "menuitemradio", "data-test-id": "bard-mode-option-carbon", "aria-checked": "true" }, [
  el("div", { class: "mode-title" }, [txt("Code & complex work")]),
  el("div", { class: "mode-desc" }, [txt("4 Carbon")]),
]);
const trigger = el("gem-menu-item", { role: "menuitem" }, [txt("Thinking level")]);
const modeMenu = el("gem-menu", { "data-test-id": "gem-mode-menu" }, [m1, trigger]);
const t1 = el("gem-menu-item", { role: "menuitemradio", "aria-checked": "false" }, [
  el("div", {}, [txt("Low")]),
  el("div", {}, [txt("Fast")]),
]);
const t2 = el("gem-menu-item", { role: "menuitemradio", "aria-checked": "true" }, [
  el("div", {}, [txt("High")]),
  el("div", {}, [txt("Deep reasoning")]),
]);
const t3 = el("gem-menu-item", { role: "menuitemradio", "aria-disabled": "true" }, [
  el("div", {}, [txt("Max")]),
  el("mat-icon", { fonticon: "lock" }),
]);
const subMenu = el("gem-menu", {}, [t1, t2, t3]);
globalThis.document = makeDocument(el("div", {}, [modeMenu, subMenu]));
"""


def test_thinking_menu_probes_js_detect_trigger_and_exclude_base_modes(tmp_path: Path) -> None:
    extras = _run_probe(tmp_path, _JS_MODE_MENU_EXTRAS_PROBE, _SCENARIO_THINKING_MENU)
    assert extras["menu_open"] is True
    assert extras["has_thinking_level"] is True
    assert "Thinking level" in extras["thinking_trigger_text"]

    levels = _run_probe(tmp_path, _JS_THINKING_OPTIONS_PROBE, _SCENARIO_THINKING_MENU)
    assert levels == [
        {"name": "Low", "description": "Fast", "selected": False, "locked": False, "available": True},
        {"name": "High", "description": "Deep reasoning", "selected": True, "locked": False, "available": True},
        {"name": "Max", "description": "", "selected": False, "locked": True, "available": False},
    ]

    closed = _run_probe(tmp_path, _JS_MODE_MENU_EXTRAS_PROBE, 'globalThis.document = makeDocument(el("div", {}, []));')
    assert closed == {"menu_open": False, "has_thinking_level": False, "thinking_trigger_text": ""}
