"""Linux sandbox spawner, creation-time kernel nftables seal, and X11 XTest / Unicode input helpers.

Implements the physical runtime execution layer of the clean-slate design:
1. Minimal-privilege sandbox spawner building exact dual-stack `nftables` atomic rulesets
   (no companion `policy-agent` container, single `cbrowser-core-net` bridge)
2. Pre-warmed zygote fork command builder with CloakBrowser anti-fingerprint flags,
   full-desktop initial window placement (preserving popup window geometry per p175),
   per-profile fontconfig CJK `<rejectfont>` generation, and 4-state extension flags
3. Desktop-level X11 XTest button/keysym/Unicode mapping so tabs, omnibox, extensions,
   popups, and web viewports all receive real X11 pointer/keyboard events, alongside
   accurate CDP fallback translation.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .sandbox_types import EgressRuleSet

if TYPE_CHECKING:
    from .sandbox_zygote import SandboxRuntimeSpec
    from .state_store import ProfileRecord

CJK_REJECT_LANGS: tuple[str, ...] = ("zh", "zh-cn", "zh-tw", "zh-hk", "zh-mo", "zh-sg")

# Standard X11 KeySyms (<X11/keysymdef.h>) for non-character DOM KeyboardEvent.code values
_DOM_CODE_TO_KEYSYM: dict[str, int] = {
    "Backspace": 0xFF08,
    "Tab": 0xFF09,
    "Enter": 0xFF0D,
    "NumpadEnter": 0xFF8D,
    "Escape": 0xFF1B,
    "Space": 0x0020,
    "PageUp": 0xFF55,
    "PageDown": 0xFF56,
    "End": 0xFF57,
    "Home": 0xFF50,
    "ArrowLeft": 0xFF51,
    "ArrowUp": 0xFF52,
    "ArrowRight": 0xFF53,
    "ArrowDown": 0xFF54,
    "Insert": 0xFF63,
    "Delete": 0xFFFF,
    "ShiftLeft": 0xFFE1,
    "ShiftRight": 0xFFE2,
    "ControlLeft": 0xFFE3,
    "ControlRight": 0xFFE4,
    "CapsLock": 0xFFE5,
    "MetaLeft": 0xFFEB,
    "MetaRight": 0xFFEC,
    "AltLeft": 0xFFE9,
    "AltRight": 0xFFEA,
    "ContextMenu": 0xFF67,
    "Minus": ord("-"),
    "Equal": ord("="),
    "BracketLeft": ord("["),
    "BracketRight": ord("]"),
    "Backslash": ord("\\"),
    "Semicolon": ord(";"),
    "Quote": ord("'"),
    "Backquote": ord("`"),
    "Comma": ord(","),
    "Period": ord("."),
    "Slash": ord("/"),
}
for _i in range(1, 13):
    _DOM_CODE_TO_KEYSYM[f"F{_i}"] = 0xFFBE + (_i - 1)
for _d in range(10):
    _DOM_CODE_TO_KEYSYM[f"Digit{_d}"] = ord(str(_d))
    _DOM_CODE_TO_KEYSYM[f"Numpad{_d}"] = 0xFFB0 + _d
for _ch_ord in range(ord("A"), ord("Z") + 1):
    _DOM_CODE_TO_KEYSYM[f"Key{chr(_ch_ord)}"] = ord(chr(_ch_ord).lower())

_DOM_CODE_TO_VK: dict[str, int] = {
    "Backspace": 8,
    "Tab": 9,
    "Enter": 13,
    "NumpadEnter": 13,
    "ShiftLeft": 16,
    "ShiftRight": 16,
    "ControlLeft": 17,
    "ControlRight": 17,
    "AltLeft": 18,
    "AltRight": 18,
    "CapsLock": 20,
    "Escape": 27,
    "Space": 32,
    "PageUp": 33,
    "PageDown": 34,
    "End": 35,
    "Home": 36,
    "ArrowLeft": 37,
    "ArrowUp": 38,
    "ArrowRight": 39,
    "ArrowDown": 40,
    "Insert": 45,
    "Delete": 46,
    "MetaLeft": 91,
    "MetaRight": 92,
}


@dataclass(frozen=True)
class XShmDamageRegion:
    x: int
    y: int
    width: int
    height: int


def coalesce_damage_regions(
    regions: list[XShmDamageRegion],
    *,
    screen_width: int,
    screen_height: int,
    max_rects: int = 16,
) -> list[XShmDamageRegion]:
    """Clip and coalesce overlapping XDamage rectangles before `/dev/shm` readout."""
    clipped: list[XShmDamageRegion] = []
    for r in regions:
        x0 = max(0, min(screen_width, r.x))
        y0 = max(0, min(screen_height, r.y))
        x1 = max(x0, min(screen_width, r.x + r.width))
        y1 = max(y0, min(screen_height, r.y + r.height))
        if x1 > x0 and y1 > y0:
            clipped.append(XShmDamageRegion(x0, y0, x1 - x0, y1 - y0))
    if len(clipped) <= max_rects:
        return clipped
    min_x = min(r.x for r in clipped)
    min_y = min(r.y for r in clipped)
    max_x = max(r.x + r.width for r in clipped)
    max_y = max(r.y + r.height for r in clipped)
    return [XShmDamageRegion(min_x, min_y, max_x - min_x, max_y - min_y)]


def render_nftables_atomic_ruleset(rules: EgressRuleSet) -> str:
    """Render an atomic dual-stack `nft -f` ruleset scoped to `table inet cbrowser_egress`.

    Idempotently creates-then-deletes only `table inet cbrowser_egress` before defining it
    in the same `nft -f` transaction, leaving Docker's `table ip nat` embedded DNS
    (`127.0.0.11:53` DNAT/SNAT) completely intact (p202/t129).
    """
    lines = [
        "table inet cbrowser_egress",
        "delete table inet cbrowser_egress",
        "table inet cbrowser_egress {",
        "    chain output {",
        "        type filter hook output priority 0; policy drop;",
        '        oifname "lo" ip daddr 127.0.0.1 accept',
        '        oifname "lo" ip6 daddr ::1 accept',
        "        ct state established,related accept",
    ]
    if rules.allow_loopback_dns:
        lines.append('        oifname "lo" ip daddr 127.0.0.11 meta l4proto { udp, tcp } accept')
    if not rules.proxy_enforced:
        lines.extend(
            [
                "        ip daddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 } drop",
                "        ip6 daddr { fc00::/7, fe80::/10 } drop",
                "        meta l4proto { tcp, udp } accept",
            ]
        )
    else:
        v4_eps = [f"{ip} . {port}" for ip, port in rules.allowed_endpoints if ":" not in ip]
        v6_eps = [f"{ip} . {port}" for ip, port in rules.allowed_endpoints if ":" in ip]
        if v4_eps:
            joined = ", ".join(v4_eps)
            lines.append(f"        ip daddr . tcp dport {{ {joined} }} accept")
        if v6_eps:
            joined6 = ", ".join(v6_eps)
            lines.append(f"        ip6 daddr . tcp dport {{ {joined6} }} accept")
        lines.append("        icmpv6 type { nd-neighbor-solicit, nd-neighbor-advert } ip6 hoplimit 255 accept")

    lines.extend(["    }", "}"])
    return "\n".join(lines) + "\n"


def _segoe_variable_scan_rules_xml() -> str:
    """Expose Segoe UI Variable Text/Display/Small optical named instances.

    Fontconfig folds the regular Text instance into the default static face;
    the variable face shares its index, so the index+variable tests keep the
    two apart. Only Windows font sets carry ``SegUIVar.ttf``.
    """
    family = "Segoe UI Variable"
    faces: list[tuple[str, list[str]]] = [
        (name, [f'    <test name="style" compare="contains"><string>{name}</string></test>'])
        for name in ("Text", "Display", "Small")
    ]
    faces.append(
        (
            "Text",
            [
                '    <test name="style" compare="eq"><string>Regular</string></test>',
                '    <test name="index" compare="eq"><int>0</int></test>',
                '    <test name="variable" compare="eq"><bool>false</bool></test>',
            ],
        )
    )
    rules: list[str] = []
    for name, tests in faces:
        rules.extend(
            [
                '  <match target="scan">',
                f'    <test name="family" compare="eq"><string>{family}</string></test>',
                '    <test name="postscriptname" compare="contains">'
                "<string>SegoeUIVariable</string></test>",
                *tests,
                '    <edit name="family" mode="append" binding="strong">',
                f"      <string>{family} {name}</string>",
                "    </edit>",
                "  </match>",
            ]
        )
    return "\n".join(rules)


def render_profile_fontconfig_xml(
    font_mount_dir: Path,
    *,
    include_cjk_fonts: bool,
    platform: str | None = None,
) -> str:
    """Generate isolated fontconfig whitelist XML (hiding Linux base fonts & toggling CJK)."""
    root = ET.Element("fontconfig")
    dir_el = ET.SubElement(root, "dir")
    dir_el.text = str(font_mount_dir)

    if not include_cjk_fonts:
        selectfont = ET.SubElement(root, "selectfont")
        rejectfont = ET.SubElement(selectfont, "rejectfont")
        for lang in CJK_REJECT_LANGS:
            pat = ET.SubElement(rejectfont, "pattern")
            patelt = ET.SubElement(pat, "patelt", name="lang")
            s_el = ET.SubElement(patelt, "string")
            s_el.text = lang

    xml_body = ET.tostring(root, encoding="unicode")
    if platform == "windows":
        xml_body = xml_body.replace(
            "</fontconfig>", _segoe_variable_scan_rules_xml() + "\n</fontconfig>"
        )
    return f'<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n{xml_body}\n'


def render_openbox_rc_xml() -> str:
    """Render minimal Openbox config with zero margins while preserving popup geometry (p175/p195)."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
        "  <margins>\n"
        "    <top>0</top>\n"
        "    <bottom>0</bottom>\n"
        "    <left>0</left>\n"
        "    <right>0</right>\n"
        "  </margins>\n"
        "  <applications>\n"
        '    <application type="normal">\n'
        "      <decor>no</decor>\n"
        "    </application>\n"
        "  </applications>\n"
        "</openbox_config>\n"
    )


def sync_chromium_theme_preferences(
    user_data_dir: Path,
    color_scheme: str,
    *,
    screen_width: int | None = None,
    screen_height: int | None = None,
    download_dir: str | None = "/exchange/downloads",
) -> None:
    """Synchronize native Chromium shell theme, initial maximized placement, and download dir."""
    default_dir = user_data_dir / "Default"
    default_dir.mkdir(parents=True, exist_ok=True)
    prefs_path = default_dir / "Preferences"
    prefs: dict[str, Any] = {}
    if prefs_path.is_file():
        try:
            parsed = json.loads(prefs_path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                prefs = parsed
        except (OSError, json.JSONDecodeError):
            prefs = {}

    browser_sec = prefs.setdefault("browser", {})
    if not isinstance(browser_sec, dict):
        browser_sec = {}
        prefs["browser"] = browser_sec
    theme_sec = browser_sec.setdefault("theme", {})
    if not isinstance(theme_sec, dict):
        theme_sec = {}
        browser_sec["theme"] = theme_sec
    theme_sec["color_scheme2"] = 2 if color_scheme == "dark" else 1

    ext_sec = prefs.setdefault("extensions", {})
    if not isinstance(ext_sec, dict):
        ext_sec = {}
        prefs["extensions"] = ext_sec
    ext_theme = ext_sec.setdefault("theme", {})
    if not isinstance(ext_theme, dict):
        ext_theme = {}
        ext_sec["theme"] = ext_theme
    ext_theme["system_theme"] = 0

    if screen_width and screen_height and screen_width > 0 and screen_height > 0:
        browser_sec["window_placement"] = {
            "bottom": screen_height,
            "left": 0,
            "maximized": True,
            "right": screen_width,
            "top": 0,
            "work_area_bottom": screen_height,
            "work_area_left": 0,
            "work_area_right": screen_width,
            "work_area_top": 0,
        }

    if download_dir:
        dl_sec = prefs.setdefault("download", {})
        if not isinstance(dl_sec, dict):
            dl_sec = {}
            prefs["download"] = dl_sec
        dl_sec["default_directory"] = download_dir
        dl_sec["prompt_for_download"] = False
        sf_sec = prefs.setdefault("savefile", {})
        if not isinstance(sf_sec, dict):
            sf_sec = {}
            prefs["savefile"] = sf_sec
        sf_sec["default_directory"] = download_dir

    prefs_path.write_text(json.dumps(prefs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_cloakbrowser_launch_argv(
    prof: ProfileRecord,
    spec: SandboxRuntimeSpec,
    *,
    chrome_binary: Path,
    proxy_url: str | None = None,
) -> list[str]:
    """Construct exact CloakBrowser Chromium argv with full-desktop main window & anti-leak flags."""
    hw = spec.hardware
    argv = [
        str(chrome_binary),
        f"--user-data-dir={spec.user_data_dir}",
        f"--fingerprint={prof.fingerprint_seed}",
        f"--fingerprint-platform={prof.fingerprint_platform}",
        f"--fingerprint-hardware-concurrency={hw.cpu_cores}",
        # Use --start-maximized + Preferences window_placement instead of --window-size/--window-position:
        # Chromium applies --window-size to newly opened popup windows too, which breaks p175 popup bounds.
        "--start-maximized",
        f"--lang={prof.locale}",
        "--disable-gtk-ime",
        "--autoplay-policy=no-user-gesture-required",
        "--no-first-run",
        "--no-default-browser-check",
        # t086: never re-enable the engine's Canvas/WebGL/audio noise injection;
        # the persistent seed/platform still drive identity.
        "--fingerprint-noise=false",
        # t114: closing a window's last tab replaces it with a blank tab instead
        # of terminating the browser and dropping the workbench session.
        "--close-window-with-last-tab=never",
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
    ]
    effective_tz = (prof.timezone or getattr(spec, "effective_timezone", "") or "").strip()
    if effective_tz:
        argv.append(f"--timezone={effective_tz}")
    if prof.color_scheme == "dark":
        argv.append("--force-dark-mode")
    if prof.mute_audio:
        argv.append("--mute-audio")
    if prof.restore_session:
        argv.append("--restore-last-session")
    # t113 AC-008: bound Chromium renderer processes per profile container.
    raw_renderer_limit = os.environ.get("CBROWSER_RENDERER_PROCESS_LIMIT", "2").strip()
    try:
        renderer_limit = int(raw_renderer_limit)
    except ValueError:
        renderer_limit = 2
    if renderer_limit > 0:
        argv.append(f"--renderer-process-limit={renderer_limit}")
    if proxy_url:
        argv.extend(
            [
                f"--proxy-server={proxy_url}",
                "--disable-quic",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ]
        )

    if not prof.allow_extensions:
        argv.extend(["--disable-extensions", "--disable-component-extensions-with-background-pages"])
    elif spec.readonly_extension_mounts:
        joined = ",".join(str(p) for p in spec.readonly_extension_mounts)
        argv.extend([f"--disable-extensions-except={joined}", f"--load-extension={joined}"])

    return argv


def dom_button_to_x11_button(code: str) -> int:
    """Map DOM MouseEvent.button ('0','1','2','3','4') to X11 button numbers (1,2,3,8,9)."""
    mapping = {
        "": 1,
        "primary": 1,
        "0": 1,
        "left": 1,
        "1": 2,
        "middle": 2,
        "2": 3,
        "right": 3,
        "3": 8,
        "4": 9,
    }
    return mapping.get(code.strip().lower(), 1)


def unicode_char_to_x11_keysym(ch: str) -> int | None:
    """Convert a single Unicode character to its canonical X11 KeySym."""
    if len(ch) != 1:
        return None
    cp = ord(ch)
    if 0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF:
        return cp
    if 0x100 <= cp <= 0x10FFFF:
        return 0x01000000 | cp
    return None


def dom_code_to_x11_keysym(code: str, key: str = "") -> int | None:
    """Resolve DOM KeyboardEvent (code, key) into an X11 KeySym."""
    if code in _DOM_CODE_TO_KEYSYM and (not key or len(key) > 1 or code == "Space"):
        return _DOM_CODE_TO_KEYSYM[code]
    if len(key) == 1:
        ks = unicode_char_to_x11_keysym(key)
        if ks is not None:
            return ks
    return _DOM_CODE_TO_KEYSYM.get(code)


@dataclass(frozen=True)
class CdpInputCommand:
    method: str
    params: dict[str, Any]


def translate_structured_input_to_cdp(
    kind: str,
    *,
    code: str = "",
    key: str = "",
    text: str = "",
    x: int = 0,
    y: int = 0,
    delta_x: float = 0.0,
    delta_y: float = 0.0,
    modifiers: int = 0,
) -> CdpInputCommand:
    """Translate structured input events into accurate CDP protocol messages (fallback & CJK)."""
    if kind == "text_commit":
        return CdpInputCommand("Input.insertText", {"text": text})
    if kind == "ime_preedit":
        return CdpInputCommand(
            "Input.imeSetComposition",
            {"text": text, "selectionStart": len(text), "selectionEnd": len(text)},
        )
    if kind in {"key_down", "key_up"}:
        vk = _DOM_CODE_TO_VK.get(code, 0)
        if vk == 0 and code.startswith("Key") and len(code) == 4:
            vk = ord(code[3].upper())
        elif vk == 0 and code.startswith("Digit") and len(code) == 6:
            vk = ord(code[5])
        resolved_key = key or (code[3:].lower() if code.startswith("Key") and len(code) == 4 else code)
        params: dict[str, Any] = {
            "type": "rawKeyDown" if kind == "key_down" else "keyUp",
            "code": code,
            "key": resolved_key,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
        if modifiers:
            params["modifiers"] = modifiers
        return CdpInputCommand("Input.dispatchKeyEvent", params)
    if kind in {"pointer_down", "pointer_up", "pointer_move"}:
        evt_map = {"pointer_down": "mousePressed", "pointer_up": "mouseReleased", "pointer_move": "mouseMoved"}
        btn_map = {"0": "left", "left": "left", "1": "middle", "middle": "middle", "2": "right", "right": "right"}
        button = "none" if kind == "pointer_move" and not code else btn_map.get(code.strip().lower(), "left")
        return CdpInputCommand(
            "Input.dispatchMouseEvent",
            {
                "type": evt_map[kind],
                "x": x,
                "y": y,
                "button": button,
                "clickCount": 1 if kind != "pointer_move" else 0,
            },
        )
    if kind == "wheel":
        return CdpInputCommand(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": delta_x, "deltaY": delta_y},
        )
    raise ValueError(f"unsupported structured input kind: {kind!r}")
