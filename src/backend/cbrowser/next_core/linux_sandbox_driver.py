"""Linux sandbox spawner, creation-time kernel nftables seal, and XShm/CDP guest daemon.

Implements the physical runtime execution layer of the clean-slate design:
1. Minimal-privilege sandbox spawner building exact dual-stack `nftables` atomic rulesets
   (no companion `policy-agent` container, single `cbrowser-isolated-br0` bridge)
2. Pre-warmed zygote fork command builder with CloakBrowser anti-fingerprint flags,
   per-profile fontconfig CJK `<rejectfont>` generation, and 4-state extension flags
3. Guest shared-memory `XShm` damage region coalescer & structured CDP Unicode input
   injector (`Input.insertText` / `Input.dispatchKeyEvent` — zero `xkbcomp` subprocesses)
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .sandbox_zygote import EgressRuleSet, SandboxRuntimeSpec
from .state_store import ProfileRecord

CJK_REJECT_LANGS: tuple[str, ...] = ("zh", "zh-cn", "zh-tw", "zh-hk", "zh-mo", "zh-sg")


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
    """Render an atomic dual-stack `nft -f` ruleset applied to target netns before browser exec."""
    lines = [
        "flush ruleset",
        "table inet cbrowser_egress {",
        "    chain output {",
        "        type filter hook output priority 0; policy drop;",
        '        oifname "lo" ip daddr 127.0.0.1 accept',
        '        oifname "lo" ip6 daddr ::1 accept',
        "        ct state established,related accept",
    ]
    if not rules.proxy_enforced:
        lines.extend(
            [
                "        ip daddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16 } drop",
                "        ip6 daddr { fc00::/7, fe80::/10 } drop",
                "        meta l4proto { tcp, udp } accept",
            ]
        )
    else:
        if rules.allow_loopback_dns:
            lines.append("        ip daddr 127.0.0.11 udp dport 53 accept")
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


def render_profile_fontconfig_xml(font_mount_dir: Path, *, include_cjk_fonts: bool) -> str:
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
    return f'<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n{xml_body}\n'


def sync_chromium_theme_preferences(user_data_dir: Path, color_scheme: str) -> None:
    """Synchronize native Chromium outer shell theme (`light`=1, `dark`=2) in `Default/Preferences`."""
    default_dir = user_data_dir / "Default"
    default_dir.mkdir(parents=True, exist_ok=True)
    prefs_path = default_dir / "Preferences"
    prefs: dict[str, Any] = {}
    if prefs_path.is_file():
        try:
            prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prefs = {}
    prefs.setdefault("browser", {}).setdefault("theme", {})["color_scheme2"] = 2 if color_scheme == "dark" else 1
    prefs.setdefault("extensions", {}).setdefault("theme", {})["system_theme"] = 0
    prefs_path.write_text(json.dumps(prefs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build_cloakbrowser_launch_argv(
    prof: ProfileRecord,
    spec: SandboxRuntimeSpec,
    *,
    chrome_binary: Path,
    proxy_url: str | None = None,
) -> list[str]:
    """Construct exact CloakBrowser Chromium argv with 4-state extension & anti-leak flags."""
    hw = spec.hardware
    argv = [
        str(chrome_binary),
        f"--user-data-dir={spec.user_data_dir}",
        f"--fingerprint={prof.fingerprint_seed}",
        f"--fingerprint-platform={prof.fingerprint_platform}",
        f"--fingerprint-hardware-concurrency={hw.cpu_cores}",
        f"--window-size={hw.screen_width},{hw.screen_height}",
        f"--lang={prof.locale}",
        "--disable-gtk-ime",
        "--no-first-run",
        "--no-default-browser-check",
        "--remote-debugging-address=127.0.0.1",
        "--remote-debugging-port=0",
    ]
    if prof.timezone:
        argv.append(f"--timezone={prof.timezone}")
    if prof.color_scheme == "dark":
        argv.append("--force-dark-mode")
    if prof.mute_audio:
        argv.append("--mute-audio")
    if prof.restore_session:
        argv.append("--restore-last-session")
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


@dataclass(frozen=True)
class CdpInputCommand:
    method: str
    params: dict[str, Any]


def translate_structured_input_to_cdp(
    kind: str,
    *,
    code: str = "",
    text: str = "",
    x: int = 0,
    y: int = 0,
    delta_x: float = 0.0,
    delta_y: float = 0.0,
) -> CdpInputCommand:
    """Translate structured input events directly into zero-keymap CDP protocol messages."""
    if kind == "text_commit":
        return CdpInputCommand("Input.insertText", {"text": text})
    if kind == "ime_preedit":
        return CdpInputCommand(
            "Input.imeSetComposition",
            {"text": text, "selectionStart": len(text), "selectionEnd": len(text)},
        )
    if kind in {"key_down", "key_up"}:
        return CdpInputCommand(
            "Input.dispatchKeyEvent",
            {"type": "rawKeyDown" if kind == "key_down" else "keyUp", "code": code},
        )
    if kind in {"pointer_down", "pointer_up", "pointer_move"}:
        evt_map = {"pointer_down": "mousePressed", "pointer_up": "mouseReleased", "pointer_move": "mouseMoved"}
        return CdpInputCommand(
            "Input.dispatchMouseEvent",
            {
                "type": evt_map[kind],
                "x": x,
                "y": y,
                "button": "left",
                "clickCount": 1 if kind != "pointer_move" else 0,
            },
        )
    if kind == "wheel":
        return CdpInputCommand(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": delta_x, "deltaY": delta_y},
        )
    raise ValueError(f"unsupported structured input kind: {kind!r}")
