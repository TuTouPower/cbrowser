"""t034: runtime upgrade must keep SQLAlchemy asyncio extra wired.

t125 contract change: retired `test_selkies_asset_extraction_resolves_path_dynamically`
because `tests/fixtures/gateway_probe/selkies_assets.py` and `scripts/vendor_selkies_web.py`
have been permanently deleted along with legacy Selkies web assets.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_api_group_installs_sqlalchemy_asyncio_extra() -> None:
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    api = pyproject["dependency-groups"]["api"]
    assert any("sqlalchemy[asyncio]" in item for item in api), (
        "SQLAlchemy 2.1 asyncio requires greenlet; api group must use the "
        "asyncio extra"
    )
    requirements = (
        REPO_ROOT / "config" / "docker" / "api_runtime" / "requirements.txt"
    ).read_text(encoding="utf-8")
    assert "greenlet==" in requirements
