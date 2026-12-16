"""t0407: real execution of Claude page JS probes against a stub DOM (Node)."""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from cbrowser.agent_executor.sites.claude import classify_chat_status
from cbrowser.agent_executor.sites.claude_probes import (
    _JS_ACCOUNT_PROBE,
    _JS_CHATS_PROBE,
    _JS_FILES_PROBE,
    _JS_HYDRATION_STATE,
    _JS_MODEL_MENU_PROBE,
    _JS_STATUS_PROBE,
    _JS_SUBMENU_PROBE,
    _JS_TURNS_PROBE,
    _JS_UPLOAD_PREVIEW,
    build_wiggle_download_js,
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
    } else if ((m = rest.match(/^\[\s*([\w-]+)\s*(?:([*^$|~]?=)\s*(?:"([^"]*)"|'([^']*)'|([^\]]*)))?\s*(?:\s+[iI])?\s*\]/))) {
      const actual = node.attrs[m[1]];
      if (actual === undefined) return false;
      const op = m[2], val = m[3] ?? m[4] ?? (m[5] !== undefined ? m[5].trim() : undefined);
      const aL = String(actual).toLowerCase(), vL = val !== undefined ? val.toLowerCase() : "";
      if (op === "=" && aL !== vL) return false;
      if (op === "*=" && !aL.includes(vL)) return false;
      if (op === "^=" && !aL.startsWith(vL)) return false;
      if (op === "$=" && !aL.endsWith(vL)) return false;
    } else {
      return false;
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
  for (const k of ["complete", "naturalWidth", "naturalHeight", "alt", "src", "currentSrc", "disabled"]) {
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
    contains(target) {
      let n = target;
      while (n) { if (n === this) return true; n = n.parentElement; }
      return false;
    },
    cloneNode() { return cloneNodeOf(this); },
    remove() { detach(this); },
    getBoundingClientRect() { return { width: 100, height: 20 }; },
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
    nodeType: 9, childNodes: [rootEl], title: "Claude", readyState: "complete",
    querySelector(sel) { return queryAll(this, sel)[0] || null; },
    querySelectorAll(sel) { return queryAll(this, sel); },
  };
  rootEl.parentElement = doc;
  return doc;
}
globalThis.location = {
  href: "https://claude.ai/chat/11111111-2222-3333-4444-555555555555",
  pathname: "/chat/11111111-2222-3333-4444-555555555555",
  search: "",
  origin: "https://claude.ai",
  hostname: "claude.ai",
};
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


def test_account_probe_js_logged_in_incognito_and_signed_out(tmp_path: Path) -> None:
    scen = r"""
    globalThis.location.href = "https://claude.ai/new?incognito=true";
    globalThis.location.pathname = "/new";
    globalThis.location.search = "?incognito=true";
    const root = el("div", {}, [
      el("button", { "data-testid": "user-menu-button" }, [txt("Alice\nFree")]),
      el("button", { "data-testid": "model-selector-dropdown", "aria-label": "Model: Sonnet 5.5 Extra" }, [txt("Sonnet 5.5\nExtra")]),
      el("div", { "data-testid": "incognito-frame" }, [txt("Incognito chat")]),
      el("div", { "data-testid": "chat-input", role: "textbox" }, []),
    ]);
    globalThis.document = makeDocument(root);
    """
    res = _run_probe(tmp_path, _JS_ACCOUNT_PROBE, scen)
    assert res["logged_in"] is True
    assert res["account"] == "Alice"
    assert res["plan"] == "Free"
    assert res["model_label"] == "Model: Sonnet 5.5 Extra"
    assert res["incognito"] is True
    assert res["chat_id"] is None
    assert res["has_textbox"] is True

    signed_out = _run_probe(
        tmp_path,
        _JS_ACCOUNT_PROBE,
        'globalThis.location.pathname = "/login"; globalThis.document = makeDocument(el("div", {}, [el("a", { href: "/login" }, [txt("Log in")])]));',
    )
    assert signed_out["logged_in"] is False


def test_model_menu_and_submenu_probes_js(tmp_path: Path) -> None:
    scen = r"""
    const m1 = el("div", { role: "menuitem" }, [txt("Opus 5.5\nPro\nFor complex work\nUpgrade")]);
    const m2 = el("div", { role: "menuitemradio", "aria-checked": "true" }, [txt("Sonnet 5.5\nMost efficient")]);
    const m3 = el("div", { role: "menuitemradio", "aria-checked": "false" }, [txt("Haiku 5.5\nFastest")]);
    const eff = el("div", { role: "menuitem" }, [txt("Effort\nExtra")]);
    const more = el("div", { role: "menuitem" }, [txt("More models")]);
    const learn = el("a", { role: "menuitem" }, [txt("Learn more")]);
    const menu0 = el("div", { role: "menu" }, [m1, m2, m3, eff, more, learn]);
    const e1 = el("div", { role: "menuitemradio", "aria-checked": "false" }, [txt("Low")]);
    const e2 = el("div", { role: "menuitemradio", "aria-checked": "true" }, [txt("Extra")]);
    const e3 = el("div", { role: "menuitemradio", "aria-checked": "false" }, [txt("Max\n5× or more usage")]);
    const menu1 = el("div", { role: "menu" }, [e1, e2, e3]);
    globalThis.document = makeDocument(el("div", {}, [menu0, menu1]));
    """
    primary = _run_probe(tmp_path, _JS_MODEL_MENU_PROBE, scen)
    assert primary["menu_open"] is True
    assert primary["has_effort"] is True
    assert primary["has_more_models"] is True
    assert [m["name"] for m in primary["models"]] == ["Opus 5.5", "Sonnet 5.5", "Haiku 5.5"]
    assert primary["models"][0]["locked"] is True and primary["models"][0]["tier_hint"] == "Pro"
    assert primary["models"][1]["selected"] is True and primary["models"][1]["locked"] is False

    sub = _run_probe(tmp_path, _JS_SUBMENU_PROBE, scen)
    assert [s["name"] for s in sub] == ["Low", "Extra", "Max"]
    assert sub[1]["selected"] is True
    assert sub[2]["locked"] is False
    assert sub[2]["tier_hint"] == ""


def test_chats_probe_js_api_and_dom_fallback(tmp_path: Path) -> None:
    api_scen = r"""
    globalThis.fetch = async (url) => {
      if (url === "/api/organizations") return { ok: true, json: async () => [{ uuid: "org-1" }] };
      return { ok: true, json: async () => [
        { uuid: "11111111-2222-3333-4444-555555555555", name: "Active Chat", is_starred: true, model: "claude-sonnet-5-5", settings: { effort_level: "xhigh" } },
        { uuid: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", name: "Old Chat", is_starred: false, model: "claude-haiku-5-5", settings: { effort_level: "low" } }
      ] };
    };
    globalThis.document = makeDocument(el("div", {}, []));
    """
    res_api = _run_probe(tmp_path, _JS_CHATS_PROBE, api_scen)
    assert res_api["source"] == "api"
    assert res_api["chats"][0]["pinned"] is True and res_api["chats"][0]["active"] is True
    assert res_api["chats"][1]["effort"] == "low"

    dom_scen = r"""
    globalThis.fetch = async () => ({ ok: false, status: 500 });
    const pLink = el("a", { href: "/chat/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" }, [txt("Pinned Thread")]);
    const rLink = el("a", { href: "/chat/11111111-2222-3333-4444-555555555555", "aria-current": "page" }, [txt("Current Thread")]);
    globalThis.document = makeDocument(el("div", { "data-testid": "sidebar" }, [
      el("section", { "data-testid": "sidebar-pinned" }, [pLink]),
      el("div", { "data-testid": "sidebar-recents" }, [rLink]),
    ]));
    """
    res_dom = _run_probe(tmp_path, _JS_CHATS_PROBE, dom_scen)
    assert res_dom["source"] == "dom"
    assert [c["pinned"] for c in res_dom["chats"]] == [True, False]
    assert res_dom["chats"][1]["active"] is True


def test_status_and_turns_probes_js_streaming_stopped_and_errors(tmp_path: Path) -> None:
    # Tool-phase generating where Stop button disappeared momentarily but data-is-streaming="true"
    tool_gen = r"""
    const row1 = el("div", { "data-testid": "transcript-row" }, [
      el("div", { "data-testid": "user-message" }, [txt("hello")])
    ]);
    const row2 = el("div", { "data-testid": "transcript-row" }, [
      el("div", { "data-testid": "assistant-message", "data-is-streaming": "true" }, [
        el("div", { "data-testid": "TurnStatus" }, [txt("Running tool")]),
        el("div", { class: "standard-markdown" }, [el("p", {}, [txt("Working...")])])
      ])
    ]);
    globalThis.document = makeDocument(el("div", {}, [row1, row2]));
    """
    st_gen = _run_probe(tmp_path, _JS_STATUS_PROBE, tool_gen)
    assert st_gen["has_stop_button"] is False and st_gen["is_streaming"] is True
    assert classify_chat_status(st_gen)["state"] == "generating"

    # Stopped turn without message-actions still classifies completed + extracts turns cleanly
    stopped_scen = r"""
    const row1 = el("div", { "data-testid": "transcript-row" }, [
      el("div", { "data-testid": "file-thumbnail" }, [txt("note.txt")]),
      el("div", { "data-testid": "user-message" }, [el("p", {}, [txt("Step 1")]), el("p", {}, [txt("Step 2")])])
    ]);
    const row2 = el("div", { "data-testid": "transcript-row" }, [
      el("div", { "data-testid": "assistant-message", "data-is-streaming": "false" }, [
        el("div", { "data-testid": "TurnStatus" }, [txt("Thinking about steps")]),
        el("div", { class: "standard-markdown" }, [
          el("ol", {}, [el("li", {}, [txt("First")]), el("li", {}, [txt("Second")])])
        ]),
        el("button", { "aria-label": "Download Output" }, [txt("dl")])
      ]),
      el("div", {}, [txt("You stopped Claude’s response")])
    ]);
    const hiddenErr = el("div", { "data-testid": "failed-send-status-region" }, [txt("ignore")], { style: { display: "none" } });
    globalThis.document = makeDocument(el("div", {}, [row1, row2, hiddenErr]));
    """
    st_stop = _run_probe(tmp_path, _JS_STATUS_PROBE, stopped_scen)
    assert st_stop["stopped_by_user"] is True and st_stop["error_signals"] == []
    assert classify_chat_status(st_stop)["state"] == "completed"

    turns = _run_probe(tmp_path, _JS_TURNS_PROBE, stopped_scen)
    t0 = turns["turns"][0]
    assert t0["user_prompt"] == "Step 1\nStep 2"
    assert t0["uploaded_files"] == ["note.txt"]
    assert t0["reply"] == "1. First\n2. Second"
    assert t0["thinking"] == "Thinking about steps"
    assert t0["stopped_by_user"] is True
    assert t0["artifacts"][0]["label"] == "Download Output"


def test_upload_hydration_and_files_probes_js(tmp_path: Path) -> None:
    up_scen = r"""
    const form = el("form", {}, [
      el("div", { "data-testid": "chat-input" }, []),
      el("div", { "data-testid": "file-thumbnail" }, [
        el("img", { src: "blob:https://claude.ai/1" }, [], { props: { complete: true, naturalWidth: 64 } })
      ]),
      el("div", { "data-testid": "file-thumbnail" }, [txt("notes.txt")]),
      el("button", { "aria-label": "Remove pic.png" }, [txt("x")]),
      el("button", { "aria-label": "Remove notes.txt" }, [txt("x")]),
    ]);
    globalThis.document = makeDocument(form);
    """
    up = _run_probe(tmp_path, _JS_UPLOAD_PREVIEW, up_scen)
    assert up["ready_count"] == 2
    assert up["img_ready"] == 1
    assert up["spinner_count"] == 0
    assert up["file_names"] == ["pic.png", "notes.txt"]

    hyd = _run_probe(tmp_path, _JS_HYDRATION_STATE, 'globalThis.document = makeDocument(el("div", {}, [el("div", { "data-testid": "chat-input" }, [])]));')
    assert hyd == {"ready": "complete", "has_input": True, "loading_visible": False}

    files_scen = r"""
    globalThis.fetch = async (url) => {
      if (url === "/api/organizations") return { ok: true, json: async () => [{ uuid: "org-1" }] };
      if (url.includes("/wiggle/list-files")) return {
        ok: true,
        json: async () => ({
          files: ["/mnt/user-data/outputs/demo.txt"],
          files_metadata: [{ path: "/mnt/user-data/outputs/demo.txt", size: 12, content_type: "text/plain", custom_metadata: { filename: "demo.txt" } }]
        })
      };
      if (url.includes("/artifacts/")) return {
        ok: true,
        json: async () => ({ artifact_versions: [{ uuid: "art-1", title: "Report", type: "text/markdown" }] })
      };
      return { ok: false, status: 404 };
    };
    globalThis.document = makeDocument(el("div", {}, []));
    """
    files_res = _run_probe(tmp_path, _JS_FILES_PROBE, files_scen)
    assert len(files_res["files"]) == 2
    assert files_res["files"][0]["name"] == "demo.txt"
    assert files_res["files"][1]["kind"] == "artifact"


def test_error_banners_files_drawer_and_wiggle_download_js(tmp_path: Path) -> None:
    err_scen = r"""
    const row1 = el("div", { "data-testid": "transcript-row" }, [el("div", { "data-testid": "user-message" }, [txt("hi")])]);
    const row2 = el("div", { "data-testid": "transcript-row" }, [
      el("div", { "data-testid": "assistant-message", "data-is-streaming": "false" }, [el("p", {}, [txt("partial")])])
    ]);
    const visErr = el("div", { "data-testid": "failed-send-status-region" }, [txt("Rate limit exceeded (429)")]);
    globalThis.document = makeDocument(el("div", {}, [row1, row2, visErr]));
    """
    st_err = _run_probe(tmp_path, _JS_STATUS_PROBE, err_scen)
    assert len(st_err["error_signals"]) >= 1
    classified = classify_chat_status(st_err)
    assert classified["state"] == "error" and classified["error_code"] == "risk_rejected"
    up_err_scen = r"""
    const form = el("form", {}, [
      el("div", { "data-testid": "chat-input" }, []),
      el("div", { role: "alert" }, [txt("File exceeds size limit")]),
    ]);
    globalThis.document = makeDocument(form);
    """
    up_err = _run_probe(tmp_path, _JS_UPLOAD_PREVIEW, up_err_scen)
    assert "exceeds size limit" in up_err["upload_error"].lower()

    drawer_dom_scen = r"""
    globalThis.fetch = async () => ({ ok: false, status: 500 });
    const drawer = el("div", { "data-chat-files-list": "true" }, [
      el("div", { "data-testid": "file-thumbnail" }, [txt("brief.pdf\npdf")])
    ]);
    const inlineCard = el("button", { "aria-label": "Download Summary" }, [txt("Summary")]);
    globalThis.document = makeDocument(el("div", {}, [drawer, inlineCard]));
    """
    dom_files = _run_probe(tmp_path, _JS_FILES_PROBE, drawer_dom_scen)
    assert [f["source"] for f in dom_files["files"]] == ["files_drawer", "dom_card"]
    assert dom_files["files"][0]["name"] == "brief.pdf"
    assert dom_files["files"][1]["kind"] == "inline_card"

    wiggle_js = build_wiggle_download_js("cid-1", "/mnt/user-data/outputs/demo.txt")
    wiggle_scen = r"""
    globalThis.fetch = async (url) => {
      if (url === "/api/organizations") return { ok: true, json: async () => [{ uuid: "org-1" }] };
      if (url === "/api/organizations/org-1/conversations/cid-1/wiggle/download-file?path=%2Fmnt%2Fuser-data%2Foutputs%2Fdemo.txt") {
        const bytes = new TextEncoder().encode("HELLO_WIGGLE");
        return { ok: true, status: 200, arrayBuffer: async () => bytes.buffer };
      }
      return { ok: false, status: 404 };
    };
    globalThis.document = makeDocument(el("div", {}, []));
    """
    res = _run_probe(tmp_path, wiggle_js, wiggle_scen)
    assert res["ok"] is True and res["len"] == 12
    assert base64.b64decode(res["b64"]) == b"HELLO_WIGGLE"
