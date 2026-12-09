"""t0362: desktop shell mainMenu must carry a standard Edit menu.

macOS routes hardware Cmd-key equivalents through ``NSApp.mainMenu``
(``performKeyEquivalent``) before delivering actions such as ``paste:``
to the first responder. A Quit-only menu therefore leaves Cmd+V (and
the other editing shortcuts) with no route into the WKWebView, which
made the login access-token field unpasteable in the desktop shell.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL_SOURCE = ROOT / "src" / "desktop" / "shell" / "main.swift"

# title -> (selector, keyEquivalent) for the standard Edit menu items.
EXPECTED_EDIT_ITEMS = {
    "Undo": ("UndoManager.undo", "z"),
    "Redo": ("UndoManager.redo", "Z"),
    "Cut": ("NSText.cut(_:)", "x"),
    "Copy": ("NSText.copy(_:)", "c"),
    "Paste": ("NSText.paste(_:)", "v"),
    "Select All": ("NSText.selectAll(_:)", "a"),
}

_ITEM_RE = re.compile(
    r'NSMenuItem\(\s*title:\s*"(?P<title>[^"]+)"\s*,\s*'
    r"action:\s*#selector\((?P<action>.+?)\)\s*,\s*"
    r'keyEquivalent:\s*"(?P<key>[^"]*)"\s*\)'
)


def _install_menu_source() -> str:
    source = SHELL_SOURCE.read_text(encoding="utf-8")
    start = source.index("private func installMenu()")
    end = source.index("private func makeWindow()", start)
    return source[start:end]


def test_main_menu_includes_standard_edit_menu_with_paste() -> None:
    body = _install_menu_source()

    assert 'NSMenu(title: "Edit")' in body
    items = {
        match.group("title"): (match.group("action"), match.group("key"))
        for match in _ITEM_RE.finditer(body)
    }
    for title, expected in EXPECTED_EDIT_ITEMS.items():
        assert items.get(title) == expected, (
            f"Edit menu item {title!r}: {items.get(title)!r} != {expected!r}"
        )


def test_edit_menu_items_target_first_responder() -> None:
    body = _install_menu_source()

    # Items are constructed without an explicit target, so AppKit
    # dispatches their actions along the responder chain to the
    # WKWebView field editor instead of a fixed receiver.
    assert "editMenu" in body
    assert ".target = self" not in body.split('NSMenu(title: "Edit")', 1)[1]
    assert "mainMenu.addItem(editItem)" in body
