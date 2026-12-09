"""t0349 AC-0002 unit tests: applications-directory symlink install/uninstall."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import desktop_app


def _make_bundle(root: Path, version: str) -> Path:
    app = root / f"cbrowser-{version}.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    resources.mkdir(parents=True)
    (contents / "Info.plist").write_text("<plist/>", encoding="utf-8")
    (resources / "desktop_build.json").write_text(
        json.dumps({"product": "cbrowser", "version": version}), encoding="utf-8"
    )
    return app


def test_install_creates_symlink_to_build_output(tmp_path: Path) -> None:
    app = _make_bundle(tmp_path / "build", "1.0.0")
    applications = tmp_path / "Applications"

    link = desktop_app.install_link(app, applications_dir=applications)

    assert link == applications / "cbrowser-1.0.0.app"
    assert link.is_symlink()
    assert desktop_app.link_target(link) == app.resolve()
    assert desktop_app.installed_version(link) == "1.0.0"


def test_install_refuses_same_name_without_replace(tmp_path: Path) -> None:
    first = _make_bundle(tmp_path / "v1", "1.0.0")
    second = _make_bundle(tmp_path / "v2", "2.0.0")
    applications = tmp_path / "Applications"
    desktop_app.install_link(first, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications)

    with pytest.raises(desktop_app.InstallError):
        desktop_app.install_link(second, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications)


def test_install_replace_switches_target_and_version(tmp_path: Path) -> None:
    first = _make_bundle(tmp_path / "v1", "1.0.0")
    second = _make_bundle(tmp_path / "v2", "2.0.0")
    applications = tmp_path / "Applications"
    link = desktop_app.install_link(first, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications)
    assert desktop_app.installed_version(link) == "1.0.0"

    desktop_app.install_link(
        second, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications, replace=True
    )

    assert desktop_app.link_target(link) == second.resolve()
    assert desktop_app.installed_version(link) == "2.0.0"


def test_install_replace_refuses_real_bundle_it_did_not_create(tmp_path: Path) -> None:
    build = _make_bundle(tmp_path / "build", "1.0.0")
    applications = tmp_path / "Applications"
    applications.mkdir()
    foreign = applications / "CBrowser.app"
    (foreign / "Contents" / "Resources").mkdir(parents=True)
    (foreign / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")

    with pytest.raises(desktop_app.InstallError):
        desktop_app.install_link(
            build, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications, replace=True
        )
    assert foreign.is_dir()
    assert not foreign.is_symlink()


def test_install_replace_refuses_a_foreign_symlink_until_forced(tmp_path: Path) -> None:
    build = _make_bundle(tmp_path / "build", "1.0.0")
    applications = tmp_path / "Applications"
    applications.mkdir()
    foreign_target = tmp_path / "Calculator.app"
    (foreign_target / "Contents").mkdir(parents=True)
    (foreign_target / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")
    link = applications / "CBrowser.app"
    link.symlink_to(foreign_target)

    with pytest.raises(desktop_app.InstallError):
        desktop_app.install_link(
            build, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications, replace=True
        )
    assert desktop_app.link_target(link) == foreign_target.resolve()

    desktop_app.install_link(
        build,
        name=desktop_app.APP_NAME_DEFAULT,
        applications_dir=applications,
        replace=True,
        force=True,
    )
    assert desktop_app.link_target(link) == build.resolve()


def test_uninstall_removes_link_but_keeps_application_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _make_bundle(tmp_path / "build", "1.0.0")
    applications = tmp_path / "Applications"
    data_root = tmp_path / "app-data"
    (data_root / "state").mkdir(parents=True)
    sentinel = data_root / "state" / "state_checkpoint.json"
    sentinel.write_text("{}", encoding="utf-8")
    link = desktop_app.install_link(app, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications)

    # If uninstall ever starts cleaning application data, this test fails
    # loudly instead of silently deleting the developer's real data root.
    def _forbidden_rmtree(*_args, **_kwargs):
        raise AssertionError("uninstall must not delete application data")

    monkeypatch.setattr(desktop_app.shutil, "rmtree", _forbidden_rmtree)

    receipt = desktop_app.uninstall_link(
        name=desktop_app.APP_NAME_DEFAULT,
        applications_dir=applications,
        data_root=data_root,
    )

    assert receipt.removed is True
    assert receipt.data_root == data_root
    assert not link.exists()
    assert not link.is_symlink()
    assert sentinel.is_file()


def test_uninstall_refuses_to_delete_a_real_bundle(tmp_path: Path) -> None:
    applications = tmp_path / "Applications"
    real = applications / "CBrowser.app"
    (real / "Contents").mkdir(parents=True)
    (real / "Contents" / "Info.plist").write_text("<plist/>", encoding="utf-8")
    with pytest.raises(desktop_app.InstallError):
        desktop_app.uninstall_link(name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications)
    assert real.is_dir()


def test_purge_requires_explicit_confirmation(tmp_path: Path) -> None:
    data_root = tmp_path / "app-data"
    log_root = tmp_path / "app-logs"
    (data_root / "state").mkdir(parents=True)
    log_root.mkdir()
    (log_root / "desktop.log").write_text("x", encoding="utf-8")
    with pytest.raises(desktop_app.InstallError):
        desktop_app.purge_desktop_data(data_root, log_root=log_root)
    assert data_root.is_dir()
    assert log_root.is_dir()

    removed = desktop_app.purge_desktop_data(
        data_root, confirm=True, log_root=log_root
    )
    assert data_root in removed
    assert log_root in removed
    assert not data_root.exists()
    assert not log_root.exists()


def test_purge_custom_root_never_touches_real_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Point HOME at a fake home so the pre-fix hard-coded
    # ~/Library/Logs/cbrowser lands in the sandbox. The old implementation
    # deletes that marker; the fixed one only cleans <data_root>/logs.
    fake_home = tmp_path / "home"
    real_logs = fake_home / "Library" / "Logs" / "cbrowser"
    real_logs.mkdir(parents=True)
    marker = real_logs / "desktop.log"
    marker.write_text("must survive", encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("CBROWSER_DESKTOP_LOG_DIR", raising=False)
    monkeypatch.delenv("CBROWSER_DESKTOP_DATA_ROOT", raising=False)

    data_root = tmp_path / "portable-data"
    (data_root / "state").mkdir(parents=True)
    (data_root / "logs").mkdir()
    (data_root / "logs" / "desktop.log").write_text("portable", encoding="utf-8")

    removed = desktop_app.purge_desktop_data(data_root, confirm=True)

    assert data_root in removed
    assert not data_root.exists()
    assert marker.is_file()
    assert marker.read_text(encoding="utf-8") == "must survive"


def test_install_requires_a_valid_app_bundle(tmp_path: Path) -> None:
    with pytest.raises(desktop_app.InstallError):
        desktop_app.install_link(tmp_path / "not-an-app", applications_dir=tmp_path / "Applications")


def test_purge_refuses_ancestor_log_root_including_symlinks(tmp_path: Path) -> None:
    parent = tmp_path / "parent"
    data_root = parent / "data"
    sibling = parent / "sibling-keep"
    data_root.mkdir(parents=True)
    sibling.mkdir(parents=True)
    (sibling / "important.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(desktop_app.InstallError, match="ancestor"):
        desktop_app.purge_desktop_data(data_root, confirm=True, log_root=parent)
    assert sibling.is_dir()
    assert (sibling / "important.txt").read_text(encoding="utf-8") == "keep"
    assert data_root.is_dir()

    link_to_parent = tmp_path / "parent-link"
    link_to_parent.symlink_to(parent)
    with pytest.raises(desktop_app.InstallError, match="ancestor"):
        desktop_app.purge_desktop_data(data_root, confirm=True, log_root=link_to_parent)
    assert sibling.is_dir()


def test_purge_env_data_root_never_touches_real_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    real_logs = fake_home / "Library" / "Logs" / "cbrowser"
    real_logs.mkdir(parents=True)
    marker = real_logs / "desktop.log"
    marker.write_text("real logs must survive", encoding="utf-8")

    env_root = tmp_path / "env-data"
    (env_root / "state").mkdir(parents=True)
    (env_root / "logs").mkdir()
    (env_root / "logs" / "desktop.log").write_text("env log", encoding="utf-8")

    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("CBROWSER_DESKTOP_DATA_ROOT", str(env_root))
    monkeypatch.delenv("CBROWSER_DESKTOP_LOG_DIR", raising=False)

    assert desktop_app.log_root_for(desktop_app.default_data_root()) == env_root.resolve() / "logs"
    removed = desktop_app.purge_desktop_data(confirm=True)
    assert env_root in removed
    assert not env_root.exists()
    assert marker.read_text(encoding="utf-8") == "real logs must survive"


def test_uninstall_guidance_quotes_spaces_and_includes_log_root() -> None:
    import shlex

    data_root = Path("/tmp/Application Support/cbrowser")
    log_root = Path("/tmp/Custom Logs/cbrowser")
    guidance = desktop_app.uninstall_guidance(data_root, log_root)
    cmd_line = next(
        line.strip()
        for line in guidance.splitlines()
        if "purge-data" in line
    )
    tokens = shlex.split(cmd_line)
    assert "--data-root" in tokens
    assert tokens[tokens.index("--data-root") + 1] == str(data_root)
    assert "--log-root" in tokens
    assert tokens[tokens.index("--log-root") + 1] == str(log_root)
    assert "--yes" in tokens


def test_install_link_uses_the_cbrowser_default_name(tmp_path: Path) -> None:
    build = _make_bundle(tmp_path / "build", "1.0.0")
    applications = tmp_path / "Applications"
    applications.mkdir()

    assert desktop_app.APP_NAME_DEFAULT == "CBrowser"
    link = desktop_app.install_link(
        build, name=desktop_app.APP_NAME_DEFAULT, applications_dir=applications
    )

    assert link == applications / "CBrowser.app"
