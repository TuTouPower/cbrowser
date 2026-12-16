"""t0386: skill docs / sites subdocs / registry contract consistency."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from cbrowser.agent_executor.sites.cli import run_site_command
from cbrowser.agent_executor.sites.registry import load_registry
from cbrowser.agent_executor.skill_guide import SKILL_GUIDE_TEXT

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / "assets" / "skills" / "cbrowser-agent"
SITES_DIR = SKILL_DIR / "sites"
SKILL_MD = SKILL_DIR / "SKILL.md"
ADAPTER_SRC_DIR = REPO_ROOT / "src" / "backend" / "cbrowser" / "agent_executor" / "sites"

# Personal-environment residue that must never ship in docs or adapters.
BANNED_PATTERNS = [
    re.compile(r"Us thd|US-thd"),
    re.compile(r"Us fae|US-fae"),
    re.compile(r"Us zkc|US-zkc"),
    re.compile(r"名称为\s*173|--search\s+173\b|173\s*环境"),
    re.compile(r"prf_[0-9a-f]{12,}"),
]


def _registry():
    return load_registry(include_env=False)


def _doc_file_for(adapter) -> str | None:
    candidates = [adapter.name, *adapter.aliases]
    for stem in candidates:
        if (SITES_DIR / f"{stem}.md").is_file():
            return f"{stem}.md"
    return None


def test_all_registered_sites_have_subdocs_and_skill_index_entries() -> None:
    registry = _registry()
    adapters = registry.adapters()
    assert len(adapters) == 16, [a.name for a in adapters]

    skill_text = SKILL_MD.read_text(encoding="utf-8")
    for adapter in adapters:
        doc = _doc_file_for(adapter)
        assert doc is not None, f"missing subdoc for site {adapter.name}"
        assert f"sites/{doc}" in skill_text, f"SKILL.md missing index entry for {doc}"
        # Backticked-token match: bare substring/word-boundary would
        # let e.g. "flow" be satisfied by "Workflow" or the prose
        # phrase "manual flow"; the index must name the adapter token.
        assert f"`{adapter.name}`" in skill_text, adapter.name

    # Every subdoc on disk belongs to a registered site (name or alias).
    known_stems = {a.name for a in adapters} | {al for a in adapters for al in a.aliases}
    for path in sorted(SITES_DIR.glob("*.md")):
        assert path.stem in known_stems, f"orphan site subdoc: {path.name}"


def test_site_cli_list_matches_registry(capsys: pytest.CaptureFixture[str]) -> None:
    import asyncio

    code = asyncio.run(run_site_command(["list"]))
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    listed = {s["name"] for s in payload["data"]["sites"]}
    assert listed == {a.name for a in _registry().adapters()}
    assert "flow" in listed


def test_flow_schema_covers_generation_actions(capsys: pytest.CaptureFixture[str]) -> None:
    import asyncio

    from cbrowser.agent_executor.sites.flow import FLOW_ADAPTER

    code = asyncio.run(run_site_command(["schema", "flow"]))
    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    actions = {a["name"] for a in payload["data"]["actions"]}
    assert actions == {a.name for a in FLOW_ADAPTER.actions}
    models_entry = next(a for a in payload["data"]["actions"] if a["name"] == "models")
    assert "project" in models_entry["params_schema"].get("properties", {})


def test_skill_md_site_contract_and_fallback_rules() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    for required in (
        "cbrowser-agent site list",
        "cbrowser-agent site info",
        "cbrowser-agent site schema",
        "--profile",
        "profile_required",
        "confirmation_required",
        "--adapter-dir",
        # Fallback loop: temporary dir first, report after.
        "临时目录先执行再汇报",
        "mktemp -d",
        # Experience consolidation workflow.
        "站点经验沉淀工作流",
        "探路验证",
        "去硬编码审查",
    ):
        assert required in text, required


def test_builtin_skill_guide_site_contract_and_fallback_rules() -> None:
    for adapter in _registry().adapters():
        assert f"`{adapter.name}`" in SKILL_GUIDE_TEXT, adapter.name
    for required in (
        "cbrowser-agent site list",
        "cbrowser-agent site schema",
        "--profile",
        "profile_required",
        "--adapter-dir",
        "Run First, Report After",
        "mktemp -d",
        "Consolidating Site Experience",
        "google_flow",
        "vcc_agency",
        "flower_yt",
    ):
        assert required in SKILL_GUIDE_TEXT, required


def test_site_subdocs_prefer_fixed_commands() -> None:
    adapters = {a.name: a for a in _registry().adapters()}
    stem_to_adapter = {}
    for adapter in adapters.values():
        stem_to_adapter[adapter.name] = adapter
        for alias in adapter.aliases:
            stem_to_adapter[alias] = adapter
    for path in sorted(SITES_DIR.glob("*.md")):
        adapter = stem_to_adapter[path.stem]
        text = path.read_text(encoding="utf-8")
        assert f"cbrowser-agent site {adapter.name}" in text, path.name


def test_no_personal_environment_hardcoding() -> None:
    targets = [SKILL_MD, *sorted(SITES_DIR.glob("*.md"))]
    targets += sorted(ADAPTER_SRC_DIR.glob("*.py"))
    offenders: list[str] = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for pattern in BANNED_PATTERNS:
            if pattern.search(text):
                offenders.append(f"{path.relative_to(REPO_ROOT)}: /{pattern.pattern}/")
    assert offenders == []
    # The specific historical residue (fixed profile name in reddit
    # doc) must not survive anywhere in the shipped skill docs.
    for path in [SKILL_MD, *sorted(SITES_DIR.glob("*.md"))]:
        assert "173" not in path.read_text(encoding="utf-8"), path.name
